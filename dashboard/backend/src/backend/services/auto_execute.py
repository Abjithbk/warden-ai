"""Automatic execution of low-risk actions (opt-in).

When OPA says an action is allowed and low risk (auto_executable), Warden can queue it for the
executor without waiting for a human click. It is OFF unless AUTO_EXECUTE_ENABLED=true, and it
always hands the incident to a human instead when:
  - an action was already tried on this incident (never retry endlessly),
  - too many automatic actions already ran in the last hour.
The executor still re-checks the policy and verifies the result, so the safety checks stay.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import (
    AgentDecision,
    ApprovalRequest,
    AuditLogEntry,
    Incident,
    IncidentStatus,
    PolicyCheck,
    RemediationAction,
)
from backend.models.enums import ApprovalStatus
from backend.services import executor_queue

AUTO_ACTOR = "warden:auto"


def _permitted(db: Session, incident: Incident) -> tuple[bool, str]:
    settings = get_settings()
    if not settings.auto_execute_enabled:
        return False, "automatic execution is switched off"

    tried = db.scalar(
        select(func.count(RemediationAction.id)).where(
            RemediationAction.incident_id == incident.id
        )
    )
    if tried:
        return False, "an action was already tried on this incident"

    since = datetime.now(UTC) - timedelta(hours=1)
    recent = db.scalar(
        select(func.count(ApprovalRequest.id)).where(
            ApprovalRequest.actioned_by == AUTO_ACTOR,
            ApprovalRequest.actioned_at >= since,
        )
    )
    if recent >= settings.auto_execute_max_per_hour:
        return False, (
            f"limit of {settings.auto_execute_max_per_hour} automatic actions per hour reached"
        )
    return True, ""


def try_auto_execute(
    db: Session,
    incident: Incident,
    decision: AgentDecision,
    check: PolicyCheck,
    diagnosis,
) -> tuple[bool, str | None]:
    """Queue the action for the executor. Returns (done, reason_it_was_not_done)."""
    ok, why = _permitted(db, incident)
    if not ok:
        return False, why

    try:
        job = executor_queue.build_job(
            incident_id=incident.id,
            action_type=decision.proposed_action,
            target=decision.target,
            namespace=decision.namespace or incident.namespace,
            key=executor_queue.auto_key(decision.id),
            replicas=executor_queue.replicas_from(decision),
            confidence=decision.confidence,
            risk="low",
        )
    except executor_queue.NotExecutableError as exc:
        return False, str(exc)

    # The policy already allowed it, so record that as an approval made by the system.
    approval = ApprovalRequest(
        incident_id=incident.id,
        policy_check_id=check.id,
        status=ApprovalStatus.approved,
        actioned_by=AUTO_ACTOR,
        actioned_at=datetime.now(UTC),
    )
    db.add(approval)
    db.flush()

    action = executor_queue.queue_execution(db, incident, approval, decision, job)
    incident.status = IncidentStatus.remediating

    db.add(
        AuditLogEntry(
            incident_id=incident.id,
            actor=AUTO_ACTOR,
            action="approval_approved",
            detail={"mode": "automatic", "reason": "low risk and allowed by policy"},
        )
    )
    db.add(
        AuditLogEntry(
            incident_id=incident.id,
            actor="executor",
            action="action_in_progress",
            detail={"action_type": action.action_type.value, "target": action.target},
        )
    )
    return True, None