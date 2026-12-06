
import logging

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from backend.core.config import get_settings

logger = logging.getLogger(__name__)


def send_incident_notification(
    alertname: str,
    service: str,
    namespace: str,
    severity: str,
    summary: str,
    description: str,
    fingerprint: str,
) -> bool:
    settings = get_settings()

    if not settings.slack_bot_token or not settings.slack_channel_id:
        logger.warning("Slack notification skipped: missing bot token or channel ID")
        return False

    message = (
        f":rotating_light: *Warden Incident Alert*\n\n"
        f"*Alert:* {alertname}\n"
        f"*Service:* {service}\n"
        f"*Namespace:* {namespace}\n"
        f"*Severity:* {severity.upper()}\n"
        f"*Summary:* {summary or 'No summary provided'}\n"
        f"*Description:* {description or 'No description provided'}\n"
        f"*Fingerprint:* `{fingerprint}`"
    )

    try:
        client = WebClient(token=settings.slack_bot_token)

        response = client.chat_postMessage(
            channel=settings.slack_channel_id,
            text=message,
        )

        logger.info("Slack notification sent successfully")
        return bool(response["ok"])

    except SlackApiError as exc:
        logger.error(
            "Slack API error: %s",
            exc.response.get("error", "unknown_error"),
        )
        return False

    except Exception:
        logger.exception("Failed to send Slack notification")
        return False

