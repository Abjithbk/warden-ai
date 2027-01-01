import json
import logging
import os
from collections import OrderedDict
from datetime import datetime, timezone
from threading import RLock, Thread
from typing import Literal
import re
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI
from pydantic import BaseModel, Field

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("warden.detector")

MAX_INCIDENTS = 200
ZERO_TIME = "0001-01-01T00:00:00Z"
AGENT_URL = os.environ.get("AGENT_URL", "http://localhost:8001")
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "http://localhost:8010/api/v1")
INTERNAL_HEADERS = {"X-Internal-Key": os.getenv("INTERNAL_API_KEY", "")}


class AMAlert(BaseModel):
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: str
    endsAt: str = ZERO_TIME
    generatorURL: str = ""
    fingerprint: str


class AMWebhook(BaseModel):
    version: str = "4"
    status: str = "firing"
    alerts: list[AMAlert] = Field(default_factory=list)


class Incident(BaseModel):
    fingerprint: str
    alertname: str
    service: str
    severity: str
    burn: str
    slo: str
    status: Literal["firing", "resolved"]
    summary: str
    description: str
    started_at: str
    resolved_at: str | None = None
    updated_at: str


app = FastAPI(title="Warden Detector Receiver")
incidents: "OrderedDict[str, Incident]" = OrderedDict()
incidents_lock = RLock()

def service_from_labels(labels: dict) -> str:
    if labels.get("deployment"):
        return labels["deployment"]
    pod = labels.get("pod")
    if pod:
        return re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$", "", pod)
    return labels.get("service", "unknown")

def normalize(alert: AMAlert) -> Incident:
    labels, ann = alert.labels, alert.annotations
    resolved_at = None
    if alert.status == "resolved" and alert.endsAt != ZERO_TIME:
        resolved_at = alert.endsAt
    return Incident(
        fingerprint=alert.fingerprint,
        alertname=labels.get("alertname", "unknown"),
        service=service_from_labels(labels),
        severity=labels.get("severity", "unknown"),
        burn=labels.get("burn", "unknown"),
        slo=labels.get("slo", "unknown"),
        status=alert.status,
        summary=ann.get("summary", ""),
        description=ann.get("description", ""),
        started_at=alert.startsAt,
        resolved_at=resolved_at,
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


def notify_dashboard(incident: Incident) -> None:
    payload = {
        "event": "alert_fired" if incident.status == "firing" else "alert_resolved",
        "fingerprint": incident.fingerprint,
        "alertname": incident.alertname,
        "service": incident.service,
        "namespace": "warden-demo",
        "severity": incident.severity,
        "summary": incident.summary,
        "description": incident.description,
        "started_at": incident.started_at,
        "resolved_at": incident.resolved_at,
        "slo": incident.slo if incident.slo != "unknown" else None,
    }
    try:
        resp = httpx.post(f"{DASHBOARD_URL}/internal/ingest", json=payload, headers=INTERNAL_HEADERS, timeout=10)
        resp.raise_for_status()
        log.info(json.dumps({"event": "dashboard_notified", "status": incident.status, "fingerprint": incident.fingerprint}))
    except Exception as exc:
        log.warning(json.dumps({"event": "dashboard_notify_failed", "error": str(exc)}))


def call_agent(incident: Incident) -> None:
    payload = {
        "name": incident.alertname,
        "namespace": "warden-demo",
        "severity": incident.severity,
        "description": incident.description,
        "pod": "",
        "fingerprint": incident.fingerprint,
    }
    try:
        resp = httpx.post(f"{AGENT_URL}/diagnose", json=payload, timeout=60)
        resp.raise_for_status()
        log.info(json.dumps({"event": "agent_diagnosis", "fingerprint": incident.fingerprint, "result": resp.json()}))
        post_diagnosis(incident.fingerprint, resp.json()["diagnosis"])
    except Exception as exc:
        log.error(json.dumps({"event": "agent_error", "fingerprint": incident.fingerprint, "error": str(exc)}))

def post_diagnosis(fingerprint: str, diag: dict) -> None:
    body = {
        "fingerprint": fingerprint,
        "diagnosis": diag,
        "policy": {
            "allowed": diag.get("allowed", False),
            "policy_status": diag.get("policy_status", "denied"),
            "policy_reasons": diag.get("policy_reasons", []),
        },
    }
    try:
        r = httpx.post(f"{DASHBOARD_URL}/internal/diagnosis", json=body, headers=INTERNAL_HEADERS, timeout=10)
        r.raise_for_status()
        log.info(json.dumps({"event": "diagnosis_saved", "fingerprint": fingerprint}))
    except Exception as exc:
        log.warning(json.dumps({"event": "diagnosis_save_failed", "error": str(exc)}))

def pipeline(incident: Incident) -> None:
    notify_dashboard(incident)
    call_agent(incident)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.post("/webhook/alertmanager")
def alertmanager_webhook(payload: AMWebhook) -> dict:
    for alert in payload.alerts:
        incident = normalize(alert)
        with incidents_lock:
            existing = incidents.get(incident.fingerprint)
            is_new_fire = incident.status == "firing" and (
                existing is None or existing.status != "firing"
            )
            if existing is None or incident.started_at >= existing.started_at:
                incidents[incident.fingerprint] = incident
                incidents.move_to_end(incident.fingerprint)
                while len(incidents) > MAX_INCIDENTS:
                    incidents.popitem(last=False)
        log.info(json.dumps({"event": "incident", **incident.model_dump()}))
        if incident.status == "firing":
            if is_new_fire:
                Thread(target=pipeline, args=(incident,), daemon=True).start()
        else:
            Thread(target=notify_dashboard, args=(incident,), daemon=True).start()
    return {"received": len(payload.alerts)}


@app.get("/incidents")
def list_incidents(status: Literal["firing", "resolved"] | None = None) -> list[Incident]:
    with incidents_lock:
        items = list(incidents.values())
    if status:
        items = [i for i in items if i.status == status]
    return list(reversed(items))