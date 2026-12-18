from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from schemas import ErrorReason, Snapshot
from snapshot import restore_snapshot, take_snapshot


def make_deployment(generation=5, replicas=1, resource_version="100"):
    return client.V1Deployment(
        metadata=client.V1ObjectMeta(
            name="frontend",
            namespace="warden-demo",
            generation=generation,
            resource_version=resource_version,
        ),
        spec=client.V1DeploymentSpec(
            replicas=replicas,
            selector=client.V1LabelSelector(match_labels={"app": "frontend"}),
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(
                    labels={"app": "frontend"},
                    annotations={"kubectl.kubernetes.io/restartedAt": "2026-12-01T00:00:00Z"},
                ),
                spec=client.V1PodSpec(
                    containers=[client.V1Container(name="server", image="frontend:warden-instrumented")]
                ),
            ),
        ),
    )


def make_snapshot(**overrides):
    base = {
        "namespace": "warden-demo",
        "name": "frontend",
        "replicas": 1,
        "template": {"metadata": {"labels": {"app": "frontend"}}},
        "generation": 5,
        "resource_version": "100",
        "taken_at": datetime.now(timezone.utc),
    }
    base.update(overrides)
    return Snapshot(**base)


@pytest.fixture
def apps():
    with patch("snapshot.apps_v1") as factory:
        api = MagicMock()
        factory.return_value = api
        yield api


def test_take_snapshot_captures_state(apps):
    apps.read_namespaced_deployment.return_value = make_deployment(generation=5, replicas=1)

    snap = take_snapshot("warden-demo", "frontend")

    assert snap.replicas == 1
    assert snap.generation == 5
    assert snap.resource_version == "100"
    annotations = snap.template["metadata"]["annotations"]
    assert annotations["kubectl.kubernetes.io/restartedAt"] == "2026-12-01T00:00:00Z"
    assert snap.template["spec"]["containers"][0]["image"] == "frontend:warden-instrumented"


def test_restore_refuses_on_generation_conflict(apps):
    apps.read_namespaced_deployment.return_value = make_deployment(generation=8)

    result = restore_snapshot(make_snapshot(), expected_generation=6)

    assert not result.success
    assert result.error_reason == ErrorReason.CONFLICT
    apps.patch_namespaced_deployment.assert_not_called()


def test_restore_sends_guarded_json_patch(apps):
    apps.read_namespaced_deployment.return_value = make_deployment(generation=6)
    apps.patch_namespaced_deployment.return_value = make_deployment(generation=7)
    snap = make_snapshot(replicas=1)

    result = restore_snapshot(snap, expected_generation=6)

    body = apps.patch_namespaced_deployment.call_args.kwargs["body"]
    assert body[0] == {"op": "test", "path": "/metadata/generation", "value": 6}
    assert {"op": "replace", "path": "/spec/replicas", "value": 1} in body
    assert {"op": "replace", "path": "/spec/template", "value": snap.template} in body
    assert result.success
    assert result.generation == 7


def test_restore_maps_api_error(apps):
    apps.read_namespaced_deployment.side_effect = ApiException(status=404, reason="Not Found")

    result = restore_snapshot(make_snapshot(), expected_generation=6)

    assert not result.success
    assert result.error_reason == ErrorReason.NOT_FOUND