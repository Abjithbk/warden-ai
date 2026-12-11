from datetime import datetime, timezone

from kubernetes.client.exceptions import ApiException

from k8s_client import apps_v1, core_v1
from schemas import ActionRequest, ActionResult, ActionType


def _dry(dry_run: bool) -> str | None:
    return "All" if dry_run else None


def restart_deployment(req: ActionRequest, dry_run: bool) -> str:
    now = datetime.now(timezone.utc).isoformat()
    body = {
        "spec": {
            "template": {
                "metadata": {
                    "annotations": {"kubectl.kubernetes.io/restartedAt": now}
                }
            }
        }
    }
    apps_v1().patch_namespaced_deployment(
        name=req.target.name,
        namespace=req.target.namespace,
        body=body,
        dry_run=_dry(dry_run),
    )
    return f"restarted deployment {req.target.name}"


def scale_deployment(req: ActionRequest, dry_run: bool) -> str:
    replicas = req.params["replicas"]
    apps_v1().patch_namespaced_deployment_scale(
        name=req.target.name,
        namespace=req.target.namespace,
        body={"spec": {"replicas": replicas}},
        dry_run=_dry(dry_run),
    )
    return f"scaled deployment {req.target.name} to {replicas}"


def delete_pod(req: ActionRequest, dry_run: bool) -> str:
    core_v1().delete_namespaced_pod(
        name=req.target.name,
        namespace=req.target.namespace,
        dry_run=_dry(dry_run),
    )
    return f"deleted pod {req.target.name}"


HANDLERS = {
    ActionType.RESTART_DEPLOYMENT: restart_deployment,
    ActionType.SCALE_DEPLOYMENT: scale_deployment,
    ActionType.DELETE_POD: delete_pod,
}


def execute(req: ActionRequest, dry_run: bool = True) -> ActionResult:
    handler = HANDLERS[req.action]
    try:
        message = handler(req, dry_run)
        if dry_run:
            message = f"[dry-run] would have {message}"
        success = True
    except ApiException as e:
        message = f"API error {e.status}: {e.reason}"
        success = False

    return ActionResult(
        action=req.action,
        target=req.target,
        dry_run=dry_run,
        success=success,
        message=message,
    )