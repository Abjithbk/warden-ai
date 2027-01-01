import argparse
import logging

from rollback_manager import run_remediation
from schemas import EXPECTED_KIND, ActionRequest, ActionType
from verifier import verify_deployment


def main() -> None:
    logging.basicConfig(level=logging.WARNING)

    parser = argparse.ArgumentParser(description="Run the full remediation flow for real.")
    parser.add_argument("action", choices=[a.value for a in ActionType])
    parser.add_argument("name", help="deployment or pod name")
    parser.add_argument("--replicas", type=int, help="required for scale_deployment")
    parser.add_argument("--window", type=float, default=90.0, help="verification window seconds")
    parser.add_argument("--interval", type=float, default=10.0, help="seconds between polls")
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

    outcome = run_remediation(
        req,
        on_state=lambda e: print(f"{e.at:%H:%M:%S}  {e.state.value:<16} {e.message}", flush=True),
        verify_fn=lambda ns, name: verify_deployment(
            ns, name, window_seconds=args.window, interval=args.interval
        ),
    )
    print(f"\nFINAL STATE: {outcome.state.value}")


if __name__ == "__main__":
    main()