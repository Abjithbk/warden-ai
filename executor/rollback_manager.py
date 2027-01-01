import logging
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, Field

from actions import execute
from k8s_client import core_v1
from policy import PolicyDecision, PolicyError, check_policy
from schemas import ActionRequest, ActionResult, RestoreResult, Snapshot
from snapshot import restore_snapshot
from verifier import (
    Health,
    VerificationResult,
    Verdict,
    verify_deployment,
    wait_for_rollout,
)

logger = logging.getLogger(__name__)


class ExecutionState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    VERIFYING = "verifying"
    ROLLING_BACK = "rolling_back"
    # terminal states
    RESOLVED = "resolved"
    ROLLED_BACK = "rolled_back"
    ROLLBACK_FAILED = "rollback_failed"
    NEEDS_HUMAN = "needs_human"
    FAILED = "failed"


TERMINAL_STATES = {
    ExecutionState.RESOLVED,
    ExecutionState.ROLLED_BACK,
    ExecutionState.ROLLBACK_FAILED,
    ExecutionState.NEEDS_HUMAN,
    ExecutionState.FAILED,
}


class StateEvent(BaseModel):
    state: ExecutionState
    message: str
    at: datetime
    data: dict[str, Any] = Field(default_factory=dict)


class ExecutionOutcome(BaseModel):
    state: ExecutionState
    action_result: ActionResult | None = None
    verification: VerificationResult | None = None
    restore: RestoreResult | None = None
    events: list[StateEvent] = Field(default_factory=list)


class ServiceResolutionError(Exception):
    pass


def resolve_service(req: ActionRequest) -> str:
    """Name of the service whose health proves the action worked."""
    if req.target.kind == "Deployment":
        return req.target.name

    # Pods are gone after delete_pod, so read the label before acting.
    try:
        pod = core_v1().read_namespaced_pod(
            name=req.target.name, namespace=req.target.namespace
        )
    except ApiException as e:
        raise ServiceResolutionError(
            f"cannot read pod {req.target.name}: API error {e.status}"
        ) from e

    app = (pod.metadata.labels or {}).get("app")
    if not app:
        raise ServiceResolutionError(
            f"pod {req.target.name} has no 'app' label, cannot tell which service to verify"
        )
    return app


class _Recorder:
    """Collects state events and forwards each one to the audit callback."""

    def __init__(self, on_state: Callable[[StateEvent], None] | None):
        self.on_state = on_state
        self.events: list[StateEvent] = []

    def emit(self, state: ExecutionState, message: str, data: dict[str, Any] | None = None) -> None:
        event = StateEvent(
            state=state, message=message, at=datetime.now(timezone.utc), data=data or {}
        )
        self.events.append(event)
        if self.on_state is not None:
            try:
                self.on_state(event)
            except Exception:
                # An audit failure must never stop remediation or rollback midway.
                logger.exception("on_state callback failed for state %s", state.value)

    def finish(self, state: ExecutionState, message: str, **parts: Any) -> ExecutionOutcome:
        self.emit(state, message)
        return ExecutionOutcome(state=state, events=self.events, **parts)


def _verify_and_decide(
    rec: _Recorder,
    *,
    req: ActionRequest,
    service: str,
    snapshot: Snapshot | None,
    generation: int | None,
    action_result: ActionResult | None,
    verify_fn: Callable[[str, str], VerificationResult],
    restore_fn: Callable[..., RestoreResult],
    rollout_fn: Callable[[str, str], tuple[Health, str]],
) -> ExecutionOutcome:
    rec.emit(
        ExecutionState.VERIFYING,
        f"verifying service '{service}'",
        {
            "generation": generation,
            "snapshot": snapshot.model_dump(mode="json") if snapshot else None,
        },
    )
    verification = verify_fn(req.target.namespace, service)
    parts: dict[str, Any] = {"action_result": action_result, "verification": verification}

    if verification.verdict == Verdict.RESOLVED:
        return rec.finish(ExecutionState.RESOLVED, verification.message, **parts)

    if verification.verdict == Verdict.UNKNOWN:
        return rec.finish(
            ExecutionState.NEEDS_HUMAN,
            f"could not verify the fix, not rolling back: {verification.message}",
            **parts,
        )

    # UNRESOLVED: fix did not work
    if snapshot is None or generation is None:
        return rec.finish(
            ExecutionState.NEEDS_HUMAN,
            f"fix did not work and this action has nothing to restore: {verification.message}",
            **parts,
        )

    rec.emit(ExecutionState.ROLLING_BACK, verification.message)
    restore = restore_fn(snapshot, expected_generation=generation)
    parts["restore"] = restore
    if not restore.success:
        return rec.finish(
            ExecutionState.ROLLBACK_FAILED, f"rollback failed: {restore.message}", **parts
        )

    health, rollout_message = rollout_fn(req.target.namespace, snapshot.name)
    if health != Health.HEALTHY:
        return rec.finish(
            ExecutionState.ROLLBACK_FAILED,
            f"snapshot restored but rollout is not healthy: {rollout_message}",
            **parts,
        )

    return rec.finish(
        ExecutionState.ROLLED_BACK,
        "fix did not work, snapshot restored, incident still open",
        **parts,
    )


def run_remediation(
    req: ActionRequest,
    *,
    on_state: Callable[[StateEvent], None] | None = None,
    execute_fn: Callable[..., ActionResult] = execute,
    verify_fn: Callable[[str, str], VerificationResult] = verify_deployment,
    restore_fn: Callable[..., RestoreResult] = restore_snapshot,
    rollout_fn: Callable[[str, str], tuple[Health, str]] = wait_for_rollout,
    resolve_fn: Callable[[ActionRequest], str] = resolve_service,
    policy_fn: Callable[[ActionRequest], PolicyDecision] = check_policy,
) -> ExecutionOutcome:
    rec = _Recorder(on_state)
    result: ActionResult | None = None
    applied = False

    try:
        rec.emit(ExecutionState.RUNNING, f"checking policy for {req.action.value} on {req.target.name}")
        try:
            decision = policy_fn(req)
        except PolicyError as e:
            return rec.finish(ExecutionState.FAILED, f"policy check failed, not executing: {e}")

        if not decision.allow:
            reasons = "; ".join(decision.reasons) or "denied"
            return rec.finish(ExecutionState.FAILED, f"blocked by policy: {reasons}")
        if decision.risk == "high" and req.risk != "high":
            return rec.finish(
                ExecutionState.FAILED,
                "blocked by policy: action is high risk but the job is not marked high risk, "
                "so it skipped approval",
            )
        rec.emit(
            ExecutionState.RUNNING,
            f"policy allowed (risk {decision.risk}), executing {req.action.value} on {req.target.name}",
        )

        try:
            service = resolve_fn(req)
        except ServiceResolutionError as e:
            return rec.finish(ExecutionState.FAILED, str(e))

        result = execute_fn(req, dry_run=False)
        if not result.success:
            return rec.finish(
                ExecutionState.FAILED, f"action failed: {result.message}", action_result=result
            )
        applied = True

        return _verify_and_decide(
            rec,
            req=req,
            service=service,
            snapshot=result.snapshot,
            generation=result.generation,
            action_result=result,
            verify_fn=verify_fn,
            restore_fn=restore_fn,
            rollout_fn=rollout_fn,
        )

    except Exception as e:
        logger.exception("unexpected error during remediation")
        # After the change was applied we cannot know the cluster state: ask a human.
        state = ExecutionState.NEEDS_HUMAN if applied else ExecutionState.FAILED
        return rec.finish(state, f"unexpected error: {e}", action_result=result)


def resume_remediation(
    req: ActionRequest,
    snapshot: Snapshot,
    generation: int,
    *,
    on_state: Callable[[StateEvent], None] | None = None,
    verify_fn: Callable[[str, str], VerificationResult] = verify_deployment,
    restore_fn: Callable[..., RestoreResult] = restore_snapshot,
    rollout_fn: Callable[[str, str], tuple[Health, str]] = wait_for_rollout,
    resolve_fn: Callable[[ActionRequest], str] = resolve_service,
) -> ExecutionOutcome:
    """Finish a job whose worker died after applying the fix: verify, roll back if needed."""
    rec = _Recorder(on_state)
    try:
        service = resolve_fn(req)
        return _verify_and_decide(
            rec,
            req=req,
            service=service,
            snapshot=snapshot,
            generation=generation,
            action_result=None,
            verify_fn=verify_fn,
            restore_fn=restore_fn,
            rollout_fn=rollout_fn,
        )
    except Exception as e:
        logger.exception("unexpected error while resuming remediation")
        return rec.finish(ExecutionState.NEEDS_HUMAN, f"could not resume after restart: {e}")