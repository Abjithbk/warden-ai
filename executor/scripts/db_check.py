import threading
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from db import make_engine
from models import Execution
from repository import (
    IdempotencyConflict,
    claim_next,
    enqueue,
    get_events,
    record_event,
    record_outcome,
)
from rollback_manager import ExecutionOutcome, ExecutionState, StateEvent
from schemas import ActionRequest

KEY = "dbcheck-restart-1"
Session = sessionmaker(make_engine(), expire_on_commit=False)


def make_req(action="restart_deployment", name="checkoutservice"):
    return ActionRequest(
        incident_id="dbcheck",
        action=action,
        target={"namespace": "warden-demo", "kind": "Deployment", "name": name},
        risk="low",
        idempotency_key=KEY,
    )


def event(state, message="", data=None):
    return StateEvent(state=state, message=message, at=datetime.now(timezone.utc), data=data or {})


def cleanup():
    with Session() as s:
        s.execute(delete(Execution).where(Execution.idempotency_key.like("dbcheck-%")))
        s.commit()


def check(label, condition):
    print(f"{'PASS' if condition else 'FAIL'}  {label}")
    if not condition:
        raise SystemExit(1)


def main():
    cleanup()
    try:
        with Session() as s:
            first, created1 = enqueue(s, make_req())
            second, created2 = enqueue(s, make_req())
            check("first enqueue creates a pending job", created1 and first.status == "pending")
            check("same key again returns the same job, no duplicate", not created2 and first.id == second.id)

            try:
                enqueue(s, make_req(name="frontend"))
                check("same key, different action is rejected", False)
            except IdempotencyConflict:
                check("same key, different action is rejected", True)

        claims = []
        barrier = threading.Barrier(2)

        def worker(name):
            with Session() as s:
                barrier.wait()
                claims.append((name, claim_next(s, name)))

        threads = [threading.Thread(target=worker, args=(f"worker-{i}",)) for i in (1, 2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        winners = [name for name, job in claims if job is not None]
        check(f"two workers racing: exactly one claims the job ({winners})", len(winners) == 1)

        job_id = first.id
        snapshot = {"name": "checkoutservice", "replicas": 1}
        with Session() as s:
            record_event(s, job_id, event(ExecutionState.RUNNING, "executing"))
            record_event(
                s,
                job_id,
                event(ExecutionState.VERIFYING, "verifying", {"generation": 19, "snapshot": snapshot}),
            )
            record_event(s, job_id, event(ExecutionState.RESOLVED, "healthy"))
            record_outcome(s, job_id, ExecutionOutcome(state=ExecutionState.RESOLVED))

        with Session() as s:
            row = s.get(Execution, job_id)
            states = [e.state for e in get_events(s, job_id)]
            check("status follows the last event", row.status == "resolved")
            check("events recorded in order", states == ["running", "verifying", "resolved"])
            check("snapshot and generation persisted", row.snapshot == snapshot and row.applied_generation == 19)
            check("finished_at set on terminal state", row.finished_at is not None)
            check("outcome stored as result", row.result is not None and row.result["state"] == "resolved")

        with Session() as s:
            check("no pending job left to claim", claim_next(s, "worker-3") is None)
    finally:
        cleanup()
        print("cleaned up test rows")


if __name__ == "__main__":
    main()