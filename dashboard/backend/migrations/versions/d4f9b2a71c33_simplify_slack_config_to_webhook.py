"""simplify slack_config to webhook-only

Revision ID: d4f9b2a71c33
Revises: c7e4a9f21b88
Create Date: 2026-12-14 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4f9b2a71c33"
down_revision: str | Sequence[str] | None = "c7e4a9f21b88"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("slack_config") as batch_op:
        batch_op.add_column(sa.Column("webhook_url_encrypted", sa.String(length=512), nullable=True))
        batch_op.drop_column("bot_token_encrypted")
        batch_op.drop_column("channel_id")
        batch_op.drop_column("signing_secret_encrypted")


def downgrade() -> None:
    with op.batch_alter_table("slack_config") as batch_op:
        batch_op.add_column(sa.Column("bot_token_encrypted", sa.String(length=512), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("channel_id", sa.String(length=64), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("signing_secret_encrypted", sa.String(length=512), nullable=False, server_default=""))
        batch_op.drop_column("webhook_url_encrypted")