from datetime import datetime, timezone

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from k8s_client import apps_v1
from schemas import ErrorReason, RestoreResult, Snapshot, error_reason_for


def take_snapshot(namespace: str, name: str) -> Snapshot:
    dep = apps_v1().read_namespaced_deployment(name=name, namespace=namespace)
    template = client.ApiClient().sanitize_for_serialization(dep.spec.template)
    return Snapshot(
        namespace=namespace,
        name=name,
        replicas=dep.spec.replicas,
        template=template,
        generation=dep.metadata.generation,
        resource_version=dep.metadata.resource_version,
        taken_at=datetime.now(timezone.utc),
    )


def restore_snapshot(snapshot: Snapshot, expected_generation: int) -> RestoreResult:
    try:
        current = apps_v1().read_namespaced_deployment(
            name=snapshot.name, namespace=snapshot.namespace
        )
        if current.metadata.generation != expected_generation:
            return RestoreResult(
                success=False,
                message=(
                    f"generation is {current.metadata.generation}, expected "
                    f"{expected_generation}: resource changed after action, not restoring"
                ),
                error_reason=ErrorReason.CONFLICT,
            )

        body = [
            {"op": "test", "path": "/metadata/generation", "value": expected_generation},
            {"op": "replace", "path": "/spec/replicas", "value": snapshot.replicas},
            {"op": "replace", "path": "/spec/template", "value": snapshot.template},
        ]
        restored = apps_v1().patch_namespaced_deployment(
            name=snapshot.name, namespace=snapshot.namespace, body=body
        )
    except ApiException as e:
        return RestoreResult(
            success=False,
            message=f"API error {e.status}: {e.reason}",
            error_reason=error_reason_for(e.status),
        )

    return RestoreResult(
        success=True,
        message=f"restored deployment {snapshot.name} to snapshot from {snapshot.taken_at.isoformat()}",
        generation=restored.metadata.generation,
    )