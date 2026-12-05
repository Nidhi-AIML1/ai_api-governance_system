import json
import hmac
import logging
import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from threading import Lock
from typing import List, Optional

import httpx
from fastapi import FastAPI, Depends, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text

import models
import schemas
from database import SessionLocal, engine, get_db
import analytics  # Phase 2 – analytics router
import graph      # Phase 3 – dependency graph router
import ml_routes  # Phase 4 – ML anomaly detection router
import dashboard_routes
import monitoring_routes
import monitoring
from traffic_generator import generate_demo_traffic

models.Base.metadata.create_all(bind=engine)
logger = logging.getLogger(__name__)

_auto_monitor_guard = Lock()
_auto_monitor_thread: Optional[threading.Thread] = None
_auto_monitor_stop: Optional[threading.Event] = None


def _auto_monitoring_enabled() -> bool:
    if os.environ.get("MONITORING_AUTOSCAN", "1") == "0":
        return False
    if os.environ.get("GOVERNANCE_TEST_MODE") == "1":
        return False
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    return True


def _auto_monitoring_interval_seconds() -> float:
    try:
        return max(5.0, float(os.environ.get("MONITORING_INTERVAL_SECONDS", "15")))
    except ValueError:
        return 15.0


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _auto_monitor_thread, _auto_monitor_stop
    stop_event: Optional[threading.Event] = None
    with _auto_monitor_guard:
        if _auto_monitoring_enabled() and (
            _auto_monitor_thread is None or not _auto_monitor_thread.is_alive()
        ):
            stop_event = threading.Event()
            _auto_monitor_stop = stop_event
            interval = _auto_monitoring_interval_seconds()

            def _monitor_loop() -> None:
                # Run first check shortly after startup, then every interval seconds
                if stop_event.wait(2.0):
                    return
                while not stop_event.is_set():
                    try:
                        db = SessionLocal()
                        try:
                            monitoring.run_monitoring_cycle_if_idle(db)
                        finally:
                            db.close()
                    except Exception:
                        logger.exception("Automatic monitoring cycle failed")
                    if stop_event.wait(interval):
                        break

            _auto_monitor_thread = threading.Thread(
                target=_monitor_loop,
                daemon=True,
                name="auto-endpoint-monitoring",
            )
            _auto_monitor_thread.start()

    try:
        yield
    finally:
        with _auto_monitor_guard:
            if _auto_monitor_stop is not None:
                _auto_monitor_stop.set()
            if _auto_monitor_thread is not None and _auto_monitor_thread.is_alive():
                _auto_monitor_thread.join(timeout=2.0)
            _auto_monitor_thread = None
            _auto_monitor_stop = None


app = FastAPI(
    title="AI-Powered API & Microservice Governance Engine",
    lifespan=lifespan,
)


def _cors_allowed_origins() -> List[str]:
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "").strip()
    if raw:
        origins = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
        if origins:
            return origins
    frontend_url = os.environ.get("FRONTEND_URL", "").strip().rstrip("/")
    defaults = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ]
    if frontend_url and frontend_url not in defaults:
        defaults.insert(0, frontend_url)
    return defaults


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_allowed_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

INGEST_TOKEN_ENV = "API_LOG_INGEST_TOKEN"
LOG_INGEST_MAX_BYTES = 16 * 1024
LOG_INGEST_RATE_LIMIT = 60
LOG_INGEST_RATE_WINDOW_SECONDS = 60
_ingest_rate_lock = Lock()
_ingest_requests: dict[str, deque[float]] = defaultdict(deque)


def ensure_log_metadata_column():
    """Add request metadata to existing SQLite databases without replacing data."""
    with engine.begin() as connection:
        if "api_logs" not in inspect(connection).get_table_names():
            return
        columns = {column["name"] for column in inspect(connection).get_columns("api_logs")}
        if "request_metadata" not in columns:
            connection.execute(text("ALTER TABLE api_logs ADD COLUMN request_metadata TEXT"))


ensure_log_metadata_column()


def ensure_log_telemetry_columns():
    """Add trace and provenance fields without replacing existing API logs."""
    with engine.begin() as connection:
        if "api_logs" not in inspect(connection).get_table_names():
            return
        columns = {column["name"] for column in inspect(connection).get_columns("api_logs")}
        if "trace_id" not in columns:
            connection.execute(text("ALTER TABLE api_logs ADD COLUMN trace_id VARCHAR(128)"))
        if "source" not in columns:
            connection.execute(
                text("ALTER TABLE api_logs ADD COLUMN source VARCHAR(32) NOT NULL DEFAULT 'legacy'")
            )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_api_logs_trace_id ON api_logs (trace_id)")
        )
        connection.execute(
            text(
                "UPDATE api_logs SET source = 'simulated' "
                "WHERE source = 'legacy' AND request_metadata LIKE '%\"source\": \"traffic_generator\"%'"
            )
        )
        connection.execute(
            text(
                "UPDATE api_logs SET source = 'runtime' "
                "WHERE source = 'legacy' AND request_metadata LIKE '%\"source\": \"request_middleware\"%'"
            )
        )


ensure_log_telemetry_columns()


def ensure_monitoring_log_columns():
    """Add nullable monitoring references without changing existing log rows."""
    with engine.begin() as connection:
        if "api_logs" not in inspect(connection).get_table_names():
            return
        columns = {column["name"] for column in inspect(connection).get_columns("api_logs")}
        if "monitoring_cycle_id" not in columns:
            connection.execute(
                text("ALTER TABLE api_logs ADD COLUMN monitoring_cycle_id VARCHAR(36)")
            )
        if "monitored_endpoint_id" not in columns:
            connection.execute(
                text("ALTER TABLE api_logs ADD COLUMN monitored_endpoint_id INTEGER")
            )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_api_logs_monitoring_cycle_id "
                "ON api_logs (monitoring_cycle_id)"
            )
        )
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_api_logs_monitoring_cycle_endpoint "
                "ON api_logs (monitoring_cycle_id, monitored_endpoint_id)"
            )
        )


ensure_monitoring_log_columns()


def ensure_recommendations_columns():
    """Add anomaly_occurrence_id to recommendations table (added in a later phase).
    Safe migration: adds column if missing, never drops or modifies existing data."""
    with engine.begin() as connection:
        if "recommendations" not in inspect(connection).get_table_names():
            return
        columns = {column["name"] for column in inspect(connection).get_columns("recommendations")}
        if "anomaly_occurrence_id" not in columns:
            connection.execute(
                text("ALTER TABLE recommendations ADD COLUMN anomaly_occurrence_id INTEGER")
            )
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_recommendations_anomaly_occurrence_id "
                    "ON recommendations (anomaly_occurrence_id)"
                )
            )


ensure_recommendations_columns()


def _is_ignored_request(path: str, method: str) -> bool:
    if method == "OPTIONS" or path in {
        "/", "/docs", "/openapi.json", "/redoc", "/favicon.ico",
        "/health", "/logs", "/demo/traffic",
    }:
        return True
    if path.startswith("/demo/"):
        return True
    if path == "/services" and method == "GET":
        return True
    internal_prefixes = (
        "/analytics", "/graph", "/ml", "/ai", "/governance", "/dashboard", "/health",
        "/monitoring",
    )
    if re.fullmatch(r"/services/\d+/monitored-endpoints(?:/.*)?", path):
        return True
    return any(path == prefix or path.startswith(prefix + "/") for prefix in internal_prefixes)


def _trace_id_from_request(request: Request) -> Optional[str]:
    traceparent = request.headers.get("traceparent", "")
    match = re.fullmatch(
        r"[0-9a-fA-F]{2}-([0-9a-fA-F]{32})-[0-9a-fA-F]{16}-[0-9a-fA-F]{2}",
        traceparent,
    )
    trace_id = match.group(1).lower() if match else request.headers.get("x-trace-id", "").strip()
    if trace_id and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", trace_id):
        return trace_id
    return None


def _check_log_ingest_rate_limit(client_key: str) -> None:
    now = time.monotonic()
    cutoff = now - LOG_INGEST_RATE_WINDOW_SECONDS
    with _ingest_rate_lock:
        stale_keys = []
        for key, requests in _ingest_requests.items():
            while requests and requests[0] <= cutoff:
                requests.popleft()
            if not requests:
                stale_keys.append(key)
        for key in stale_keys:
            del _ingest_requests[key]

        requests = _ingest_requests[client_key]
        if len(requests) >= LOG_INGEST_RATE_LIMIT:
            raise HTTPException(status_code=429, detail="Log ingestion rate limit exceeded")
        requests.append(now)


def require_log_ingest_auth(
    request: Request,
    authorization: Optional[str] = Header(None),
) -> None:
    expected_token = os.environ.get(INGEST_TOKEN_ENV, "").strip()
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail=f"Log ingestion is disabled until {INGEST_TOKEN_ENV} is configured",
        )
    scheme, separator, supplied_token = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not hmac.compare_digest(supplied_token, expected_token)
    ):
        raise HTTPException(status_code=401, detail="Valid bearer token required")

    client_key = request.client.host if request.client else "unknown"
    _check_log_ingest_rate_limit(client_key)


def _persist_request_telemetry(
    request: Request,
    endpoint: str,
    status_code: int,
    response_time_ms: float,
    request_id: str,
):
    service_name = request.headers.get("x-monitored-service", "").strip()[:80]
    db = SessionLocal()
    try:
        service = db.query(models.Service).filter_by(name=service_name).first() if service_name else None
        if service is None:
            service = db.query(models.Service).filter_by(name="governance-api").first()
        if service is None:
            service = models.Service(
                name="governance-api",
                owner="platform",
                description="Incoming API requests monitored by the governance engine",
            )
            db.add(service)
            db.flush()

        client = request.client
        metadata = {
            "request_id": request_id,
            "client_ip": client.host if client else None,
            "user_agent": request.headers.get("user-agent", "")[:256],
            "source": "request_middleware",
        }
        db.add(models.ApiLog(
            service_id=service.id,
            endpoint=endpoint,
            method=request.method,
            status_code=status_code,
            response_time_ms=round(response_time_ms, 2),
            trace_id=_trace_id_from_request(request),
            source="runtime",
            request_metadata=json.dumps(metadata),
        ))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Could not persist API request telemetry for %s %s", request.method, endpoint)
    finally:
        db.close()


@app.middleware("http")
async def record_api_request(request: Request, call_next):
    if request.url.path == "/logs" and request.method == "POST":
        content_length = request.headers.get("content-length")
        if content_length is None:
            return Response(status_code=411, content="Content-Length header required")
        try:
            if int(content_length) > LOG_INGEST_MAX_BYTES:
                return Response(status_code=413, content="Log payload is too large")
        except ValueError:
            return Response(status_code=400, content="Invalid Content-Length header")

    started_at = time.perf_counter()
    request_id = request.headers.get("x-request-id", str(uuid.uuid4()))[:128]
    path = request.url.path
    try:
        response = await call_next(request)
    except Exception:
        if not _is_ignored_request(path, request.method):
            route = request.scope.get("route")
            endpoint = getattr(route, "path", path)
            _persist_request_telemetry(
                request,
                endpoint,
                status_code=500,
                response_time_ms=(time.perf_counter() - started_at) * 1000,
                request_id=request_id,
            )
        raise

    response.headers["X-Request-ID"] = request_id
    if not _is_ignored_request(path, request.method):
        route = request.scope.get("route")
        endpoint = getattr(route, "path", path)
        _persist_request_telemetry(
            request,
            endpoint,
            status_code=response.status_code,
            response_time_ms=(time.perf_counter() - started_at) * 1000,
            request_id=request_id,
        )
    return response

# Phase 2 – analytics endpoints
app.include_router(analytics.router)

# Phase 3 – dependency graph endpoints
app.include_router(graph.router)

# Phase 4 – ML anomaly detection endpoints
app.include_router(ml_routes.router)
app.include_router(dashboard_routes.router)
app.include_router(monitoring_routes.router)


@app.get("/")
def home():
    return {"message": "Governance Engine is running"}


# ---------- Services ----------
@app.post("/services", response_model=schemas.ServiceOut)
def create_service(data: schemas.ServiceCreate, db: Session = Depends(get_db)):
    if db.query(models.Service).filter_by(name=data.name).first():
        raise HTTPException(status_code=400, detail="Service already exists")
    service = models.Service(**data.model_dump())
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


@app.get("/services", response_model=List[schemas.ServiceOut])
def list_services(db: Session = Depends(get_db)):
    return db.query(models.Service).all()


# ---------- Logs ----------
@app.post("/logs", response_model=schemas.LogOut, dependencies=[Depends(require_log_ingest_auth)])
def create_log(data: schemas.LogCreate, db: Session = Depends(get_db)):
    if not db.get(models.Service, data.service_id):
        raise HTTPException(status_code=404, detail="Service not found")
    if data.caller_service_id is not None and not db.get(models.Service, data.caller_service_id):
        raise HTTPException(status_code=404, detail="Caller service not found")
    log_data = data.model_dump(exclude_none=True)
    log = models.ApiLog(**log_data, source="ingested")
    log.request_metadata = json.dumps({"source": "api_ingest", "kind": "ingested"})
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


_VALID_LOG_SOURCES = {"runtime", "ingested", "simulated", "legacy", "monitoring"}


@app.get("/logs", response_model=List[schemas.LogOut])
def list_logs(
    service_id: Optional[int] = None,
    source: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    if source is not None and source not in _VALID_LOG_SOURCES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid source '{source}'. Allowed values: {sorted(_VALID_LOG_SOURCES)}",
        )
    q = db.query(models.ApiLog)
    if service_id:
        q = q.filter(models.ApiLog.service_id == service_id)
    if source is not None:
        q = q.filter(models.ApiLog.source == source)
    return q.order_by(models.ApiLog.timestamp.desc()).limit(limit).all()


@app.get("/logs/{log_id}", response_model=schemas.LogOut)
def get_log(log_id: int, db: Session = Depends(get_db)):
    log = db.get(models.ApiLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="Log entry not found")
    return log


@app.post("/demo/traffic")
def create_demo_traffic(
    count: int = Query(20, ge=4, le=200, description="Number of safe simulated API calls"),
    service_name: Optional[str] = Query(None, description="Existing service to associate with the calls"),
    db: Session = Depends(get_db),
):
    """Persist safe simulated successes and failures; no sample operation is executed."""
    try:
        return generate_demo_traffic(db, count=count, service_name=service_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/demo/payment/{action}")
async def toggle_demo_payment(action: str):
    """Proxy Demo Controls (/fail and /recover) to payment-service inside the host/container."""
    if action not in {"fail", "recover"}:
        raise HTTPException(status_code=404, detail="Action must be 'fail' or 'recover'")
    payment_port = os.environ.get("PAYMENT_SERVICE_PORT", "8002").strip() or "8002"
    payment_base_url = os.environ.get(
        "PAYMENT_SERVICE_URL", f"http://127.0.0.1:{payment_port}"
    ).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            resp = await client.post(f"{payment_base_url}/{action}")
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"payment-service /{action} returned HTTP {resp.status_code}",
            )
        return resp.json()
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not reach payment-service /{action}: {exc}",
        ) from exc

import ai_routes
app.include_router(ai_routes.router)

import governance_routes
app.include_router(governance_routes.router)