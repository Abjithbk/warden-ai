import pytest
from pydantic import ValidationError

from schemas import ActionRequest


def make(**overrides):
    base = {
        "incident_id": "inc-1",
        "action": "restart_deployment",
        "target": {"namespace": "warden-demo", "kind": "Deployment", "name": "checkoutservice"},
        "risk": "low",
        "idempotency_key": "inc-1-restart",
    }
    base.update(overrides)
    return base


def test_valid_restart_accepted():
    req = ActionRequest(**make())
    assert req.target.name == "checkoutservice"


def test_disallowed_namespace_rejected():
    with pytest.raises(ValidationError, match="not allowed"):
        ActionRequest(**make(target={"namespace": "kube-system", "kind": "Deployment", "name": "x"}))


def test_wrong_kind_for_action_rejected():
    with pytest.raises(ValidationError, match="requires kind Pod"):
        ActionRequest(**make(action="delete_pod"))


def test_scale_without_replicas_rejected():
    with pytest.raises(ValidationError, match="params.replicas"):
        ActionRequest(**make(action="scale_deployment"))


def test_scale_negative_replicas_rejected():
    with pytest.raises(ValidationError, match="params.replicas"):
        ActionRequest(**make(action="scale_deployment", params={"replicas": -1}))


def test_unknown_action_rejected():
    with pytest.raises(ValidationError):
        ActionRequest(**make(action="drain_node"))