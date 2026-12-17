import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from models import Execution, ExecutionEvent
from rollback_manager import TERMINAL_STATES, ExecutionOutcome, StateEvent
from schemas import ActionRequest


class IdempotencyConflict(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(session: Session, req: ActionRequest) -> tuple[Execution, bool]:
    """Insert a PENDING job. Same key twice returns the existing job, never a second one."""
    payload = req.model_dump(mode="json")
    stmt = (
        insert(Execution)
        .values(
            idempotency_key=req.idempotency_key,
            incident_id=req.incident_id,
            action=payload,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(Execution.id)
    )
    created = session.execute(stmt).scalar_one_or_none() is not None
    session.commit()

    execution = session.execute(
        select(Execution).where(Execution.idempotency_key == req.idempotency_key)
    ).scalar_one()
    if not created and execution.action != payload:
        raise IdempotencyConflict(
            f"idempotency key '{req.idempotency_key}' already used for a different action"
        )
    return execution, created


def claim_next(session: Session, worker_id: str) -> Execution | None:
    """Claim the oldest PENDING job. SKIP LOCKED lets several workers poll without overlap."""
    stmt = (
        select(Execution)
        .where(Execution.status == "pending")
        .order_by(Execution.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    execution = session.execute(stmt).scalar_one_or_none()
    if execution is None:
        session.rollback()
        return None

    now = _now()
    execution.status = "running"
    execution.claimed_by = worker_id
    execution.heartbeat_at = now
    execution.updated_at = now
    session.commit()
    return execution


def record_event(session: Session, execution_id: uuid.UUID, event: StateEvent) -> None:
    """One call per state change: audit row plus the execution's current status."""
    execution = session.get(Execution, execution_id)
    session.add(
        ExecutionEvent(
            execution_id=execution_id,
            state=event.state.value,
            message=event.message,
            at=event.at,
        )
    )
    execution.status = event.state.value
    execution.updated_at = event.at
    execution.heartbeat_at = event.at

    snapshot = event.data.get("snapshot")
    if snapshot is not None:
        execution.snapshot = snapshot
        execution.applied_generation = event.data.get("generation")

    if event.state in TERMINAL_STATES:
        execution.finished_at = event.at
    session.commit()


def record_outcome(session: Session, execution_id: uuid.UUID, outcome: ExecutionOutcome) -> None:
    execution = session.get(Execution, execution_id)
    execution.result = outcome.model_dump(mode="json", exclude={"events"})
    session.commit()


def get_events(session: Session, execution_id: uuid.UUID) -> list[ExecutionEvent]:
    stmt = (
        select(ExecutionEvent)
        .where(ExecutionEvent.execution_id == execution_id)
        .order_by(ExecutionEvent.id)
    )
    return list(session.execute(stmt).scalars())