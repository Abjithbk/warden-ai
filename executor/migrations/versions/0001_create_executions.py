"""create executions and execution_events

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "warden"
STATES = (
    "pending",
    "running",
    "verifying",
    "rolling_back",
    "resolved",
    "rolled_back",
    "rollback_failed",
    "needs_human",
    "failed",
)


def upgrade() -> None:
    states = ", ".join(f"'{s}'" for s in STATES)
    op.create_table(
        "executions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("idempotency_key", sa.Text(), nullable=False, unique=True),
        sa.Column("incident_id", sa.Text(), nullable=False),
        sa.Column("action", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("applied_generation", sa.Integer()),
        sa.Column("snapshot", postgresql.JSONB()),
        sa.Column("result", postgresql.JSONB()),
        sa.Column("claimed_by", sa.Text()),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(f"status IN ({states})", name="ck_executions_status"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_executions_pending",
        "executions",
        ["created_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "execution_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_execution_events_execution_id", "execution_events", ["execution_id"], schema=SCHEMA
    )


def downgrade() -> None:
    op.drop_table("execution_events", schema=SCHEMA)
    op.drop_table("executions", schema=SCHEMA)