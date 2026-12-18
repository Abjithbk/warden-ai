import argparse

from policy import PolicyError, check_policy
from schemas import EXPECTED_KIND, ActionRequest, ActionType


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the policy engine about an action.")
    parser.add_argument("action", choices=[a.value for a in ActionType])
    parser.add_argument("name")
    parser.add_argument("--replicas", type=int)
    args = parser.parse_args()

    action = ActionType(args.action)
    req = ActionRequest(
        incident_id="manual",
        action=action,
        target={"namespace": "warden-demo", "kind": EXPECTED_KIND[action], "name": args.name},
        params={"replicas": args.replicas} if args.replicas is not None else {},
        risk="low",
        idempotency_key="policy-check",
    )
    try:
        print(check_policy(req).model_dump_json(indent=2))
    except PolicyError as e:
        print(f"POLICY ERROR (the executor would refuse to run): {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()