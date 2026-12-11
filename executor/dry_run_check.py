from actions import execute
from schemas import ActionRequest

requests = [
    {
        "incident_id": "inc-test-1",
        "action": "restart_deployment",
        "target": {"namespace": "warden-demo", "kind": "Deployment", "name": "checkoutservice"},
        "risk": "low",
        "idempotency_key": "inc-test-1-restart",
    },
    {
        "incident_id": "inc-test-2",
        "action": "scale_deployment",
        "target": {"namespace": "warden-demo", "kind": "Deployment", "name": "frontend"},
        "params": {"replicas": 2},
        "risk": "low",
        "idempotency_key": "inc-test-2-scale",
    },
]

for raw in requests:
    req = ActionRequest(**raw)
    result = execute(req, dry_run=True)
    print(result.model_dump_json(indent=2))