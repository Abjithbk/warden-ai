import os

import httpx
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, Field, ValidationError

from k8s_client import apps_v1
from schemas import ActionRequest, ActionType

DEFAULT_OPA_URL = "http://opa:8181/v1/data/warden/remediation/decision"

# The policy speaks "restart/scale/rollback", the executor speaks Kubernetes verbs.
OPA_ACTIONS = {
    ActionType.RESTART_DEPLOYMENT: "restart",
    ActionType.SCALE_DEPLOYMENT: "scale",
    ActionType.DELETE_POD: "delete_pod",
}


class PolicyDecision(BaseModel):
    allow: bool
    risk: str
    reasons: list[str] = Field(default_factory=list)


class PolicyError(Exception):
    """The policy engine could not give a decision. The caller must not execute."""


def build_input(req: ActionRequest, current_replicas: int | None) -> dict:
    payload = {
        "action": OPA_ACTIONS[req.action],
        "namespace": req.target.namespace,
        "target": req.target.name,
    }
    if req.action == ActionType.SCALE_DEPLOYMENT:
        payload["desired_replicas"] = req.params["replicas"]
        payload["current_replicas"] = current_replicas
    if "confidence" in req.params:
        payload["confidence"] = req.params["confidence"]
    return payload


def _current_replicas(req: ActionRequest) -> int | None:
    if req.action != ActionType.SCALE_DEPLOYMENT:
        return None
    try:
        dep = apps_v1().read_namespaced_deployment(
            name=req.target.name, namespace=req.target.namespace
        )
    except ApiException as e:
        raise PolicyError(f"cannot read current replicas: API error {e.status}") from e
    return dep.spec.replicas


def check_policy(req: ActionRequest) -> PolicyDecision:
    url = os.getenv("OPA_URL", DEFAULT_OPA_URL)
    payload = {"input": build_input(req, _current_replicas(req))}

    try:
        response = httpx.post(url, json=payload, timeout=5.0)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as e:
        raise PolicyError(f"policy engine unreachable: {e}") from e

    result = body.get("result") if isinstance(body, dict) else None
    if not isinstance(result, dict):
        raise PolicyError("policy engine returned no decision")

    try:
        return PolicyDecision(**result)
    except ValidationError as e:
        raise PolicyError("policy engine returned a malformed decision") from e