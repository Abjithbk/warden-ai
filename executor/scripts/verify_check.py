import argparse
import logging

from verifier import verify_deployment


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description="Verify a deployment is healthy.")
    parser.add_argument("name", help="deployment/service name: frontend or checkoutservice")
    parser.add_argument("--namespace", default="warden-demo")
    parser.add_argument("--window", type=float, default=600.0, help="max seconds to wait")
    parser.add_argument("--interval", type=float, default=30.0, help="seconds between polls")
    parser.add_argument("--healthy", type=int, default=3, help="consecutive healthy polls needed")
    args = parser.parse_args()

    result = verify_deployment(
        args.namespace,
        args.name,
        window_seconds=args.window,
        interval=args.interval,
        required_healthy=args.healthy,
    )
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()