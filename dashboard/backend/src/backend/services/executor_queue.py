"""Bridge between the dashboard and the executor (M7).

Dashboard -> executor: INSERT a job into the executor's queue table (warden.executions).
Executor -> dashboard: read the finished jobs back and update our own rows.

Both services share one Postgres database, so no HTTP is needed between them, and the
job insert commits in the same transaction as the approval.
"""

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from backend.logging import logger
from backend.models import (
    ActionStatus,
    AgentDecision,
    AuditLogEntry,
    Incident,
    IncidentStatus,
    RemediationAction,
)
from backend.models.enums import ActionType

SYNC_INTERVAL_SECONDS = 3.0

# dashboard action -> (executor action, Kubernetes kind of the target)
ACTION_MAP = {
    ActionType.rollout_restart: ("restart_deployment", "Deployment"),
    ActionType.restart_pod: ("delete_pod", "Pod"),
    ActionType.scale_deployment: ("scale_deployment", "Deployment"),
}

SUCCESS_STATES = {"resolved"}
FAILED_STATES = {"rolled_back", "rollback_failed", "needs_human", "failed"}
FINISHED_STATES = SUCCESS_STATES | FAILED_STATES


class NotExecutableError(Exception):
    """The executor has no handler for this action, or the request is incomplete."""


def idempotency_key(approval_id: int) -> str:
    return f"approval-{approval_id}"


def replicas_from(decision: AgentDecision) -> int | None:
    """Replica count the agent asked for, saved in the decision's reasoning trace."""
    for step in decision.reasoning_trace or []:
        if isinstance(step, dict) and step.get("step") == "params":
            value = step.get("desired_replicas")
            return value if isinstance(value, int) else None
    return None


def build_job(
    *,
    incident_id: int,
    action_type: ActionType,
    target: str,
    namespace: str,
    key: str,
    replicas: int | None = None,
    confidence: float | None = None,
) -> dict:
    """The JSON the executor's ActionRequest expects. Raises NotExecutableError."""
    mapping = ACTION_MAP.get(action_type)
    if mapping is None:
        raise NotExecutableError(f"The executor cannot run '{action_type.value}'")
    action, kind = mapping

    params: dict = {}
    if action_type == ActionType.scale_deployment:
        if replicas is None:
            raise NotExecutableError("scale_deployment needs a replica count and the agent gave none")
        params["replicas"] = replicas
    if confidence is not None:
        params["confidence"] = confidence

    return {
        "incident_id": str(incident_id),
        "action": action,
        "target": {"namespace": namespace, "kind": kind, "name": target},
        "params": params,
        "risk": "high",  # a human approved it, so it counts as the approved (high) path
        "idempotency_key": key,
    }


def enqueue_job(db: Session, job: dict) -> None:
    """Add the job to the executor queue. Not committed here: the caller's commit does it."""
    is_postgres = db.get_bind().dialect.name == "postgresql"
    value = "CAST(:action AS jsonb)" if is_postgres else ":action"
    db.execute(
        text(
            "INSERT INTO warden.executions (idempotency_key, incident_id, action) "
            f"VALUES (:key, :incident, {value}) "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
        {
            "key": job["idempotency_key"],
            "incident": job["incident_id"],
            "action": json.dumps(job),
        },
    )


def sync_executions(db: Session) -> int:
    """Copy finished executor jobs onto our actions and incidents. Returns rows updated."""
    actions = db.scalars(
        select(RemediationAction).where(
            RemediationAction.status.in_([ActionStatus.pending, ActionStatus.in_progress])
        )
    ).all()
    by_key = {
        (a.result or {}).get("execution_key"): a
        for a in actions
        if (a.result or {}).get("execution_key")
    }
    if not by_key:
        return 0

    rows = db.execute(
        text(
            "SELECT e.idempotency_key, e.status, "
            "(SELECT ev.message FROM warden.execution_events ev "
            " WHERE ev.execution_id = e.id ORDER BY ev.id DESC LIMIT 1) AS message "
            "FROM warden.executions e WHERE e.idempotency_key IN :keys"
        ).bindparams(bindparam("keys", expanding=True)),
        {"keys": list(by_key)},
    ).all()

    now = datetime.now(UTC)
    updated = 0
    for key, status, message in rows:
        if status not in FINISHED_STATES:
            continue
        action = by_key[key]
        ok = status in SUCCESS_STATES
        action.status = ActionStatus.succeeded if ok else ActionStatus.failed
        action.completed_at = now
        action.result = {
            **(action.result or {}),
            "executor_status": status,
            "message": message or status,
        }

        incident = db.get(Incident, action.incident_id)
        # Only move incidents we are still remediating: the alert may have resolved it already.
        if incident is not None and incident.status == IncidentStatus.remediating:
            if ok:
                incident.status = IncidentStatus.resolved
                incident.resolved_at = now
            else:
                incident.status = IncidentStatus.active

        db.add(
            AuditLogEntry(
                incident_id=action.incident_id,
                actor="executor",
                action="action_succeeded" if ok else "action_failed",
                detail={
                    "action_type": action.action_type.value,
                    "target": action.target,
                    "executor_status": status,
                    "message": message,
                },
            )
        )
        updated += 1

    if updated:
        db.commit()
    return updated


def start_sync_loop(
    session_factory: Callable[[], Session], stop: threading.Event
) -> threading.Thread:
    """Background thread: every few seconds pull finished executor jobs into the dashboard."""

    def loop() -> None:
        while not stop.wait(SYNC_INTERVAL_SECONDS):
            try:
                with session_factory() as db:
                    sync_executions(db)
            except Exception as exc:  # database hiccup: try again next tick
                logger.warning("executor_sync_failed", error=str(exc))

    thread = threading.Thread(target=loop, name="executor-sync", daemon=True)
    thread.start()
    return thread