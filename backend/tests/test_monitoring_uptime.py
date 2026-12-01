"""Tests for GET /monitoring/uptime and compute_service_uptime."""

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


def test_monitoring_uptime_calculation():
    db = SessionLocal()
    try:
        order = Service(name="order-service")
        payment = Service(name="payment-service")
        ignored = Service(name="test-service-uptime-hidden")
        db.add_all([order, payment, ignored])
        db.flush()

        now = datetime.now(timezone.utc)
        rows = [
            # order-service: 4 healthy / 4 total = 100.0%
            *[
                ApiLog(
                    service_id=order.id, endpoint="/health", method="GET",
                    status_code=200, response_time_ms=10.0,
                    timestamp=now - timedelta(minutes=i + 1),
                    source="monitoring",
                    request_metadata=json.dumps({"outcome": "healthy"}),
                )
                for i in range(4)
            ],
            # payment-service: 3 healthy, 1 failed = 75.0%
            ApiLog(
                service_id=payment.id, endpoint="/health", method="GET",
                status_code=200, response_time_ms=10.0,
                timestamp=now - timedelta(minutes=4),
                source="monitoring",
                request_metadata=json.dumps({"outcome": "healthy"}),
            ),
            ApiLog(
                service_id=payment.id, endpoint="/health", method="GET",
                status_code=503, response_time_ms=12.0,
                timestamp=now - timedelta(minutes=3),
                source="monitoring",
                request_metadata=json.dumps({"outcome": "http_5xx"}),
            ),
            ApiLog(
                service_id=payment.id, endpoint="/health", method="GET",
                status_code=200, response_time_ms=11.0,
                timestamp=now - timedelta(minutes=2),
                source="monitoring",
                request_metadata=json.dumps({"outcome": "healthy"}),
            ),
            ApiLog(
                service_id=payment.id, endpoint="/health", method="GET",
                status_code=200, response_time_ms=11.0,
                timestamp=now - timedelta(minutes=1),
                source="monitoring",
                request_metadata=json.dumps({"outcome": "healthy"}),
            ),
            # runtime logs must NOT count toward monitoring uptime
            ApiLog(
                service_id=order.id, endpoint="/order", method="POST",
                status_code=500, response_time_ms=50.0,
                timestamp=now - timedelta(minutes=1),
                source="runtime",
            ),
            # test-service-* should be excluded
            ApiLog(
                service_id=ignored.id, endpoint="/health", method="GET",
                status_code=500, response_time_ms=10.0,
                timestamp=now - timedelta(minutes=1),
                source="monitoring",
                request_metadata=json.dumps({"outcome": "http_5xx"}),
            ),
        ]
        db.add_all(rows)
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    resp = client.get("/monitoring/uptime")
    assert resp.status_code == 200, resp.text
    data = {row["service_name"]: row for row in resp.json()}
    assert "test-service-uptime-hidden" not in data
    assert data["order-service"]["uptime_percent"] == 100.0
    assert data["order-service"]["total_checks"] == 4
    assert data["payment-service"]["uptime_percent"] == 75.0
    assert data["payment-service"]["healthy_checks"] == 3
    assert data["payment-service"]["failed_checks"] == 1
    assert data["payment-service"]["latest_outcome"] == "healthy"
    print("  GET /monitoring/uptime PASS")


if __name__ == "__main__":
    test_monitoring_uptime_calculation()
