from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException
from policy import PolicyDecision, PolicyError
from rollback_manager import (
    ExecutionState,
    ServiceResolutionError,
    resolve_service,
    run_remediation,
)
from schemas import (
    ActionRequest,
    ActionResult,
    ActionType,
    ErrorReason,
    RestoreResult,
    Snapshot,
    Target,
)
from verifier import Health, Verdict, VerificationResult

NOW = datetime.now(timezone.utc)


def make_req(action="restart_deployment", kind="Deployment", name="checkoutservice"):
    return ActionRequest(
        incident_id="inc-1",
        action=action,
        target={"namespace": "warden-demo", "kind": kind, "name": name},
        risk="low",
        idempotency_key="inc-1-key",
    )


def make_snapshot():
    return Snapshot(
        namespace="warden-demo",
        name="checkoutservice",
        replicas=1,
        template={"metadata": {}},
        generation=18,
        resource_version="900",
        taken_at=NOW,
    )


def make_result(success=True, with_snapshot=True, generation=19):
    return ActionResult(
        action=ActionType.RESTART_DEPLOYMENT,
        target=Target(namespace="warden-demo", kind="Deployment", name="checkoutservice"),
        dry_run=False,
        success=success,
        message="done" if success else "API error 404: Not Found",
        started_at=NOW,
        finished_at=NOW,
        generation=generation if success else None,
        snapshot=make_snapshot() if with_snapshot else None,
    )


def verdict(v):
    return VerificationResult(
        verdict=v, message=f"{v.value} message", polls=3, elapsed_seconds=60.0
    )


RESTORED = RestoreResult(success=True, message="restored", generation=20)
CONFLICT = RestoreResult(
    success=False, message="generation changed", error_reason=ErrorReason.CONFLICT
)
ROLLOUT_OK = (Health.HEALTHY, "rollout complete")


ALLOW_LOW = PolicyDecision(allow=True, risk="low")


def run(execute_result, verification=None, restore=RESTORED, rollout=ROLLOUT_OK, req=None, **kwargs):
    def fake(value):
        if isinstance(value, Exception):
            return MagicMock(side_effect=value)
        return MagicMock(return_value=value)

    mocks = SimpleNamespace(
        execute=fake(execute_result),
        verify=fake(verification),
        restore=fake(restore),
        rollout=fake(rollout),
    )
    kwargs.setdefault("resolve_fn", lambda r: r.target.name)
    kwargs.setdefault("policy_fn", lambda r: ALLOW_LOW)
    outcome = run_remediation(
        req or make_req(),
        execute_fn=mocks.execute,
        verify_fn=mocks.verify,
        restore_fn=mocks.restore,
        rollout_fn=mocks.rollout,
        **kwargs,
    )
    return outcome, mocks


def test_resolved_when_verification_resolved():
    outcome, m = run(make_result(), verdict(Verdict.RESOLVED))

    assert outcome.state == ExecutionState.RESOLVED
    m.restore.assert_not_called()


def test_failed_when_action_fails():
    outcome, m = run(make_result(success=False))

    assert outcome.state == ExecutionState.FAILED
    m.verify.assert_not_called()
    m.restore.assert_not_called()


def test_needs_human_when_verification_unknown():
    outcome, m = run(make_result(), verdict(Verdict.UNKNOWN))

    assert outcome.state == ExecutionState.NEEDS_HUMAN
    m.restore.assert_not_called()


def test_rolled_back_when_unresolved_and_restore_ok():
    result = make_result()
    outcome, m = run(result, verdict(Verdict.UNRESOLVED))

    assert outcome.state == ExecutionState.ROLLED_BACK
    m.restore.assert_called_once_with(result.snapshot, expected_generation=19)
    m.rollout.assert_called_once_with("warden-demo", "checkoutservice")
    assert outcome.restore.success


def test_rollback_failed_on_conflict():
    outcome, m = run(make_result(), verdict(Verdict.UNRESOLVED), restore=CONFLICT)

    assert outcome.state == ExecutionState.ROLLBACK_FAILED
    assert outcome.restore.error_reason == ErrorReason.CONFLICT
    m.rollout.assert_not_called()


def test_rollback_failed_when_rollout_unhealthy_after_restore():
    outcome, _ = run(
        make_result(),
        verdict(Verdict.UNRESOLVED),
        rollout=(Health.UNHEALTHY, "rollout stuck"),
    )

    assert outcome.state == ExecutionState.ROLLBACK_FAILED
    assert "not healthy" in outcome.events[-1].message


def test_needs_human_when_unresolved_but_no_snapshot():
    outcome, m = run(make_result(with_snapshot=False), verdict(Verdict.UNRESOLVED))

    assert outcome.state == ExecutionState.NEEDS_HUMAN
    m.restore.assert_not_called()


def test_events_follow_rollback_path():
    outcome, _ = run(make_result(), verdict(Verdict.UNRESOLVED))

    assert [e.state for e in outcome.events] == [
        ExecutionState.RUNNING,
        ExecutionState.RUNNING,
        ExecutionState.VERIFYING,
        ExecutionState.ROLLING_BACK,
        ExecutionState.ROLLED_BACK,
    ]
    assert outcome.events[-1].state == outcome.state


def test_on_state_callback_receives_every_event():
    seen = []
    outcome, _ = run(make_result(), verdict(Verdict.RESOLVED), on_state=seen.append)

    assert [e.state for e in seen] == [e.state for e in outcome.events]
    assert len(seen) == 4


def test_failing_callback_does_not_break_remediation():
    def boom(event):
        raise RuntimeError("db down")

    outcome, _ = run(make_result(), verdict(Verdict.RESOLVED), on_state=boom)

    assert outcome.state == ExecutionState.RESOLVED


def test_unexpected_error_after_action_needs_human():
    outcome, _ = run(make_result(), RuntimeError("boom"))

    assert outcome.state == ExecutionState.NEEDS_HUMAN
    assert "unexpected error" in outcome.events[-1].message


def test_service_resolution_error_fails_before_executing():
    def bad_resolve(req):
        raise ServiceResolutionError("no app label")

    outcome, m = run(make_result(), resolve_fn=bad_resolve)

    assert outcome.state == ExecutionState.FAILED
    m.execute.assert_not_called()


# ---- resolve_service ----


def test_resolve_service_for_deployment_is_its_name():
    assert resolve_service(make_req()) == "checkoutservice"


def test_resolve_service_for_pod_uses_app_label():
    pod = client.V1Pod(metadata=client.V1ObjectMeta(labels={"app": "frontend"}))
    with patch("rollback_manager.core_v1") as factory:
        factory.return_value.read_namespaced_pod.return_value = pod
        service = resolve_service(make_req("delete_pod", kind="Pod", name="frontend-abc"))

    assert service == "frontend"


def test_resolve_service_pod_without_app_label():
    pod = client.V1Pod(metadata=client.V1ObjectMeta(labels={}))
    with patch("rollback_manager.core_v1") as factory:
        factory.return_value.read_namespaced_pod.return_value = pod
        with pytest.raises(ServiceResolutionError, match="app"):
            resolve_service(make_req("delete_pod", kind="Pod", name="x"))


def test_resolve_service_pod_not_found():
    with patch("rollback_manager.core_v1") as factory:
        factory.return_value.read_namespaced_pod.side_effect = ApiException(status=404)
        with pytest.raises(ServiceResolutionError, match="404"):
            resolve_service(make_req("delete_pod", kind="Pod", name="gone"))
def test_policy_denial_blocks_execution():
    deny = PolicyDecision(allow=False, risk="high", reasons=["namespace 'x' is protected"])
    outcome, m = run(make_result(), policy_fn=lambda r: deny)

    assert outcome.state == ExecutionState.FAILED
    assert "blocked by policy" in outcome.events[-1].message
    assert "protected" in outcome.events[-1].message
    m.execute.assert_not_called()


def test_policy_error_blocks_execution_fail_closed():
    def broken(r):
        raise PolicyError("policy engine unreachable")

    outcome, m = run(make_result(), policy_fn=broken)

    assert outcome.state == ExecutionState.FAILED
    assert "not executing" in outcome.events[-1].message
    m.execute.assert_not_called()


def test_high_risk_action_labelled_low_is_blocked():
    high = PolicyDecision(allow=True, risk="high")
    outcome, m = run(make_result(), policy_fn=lambda r: high)

    assert outcome.state == ExecutionState.FAILED
    assert "skipped approval" in outcome.events[-1].message
    m.execute.assert_not_called()


def test_high_risk_action_marked_high_is_executed():
    high = PolicyDecision(allow=True, risk="high")
    req = make_req().model_copy(update={"risk": "high"})
    outcome, m = run(make_result(), verdict(Verdict.RESOLVED), req=req, policy_fn=lambda r: high)

    assert outcome.state == ExecutionState.RESOLVED
    m.execute.assert_called_once()