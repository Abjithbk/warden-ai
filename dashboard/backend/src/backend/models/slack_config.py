from datetime import datetime

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base
from backend.db.mixins import TimestampMixin


class SlackConfig(Base, TimestampMixin):
    __tablename__ = "slack_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_url_encrypted: Mapped[str] = mapped_column(String(512), nullable=False)

    is_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)