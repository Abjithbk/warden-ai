import os
import logging
from fastapi import FastAPI
from pydantic import BaseModel
from graph import build_graph
from rag.retriever import store_incident

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("warden.agent")

api = FastAPI(title="Warden Agent")



# Build once at startup — not on every request
_graph = build_graph()


class DiagnoseRequest(BaseModel):
    name: str
    namespace: str = "warden-demo"
    severity: str = "critical"
    description: str = ""
    pod: str = ""
    fingerprint: str = ""





@api.get("/healthz")
def healthz():
    return {"status": "ok"}


@api.post("/diagnose")
def diagnose(req: DiagnoseRequest):
    log.info(
        "diagnose request: fingerprint=%s name=%s namespace=%s",
        req.fingerprint, req.name, req.namespace,
    )

    alert = {
        "name": req.name,
        "namespace": req.namespace,
        "severity": req.severity,
        "description": req.description,
        "pod": req.pod,
    }

    result = _graph.invoke({
        "alert": alert,
        "k8s_context": "",
        "runbook_context": "",
        "incident_history": "",
        "diagnosis": {},
        "execution_result": {},
    })

    diagnosis = result.get("diagnosis", {})

    return {"fingerprint": req.fingerprint, "diagnosis": diagnosis}
