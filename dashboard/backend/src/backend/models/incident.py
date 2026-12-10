"""
Incident domain models.
Centralizes Incident and all related child records that compose the remediation trace:
Detection, AgentDecision, PolicyCheck, ApprovalRequest, and RemediationAction.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base
from backend.db.mixins import TimestampMixin
from backend.models.enums import (
    ActionStatus,
    ActionType,
    ApprovalStatus,
    IncidentSeverity,
    IncidentStatus,
    PolicyVerdict,
)

if TYPE_CHECKING:
    from backend.models.audit import AuditLogEntry




class Incident(Base, TimestampMixin):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint : Mapped[str] = mapped_column(
        String(64) , unique=True , index=True,nullable=False
    )

    alertname : Mapped[str] = mapped_column (
        String(255) , nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    service: Mapped[str] = mapped_column(String(255), nullable=False)
    namespace: Mapped[str] = mapped_column(String(255), nullable=False)

    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    slo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    burn: Mapped[float | None] = mapped_column(Float, nullable=True)

    severity: Mapped[IncidentSeverity] = mapped_column(
        Enum(IncidentSeverity, native_enum=False , length = 32), nullable=False
    )
    status: Mapped[IncidentStatus] = mapped_column(
        Enum(IncidentStatus, native_enum=False,length = 32),
        nullable=False,
        default=IncidentStatus.active,
    )

    started_at : Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True) , nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    detections: Mapped[list["Detection"]] = relationship(
        back_populates="incident",
        order_by="(Detection.created_at,Detection.id)",
        cascade="all, delete-orphan",
    )
    agent_decisions: Mapped[list["AgentDecision"]] = relationship(
        back_populates="incident",
        order_by="(AgentDecision.created_at,AgentDecision.id)",
        cascade="all, delete-orphan",
    )
    policy_checks: Mapped[list["PolicyCheck"]] = relationship(
        back_populates="incident",
        order_by="(PolicyCheck.created_at, PolicyCheck.id)",
        cascade="all, delete-orphan",
    )
    approval_requests: Mapped[list["ApprovalRequest"]] = relationship(
        back_populates="incident",
        order_by="(ApprovalRequest.created_at, ApprovalRequest.id)",
        cascade="all, delete-orphan",
    )
    remediation_actions: Mapped[list["RemediationAction"]] = relationship(
        back_populates="incident",
        order_by="(RemediationAction.created_at, RemediationAction.id)",
        cascade="all, delete-orphan",
    )
    audit_log_entries: Mapped[list["AuditLogEntry"]] = relationship(
        back_populates="incident",
        order_by="(AuditLogEntry.created_at, AuditLogEntry.id)",
        cascade="all, delete-orphan",
    )



class Detection(Base, TimestampMixin):
    __tablename__ = "detections"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    signal: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )

    incident: Mapped["Incident"] = relationship(back_populates="detections")


class AgentDecision(Base, TimestampMixin):
    __tablename__ = "agent_decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id"), nullable=False, index=True
    )
    reasoning_trace: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    proposed_action: Mapped[ActionType] = mapped_column(
        Enum(ActionType, native_enum=False , length = 32), nullable=False
    )
    target: Mapped[str] = mapped_column(String(255), nullable=False)

    namespace: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk: Mapped[str | None] = mapped_column(String(16), nullable=True)

    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    incident: Mapped["Incident"] = relationship(back_populates="agent_decisions")


class PolicyCheck(Base, TimestampMixin):
    __tablename__ = "policy_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id"), nullable=False, index=True
    )
    agent_decision_id: Mapped[int] = mapped_column(
        ForeignKey("agent_decisions.id"), nullable=False, index=True
    )
    verdict: Mapped[PolicyVerdict] = mapped_column(
        Enum(PolicyVerdict, native_enum=False,length=32), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    policy_name: Mapped[str | None] = mapped_column(String(255), nullable=True)


    incident: Mapped["Incident"] = relationship(back_populates="policy_checks")


class ApprovalRequest(Base, TimestampMixin):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index(
            "uq_one_pending_approval_per_incident",
            "incident_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id"), nullable=False, index=True
    )
    policy_check_id: Mapped[int] = mapped_column(
        ForeignKey("policy_checks.id"), nullable=False, index=True
    )
    status: Mapped[ApprovalStatus] = mapped_column(
        Enum(ApprovalStatus, native_enum=False,length=32),
        nullable=False,
        default=ApprovalStatus.pending,
    )
    actioned_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actioned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    slack_channel: Mapped[str | None] = mapped_column(String(64), nullable=True)
    slack_message_ts: Mapped[str | None] = mapped_column(String(64), nullable=True)

    incident: Mapped["Incident"] = relationship(back_populates="approval_requests")


class RemediationAction(Base, TimestampMixin):
    __tablename__ = "remediation_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id"), nullable=False, index=True
    )
    approval_request_id: Mapped[int] = mapped_column(
        ForeignKey("approval_requests.id"), nullable=False, index=True
    )
    action_type: Mapped[ActionType] = mapped_column(
        Enum(ActionType, native_enum=False,length=32), nullable=False
    )
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[ActionStatus] = mapped_column(
        Enum(ActionStatus, native_enum=False,length=32),
        nullable=False,
        default=ActionStatus.pending,
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    incident: Mapped["Incident"] = relationship(back_populates="remediation_actions")
