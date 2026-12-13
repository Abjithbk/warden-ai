import logging
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, Field

from actions import execute
from k8s_client import core_v1
from schemas import ActionRequest, ActionResult, RestoreResult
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


def run_remediation(
    req: ActionRequest,
    *,
    on_state: Callable[[StateEvent], None] | None = None,
    execute_fn: Callable[..., ActionResult] = execute,
    verify_fn: Callable[[str, str], VerificationResult] = verify_deployment,
    restore_fn: Callable[..., RestoreResult] = restore_snapshot,
    rollout_fn: Callable[[str, str], tuple[Health, str]] = wait_for_rollout,
    resolve_fn: Callable[[ActionRequest], str] = resolve_service,
) -> ExecutionOutcome:
    events: list[StateEvent] = []

    def emit(state: ExecutionState, message: str) -> None:
        event = StateEvent(state=state, message=message, at=datetime.now(timezone.utc))
        events.append(event)
        if on_state is not None:
            try:
                on_state(event)
            except Exception:
                # An audit failure must never stop remediation or rollback midway.
                logger.exception("on_state callback failed for state %s", state.value)

    def finish(state: ExecutionState, message: str, **parts: Any) -> ExecutionOutcome:
        emit(state, message)
        return ExecutionOutcome(state=state, events=events, **parts)

    result: ActionResult | None = None
    applied = False

    try:
        emit(ExecutionState.RUNNING, f"executing {req.action.value} on {req.target.name}")

        try:
            service = resolve_fn(req)
        except ServiceResolutionError as e:
            return finish(ExecutionState.FAILED, str(e))

        result = execute_fn(req, dry_run=False)
        if not result.success:
            return finish(
                ExecutionState.FAILED, f"action failed: {result.message}", action_result=result
            )
        applied = True

        emit(ExecutionState.VERIFYING, f"verifying service '{service}'")
        verification = verify_fn(req.target.namespace, service)

        if verification.verdict == Verdict.RESOLVED:
            return finish(
                ExecutionState.RESOLVED,
                verification.message,
                action_result=result,
                verification=verification,
            )

        if verification.verdict == Verdict.UNKNOWN:
            return finish(
                ExecutionState.NEEDS_HUMAN,
                f"could not verify the fix, not rolling back: {verification.message}",
                action_result=result,
                verification=verification,
            )

        # UNRESOLVED: fix did not work
        if result.snapshot is None or result.generation is None:
            return finish(
                ExecutionState.NEEDS_HUMAN,
                f"fix did not work and this action has nothing to restore: {verification.message}",
                action_result=result,
                verification=verification,
            )

        emit(ExecutionState.ROLLING_BACK, verification.message)
        restore = restore_fn(result.snapshot, expected_generation=result.generation)
        if not restore.success:
            return finish(
                ExecutionState.ROLLBACK_FAILED,
                f"rollback failed: {restore.message}",
                action_result=result,
                verification=verification,
                restore=restore,
            )

        health, rollout_message = rollout_fn(req.target.namespace, result.snapshot.name)
        if health != Health.HEALTHY:
            return finish(
                ExecutionState.ROLLBACK_FAILED,
                f"snapshot restored but rollout is not healthy: {rollout_message}",
                action_result=result,
                verification=verification,
                restore=restore,
            )

        return finish(
            ExecutionState.ROLLED_BACK,
            "fix did not work, snapshot restored, incident still open",
            action_result=result,
            verification=verification,
            restore=restore,
        )

    except Exception as e:
        logger.exception("unexpected error during remediation")
        # After the change was applied we cannot know the cluster state: ask a human.
        state = ExecutionState.NEEDS_HUMAN if applied else ExecutionState.FAILED
        return finish(state, f"unexpected error: {e}", action_result=result)