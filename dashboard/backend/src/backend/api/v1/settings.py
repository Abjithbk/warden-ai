from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from backend.core.limiter import limiter
from backend.db.session import get_db
from backend.schemas.slack import SlackConnectIn, SlackConnectOut
from backend.services import slack_config_service

router = APIRouter(prefix="/settings", tags=["settings"])


@router.post("/slack/connect", response_model=SlackConnectOut)
@limiter.limit("5/minute")
def connect_slack(request: Request, body: SlackConnectIn, db: Session = Depends(get_db)) -> SlackConnectOut:
    row, error = slack_config_service.connect(db, webhook_url=body.webhook_url)
    return SlackConnectOut(connected=row.is_connected, error=error)