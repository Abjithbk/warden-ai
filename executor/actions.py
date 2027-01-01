from dataclasses import dataclass
from datetime import datetime, timezone

from kubernetes.client.exceptions import ApiException

from k8s_client import apps_v1, core_v1
from schemas import ActionRequest, ActionResult, ActionType, error_reason_for
from snapshot import take_snapshot


@dataclass
class Outcome:
    message: str
    generation: int | None = None
    resource_version: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dry(dry_run: bool) -> str | None:
    return "All" if dry_run else None


def restart_deployment(req: ActionRequest, dry_run: bool) -> Outcome:
    body = {
        "spec": {
            "template": {
                "metadata": {
                    "annotations": {"kubectl.kubernetes.io/restartedAt": _now().isoformat()}
                }
            }
        }
    }
    dep = apps_v1().patch_namespaced_deployment(
        name=req.target.name,
        namespace=req.target.namespace,
        body=body,
        dry_run=_dry(dry_run),
    )
    return Outcome(
        message=f"restarted deployment {req.target.name}",
        generation=dep.metadata.generation,
        resource_version=dep.metadata.resource_version,
    )


def scale_deployment(req: ActionRequest, dry_run: bool) -> Outcome:
    replicas = req.params["replicas"]
    apps_v1().patch_namespaced_deployment_scale(
        name=req.target.name,
        namespace=req.target.namespace,
        body={"spec": {"replicas": replicas}},
        dry_run=_dry(dry_run),
    )
    dep = apps_v1().read_namespaced_deployment(
        name=req.target.name,
        namespace=req.target.namespace,
    )
    return Outcome(
        message=f"scaled deployment {req.target.name} to {replicas}",
        generation=dep.metadata.generation,
        resource_version=dep.metadata.resource_version,
    )


def delete_pod(req: ActionRequest, dry_run: bool) -> Outcome:
    pod = core_v1().delete_namespaced_pod(
        name=req.target.name,
        namespace=req.target.namespace,
        dry_run=_dry(dry_run),
    )
    metadata = getattr(pod, "metadata", None)
    return Outcome(
        message=f"deleted pod {req.target.name}",
        resource_version=getattr(metadata, "resource_version", None),
    )


HANDLERS = {
    ActionType.RESTART_DEPLOYMENT: restart_deployment,
    ActionType.SCALE_DEPLOYMENT: scale_deployment,
    ActionType.DELETE_POD: delete_pod,
}


def execute(req: ActionRequest, dry_run: bool = True) -> ActionResult:
    started_at = _now()
    snapshot = None
    try:
        if not dry_run and req.target.kind == "Deployment":
            snapshot = take_snapshot(req.target.namespace, req.target.name)
        outcome = HANDLERS[req.action](req, dry_run)
    except ApiException as e:
        return ActionResult(
            action=req.action,
            target=req.target,
            dry_run=dry_run,
            success=False,
            message=f"API error {e.status}: {e.reason}",
            started_at=started_at,
            finished_at=_now(),
            error_reason=error_reason_for(e.status),
            snapshot=snapshot,
        )

    message = f"[dry-run] would have {outcome.message}" if dry_run else outcome.message
    return ActionResult(
        action=req.action,
        target=req.target,
        dry_run=dry_run,
        success=True,
        message=message,
        started_at=started_at,
        finished_at=_now(),
        generation=outcome.generation,
        resource_version=outcome.resource_version,
        snapshot=snapshot,
    )