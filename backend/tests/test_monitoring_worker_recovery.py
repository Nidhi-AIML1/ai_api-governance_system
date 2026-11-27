"""Verify monitoring cycles persist partial results after a worker exception."""

import os
import sys
from datetime import datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database()

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["MONITORING_MAX_WORKERS"] = "1"
os.environ["MONITORING_ADMIN_TOKEN"] = "monitoring-recovery-test-admin"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import monitoring
from database import SessionLocal, engine
from main import app
from models import ApiLog


def run():
    headers = {"Authorization": "Bearer monitoring-recovery-test-admin"}
    with TestClient(app) as client:
        service_response = client.post(
            "/services",
            json={"name": "worker-recovery-test-service", "owner": "test"},
        )
        assert service_response.status_code == 200, service_response.text
        service_id = service_response.json()["id"]

        endpoints = [
            ("healthy-before-error", "/healthy", 200, "healthy"),
            ("worker-error", "/worker-error", None, None),
            ("http-failure-after-error", "/http-failure", 503, "http_5xx"),
        ]
        created = {}
        for name, path, _, _ in endpoints:
            response = client.post(
                f"/services/{service_id}/monitored-endpoints",
                headers=headers,
                json={
                    "service_id": service_id,
                    "name": name,
                    "url": f"http://127.0.0.1:1{path}",
                    "method": "GET",
                    "timeout_seconds": 1,
                },
            )
            assert response.status_code == 200, response.text
            created[name] = response.json()["id"]

        def probe(endpoint, _cycle_id):
            if endpoint["name"] == "worker-error":
                raise RuntimeError("deliberate worker exception")
            status_code = 200 if endpoint["name"] == "healthy-before-error" else 503
            return {
                "status_code": status_code,
                "response_time_ms": 12.5,
                "outcome": "healthy" if status_code == 200 else "http_5xx",
                "error_detail": None if status_code == 200 else f"HTTP {status_code}",
            }

        with patch.object(monitoring, "_probe", side_effect=probe):
            response = client.post("/monitoring/run", headers=headers)
        assert response.status_code == 200, response.text
        cycle = response.json()

        assert cycle["status"] == "incomplete", cycle
        assert cycle["completed_at"] is not None, cycle
        assert cycle["apis_checked"] == 3, cycle
        results = {item["endpoint_id"]: item for item in cycle["endpoint_results"]}
        assert results[created["healthy-before-error"]]["outcome"] == "healthy", results
        assert results[created["http-failure-after-error"]]["outcome"] == "http_5xx", results
        worker_result = results[created["worker-error"]]
        assert worker_result["outcome"] == "worker_error", worker_result
        assert worker_result["status_code"] == 599, worker_result
        assert "RuntimeError: deliberate worker exception" in worker_result["error_detail"]
        worker_timestamp = datetime.fromisoformat(worker_result["timestamp"])
        assert worker_timestamp.tzinfo is not None
        assert worker_timestamp.utcoffset() == timezone.utc.utcoffset(worker_timestamp)

        latest_response = client.get("/monitoring/latest")
        assert latest_response.status_code == 200, latest_response.text
        latest = latest_response.json()
        assert latest["cycle_id"] == cycle["cycle_id"], latest
        assert latest["status"] == "incomplete", latest
        latest_worker_result = next(
            item for item in latest["endpoint_results"]
            if item["endpoint_id"] == created["worker-error"]
        )
        assert latest_worker_result["error_detail"] == worker_result["error_detail"]

        db = SessionLocal()
        try:
            persisted = (
                db.query(ApiLog)
                .filter(ApiLog.monitoring_cycle_id == cycle["cycle_id"])
                .all()
            )
            assert len(persisted) == 3, len(persisted)
        finally:
            db.close()

    engine.dispose()
    print(
        "Monitoring worker recovery PASS: unexpected worker exception persisted as an "
        "incomplete cycle with earlier and later endpoint results"
    )


if __name__ == "__main__":
    run()
