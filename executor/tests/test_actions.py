from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from kubernetes.client.exceptions import ApiException

from actions import execute
from schemas import ActionRequest, ErrorReason, Snapshot


def make_req(action, kind="Deployment", name="checkoutservice", params=None):
    return ActionRequest(
        incident_id="inc-test",
        action=action,
        target={"namespace": "warden-demo", "kind": kind, "name": name},
        params=params or {},
        risk="low",
        idempotency_key="inc-test-key",
    )


@pytest.fixture
def apps():
    with patch("actions.apps_v1") as factory:
        api = MagicMock()
        factory.return_value = api
        api.patch_namespaced_deployment.return_value.metadata.generation = 18
        api.patch_namespaced_deployment.return_value.metadata.resource_version = "1000"
        api.read_namespaced_deployment.return_value.metadata.generation = 15
        api.read_namespaced_deployment.return_value.metadata.resource_version = "2000"
        yield api


@pytest.fixture
def core():
    with patch("actions.core_v1") as factory:
        api = MagicMock()
        factory.return_value = api
        api.delete_namespaced_pod.return_value.metadata.resource_version = "3000"
        yield api


@pytest.fixture(autouse=True)
def snap():
    with patch("actions.take_snapshot") as mock:
        mock.return_value = Snapshot(
            namespace="warden-demo",
            name="checkoutservice",
            replicas=1,
            template={"metadata": {}},
            generation=17,
            resource_version="900",
            taken_at=datetime.now(timezone.utc),
        )
        yield mock


def test_restart_dry_run_sends_dry_run_all(apps):
    result = execute(make_req("restart_deployment"), dry_run=True)

    kwargs = apps.patch_namespaced_deployment.call_args.kwargs
    assert kwargs["dry_run"] == "All"
    annotations = kwargs["body"]["spec"]["template"]["metadata"]["annotations"]
    assert "kubectl.kubernetes.io/restartedAt" in annotations
    assert result.success
    assert result.dry_run
    assert result.message.startswith("[dry-run]")


def test_restart_real_sends_no_dry_run(apps):
    result = execute(make_req("restart_deployment"), dry_run=False)

    assert apps.patch_namespaced_deployment.call_args.kwargs["dry_run"] is None
    assert result.generation == 18
    assert result.resource_version == "1000"
    assert not result.message.startswith("[dry-run]")


def test_scale_sends_replica_count(apps):
    result = execute(make_req("scale_deployment", name="frontend", params={"replicas": 3}), dry_run=False)

    body = apps.patch_namespaced_deployment_scale.call_args.kwargs["body"]
    assert body == {"spec": {"replicas": 3}}
    assert result.generation == 15


def test_delete_pod_calls_core_api(core):
    result = execute(make_req("delete_pod", kind="Pod", name="frontend-abc"), dry_run=False)

    core.delete_namespaced_pod.assert_called_once_with(
        name="frontend-abc", namespace="warden-demo", dry_run=None
    )
    assert result.success
    assert result.resource_version == "3000"


@pytest.mark.parametrize(
    "status,reason",
    [
        (404, ErrorReason.NOT_FOUND),
        (403, ErrorReason.FORBIDDEN),
        (409, ErrorReason.CONFLICT),
        (422, ErrorReason.INVALID),
        (500, ErrorReason.API_ERROR),
    ],
)
def test_api_errors_mapped_to_reason(apps, status, reason):
    apps.patch_namespaced_deployment.side_effect = ApiException(status=status, reason="boom")

    result = execute(make_req("restart_deployment"), dry_run=False)

    assert not result.success
    assert result.error_reason == reason


def test_timestamps_recorded(apps):
    result = execute(make_req("restart_deployment"), dry_run=True)
    assert result.finished_at >= result.started_at


def test_real_deployment_action_takes_snapshot(apps, snap):
    result = execute(make_req("restart_deployment"), dry_run=False)

    snap.assert_called_once_with("warden-demo", "checkoutservice")
    assert result.snapshot is not None
    assert result.snapshot.generation == 17


def test_dry_run_skips_snapshot(apps, snap):
    result = execute(make_req("restart_deployment"), dry_run=True)

    snap.assert_not_called()
    assert result.snapshot is None


def test_delete_pod_skips_snapshot(core, snap):
    result = execute(make_req("delete_pod", kind="Pod", name="frontend-abc"), dry_run=False)

    snap.assert_not_called()
    assert result.snapshot is None