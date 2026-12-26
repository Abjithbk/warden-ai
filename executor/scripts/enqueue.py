import argparse
import uuid

from sqlalchemy.orm import sessionmaker

from db import make_engine
from repository import enqueue
from schemas import EXPECTED_KIND, ActionRequest, ActionType


def main() -> None:
    parser = argparse.ArgumentParser(description="Queue an action, like an approval would.")
    parser.add_argument("action", choices=[a.value for a in ActionType])
    parser.add_argument("name")
    parser.add_argument("--replicas", type=int)
    parser.add_argument("--key", help="idempotency key (default: random)")
    parser.add_argument("--risk", choices=["low", "high"], default="low")
    args = parser.parse_args()

    action = ActionType(args.action)
    req = ActionRequest(
        incident_id="manual",
        action=action,
        target={"namespace": "warden-demo", "kind": EXPECTED_KIND[action], "name": args.name},
        params={"replicas": args.replicas} if args.replicas is not None else {},
        risk=args.risk,
        idempotency_key=args.key or f"manual-{uuid.uuid4().hex[:8]}",
    )
    with sessionmaker(make_engine())() as session:
        execution, created = enqueue(session, req)
    print(execution.id, "queued" if created else "already existed (same idempotency key)")


if __name__ == "__main__":
    main()