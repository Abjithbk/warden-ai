from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.schemas.ingest import AlertEventIn
from backend.services.ingest import ingest_alert

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/ingest")
def ingest_endpoint(payload: AlertEventIn, db: Session = Depends(get_db)):
    try:
        inc = ingest_alert(db, payload)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e))
    return {"incident_id": inc.id, "fingerprint": inc.fingerprint}