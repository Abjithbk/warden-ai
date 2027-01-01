# Warden executor

The part of Warden that changes the cluster. It does not decide anything: it takes an action that was
already proposed by the agent and approved (by a person, or automatically for low risk), then runs it
safely.

```
dashboard / auto-execute --INSERT--> warden.executions (Postgres queue)
                                          |
                                     worker.py claims a job
                                          |
        1. re-check the policy (OPA)  -- denied or "high risk but job says low" --> failed
        2. snapshot the Deployment
        3. run the action (Kubernetes API)
        4. verify on live metrics (Prometheus), 3 healthy polls in a row
        5. not healthy --> restore the snapshot --> verify again
                                          |
                  resolved | rolled_back | rollback_failed | needs_human | failed
```

The dashboard backend reads these results back (`executor_queue.sync_executions`) and updates the
incident. Both services use the same Postgres database; the executor owns the `warden` schema.

## Files

| File | Role |
|---|---|
| `worker.py` | Entry point: polls the queue, heartbeat, recovers jobs of a crashed worker |
| `rollback_manager.py` | The state machine: remediate, verify, restore |
| `actions.py` | The three actions: `restart_deployment`, `scale_deployment`, `delete_pod` (dry run by default) |
| `policy.py` | Asks OPA again right before running; fails closed |
| `verifier.py` | Health check from Prometheus (traffic and alerts) and the rollout status |
| `snapshot.py` | Saves and restores a Deployment's spec |
| `repository.py`, `db.py`, `models.py` | Queue operations, connection, tables |
| `schemas.py` | `ActionRequest`: the job shape |
| `k8s_client.py` | Kubernetes API client |
| `migrations/`, `alembic.ini` | Creates the `warden` schema (version table `alembic_version_executor`) |
| `k8s/` | Deployment, ServiceAccount and RBAC (limited to `warden-demo`) |
| `scripts/` | Manual tools for development, not part of the image (except `show.py`) |
| `tests/` | Unit tests, no database or cluster needed |

## The job

```json
{
  "incident_id": "16",
  "action": "delete_pod",
  "target": {"namespace": "warden-demo", "kind": "Pod", "name": "checkoutservice-abc"},
  "params": {"confidence": 0.92},
  "risk": "low",
  "idempotency_key": "auto-5"
}
```

- `action`: `restart_deployment`, `scale_deployment` (needs `params.replicas`) or `delete_pod`.
- `risk`: `high` when a person approved it, `low` for an automatic run. If OPA says high and the job says
  low, the job is refused.
- `params.confidence` (optional) is passed on to OPA, which uses it for the risk level.
- `idempotency_key` makes a retried insert a no-op.

## Job states

`pending`, `running`, `verifying`, `rolling_back`, then one final state:
`resolved`, `rolled_back`, `rollback_failed`, `needs_human`, `failed`.
A snapshot exists only for Deployments, so a failed `delete_pod` ends as `needs_human`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | required | Postgres (secret `warden-executor-db`) |
| `OPA_URL` | in-cluster OPA service | Policy engine |
| `PROMETHEUS_URL` | in-cluster Prometheus | Health checks |
| `POLL_INTERVAL_SECONDS` | `2` | Queue polling |
| `STALE_AFTER_SECONDS` | `120` | A running job without a heartbeat for this long is taken over |

## Develop

```bash
cd executor
uv sync
uv run pytest -q
```

Debug a job by hand (from `executor/`, with `DATABASE_URL` set):

```bash
PYTHONPATH=. uv run python scripts/show.py <job-id>
```

In the cluster:

```bash
kubectl -n warden-system exec deploy/warden-executor -- python scripts/show.py <job-id>
```

## Build and deploy

```bash
docker build -t warden-executor:dev executor
kind load docker-image warden-executor:dev --name warden
kubectl -n warden-system rollout restart deploy/warden-executor
```

The Dockerfile copies the worker's modules by name. If you add a module, add it to the `COPY` line.
CI builds the image and imports the worker, so a forgotten module fails the pull request.

## Known limits

- The verifier has traffic queries only for `frontend` and `checkoutservice`; other services end as `needs_human`.
- No `rollback_deployment` action yet.
- One worker replica.