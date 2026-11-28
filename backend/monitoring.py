"""Safe, configured HTTP endpoint checks persisted as API log events."""

import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from models import ApiLog, MonitoredEndpoint, MonitoringCycle

MAX_WORKERS = 8
DEFAULT_WORKERS = 4
_monitoring_cycle_lock = threading.RLock()


def utc_isoformat(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def _worker_count() -> int:
    value = int(os.environ.get("MONITORING_MAX_WORKERS", DEFAULT_WORKERS))
    if not 1 <= value <= MAX_WORKERS:
        raise ValueError(f"MONITORING_MAX_WORKERS must be between 1 and {MAX_WORKERS}")
    return value


def _probe(endpoint: dict[str, Any], cycle_id: str) -> dict[str, Any]:
    headers = {}
    token_env_var = endpoint["token_env_var"]
    if token_env_var:
        token = os.environ.get(token_env_var)
        if not token:
            return {
                "status_code": 599,
                "response_time_ms": 0.0,
                "outcome": "configuration_error",
                "error_detail": f"Configured token environment variable {token_env_var} is not set",
                "checked_at": datetime.now(timezone.utc),
            }
        headers["Authorization"] = f"Bearer {token}"

    started = time.perf_counter()
    try:
        response = httpx.request(
            endpoint["method"],
            endpoint["url"],
            headers=headers,
            timeout=endpoint["timeout_seconds"],
            follow_redirects=False,
            trust_env=False,
        )
        response_time_ms = round((time.perf_counter() - started) * 1000, 2)
        status_code = response.status_code
        if 200 <= status_code < 300:
            outcome = "healthy"
        elif 400 <= status_code < 500:
            outcome = "http_4xx"
        elif 500 <= status_code < 600:
            outcome = "http_5xx"
        else:
            outcome = "http_failure"
        return {
            "status_code": status_code,
            "response_time_ms": response_time_ms,
            "outcome": outcome,
            "error_detail": None if outcome == "healthy" else f"HTTP {status_code}",
            "checked_at": datetime.now(timezone.utc),
        }
    except httpx.TimeoutException as exc:
        return {
            "status_code": 598,
            "response_time_ms": round((time.perf_counter() - started) * 1000, 2),
            "outcome": "timeout",
            "error_detail": str(exc)[:500] or "Endpoint request timed out",
            "checked_at": datetime.now(timezone.utc),
        }
    except httpx.RequestError as exc:
        return {
            "status_code": 599,
            "response_time_ms": round((time.perf_counter() - started) * 1000, 2),
            "outcome": "connection_error",
            "error_detail": str(exc)[:500] or "Endpoint connection failed",
            "checked_at": datetime.now(timezone.utc),
        }


def run_monitoring_cycle_if_idle(db: Session) -> dict[str, Any] | None:
    """Run a monitoring cycle only if no other cycle is currently in progress."""
    if not _monitoring_cycle_lock.acquire(blocking=False):
        return None
    try:
        return run_monitoring_cycle(db)
    finally:
        _monitoring_cycle_lock.release()


def run_monitoring_cycle(db: Session) -> dict[str, Any]:
    """Check each enabled endpoint once and persist one event per cycle/endpoint."""
    with _monitoring_cycle_lock:
        return _run_monitoring_cycle_locked(db)


def _run_monitoring_cycle_locked(db: Session) -> dict[str, Any]:
    endpoints = (
        db.query(MonitoredEndpoint)
        .filter(MonitoredEndpoint.enabled == 1)
        .order_by(MonitoredEndpoint.id)
        .all()
    )
    cycle = MonitoringCycle(
        id=str(uuid.uuid4()),
        started_at=datetime.now(timezone.utc),
        configured_count=len(endpoints),
        status="running",
    )
    db.add(cycle)
    db.commit()

    endpoint_data = [
        {
            "id": endpoint.id,
            "service_id": endpoint.service_id,
            "name": endpoint.name,
            "url": endpoint.url,
            "method": endpoint.method,
            "timeout_seconds": endpoint.timeout_seconds,
            "token_env_var": endpoint.token_env_var,
        }
        for endpoint in endpoints
    ]
    results = {}
    worker_failed = False
    if endpoint_data:
        with ThreadPoolExecutor(max_workers=min(_worker_count(), len(endpoint_data))) as pool:
            futures = {
                pool.submit(_probe, endpoint, cycle.id): endpoint
                for endpoint in endpoint_data
            }
            for future in as_completed(futures):
                endpoint = futures[future]
                try:
                    results[endpoint["id"]] = future.result()
                except Exception as exc:
                    worker_failed = True
                    error_detail = f"{type(exc).__name__}: {exc}"[:500]
                    results[endpoint["id"]] = {
                        "status_code": 599,
                        "response_time_ms": 0.0,
                        "outcome": "worker_error",
                        "error_detail": error_detail or type(exc).__name__,
                        "checked_at": datetime.now(timezone.utc),
                    }

    for endpoint in endpoint_data:
        result = results[endpoint["id"]]
        path = urlsplit(endpoint["url"]).path or "/"
        metadata = {
            "source": "endpoint_monitor",
            "kind": "monitoring",
            "cycle_id": cycle.id,
            "monitored_endpoint_id": endpoint["id"],
            "endpoint_name": endpoint["name"],
            "outcome": result["outcome"],
            "error_detail": result["error_detail"],
        }
        db.add(ApiLog(
            service_id=endpoint["service_id"],
            endpoint=path,
            method=endpoint["method"],
            status_code=result["status_code"],
            response_time_ms=result["response_time_ms"],
            timestamp=result.get("checked_at") or datetime.now(timezone.utc),
            source="monitoring",
            request_metadata=json.dumps(metadata),
            monitoring_cycle_id=cycle.id,
            monitored_endpoint_id=endpoint["id"],
        ))

    cycle.completed_at = datetime.now(timezone.utc)
    if worker_failed:
        cycle.status = "incomplete"
    else:
        cycle.status = "completed" if endpoint_data else "no_endpoints"
    db.commit()
    return monitoring_cycle_summary(db, cycle)


def monitoring_cycle_summary(db: Session, cycle: MonitoringCycle) -> dict[str, Any]:
    logs = (
        db.query(ApiLog)
        .filter(ApiLog.monitoring_cycle_id == cycle.id)
        .order_by(ApiLog.response_time_ms.desc())
        .all()
    )
    details = []
    outcomes = []
    for row in logs:
        metadata = json.loads(row.request_metadata or "{}")
        outcome = metadata.get("outcome", "unknown")
        outcomes.append(outcome)
        details.append({
            "service_id": row.service_id,
            "endpoint_id": row.monitored_endpoint_id,
            "endpoint": row.endpoint,
            "method": row.method,
            "status_code": row.status_code,
            "response_time_ms": row.response_time_ms,
            "timestamp": utc_isoformat(row.timestamp) if row.timestamp else None,
            "outcome": outcome,
            "error_detail": metadata.get("error_detail"),
        })

    total = len(logs)
    healthy = outcomes.count("healthy")
    completed_at = cycle.completed_at
    return {
        "cycle_id": cycle.id,
        "status": cycle.status,
        "started_at": utc_isoformat(cycle.started_at),
        "completed_at": utc_isoformat(completed_at) if completed_at else None,
        "last_cycle_timestamp": utc_isoformat(completed_at or cycle.started_at),
        "configured_endpoints": cycle.configured_count,
        "apis_checked": total,
        "healthy_apis": healthy,
        "failed_apis": total - healthy,
        "timeout_apis": outcomes.count("timeout"),
        "http_4xx_errors": outcomes.count("http_4xx"),
        "http_5xx_errors": outcomes.count("http_5xx"),
        "connection_errors": outcomes.count("connection_error"),
        "configuration_errors": outcomes.count("configuration_error"),
        "average_response_time_ms": (
            round(sum(row.response_time_ms for row in logs) / total, 2) if total else 0.0
        ),
        "slowest_endpoints": details[:5],
        "endpoint_results": details,
        "configuration_message": (
            "No monitored endpoints are configured. Add an endpoint to a registered service."
            if cycle.configured_count == 0 else None
        ),
    }


def latest_monitoring_cycle(db: Session) -> dict[str, Any]:
    cycle = (
        db.query(MonitoringCycle)
        .order_by(MonitoringCycle.started_at.desc())
        .first()
    )
    return monitoring_cycle_summary(db, cycle) if cycle else {
        "cycle_id": None,
        "status": "not_run",
        "started_at": None,
        "completed_at": None,
        "last_cycle_timestamp": None,
        "configured_endpoints": 0,
        "apis_checked": 0,
        "healthy_apis": 0,
        "failed_apis": 0,
        "timeout_apis": 0,
        "http_4xx_errors": 0,
        "http_5xx_errors": 0,
        "connection_errors": 0,
        "configuration_errors": 0,
        "average_response_time_ms": 0.0,
        "slowest_endpoints": [],
        "endpoint_results": [],
        "configuration_message": "No monitoring cycle has run. Configure endpoints, then refresh.",
    }
