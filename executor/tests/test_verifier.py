from unittest.mock import MagicMock, patch

import httpx
import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from verifier import (
    Health,
    PrometheusError,
    Verdict,
    _query,
    check_health,
    verify,
    verify_deployment,
    wait_for_rollout,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def fake_query(alerts=None, traffic="1.5"):
    def _q(promql):
        if promql.startswith("ALERTS"):
            return alerts or []
        if traffic is None:
            return []
        return [{"metric": {}, "value": [0, traffic]}]

    return _q


def make_dep(generation=2, observed=2, desired=1, updated=1, total=1, available=1):
    return client.V1Deployment(
        metadata=client.V1ObjectMeta(generation=generation),
        spec=client.V1DeploymentSpec(
            replicas=desired,
            selector=client.V1LabelSelector(),
            template=client.V1PodTemplateSpec(),
        ),
        status=client.V1DeploymentStatus(
            observed_generation=observed,
            updated_replicas=updated,
            replicas=total,
            available_replicas=available,
        ),
    )


# ---- check_health ----


def test_healthy_when_no_alerts_and_traffic():
    with patch("verifier._query", side_effect=fake_query()):
        health, _ = check_health("checkoutservice")
    assert health == Health.HEALTHY


def test_unhealthy_when_alert_active():
    alerts = [{"metric": {"alertname": "WardenErrorBudgetBurnFast"}, "value": [0, "1"]}]
    with patch("verifier._query", side_effect=fake_query(alerts=alerts)):
        health, message = check_health("checkoutservice")
    assert health == Health.UNHEALTHY
    assert "WardenErrorBudgetBurnFast" in message


def test_unknown_when_no_traffic():
    with patch("verifier._query", side_effect=fake_query(traffic="0")):
        health, _ = check_health("frontend")
    assert health == Health.UNKNOWN


def test_unknown_when_traffic_series_missing():
    with patch("verifier._query", side_effect=fake_query(traffic=None)):
        health, _ = check_health("frontend")
    assert health == Health.UNKNOWN


def test_unknown_when_traffic_is_nan():
    with patch("verifier._query", side_effect=fake_query(traffic="NaN")):
        health, _ = check_health("frontend")
    assert health == Health.UNKNOWN


def test_unknown_for_service_without_sli():
    with patch("verifier._query") as query:
        health, message = check_health("cartservice")
    assert health == Health.UNKNOWN
    assert "no SLI" in message
    query.assert_not_called()


def test_unknown_when_prometheus_unreachable():
    with patch("verifier._query", side_effect=PrometheusError("refused")):
        health, message = check_health("frontend")
    assert health == Health.UNKNOWN
    assert "unreachable" in message


def test_alert_query_scoped_to_warden_alerts_and_service():
    with patch("verifier._query", side_effect=fake_query()) as query:
        check_health("checkoutservice")
    alert_query = query.call_args_list[0].args[0]
    assert 'alertname=~"Warden.*"' in alert_query
    assert 'service="checkoutservice"' in alert_query


def test_alert_query_also_matches_kubernetes_alerts_by_deployment_and_pod():
    with patch("verifier._query", side_effect=fake_query()) as query:
        check_health("checkoutservice")
    alert_query = query.call_args_list[0].args[0]
    # kube-state-metrics alerts have service="prometheus-kube-state-metrics", so match by app name
    assert 'deployment="checkoutservice"' in alert_query
    assert 'pod=~"checkoutservice-[a-z0-9]+-[a-z0-9]+"' in alert_query
    assert alert_query.startswith("ALERTS")


# ---- _query ----


def test_query_returns_result_list():
    response = MagicMock()
    response.json.return_value = {
        "status": "success",
        "data": {"result": [{"metric": {}, "value": [0, "1"]}]},
    }
    with patch("verifier.httpx.get", return_value=response) as get:
        result = _query("up")

    assert result == [{"metric": {}, "value": [0, "1"]}]
    assert get.call_args.kwargs["params"] == {"query": "up"}


def test_query_wraps_http_errors():
    with patch("verifier.httpx.get", side_effect=httpx.ConnectError("refused")):
        with pytest.raises(PrometheusError):
            _query("up")


def test_query_rejects_non_success_status():
    response = MagicMock()
    response.json.return_value = {"status": "error", "error": "bad query"}
    with patch("verifier.httpx.get", return_value=response):
        with pytest.raises(PrometheusError, match="bad query"):
            _query("up")


# ---- verify loop ----


def run_verify(results=None, return_value=None, **kwargs):
    clock = FakeClock()
    patch_args = {"side_effect": results} if results is not None else {"return_value": return_value}
    with patch("verifier.check_health", **patch_args):
        return verify("checkoutservice", sleep=clock.sleep, clock=clock, **kwargs)


H = (Health.HEALTHY, "ok")
U = (Health.UNHEALTHY, "alerts active")


def test_resolved_after_consecutive_healthy_polls():
    result = run_verify(results=[H, H, H], interval=30.0)
    assert result.verdict == Verdict.RESOLVED
    assert result.polls == 3
    assert result.elapsed_seconds == 60.0


def test_healthy_streak_resets_on_unhealthy_poll():
    result = run_verify(results=[H, H, U, H, H, H])
    assert result.verdict == Verdict.RESOLVED
    assert result.polls == 6


def test_unresolved_when_unhealthy_until_window_end():
    # polls at t=0,30,60,90,120: the last one is past the 100s window
    result = run_verify(return_value=U, window_seconds=100.0, interval=30.0)
    assert result.verdict == Verdict.UNRESOLVED
    assert result.polls == 5


def test_unknown_when_prometheus_unknown_at_window_end():
    result = run_verify(
        return_value=(Health.UNKNOWN, "prometheus unreachable"),
        window_seconds=60.0,
        interval=30.0,
    )
    assert result.verdict == Verdict.UNKNOWN


def test_unknown_when_healthy_streak_incomplete_at_window_end():
    result = run_verify(results=[U, U, U, U, H], window_seconds=120.0, interval=30.0)
    assert result.verdict == Verdict.UNKNOWN
    assert result.polls == 5


# ---- wait_for_rollout ----


@pytest.fixture
def apps():
    with patch("verifier.apps_v1") as factory:
        api = MagicMock()
        factory.return_value = api
        yield api


def run_rollout(**kwargs):
    clock = FakeClock()
    return wait_for_rollout(
        "warden-demo", "checkoutservice", sleep=clock.sleep, clock=clock, **kwargs
    )


def test_rollout_complete(apps):
    apps.read_namespaced_deployment.return_value = make_dep()
    health, _ = run_rollout()
    assert health == Health.HEALTHY


def test_rollout_waits_for_progress(apps):
    stuck = make_dep(updated=0, available=0)
    apps.read_namespaced_deployment.side_effect = [stuck, stuck, make_dep()]
    health, _ = run_rollout()
    assert health == Health.HEALTHY
    assert apps.read_namespaced_deployment.call_count == 3


def test_rollout_timeout_is_unhealthy(apps):
    apps.read_namespaced_deployment.return_value = make_dep(updated=0, available=0)
    health, message = run_rollout(timeout=20.0, interval=5.0)
    assert health == Health.UNHEALTHY
    assert "not complete" in message


def test_rollout_not_complete_while_old_replicas_remain(apps):
    apps.read_namespaced_deployment.return_value = make_dep(total=2)
    health, _ = run_rollout(timeout=10.0, interval=5.0)
    assert health == Health.UNHEALTHY


def test_rollout_api_error_is_unknown(apps):
    apps.read_namespaced_deployment.side_effect = ApiException(status=403, reason="Forbidden")
    health, message = run_rollout()
    assert health == Health.UNKNOWN
    assert "403" in message


# ---- verify_deployment ----


def test_failed_rollout_is_unresolved_without_checking_metrics():
    with patch("verifier.wait_for_rollout", return_value=(Health.UNHEALTHY, "stuck")), \
         patch("verifier.verify") as verify_mock:
        result = verify_deployment("warden-demo", "checkoutservice")
    assert result.verdict == Verdict.UNRESOLVED
    verify_mock.assert_not_called()


def test_rollout_api_error_is_unknown_without_checking_metrics():
    with patch("verifier.wait_for_rollout", return_value=(Health.UNKNOWN, "API error")), \
         patch("verifier.verify") as verify_mock:
        result = verify_deployment("warden-demo", "checkoutservice")
    assert result.verdict == Verdict.UNKNOWN
    verify_mock.assert_not_called()


def test_healthy_rollout_then_verifies_metrics():
    expected = MagicMock()
    with patch("verifier.wait_for_rollout", return_value=(Health.HEALTHY, "done")), \
         patch("verifier.verify", return_value=expected) as verify_mock:
        result = verify_deployment("warden-demo", "checkoutservice", window_seconds=60.0)
    assert result is expected
    assert verify_mock.call_args.kwargs["service"] == "checkoutservice"
    assert verify_mock.call_args.kwargs["window_seconds"] == 60.0