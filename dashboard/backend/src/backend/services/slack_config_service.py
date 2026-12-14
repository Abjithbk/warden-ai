"""
Minimal Slack notifier: user pastes a group's Incoming Webhook URL in
Settings; we validate it by sending a real test message, store it
encrypted, and later post high-risk incident alerts to it. One-way only —
no bot token, no buttons, no inbound webhook.
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.logging import logger
from backend.models import SlackConfig
from backend.security import crypto
from backend.services._common import commit_or_rollback
from backend.services.slack_service import SlackError, _post_json

ALLOWED_WEBHOOK_PREFIX = "https://hooks.slack.com/services/"


def get_singleton(db: Session) -> SlackConfig | None:
    return db.execute(select(SlackConfig).limit(1)).scalar_one_or_none()


def _send_raw(webhook_url: str, text: str) -> None:
    """Slack incoming webhooks reply with the plain text 'ok', not JSON — _post_json already handles that."""
    data = _post_json(webhook_url, {"text": text})
    if not data.get("ok", True) and "raw" in data:
        # non-JSON, non-'ok' response means Slack rejected it
        raise SlackError(data.get("raw", "unknown webhook error"))


def connect(db: Session, *, webhook_url: str) -> tuple[SlackConfig, str | None]:
    error: str | None = None

    if not webhook_url.startswith(ALLOWED_WEBHOOK_PREFIX):
        error = f"URL must start with {ALLOWED_WEBHOOK_PREFIX}"
    else:
        try:
            _send_raw(webhook_url, ":white_check_mark: Warden connected to this channel.")
        except SlackError as exc:
            error = f"Slack rejected the webhook: {exc}"

    row = get_singleton(db)
    if row is None:
        row = SlackConfig(webhook_url_encrypted="")
        db.add(row)

    row.webhook_url_encrypted = crypto.encrypt(webhook_url)
    row.is_connected = error is None
    row.last_error = error
    row.last_verified_at = datetime.now(timezone.utc)

    commit_or_rollback(db)
    db.refresh(row)

    logger.info("slack_webhook_connect_attempted", connected=row.is_connected)
    return row, error


def send_high_risk_alert(db: Session, incident) -> bool:
    """
    Fire-and-forget alert for risk_level == 'high'. Returns False (and logs)
    instead of raising, since a failed Slack post should never block the
    incident pipeline itself.
    """
    row = get_singleton(db)
    if row is None or not row.is_connected:
        logger.warning("slack_not_connected_skipping_alert", incident_id=incident.id)
        return False

    webhook_url = crypto.decrypt(row.webhook_url_encrypted)
    text = (
        f":rotating_light: *HIGH RISK* · Incident #{incident.id}\n"
        f"*{incident.title}*\n"
        f"Service: {incident.service} · Namespace: {incident.namespace}"
    )
    try:
        _send_raw(webhook_url, text)
        return True
    except SlackError as exc:
        logger.warning("slack_high_risk_alert_failed", incident_id=incident.id, error=str(exc))
        return False