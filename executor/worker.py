import logging
import os
import signal
import socket
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from db import make_engine
from models import Execution
from repository import claim_next, record_event, record_outcome
from rollback_manager import (
    ExecutionOutcome,
    ExecutionState,
    StateEvent,
    resume_remediation,
    run_remediation,
)
from schemas import ActionRequest, Snapshot

logger = logging.getLogger(__name__)

STALE_STATES = ("running", "verifying", "rolling_back")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Worker:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        worker_id: str,
        *,
        poll_interval: float = 2.0,
        heartbeat_interval: float = 15.0,
        stale_after: float = 120.0,
        remediate: Callable[..., ExecutionOutcome] = run_remediation,
        resume: Callable[..., ExecutionOutcome] = resume_remediation,
    ):
        self.session_factory = session_factory
        self.worker_id = worker_id
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self.stale_after = stale_after
        self.remediate = remediate
        self.resume = resume

    # ---- running one job ----

    def _heartbeat_loop(self, execution_id, stop: threading.Event) -> None:
        """Proves the worker is alive while a long verification runs."""
        while not stop.wait(self.heartbeat_interval):
            try:
                with self.session_factory() as session:
                    session.execute(
                        update(Execution)
                        .where(Execution.id == execution_id)
                        .values(heartbeat_at=_now())
                    )
                    session.commit()
            except Exception:
                logger.exception("heartbeat failed for %s", execution_id)

    def _run(self, execution: Execution, work: Callable[[Callable[[StateEvent], None]], ExecutionOutcome]) -> None:
        stop = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat_loop, args=(execution.id, stop), daemon=True
        )
        heartbeat.start()

        def on_state(event: StateEvent) -> None:
            with self.session_factory() as session:
                record_event(session, execution.id, event)

        try:
            outcome = work(on_state)
            with self.session_factory() as session:
                record_outcome(session, execution.id, outcome)
            logger.info("job %s finished: %s", execution.id, outcome.state.value)
        except Exception:
            # Row stays in its last state; stale-job recovery will pick it up.
            logger.exception("job %s crashed", execution.id)
        finally:
            stop.set()
            heartbeat.join(timeout=5)

    def _end_job(self, execution_id, state: ExecutionState, message: str) -> None:
        event = StateEvent(state=state, message=message, at=_now())
        with self.session_factory() as session:
            record_event(session, execution_id, event)

    def process_one(self) -> bool:
        with self.session_factory() as session:
            execution = claim_next(session, self.worker_id)
        if execution is None:
            return False

        logger.info("claimed job %s", execution.id)
        try:
            req = ActionRequest(**execution.action)
        except ValidationError as e:
            self._end_job(
                execution.id,
                ExecutionState.FAILED,
                f"invalid action payload ({e.error_count()} validation errors)",
            )
            return True

        self._run(execution, lambda on_state: self.remediate(req, on_state=on_state))
        return True

    # ---- crash recovery ----

    def recover_once(self) -> bool:
        """Take over one job whose worker stopped sending heartbeats."""
        cutoff = _now() - timedelta(seconds=self.stale_after)
        with self.session_factory() as session:
            stmt = (
                select(Execution)
                .where(Execution.status.in_(STALE_STATES), Execution.heartbeat_at < cutoff)
                .order_by(Execution.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            execution = session.execute(stmt).scalar_one_or_none()
            if execution is None:
                session.rollback()
                return False
            # Taking over refreshes the heartbeat, so no other worker recovers it too.
            execution.claimed_by = self.worker_id
            execution.heartbeat_at = _now()
            session.commit()

        logger.warning("recovering stale job %s stuck in '%s'", execution.id, execution.status)
        resumable = (
            execution.status == "verifying"
            and execution.snapshot is not None
            and execution.applied_generation is not None
        )
        if resumable:
            try:
                req = ActionRequest(**execution.action)
                snapshot = Snapshot(**execution.snapshot)
            except ValidationError:
                self._end_job(
                    execution.id, ExecutionState.NEEDS_HUMAN, "stored job data is invalid, cannot resume"
                )
                return True
            generation = execution.applied_generation
            self._run(
                execution,
                lambda on_state: self.resume(req, snapshot, generation, on_state=on_state),
            )
            return True

        reasons = {
            "running": "worker stopped while executing, the action may or may not have been applied: check the cluster",
            "rolling_back": "worker stopped during rollback, state of the deployment is unknown: check the cluster",
            "verifying": "worker stopped while verifying and there is no snapshot to restore: check the cluster",
        }
        self._end_job(execution.id, ExecutionState.NEEDS_HUMAN, reasons[execution.status])
        return True

    # ---- main loop ----

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                busy = self.recover_once() or self.process_one()
            except Exception:
                logger.exception("worker loop error (database unreachable?)")
                busy = False
            if not busy:
                stop.wait(self.poll_interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    worker_id = os.getenv("HOSTNAME") or f"worker-{uuid.uuid4().hex[:8]}"
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    worker = Worker(
        sessionmaker(make_engine(), expire_on_commit=False),
        worker_id,
        poll_interval=float(os.getenv("POLL_INTERVAL_SECONDS", "2")),
        stale_after=float(os.getenv("STALE_AFTER_SECONDS", "120")),
    )
    logger.info("worker %s started on host %s", worker_id, socket.gethostname())
    worker.run_forever(stop)
    logger.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()