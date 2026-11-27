"""Test complete and reliable Refresh All Data functionality across all five pages.

This test:
1. Runs against an isolated temporary SQLite database fixture (NEVER governance.db).
2. Verifies initial state across all five pages.
3. Inserts new persisted records (services, logs, endpoints, anomalies, recommendations, scans).
4. Simulates the frontend Refresh All Data flow (calling all read-only endpoints in parallel).
5. Confirms the new records appear immediately in the refreshed data.
6. Confirms Refresh is strictly read-only (no auto-monitoring, no auto-scans, no auto-ML).
"""

import os
from pathlib import Path
import sys
from datetime import datetime, timezone, timedelta

# Guard: must configure test database before importing application modules
from database_fixture import (
    DEVELOPMENT_DATABASE,
    assert_isolated_database_url,
    configure_test_database,
)

sys.path.insert(0, str(DEVELOPMENT_DATABASE.parent))

def run():
    os.environ["MONITORING_ADMIN_TOKEN"] = "test-token"
    database_path = configure_test_database()
    active_path = assert_isolated_database_url(os.environ["DATABASE_URL"])
    assert active_path == database_path
    assert active_path != DEVELOPMENT_DATABASE, "FATAL: Must never use development database!"

    from fastapi.testclient import TestClient
    from database import engine, SessionLocal
    from models import (
        Service, ApiLog, MonitoredEndpoint, Anomaly, AnomalyOccurrence,
        Recommendation, DetectionRun
    )
    from governance import GovernanceScan
    from main import app

    client = TestClient(app)

    print("--- 1. Initial Read-Only Load (Pre-Refresh) ---")
    # Overview
    s0 = client.get("/analytics/summary").json()
    assert s0["total_requests"] == 0
    assert s0["total_services"] == 0

    # Monitoring
    srv0 = client.get("/services").json()
    assert len(srv0) == 0

    # Dependencies
    g0 = client.get("/graph").json()
    assert len(g0["nodes"]) == 0

    # Governance
    scans0 = client.get("/governance/scans?limit=8").json()
    assert len(scans0) == 0

    # Anomalies & AI
    ao0 = client.get("/dashboard/analytics-only").json()
    assert ao0["ml"]["anomaly_records"] == 0
    recs0 = client.get("/ai/recommendations").json()
    assert len(recs0) == 0
    print("[PASS] Initial empty states verified across all 5 pages.")

    print("\n--- 2. Persisting New Test Records to Isolated Database ---")
    db = SessionLocal()
    try:
        # 1. New Service
        srv = Service(name="order-service", owner="Commerce Team", description="Order Processing")
        db.add(srv)
        db.flush()
        srv_id = srv.id

        # 2. New Runtime ApiLogs (200 OK and 500 Error)
        now = datetime.now(timezone.utc)
        log1 = ApiLog(
            service_id=srv_id,
            method="POST",
            endpoint="/orders",
            status_code=200,
            response_time_ms=120.0,
            timestamp=now - timedelta(minutes=10),
            source="runtime",
        )
        log2 = ApiLog(
            service_id=srv_id,
            method="POST",
            endpoint="/orders",
            status_code=500,
            response_time_ms=850.0,
            timestamp=now - timedelta(minutes=5),
            source="runtime",
        )
        db.add_all([log1, log2])

        # 3. New MonitoredEndpoint
        ep = MonitoredEndpoint(
            service_id=srv_id,
            name="order-health",
            url="http://order-service/health",
            method="GET",
            timeout_seconds=5.0,
            enabled=True,
        )
        db.add(ep)

        # 4. New Anomaly and AnomalyOccurrence
        anom = Anomaly(
            service_id=srv_id,
            window_start=now - timedelta(minutes=15),
            window_end=now - timedelta(minutes=10),
            score=0.885,
            avg_response_ms=850.0,
            error_rate=0.5,
            detected_at=now,
        )
        db.add(anom)
        db.flush()

        # 5. New AI Recommendation linked to anomaly
        rec = Recommendation(
            anomaly_id=anom.id,
            service_id=srv_id,
            priority="Critical",
            summary="High error rate and latency spike detected on order-service.",
            probable_causes='["Database connection pool exhaustion", "Downstream payment timeout"]',
            impact="Order submissions are failing with HTTP 500 errors.",
            suggested_fixes='["Increase DB pool capacity", "Check payment gateway latency"]',
            source="rule-based",
            created_at=now,
        )
        db.add(rec)

        # 6. New GovernanceScan
        import json
        scan_payload = {
            "summary": {
                "total_findings": 1,
                "score": 78,
                "grade": "C",
                "by_severity": {"High": 1, "Critical": 0, "Medium": 0, "Low": 0},
                "by_category": {"dependency_drift": 1},
                "drift_percent": 25,
                "dependencies_observed": 1,
                "dependencies_documented": 0,
                "apis_observed": 1,
                "apis_documented": 0,
            },
            "findings": [
                {
                    "id": "drift-1",
                    "category": "dependency_drift",
                    "severity": "High",
                    "title": "Undocumented dependency call",
                    "detail": "order-service called an undocumented endpoint",
                    "recommendation": "Document relationship in catalog",
                    "service": "order-service",
                }
            ],
            "inventory": [],
            "architecture": {"nodes": [], "edges": []},
        }
        scan = GovernanceScan(
            trigger="scheduled",
            created_at=now,
            result_json=json.dumps(scan_payload),
        )
        db.add(scan)

        db.commit()
        print(f"[PASS] Successfully persisted new records: Service ID={srv_id}, Anomaly ID={anom.id}.")
    finally:
        db.close()

    print("\n--- 3. Simulating Full Refresh All Data Flow Across All 5 Pages ---")
    # All endpoints called on refresh:
    # Page 1: Overview
    s1 = client.get("/analytics/summary").json()
    h1 = client.get("/analytics/health").json()
    g1 = client.get("/graph").json()
    m1 = client.get("/monitoring/latest").json()
    gov1 = client.get("/governance/report").json()

    # Page 2: Monitoring
    srv1 = client.get("/services").json()
    ep1 = client.get("/monitoring/endpoints", headers={"Authorization": "Bearer test-token"}).json()

    # Page 3: Dependencies
    # (uses g1 and srv1)

    # Page 4: API Governance
    gov_st1 = client.get("/governance/status").json()
    scans1 = client.get("/governance/scans?limit=8").json()

    # Page 5: Anomalies & AI
    ao1 = client.get("/dashboard/analytics-only").json()
    recs1 = client.get("/ai/recommendations").json()

    print("\n--- 4. Verifying Refreshed State Updates ---")
    # Overview Verification
    assert s1["total_services"] == 1, f"Expected 1 service, got {s1['total_services']}"
    assert s1["total_requests"] == 2, f"Expected 2 requests, got {s1['total_requests']}"
    assert s1["overall_error_rate"] == 0.5, f"Expected 0.5 error rate, got {s1['overall_error_rate']}"
    assert len(h1) == 1 and h1[0]["service_name"] == "order-service"
    print("  [PASS] Overview refreshed: 1 service, 2 requests, 50% error rate.")

    # Monitoring Verification
    assert len(srv1) == 1 and srv1[0]["name"] == "order-service"
    assert len(ep1) == 1 and ep1[0]["name"] == "order-health"
    print("  [PASS] Monitoring refreshed: order-service and order-health endpoint present.")

    # Dependencies Verification
    assert len(g1["nodes"]) == 1 and g1["nodes"][0]["name"] == "order-service"
    print("  [PASS] Dependencies refreshed: order-service node present in graph topology.")

    # Governance Verification
    assert len(scans1) == 1 and scans1[0]["score"] == 78
    assert gov1["scan"]["summary"]["score"] == 78
    assert gov1["scan"]["summary"]["grade"] == "C"
    assert len(gov1["scan"]["findings"]) == 1
    print("  [PASS] Governance refreshed: latest scan score 78 (Grade C) with 1 finding.")

    # Anomalies and AI Verification
    assert ao1["ml"]["anomaly_records"] == 1, f"Expected 1 anomaly record, got {ao1['ml']['anomaly_records']}"
    assert len(recs1) == 1 and recs1[0]["priority"] == "Critical"
    assert recs1[0]["anomaly_id"] == anom.id
    print("  [PASS] Anomalies & AI refreshed: 1 anomaly record, 1 Critical recommendation.")

    print("\n--- 5. Verifying Read-Only Invariance ---")
    # Verify no probe was executed
    assert m1["cycle_id"] is None
    assert m1["status"] == "not_run"
    # Verify no extra scan was triggered by refresh
    scans_check = client.get("/governance/scans?limit=8").json()
    assert len(scans_check) == 1, "Refresh must not create new governance scans!"

    print("\n=======================================================")
    print("REFRESH ALL DATA TEST: ALL 5 PAGES PASSED 100%")
    print("=======================================================")

if __name__ == "__main__":
    run()
