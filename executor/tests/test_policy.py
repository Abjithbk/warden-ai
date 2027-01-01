from unittest.mock import MagicMock, patch

import httpx
import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from policy import PolicyError, build_input, check_policy
from schemas import ActionRequest


def make_req(action="restart_deployment", kind="Deployment", name="checkoutservice", params=None):
    return ActionRequest(
        incident_id="inc-1",
        action=action,
        target={"namespace": "warden-demo", "kind": kind, "name": name},
        params=params or {},
        risk="low",
        idempotency_key="inc-1-key",
    )


def opa_response(body):
    response = MagicMock()
    response.json.return_value = body
    return response


ALLOW = {"result": {"allow": True, "risk": "low", "reasons": []}}


def test_restart_input_uses_policy_vocabulary():
    assert build_input(make_req(), None) == {
        "action": "restart",
        "namespace": "warden-demo",
        "target": "checkoutservice",
    }


def test_scale_input_has_desired_and_current_replicas():
    req = make_req("scale_deployment", name="frontend", params={"replicas": 3})
    assert build_input(req, 1) == {
        "action": "scale",
        "namespace": "warden-demo",
        "target": "frontend",
        "desired_replicas": 3,
        "current_replicas": 1,
    }


def test_allow_decision_parsed():
    with patch("policy.httpx.post", return_value=opa_response(ALLOW)) as post:
        decision = check_policy(make_req())

    assert decision.allow
    assert decision.risk == "low"
    assert post.call_args.kwargs["json"]["input"]["action"] == "restart"


def test_deny_decision_keeps_reasons():
    body = {"result": {"allow": False, "risk": "high", "reasons": ["namespace 'x' is protected"]}}
    with patch("policy.httpx.post", return_value=opa_response(body)):
        decision = check_policy(make_req())

    assert not decision.allow
    assert decision.reasons == ["namespace 'x' is protected"]


def test_scale_reads_current_replicas_from_cluster():
    dep = client.V1Deployment(spec=client.V1DeploymentSpec(
        replicas=1,
        selector=client.V1LabelSelector(),
        template=client.V1PodTemplateSpec(),
    ))
    req = make_req("scale_deployment", name="frontend", params={"replicas": 2})
    with patch("policy.apps_v1") as apps, patch("policy.httpx.post", return_value=opa_response(ALLOW)) as post:
        apps.return_value.read_namespaced_deployment.return_value = dep
        check_policy(req)

    assert post.call_args.kwargs["json"]["input"]["current_replicas"] == 1


def test_cluster_read_failure_is_policy_error():
    req = make_req("scale_deployment", name="frontend", params={"replicas": 2})
    with patch("policy.apps_v1") as apps:
        apps.return_value.read_namespaced_deployment.side_effect = ApiException(status=404)
        with pytest.raises(PolicyError, match="404"):
            check_policy(req)


def test_unreachable_engine_is_policy_error():
    with patch("policy.httpx.post", side_effect=httpx.ConnectError("refused")):
        with pytest.raises(PolicyError, match="unreachable"):
            check_policy(make_req())


def test_missing_result_is_policy_error():
    with patch("policy.httpx.post", return_value=opa_response({})):
        with pytest.raises(PolicyError, match="no decision"):
            check_policy(make_req())


def test_malformed_result_is_policy_error():
    with patch("policy.httpx.post", return_value=opa_response({"result": {"risk": "low"}})):
        with pytest.raises(PolicyError, match="malformed"):
            check_policy(make_req())

def test_confidence_is_forwarded_to_policy_when_present():
    req = make_req(params={"confidence": 0.9})
    assert build_input(req, None)["confidence"] == 0.9


def test_confidence_is_omitted_when_absent():
    assert "confidence" not in build_input(make_req(), None)