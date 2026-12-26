import logging
import os
import time
from enum import Enum

import httpx
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel

from k8s_client import apps_v1

logger = logging.getLogger(__name__)

DEFAULT_PROMETHEUS_URL = "http://prometheus-operated.monitoring.svc:9090"

# Services with a Warden SLI. Traffic query proves the service is actually receiving
# requests: error ratio is errors/total, so zero traffic gives NaN and no alert fires.
TRAFFIC_QUERIES = {
    "frontend": 'sum(rate(frontend_http_requests_total{path!="/_healthz"}[1m]))',
    "checkoutservice": (
        'sum(rate(checkoutservice_grpc_requests_total'
        '{method!="/grpc.health.v1.Health/Check"}[1m]))'
    ),
}


class Health(str, Enum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class Verdict(str, Enum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    UNKNOWN = "unknown"


class VerificationResult(BaseModel):
    verdict: Verdict
    message: str
    polls: int
    elapsed_seconds: float


class PrometheusError(Exception):
    pass


def _query(promql: str) -> list[dict]:
    url = os.getenv("PROMETHEUS_URL", DEFAULT_PROMETHEUS_URL)
    try:
        response = httpx.get(
            f"{url}/api/v1/query", params={"query": promql}, timeout=5.0
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as e:
        raise PrometheusError(str(e)) from e

    if body.get("status") != "success":
        raise PrometheusError(f"query failed: {body.get('error', 'unknown error')}")
    return body["data"]["result"]


def _alert_query(service: str) -> str:
    """Active Warden alerts for a service.

    Burn-rate alerts carry service="<name>". Kubernetes alerts (crash loop, not ready, deployment
    unavailable) come from kube-state-metrics, so their `service` label is the metrics target and
    only `deployment` or `pod` name the app. Match all three, or those alerts would be missed.
    """
    selectors = (
        f'service="{service}"',
        f'deployment="{service}"',
        f'pod=~"{service}-[a-z0-9]+-[a-z0-9]+"',
    )
    return " or ".join(f'ALERTS{{alertname=~"Warden.*",{sel}}}' for sel in selectors)


def check_health(service: str) -> tuple[Health, str]:
    traffic_query = TRAFFIC_QUERIES.get(service)
    if traffic_query is None:
        return Health.UNKNOWN, f"no SLI defined for service '{service}'"

    try:
        alerts = _query(_alert_query(service))
        traffic = _query(traffic_query)
    except PrometheusError as e:
        return Health.UNKNOWN, f"prometheus unreachable: {e}"

    if alerts:
        names = sorted({a["metric"].get("alertname", "?") for a in alerts})
        return Health.UNHEALTHY, f"alerts active: {', '.join(names)}"

    rate = float(traffic[0]["value"][1]) if traffic else 0.0
    if not rate > 0:  # also catches NaN
        return Health.UNKNOWN, "no traffic, cannot judge health"

    return Health.HEALTHY, f"no alerts, traffic {rate:.2f} req/s"


def wait_for_rollout(
    namespace: str,
    name: str,
    timeout: float = 180.0,
    interval: float = 5.0,
    sleep=time.sleep,
    clock=time.monotonic,
) -> tuple[Health, str]:
    deadline = clock() + timeout
    while True:
        try:
            dep = apps_v1().read_namespaced_deployment(name=name, namespace=namespace)
        except ApiException as e:
            return Health.UNKNOWN, f"API error {e.status}: {e.reason}"

        status = dep.status
        desired = dep.spec.replicas or 0
        observed = status.observed_generation or 0
        updated = status.updated_replicas or 0
        total = status.replicas or 0
        available = status.available_replicas or 0
        progress = (
            f"generation {observed}/{dep.metadata.generation}, "
            f"updated {updated}/{desired}, total {total}/{desired}, "
            f"available {available}/{desired}"
        )

        # total == desired means old replicas are gone, not just new ones available
        if (
            observed >= dep.metadata.generation
            and updated == desired
            and total == desired
            and available == desired
        ):
            return Health.HEALTHY, f"rollout complete: {progress}"

        if clock() >= deadline:
            return Health.UNHEALTHY, f"rollout not complete after {timeout:.0f}s: {progress}"
        sleep(interval)


def verify(
    service: str,
    window_seconds: float = 600.0,
    interval: float = 30.0,
    required_healthy: int = 3,
    sleep=time.sleep,
    clock=time.monotonic,
) -> VerificationResult:
    start = clock()
    consecutive = 0
    polls = 0

    while True:
        health, message = check_health(service)
        polls += 1
        logger.info("poll %d: %s (%s)", polls, health.value, message)

        consecutive = consecutive + 1 if health == Health.HEALTHY else 0
        elapsed = clock() - start

        if consecutive >= required_healthy:
            return VerificationResult(
                verdict=Verdict.RESOLVED,
                message=f"{consecutive} consecutive healthy polls: {message}",
                polls=polls,
                elapsed_seconds=elapsed,
            )
        if elapsed >= window_seconds:
            break
        sleep(interval)

    # Only a confirmed unhealthy last poll justifies rollback. Anything else is
    # missing evidence, so escalate to a human instead of undoing a possibly good fix.
    if health == Health.UNHEALTHY:
        verdict = Verdict.UNRESOLVED
        text = f"still unhealthy after {window_seconds:.0f}s: {message}"
    else:
        verdict = Verdict.UNKNOWN
        text = f"not enough evidence after {window_seconds:.0f}s: {message}"

    return VerificationResult(
        verdict=verdict, message=text, polls=polls, elapsed_seconds=elapsed
    )


def verify_deployment(
    namespace: str,
    name: str,
    window_seconds: float = 600.0,
    interval: float = 30.0,
    required_healthy: int = 3,
) -> VerificationResult:
    health, message = wait_for_rollout(namespace, name)
    if health == Health.UNHEALTHY:
        return VerificationResult(
            verdict=Verdict.UNRESOLVED, message=message, polls=0, elapsed_seconds=0.0
        )
    if health == Health.UNKNOWN:
        return VerificationResult(
            verdict=Verdict.UNKNOWN, message=message, polls=0, elapsed_seconds=0.0
        )

    return verify(
        service=name,
        window_seconds=window_seconds,
        interval=interval,
        required_healthy=required_healthy,
    )