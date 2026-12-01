"""Tests for GET /monitoring/incidents and compute_incident_history."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database

configure_test_database()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from database import SessionLocal
from main import app
from models import ApiLog, Service


def test_incident_history_resolved_and_ongoing():
    db = SessionLocal()
    try:
        pay = Service(name="payment-service")
        inv = Service(name="inventory-service")
        db.add_all([pay, inv])
        db.flush()

        t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
        # payment-service fails for 45s then recovers, then fails again (ongoing)
        logs = [
            ApiLog(
                service_id=pay.id, endpoint="/health", method="GET",
                status_code=200, response_time_ms=10.0, timestamp=t0,
                source="monitoring", monitored_endpoint_id=1,
                request_metadata=json.dumps({"outcome": "healthy"}),
            ),
            ApiLog(
                service_id=pay.id, endpoint="/health", method="GET",
                status_code=503, response_time_ms=15.0, timestamp=t0 + timedelta(seconds=15),
                source="monitoring", monitored_endpoint_id=1,
                request_metadata=json.dumps({"outcome": "http_5xx", "error_detail": "HTTP 503"}),
            ),
            ApiLog(
                service_id=pay.id, endpoint="/health", method="GET",
                status_code=503, response_time_ms=15.0, timestamp=t0 + timedelta(seconds=30),
                source="monitoring", monitored_endpoint_id=1,
                request_metadata=json.dumps({"outcome": "http_5xx", "error_detail": "HTTP 503"}),
            ),
            ApiLog(
                service_id=pay.id, endpoint="/health", method="GET",
                status_code=200, response_time_ms=12.0, timestamp=t0 + timedelta(seconds=60),
                source="monitoring", monitored_endpoint_id=1,
                request_metadata=json.dumps({"outcome": "healthy"}),
            ),
            ApiLog(
                service_id=inv.id, endpoint="/health", method="GET",
                status_code=500, response_time_ms=20.0, timestamp=t0 + timedelta(seconds=90),
                source="monitoring", monitored_endpoint_id=2,
                request_metadata=json.dumps({"outcome": "http_5xx", "error_detail": "HTTP 500"}),
            ),
        ]
        db.add_all(logs)
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get("/monitoring/incidents?limit=20")
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 2, f"Expected 2 incidents, got {rows}"

    # Sorted newest fail_time first
    inv_inc = rows[0]
    assert inv_inc["service_name"] == "inventory-service"
    assert inv_inc["status"] == "ongoing"
    assert inv_inc["recover_time"] is None
    assert inv_inc["http_code"] == 500

    pay_inc = rows[1]
    assert pay_inc["service_name"] == "payment-service"
    assert pay_inc["status"] == "resolved"
    assert pay_inc["duration_seconds"] == 45.0
    assert pay_inc["http_code"] == 503
    assert pay_inc["failed_checks"] == 2
    print("  GET /monitoring/incidents PASS")


if __name__ == "__main__":
    test_incident_history_resolved_and_ongoing()
