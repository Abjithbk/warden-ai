import argparse

from actions import execute
from schemas import EXPECTED_KIND, ActionRequest, ActionType
from snapshot import restore_snapshot

RESTORABLE = [ActionType.RESTART_DEPLOYMENT.value, ActionType.SCALE_DEPLOYMENT.value]


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply an action for real, then restore its snapshot.")
    parser.add_argument("action", choices=RESTORABLE)
    parser.add_argument("name", help="deployment name")
    parser.add_argument("--replicas", type=int, help="required for scale_deployment")
    args = parser.parse_args()

    action = ActionType(args.action)
    params = {"replicas": args.replicas} if args.replicas is not None else {}
    req = ActionRequest(
        incident_id="manual",
        action=action,
        target={"namespace": "warden-demo", "kind": EXPECTED_KIND[action], "name": args.name},
        params=params,
        risk="low",
        idempotency_key=f"manual-{action.value}-{args.name}",
    )

    result = execute(req, dry_run=False)
    print(result.model_dump_json(indent=2, exclude={"snapshot": {"template"}}))
    if not result.success or result.snapshot is None:
        print("nothing to restore")
        return

    input("Action applied. Press Enter to restore snapshot...")
    restore = restore_snapshot(result.snapshot, expected_generation=result.generation)
    print(restore.model_dump_json(indent=2))


if __name__ == "__main__":
    main()