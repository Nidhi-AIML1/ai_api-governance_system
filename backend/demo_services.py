"""
Three lightweight demo microservices for live Governance Engine demonstration:
- order-service     (port 8001): Calls inventory-service and payment-service with X-Trace-ID
- payment-service   (port 8002): Supports /fail and /recover toggles
- inventory-service (port 8003): Reserves inventory items

Run all three with a single command:
    .\\venv\\Scripts\\python.exe demo_services.py
"""

import asyncio
import os
import time
import uuid
from typing import Optional

import httpx
import uvicorn
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

DEMO_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]

ORDER_PORT = int(os.environ.get("ORDER_SERVICE_PORT", "8001"))
PAYMENT_PORT = int(os.environ.get("PAYMENT_SERVICE_PORT", "8002"))
INVENTORY_PORT = int(os.environ.get("INVENTORY_SERVICE_PORT", "8003"))

PAYMENT_BASE_URL = os.environ.get("PAYMENT_SERVICE_URL", f"http://127.0.0.1:{PAYMENT_PORT}")
INVENTORY_BASE_URL = os.environ.get("INVENTORY_SERVICE_URL", f"http://127.0.0.1:{INVENTORY_PORT}")
_default_engine_port = os.environ.get("PORT", "8000").strip() or "8000"
GOVERNANCE_URL = os.environ.get(
    "GOVERNANCE_ENGINE_URL", f"http://127.0.0.1:{_default_engine_port}"
).rstrip("/")

_service_id_cache: dict[str, int] = {}


async def _resolve_service_id(client: httpx.AsyncClient, service_name: Optional[str]) -> Optional[int]:
    if not service_name:
        return None
    if service_name in _service_id_cache:
        return _service_id_cache[service_name]
    resp = await client.get(f"{GOVERNANCE_URL}/services")
    if resp.status_code != 200:
        return None
    for item in resp.json():
        name = item.get("name")
        sid = item.get("id")
        if name and sid is not None:
            _service_id_cache[name] = int(sid)
    return _service_id_cache.get(service_name)


async def _emit_telemetry(
    service_name: str,
    endpoint: str,
    method: str,
    status_code: int,
    response_time_ms: float,
    trace_id: str,
    caller_service_name: Optional[str] = None,
) -> None:
    """Best-effort async telemetry to Governance Engine; never breaks demo services if engine is down."""
    token = os.environ.get("API_LOG_INGEST_TOKEN", "").strip()
    if not token:
        print(f"[TELEMETRY SKIP] API_LOG_INGEST_TOKEN missing for {service_name} {endpoint}", flush=True)
        return
    try:
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            service_id = await _resolve_service_id(client, service_name)
            if service_id is None:
                print(f"[TELEMETRY WARN] Service not registered: {service_name}", flush=True)
                return
            caller_id = (
                await _resolve_service_id(client, caller_service_name)
                if caller_service_name
                else None
            )
            payload = {
                "service_id": service_id,
                "caller_service_id": caller_id,
                "endpoint": endpoint,
                "method": method,
                "status_code": status_code,
                "response_time_ms": round(max(response_time_ms, 0.1), 2),
                "trace_id": trace_id,
            }
            resp = await client.post(
                f"{GOVERNANCE_URL}/logs",
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code >= 300:
                print(
                    f"[TELEMETRY ERROR] POST /logs failed ({resp.status_code}): {resp.text}",
                    flush=True,
                )
    except Exception as exc:
        # Engine band ho tab bhi demo services chalti rahein
        print(f"[TELEMETRY ERROR] {service_name} {endpoint}: {exc}", flush=True)
        return


def _schedule_telemetry(
    service_name: str,
    endpoint: str,
    method: str,
    status_code: int,
    response_time_ms: float,
    trace_id: str,
    caller_service_name: Optional[str] = None,
) -> None:
    asyncio.create_task(
        _emit_telemetry(
            service_name=service_name,
            endpoint=endpoint,
            method=method,
            status_code=status_code,
            response_time_ms=response_time_ms,
            trace_id=trace_id,
            caller_service_name=caller_service_name,
        )
    )


class OrderRequest(BaseModel):
    item_id: str = "sku-laptop-01"
    quantity: int = 1
    amount: float = 499.0


class ReserveRequest(BaseModel):
    item_id: str = "sku-laptop-01"
    quantity: int = 1


class PayRequest(BaseModel):
    order_id: str = "ord-demo"
    amount: float = 499.0


def _attach_demo_cors(target_app: FastAPI) -> None:
    target_app.add_middleware(
        CORSMiddleware,
        allow_origins=DEMO_ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# ---------------------------------------------------------------------------
# 1. Inventory Service (8003)
# ---------------------------------------------------------------------------
inventory_app = FastAPI(title="Inventory Service", version="1.0.0")
_attach_demo_cors(inventory_app)


@inventory_app.get("/health")
def inventory_health():
    return {"service": "inventory-service", "status": "healthy"}


@inventory_app.post("/reserve")
async def reserve_inventory(
    payload: Optional[ReserveRequest] = Body(default=None),
    x_trace_id: Optional[str] = Header(default=None),
    x_caller_service: Optional[str] = Header(default=None),
):
    started = time.perf_counter()
    req = payload or ReserveRequest()
    trace_id = x_trace_id or str(uuid.uuid4())
    await asyncio.sleep(0.02)
    elapsed_ms = (time.perf_counter() - started) * 1000
    _schedule_telemetry(
        service_name="inventory-service",
        endpoint="/reserve",
        method="POST",
        status_code=200,
        response_time_ms=elapsed_ms,
        trace_id=trace_id,
        caller_service_name=x_caller_service,
    )
    return {
        "service": "inventory-service",
        "status": "reserved",
        "item_id": req.item_id,
        "quantity": req.quantity,
        "caller": x_caller_service,
        "trace_id": trace_id,
    }


# ---------------------------------------------------------------------------
# 2. Payment Service (8002)
# ---------------------------------------------------------------------------
payment_app = FastAPI(title="Payment Service", version="1.0.0")
_attach_demo_cors(payment_app)
_payment_state = {"failed": False, "reason": None}


@payment_app.get("/health")
def payment_health():
    if _payment_state["failed"]:
        raise HTTPException(
            status_code=503,
            detail={
                "service": "payment-service",
                "status": "unhealthy",
                "reason": _payment_state["reason"] or "Simulated payment outage",
            },
        )
    return {"service": "payment-service", "status": "healthy"}


@payment_app.post("/fail")
def trigger_payment_failure(reason: str = "Simulated payment gateway outage"):
    _payment_state["failed"] = True
    _payment_state["reason"] = reason
    return {"service": "payment-service", "status": "failed", "reason": reason}


@payment_app.post("/recover")
def recover_payment_service():
    _payment_state["failed"] = False
    _payment_state["reason"] = None
    return {"service": "payment-service", "status": "healthy"}


@payment_app.get("/status")
def payment_status():
    return {
        "service": "payment-service",
        "failed": _payment_state["failed"],
        "status": "unhealthy" if _payment_state["failed"] else "healthy",
        "reason": _payment_state["reason"],
    }


@payment_app.post("/pay")
async def process_payment(
    payload: Optional[PayRequest] = Body(default=None),
    x_trace_id: Optional[str] = Header(default=None),
    x_caller_service: Optional[str] = Header(default=None),
):
    started = time.perf_counter()
    req = payload or PayRequest()
    trace_id = x_trace_id or str(uuid.uuid4())
    await asyncio.sleep(0.03)
    elapsed_ms = (time.perf_counter() - started) * 1000
    if _payment_state["failed"]:
        _schedule_telemetry(
            service_name="payment-service",
            endpoint="/pay",
            method="POST",
            status_code=500,
            response_time_ms=elapsed_ms,
            trace_id=trace_id,
            caller_service_name=x_caller_service,
        )
        raise HTTPException(
            status_code=500,
            detail={
                "service": "payment-service",
                "status": "failed",
                "error": _payment_state["reason"] or "Simulated payment gateway outage",
                "caller": x_caller_service,
                "trace_id": trace_id,
            },
        )
    _schedule_telemetry(
        service_name="payment-service",
        endpoint="/pay",
        method="POST",
        status_code=200,
        response_time_ms=elapsed_ms,
        trace_id=trace_id,
        caller_service_name=x_caller_service,
    )
    return {
        "service": "payment-service",
        "status": "paid",
        "order_id": req.order_id,
        "amount": req.amount,
        "caller": x_caller_service,
        "trace_id": trace_id,
    }


# ---------------------------------------------------------------------------
# 3. Order Service (8001)
# ---------------------------------------------------------------------------
order_app = FastAPI(title="Order Service", version="1.0.0")
_attach_demo_cors(order_app)


@order_app.get("/health")
def order_health():
    return {"service": "order-service", "status": "healthy"}


@order_app.post("/order")
async def create_order(
    payload: Optional[OrderRequest] = Body(default=None),
    x_trace_id: Optional[str] = Header(default=None),
):
    req = payload or OrderRequest()
    trace_id = x_trace_id or f"trace-{uuid.uuid4().hex[:12]}"
    order_id = f"ord-{uuid.uuid4().hex[:8]}"
    started = time.perf_counter()

    headers = {
        "X-Trace-ID": trace_id,
        "X-Caller-Service": "order-service",
    }

    async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
        inv_resp = await client.post(
            f"{INVENTORY_BASE_URL}/reserve",
            json={"item_id": req.item_id, "quantity": req.quantity},
            headers=headers,
        )
        if inv_resp.status_code >= 400:
            elapsed_ms = (time.perf_counter() - started) * 1000
            _schedule_telemetry(
                service_name="order-service",
                endpoint="/order",
                method="POST",
                status_code=502,
                response_time_ms=elapsed_ms,
                trace_id=trace_id,
            )
            raise HTTPException(
                status_code=502,
                detail={
                    "service": "order-service",
                    "order_id": order_id,
                    "trace_id": trace_id,
                    "failed_dependency": "inventory-service",
                    "downstream_status": inv_resp.status_code,
                    "downstream_detail": inv_resp.text,
                },
            )

        pay_resp = await client.post(
            f"{PAYMENT_BASE_URL}/pay",
            json={"order_id": order_id, "amount": req.amount},
            headers=headers,
        )
        if pay_resp.status_code >= 400:
            elapsed_ms = (time.perf_counter() - started) * 1000
            _schedule_telemetry(
                service_name="order-service",
                endpoint="/order",
                method="POST",
                status_code=502,
                response_time_ms=elapsed_ms,
                trace_id=trace_id,
            )
            raise HTTPException(
                status_code=502,
                detail={
                    "service": "order-service",
                    "order_id": order_id,
                    "trace_id": trace_id,
                    "failed_dependency": "payment-service",
                    "downstream_status": pay_resp.status_code,
                    "downstream_detail": pay_resp.text,
                },
            )

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    _schedule_telemetry(
        service_name="order-service",
        endpoint="/order",
        method="POST",
        status_code=200,
        response_time_ms=elapsed_ms,
        trace_id=trace_id,
    )
    return {
        "service": "order-service",
        "status": "completed",
        "order_id": order_id,
        "trace_id": trace_id,
        "elapsed_ms": elapsed_ms,
        "inventory": inv_resp.json(),
        "payment": pay_resp.json(),
    }


DEMO_TRAFFIC_INTERVAL_SECONDS = max(
    2.0, float(os.environ.get("DEMO_TRAFFIC_INTERVAL_SECONDS", "10"))
)


async def _auto_order_traffic() -> None:
    """Send one real POST /order call every 10s so demo telemetry keeps flowing."""
    await asyncio.sleep(2.5)
    async with httpx.AsyncClient(timeout=6.0, trust_env=False) as client:
        for _ in range(30):
            try:
                ready = await client.get(f"{GOVERNANCE_URL}/services")
                if ready.status_code == 200:
                    break
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(1.0)

        while True:
            try:
                resp = await client.post(
                    f"http://127.0.0.1:{ORDER_PORT}/order",
                    json={"item_id": "demo-traffic-item", "quantity": 1, "amount": 499.0},
                )
                print(
                    f"[DEMO TRAFFIC] POST /order -> HTTP {resp.status_code}",
                    flush=True,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[DEMO TRAFFIC ERROR] {exc}", flush=True)
            await asyncio.sleep(DEMO_TRAFFIC_INTERVAL_SECONDS)


async def _serve_all() -> None:
    servers = [
        uvicorn.Server(
            uvicorn.Config(order_app, host="127.0.0.1", port=ORDER_PORT, log_level="warning")
        ),
        uvicorn.Server(
            uvicorn.Config(payment_app, host="127.0.0.1", port=PAYMENT_PORT, log_level="warning")
        ),
        uvicorn.Server(
            uvicorn.Config(inventory_app, host="127.0.0.1", port=INVENTORY_PORT, log_level="warning")
        ),
    ]
    print(
        f"Starting demo services:\n"
        f"  - order-service     -> http://127.0.0.1:{ORDER_PORT}\n"
        f"  - payment-service   -> http://127.0.0.1:{PAYMENT_PORT}\n"
        f"  - inventory-service -> http://127.0.0.1:{INVENTORY_PORT}\n"
        f"  - auto demo traffic -> every {DEMO_TRAFFIC_INTERVAL_SECONDS:.0f}s POST /order",
        flush=True,
    )
    auto_task = None
    if os.environ.get("DEMO_AUTO_TRAFFIC", "1") != "0":
        auto_task = asyncio.create_task(_auto_order_traffic())
    try:
        await asyncio.gather(*(server.serve() for server in servers))
    finally:
        if auto_task is not None:
            auto_task.cancel()
            await asyncio.gather(auto_task, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(_serve_all())
