from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ALLOWED_NAMESPACES = {"warden-demo"}


class ActionType(str, Enum):
    RESTART_DEPLOYMENT = "restart_deployment"
    SCALE_DEPLOYMENT = "scale_deployment"
    DELETE_POD = "delete_pod"


class ErrorReason(str, Enum):
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    CONFLICT = "conflict"
    INVALID = "invalid"
    API_ERROR = "api_error"


_ERROR_MAP = {
    404: ErrorReason.NOT_FOUND,
    403: ErrorReason.FORBIDDEN,
    409: ErrorReason.CONFLICT,
    422: ErrorReason.INVALID,
}


def error_reason_for(status: int | None) -> ErrorReason:
    return _ERROR_MAP.get(status, ErrorReason.API_ERROR)


EXPECTED_KIND = {
    ActionType.RESTART_DEPLOYMENT: "Deployment",
    ActionType.SCALE_DEPLOYMENT: "Deployment",
    ActionType.DELETE_POD: "Pod",
}


class Target(BaseModel):
    namespace: str
    kind: Literal["Deployment", "Pod"]
    name: str = Field(min_length=1, max_length=253)


class ActionRequest(BaseModel):
    incident_id: str
    action: ActionType
    target: Target
    params: dict[str, Any] = Field(default_factory=dict)
    risk: Literal["low", "high"]
    idempotency_key: str

    @model_validator(mode="after")
    def validate_action(self) -> "ActionRequest":
        if self.target.namespace not in ALLOWED_NAMESPACES:
            raise ValueError(f"namespace '{self.target.namespace}' not allowed")

        expected = EXPECTED_KIND[self.action]
        if self.target.kind != expected:
            raise ValueError(f"{self.action.value} requires kind {expected}")

        if self.action == ActionType.SCALE_DEPLOYMENT:
            replicas = self.params.get("replicas")
            if not isinstance(replicas, int) or replicas < 0:
                raise ValueError("scale_deployment requires integer params.replicas >= 0")

        return self


class Snapshot(BaseModel):
    namespace: str
    name: str
    replicas: int
    template: dict[str, Any]
    generation: int
    resource_version: str
    taken_at: datetime


class ActionResult(BaseModel):
    action: ActionType
    target: Target
    dry_run: bool
    success: bool
    message: str
    started_at: datetime
    finished_at: datetime
    generation: int | None = None
    resource_version: str | None = None
    error_reason: ErrorReason | None = None
    snapshot: Snapshot | None = None


class RestoreResult(BaseModel):
    success: bool
    message: str
    generation: int | None = None
    error_reason: ErrorReason | None = None