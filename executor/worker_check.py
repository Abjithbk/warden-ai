from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from db import make_engine
from models import Execution
from repository import enqueue, get_events
from rollback_manager import ExecutionOutcome, ExecutionState, StateEvent
from schemas import ActionRequest, Snapshot
from worker import Worker

Session = sessionmaker(make_engine(), expire_on_commit=False)
resumed = []


def now():
    return datetime.now(timezone.utc)


def make_req(key):
    return ActionRequest(
        incident_id="wcheck",
        action="restart_deployment",
        target={"namespace": "warden-demo", "kind": "Deployment", "name": "checkoutservice"},
        risk="low",
        idempotency_key=key,
    )


def snapshot_dict():
    return Snapshot(
        namespace="warden-demo",
        name="checkoutservice",
        replicas=1,
        template={"metadata": {}},
        generation=18,
        resource_version="1",
        taken_at=now(),
    ).model_dump(mode="json")


def fake_remediate(req, on_state):
    data = {"generation": 19, "snapshot": snapshot_dict()}
    on_state(StateEvent(state=ExecutionState.RUNNING, message="fake run", at=now()))
    on_state(StateEvent(state=ExecutionState.VERIFYING, message="fake verify", at=now(), data=data))
    on_state(StateEvent(state=ExecutionState.RESOLVED, message="fake resolved", at=now()))
    return ExecutionOutcome(state=ExecutionState.RESOLVED)


def fake_resume(req, snapshot, generation, on_state):
    resumed.append((snapshot.name, generation))
    on_state(StateEvent(state=ExecutionState.VERIFYING, message="resumed", at=now()))
    on_state(StateEvent(state=ExecutionState.RESOLVED, message="resolved after resume", at=now()))
    return ExecutionOutcome(state=ExecutionState.RESOLVED)


def insert_row(key, status, heartbeat_age_seconds, with_snapshot=False, action=None):
    with Session() as s:
        row = Execution(
            idempotency_key=key,
            incident_id="wcheck",
            action=action if action is not None else make_req(key).model_dump(mode="json"),
            status=status,
            heartbeat_at=now() - timedelta(seconds=heartbeat_age_seconds),
            snapshot=snapshot_dict() if with_snapshot else None,
            applied_generation=19 if with_snapshot else None,
        )
        s.add(row)
        s.commit()
        return row.id


def status_of(execution_id):
    with Session() as s:
        return s.get(Execution, execution_id).status


def cleanup():
    with Session() as s:
        s.execute(delete(Execution).where(Execution.idempotency_key.like("wcheck-%")))
        s.commit()


def check(label, condition):
    print(f"{'PASS' if condition else 'FAIL'}  {label}")
    if not condition:
        raise SystemExit(1)


def main():
    cleanup()
    with Session() as s:
        foreign = s.execute(
            select(func.count()).select_from(Execution).where(
                Execution.status.in_(("pending", "running", "verifying", "rolling_back"))
            )
        ).scalar_one()
    if foreign:
        raise SystemExit(f"{foreign} unfinished jobs in the database, refusing to run")

    worker = Worker(
        Session, "wcheck-worker", stale_after=60.0, remediate=fake_remediate, resume=fake_resume
    )
    try:
        # normal job
        with Session() as s:
            job, _ = enqueue(s, make_req("wcheck-normal"))
        check("worker claims and finishes a pending job", worker.process_one() and status_of(job.id) == "resolved")
        with Session() as s:
            states = [e.state for e in get_events(s, job.id)]
            row = s.get(Execution, job.id)
        check("audit events written by the worker", states == ["running", "verifying", "resolved"])
        check("snapshot stored for crash recovery", row.snapshot is not None and row.applied_generation == 19)
        check("nothing left to process", worker.process_one() is False)

        # invalid payload
        bad = insert_row("wcheck-bad", "pending", 0, action={"bogus": 1})
        worker.process_one()
        check("invalid payload ends as failed, no crash", status_of(bad) == "failed")

        # stale jobs
        verifying = insert_row("wcheck-stale-verifying", "verifying", 600, with_snapshot=True)
        running = insert_row("wcheck-stale-running", "running", 600)
        rolling = insert_row("wcheck-stale-rolling", "rolling_back", 600, with_snapshot=True)
        while worker.recover_once():
            pass
        check("stale verifying job with snapshot is resumed", status_of(verifying) == "resolved" and resumed == [("checkoutservice", 19)])
        check("stale running job escalates to a human", status_of(running) == "needs_human")
        check("stale rolling_back job escalates to a human", status_of(rolling) == "needs_human")

        # live job must not be touched
        alive = insert_row("wcheck-alive", "verifying", 5, with_snapshot=True)
        check("fresh heartbeat is not recovered", worker.recover_once() is False and status_of(alive) == "verifying")
    finally:
        cleanup()
        print("cleaned up test rows")


if __name__ == "__main__":
    main()