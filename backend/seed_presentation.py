"""
Populate a clean, presentation-ready baseline in backend/governance.db and
train the Isolation Forest model in backend/models_store/.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe seed_presentation.py
"""

import json
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Ensure tests/autoscan side effects don't interfere during seeding
os.environ.setdefault("GOVERNANCE_AUTOSCAN", "0")

from sqlalchemy import func
from database import Base, SessionLocal, engine
import models  # noqa: F401
import governance as gov
import ai_recommender as ai
from ml import detect_anomalies, load_artifacts, train_and_save_model
from ml_routes import save_detected_anomalies_with_history
from models import (
    Anomaly,
    AnomalyOccurrence,
    ApiLog,
    DetectionRun,
    MonitoredEndpoint,
    MonitoringCycle,
    Recommendation,
    Service,
)

RANDOM_SEED = 42

SERVICES = [
    {
        "name": "order-service",
        "owner": "checkout-team",
        "description": "Demo order orchestrator calling inventory and payment services",
    },
    {
        "name": "payment-service",
        "owner": "payments-team",
        "description": "Demo payment processor with /fail and /recover outage toggles",
    },
    {
        "name": "inventory-service",
        "owner": "fulfillment-team",
        "description": "Demo inventory reservation service",
    },
    {
        "name": "login-service",
        "owner": "auth-team",
        "description": "Handles user authentication & JWT",
    },
    {
        "name": "user-service",
        "owner": "platform-team",
        "description": "User profiles and preferences",
    },
    {
        "name": "notification-service",
        "owner": "platform-team",
        "description": "Email, SMS, push notifications",
    },
]

DEMO_HEALTH_ENDPOINTS = [
    ("order-service", "order-health", "http://127.0.0.1:8001/health"),
    ("payment-service", "payment-health", "http://127.0.0.1:8002/health"),
    ("inventory-service", "inventory-health", "http://127.0.0.1:8003/health"),
]

CALL_GRAPH = {
    "login-service": ["user-service"],
    "order-service": ["user-service", "payment-service", "inventory-service", "notification-service"],
    "payment-service": ["notification-service"],
}

ENDPOINTS = {
    "login-service": [
        ("/auth/login", "POST"),
        ("/auth/logout", "POST"),
        ("/auth/refresh", "POST"),
        ("/auth/verify", "GET"),
    ],
    "user-service": [
        ("/users", "GET"),
        ("/users/{id}", "GET"),
        ("/users/{id}", "PUT"),
        ("/users/{id}/prefs", "GET"),
    ],
    "order-service": [
        ("/order", "POST"),
        ("/orders", "GET"),
        ("/orders/{id}", "GET"),
        ("/orders/{id}/cancel", "POST"),
    ],
    "payment-service": [
        ("/pay", "POST"),
        ("/payments/charge", "POST"),
        ("/payments/refund", "POST"),
        ("/payments/methods", "GET"),
    ],
    "inventory-service": [
        ("/reserve", "POST"),
        ("/inventory", "GET"),
        ("/inventory/{sku}", "GET"),
        ("/inventory/release", "POST"),
    ],
    "notification-service": [
        ("/notify/email", "POST"),
        ("/notify/sms", "POST"),
        ("/notify/push", "POST"),
        ("/notify/status", "GET"),
    ],
}

BASELINES = {
    "login-service": (75.0, 15.0),
    "user-service": (55.0, 12.0),
    "order-service": (115.0, 22.0),
    "payment-service": (145.0, 25.0),
    "inventory-service": (65.0, 14.0),
    "notification-service": (85.0, 18.0),
}


def main() -> int:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    rng = random.Random(RANDOM_SEED)

    try:
        # Clear existing tables for a clean, deterministic presentation state
        db.query(Recommendation).delete()
        db.query(AnomalyOccurrence).delete()
        db.query(DetectionRun).delete()
        db.query(Anomaly).delete()
        db.query(gov.GovernanceScan).delete()
        db.query(gov.ApiCatalogEntry).delete()
        db.query(gov.DocumentedDependency).delete()
        db.query(ApiLog).delete()
        db.query(MonitoredEndpoint).delete()
        db.query(MonitoringCycle).delete()
        db.query(Service).delete()
        db.commit()

        # 1. Create services
        service_ids: dict[str, int] = {}
        for svc_def in SERVICES:
            svc = Service(**svc_def)
            db.add(svc)
            db.flush()
            service_ids[svc.name] = svc.id
        db.commit()

        # 2. Register monitored /health endpoints for the 3 live demo services
        for svc_name, ep_name, url in DEMO_HEALTH_ENDPOINTS:
            db.add(
                MonitoredEndpoint(
                    service_id=service_ids[svc_name],
                    name=ep_name,
                    url=url,
                    method="GET",
                    timeout_seconds=3.0,
                    enabled=1,
                )
            )
        db.commit()

        # 3. Generate 72 hours of realistic ingested telemetry in clean 5-min windows
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        start_time = now - timedelta(hours=72)
        total_windows = 72 * 12  # 864 five-minute windows

        # Pick 4 distinct anomaly windows (each 20 minutes = 4 consecutive 5-min windows)
        payment_spike_1 = (now - timedelta(hours=54), now - timedelta(hours=53, minutes=40))
        payment_spike_2 = (now - timedelta(hours=18), now - timedelta(hours=17, minutes=40))
        inventory_err_spike = (now - timedelta(hours=30), now - timedelta(hours=29, minutes=40))
        order_slow_window = (now - timedelta(hours=8), now - timedelta(hours=7, minutes=40))

        logs: list[ApiLog] = []
        reverse_callers: dict[str, list[str]] = {name: [] for name in service_ids}
        for caller, callees in CALL_GRAPH.items():
            for callee in callees:
                reverse_callers[callee].append(caller)

        def add_log(
            svc_name: str,
            ep: str,
            method: str,
            status: int,
            rt: float,
            ts: datetime,
            caller_name: str | None = None,
        ) -> None:
            logs.append(
                ApiLog(
                    service_id=service_ids[svc_name],
                    caller_service_id=service_ids[caller_name] if caller_name else None,
                    endpoint=ep,
                    method=method,
                    status_code=status,
                    response_time_ms=round(max(5.0, rt), 2),
                    timestamp=ts,
                    trace_id=f"trace-{uuid.uuid4().hex[:12]}",
                    source="ingested",
                    request_metadata=json.dumps({"source": "api_ingest", "kind": "ingested"}),
                )
            )

        # Sample ~150 five-minute windows across 72 hours so every service has 25+ clean windows
        for w_idx in range(0, total_windows, 5):
            w_start = start_time + timedelta(minutes=w_idx * 5)
            for svc_name in service_ids:
                base_ms, std_ms = BASELINES[svc_name]
                for i in range(rng.randint(3, 5)):
                    ts = w_start + timedelta(seconds=rng.randint(5, 290))
                    ep, method = rng.choice(ENDPOINTS[svc_name])
                    callers = reverse_callers[svc_name]
                    caller_name = rng.choice(callers) if callers and rng.random() < 0.75 else None
                    status = 200 if rng.random() > 0.01 else rng.choice([400, 500])
                    rt = rng.gauss(base_ms, std_ms)
                    add_log(svc_name, ep, method, status, rt, ts, caller_name)

        # Inject the 4 clear anomaly windows (high volume so they stand out cleanly)
        def inject_window(svc_name: str, w_pair: tuple[datetime, datetime], mode: str) -> None:
            w_start, w_end = w_pair
            secs = int((w_end - w_start).total_seconds())
            for k in range(0, secs, 300):
                bucket_start = w_start + timedelta(seconds=k)
                for _ in range(12):
                    ts = bucket_start + timedelta(seconds=rng.randint(5, 290))
                    ep, method = rng.choice(ENDPOINTS[svc_name])
                    callers = reverse_callers[svc_name]
                    caller_name = rng.choice(callers) if callers and rng.random() < 0.8 else None
                    if mode == "latency_high":
                        rt = rng.gauss(900.0, 95.0)
                        status = 200
                    elif mode == "latency_med":
                        rt = rng.gauss(680.0, 75.0)
                        status = 200
                    else:  # error_spike
                        rt = rng.gauss(140.0, 25.0)
                        status = 503 if rng.random() < 0.55 else 200
                    add_log(svc_name, ep, method, status, rt, ts, caller_name)

        inject_window("payment-service", payment_spike_1, "latency_high")
        inject_window("payment-service", payment_spike_2, "latency_high")
        inject_window("inventory-service", inventory_err_spike, "error_spike")
        inject_window("order-service", order_slow_window, "latency_med")

        # Add one consistently slow endpoint (p95 > 500ms, healthy status) for Governance performance check
        for i in range(25):
            ts = now - timedelta(hours=10) + timedelta(minutes=i * 15)
            add_log(
                "payment-service",
                "/payments/reconcile",
                "GET",
                200,
                rng.gauss(640.0, 45.0),
                ts,
                caller_name="order-service",
            )

        db.bulk_save_objects(logs)
        db.commit()
        print(f"[SEED] Inserted {len(logs)} ingested API logs across {len(service_ids)} services.")

        # 4. Train Isolation Forest model
        info = train_and_save_model(db, contamination=0.01)
        print(
            f"[ML]   Trained Isolation Forest ({info['windows_count']} windows, "
            f"version={info['artifact_version']})."
        )

        # 5. Run ML detection and persist immutable run + occurrences + snapshot
        _, _, model_info = load_artifacts()
        run = DetectionRun(started_at=datetime.now(timezone.utc), status="running")
        db.add(run)
        db.commit()
        db.refresh(run)

        detected, features_df = detect_anomalies(db)
        run.completed_at = datetime.now(timezone.utc)
        run.status = "completed"
        run.artifact_version = model_info.get("artifact_version", "unknown")
        run.eligible_records = model_info.get("eligible_records")
        run.windows_analyzed = len(features_df)
        run.anomalies_found = len(detected)
        save_detected_anomalies_with_history(db, detected, run.id)
        print(f"[ML]   Detected {len(detected)} anomalies across {len(features_df)} windows.")

        # 6. Generate AI recommendations for top 5 anomalies
        top_anomalies = db.query(Anomaly).order_by(Anomaly.score.desc()).limit(5).all()
        for anom in top_anomalies:
            ctx = ai.build_context(db, ai.load_anomaly(db, anom.id))
            rec = ai.generate_recommendation(ctx)
            ai.save_recommendation(db, anom.id, ctx["service_id"], rec)
        print(f"[AI]   Generated {len(top_anomalies)} recommendations.")

        # 7. Seed API Governance catalog + documented architecture + run initial scan
        seeded = gov.seed_demo(db)
        scan = gov.run_scan(db, trigger="manual")
        print(
            f"[GOV]  Governance scan complete: score={scan['summary']['score']} "
            f"(Grade {scan['summary']['grade']}), findings={scan['summary']['total_findings']}, "
            f"catalog={seeded['catalog_entries']}"
        )

        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
