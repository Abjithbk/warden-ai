import argparse

from actions import execute
from schemas import EXPECTED_KIND, ActionRequest, ActionType


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one executor action (dry-run by default).")
    parser.add_argument("action", choices=[a.value for a in ActionType])
    parser.add_argument("name", help="deployment or pod name")
    parser.add_argument("--namespace", default="warden-demo")
    parser.add_argument("--replicas", type=int, help="required for scale_deployment")
    parser.add_argument("--real", action="store_true", help="apply for real (default is dry-run)")
    args = parser.parse_args()

    action = ActionType(args.action)
    params = {"replicas": args.replicas} if args.replicas is not None else {}

    req = ActionRequest(
        incident_id="manual",
        action=action,
        target={"namespace": args.namespace, "kind": EXPECTED_KIND[action], "name": args.name},
        params=params,
        risk="low",
        idempotency_key=f"manual-{action.value}-{args.name}",
    )
    result = execute(req, dry_run=not args.real)
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()