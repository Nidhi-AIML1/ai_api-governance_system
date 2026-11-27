"""Focused tests for persisted telemetry fields and database-driven simulation."""

import os
import sys
import tempfile
from datetime import datetime, timezone

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["API_LOG_INGEST_TOKEN"] = "telemetry-test-token"
db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name.replace("\\", "/")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database(os.environ["DATABASE_URL"])

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from database import SessionLocal, engine
from main import app
from models import ApiLog
from traffic_generator import generate_demo_traffic
import main as main_module


def run():
    try:
        with TestClient(app) as client:
            first = client.post("/services", json={"name": "telemetry-service-a"})
            second = client.post("/services", json={"name": "telemetry-service-b"})
            assert first.status_code == 200, first.text
            assert second.status_code == 200, second.text
            first_id = first.json()["id"]
            second_id = second.json()["id"]

            main_module.LOG_INGEST_RATE_LIMIT = 1
            response = client.post(
                "/logs",
                headers={"Authorization": "Bearer telemetry-test-token"},
                json={
                    "service_id": first_id,
                    "endpoint": "/checkout",
                    "method": "post",
                    "status_code": 201,
                    "response_time_ms": 45.5,
                    "trace_id": "0123456789abcdef0123456789abcdef",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )
            assert response.status_code == 200, response.text
            ingested = response.json()
            assert ingested["source"] == "ingested"
            assert ingested["method"] == "POST"
            assert ingested["trace_id"] == "0123456789abcdef0123456789abcdef"

            limited = client.post(
                "/logs",
                headers={"Authorization": "Bearer telemetry-test-token"},
                json={
                    "service_id": first_id,
                    "endpoint": "/limited",
                    "method": "GET",
                    "status_code": 200,
                    "response_time_ms": 1,
                },
            )
            assert limited.status_code == 429

            db = SessionLocal()
            try:
                generated = generate_demo_traffic(db, count=40)
                assert generated["requests_generated"] == 40
                assert {"telemetry-service-a", "telemetry-service-b"}.issubset(
                    set(generated["services"])
                )
                assert sum(generated["services"].values()) == 40

                rows = (
                    db.query(ApiLog)
                    .filter(ApiLog.source == "simulated")
                    .all()
                )
                assert len(rows) == 40
                assert {first_id, second_id}.issubset({row.service_id for row in rows})
                assert all(row.trace_id for row in rows)
                assert all(row.request_metadata for row in rows)

                saved_ingested = (
                    db.query(ApiLog)
                    .filter(
                        ApiLog.service_id == first_id,
                        ApiLog.endpoint == "/checkout",
                        ApiLog.source == "ingested",
                    )
                    .one()
                )
                assert saved_ingested.source == "ingested"
                assert saved_ingested.status_code == 201
                assert saved_ingested.response_time_ms == 45.5
            finally:
                db.close()

            unauthorized = client.post(
                "/logs",
                json={
                    "service_id": first_id,
                    "endpoint": "/unauthorized",
                    "method": "GET",
                    "status_code": 200,
                    "response_time_ms": 1,
                },
            )
            assert unauthorized.status_code == 401

            oversized = client.post(
                "/logs",
                headers={
                    "Authorization": "Bearer telemetry-test-token",
                    "Content-Length": str(main_module.LOG_INGEST_MAX_BYTES + 1),
                },
                content=b"{}",
            )
            assert oversized.status_code == 413

        print("Telemetry pipeline PASS: persistence, multi-service generation, source and auth")
    finally:
        engine.dispose()
        for path in (db_file.name, db_file.name + "-wal", db_file.name + "-shm"):
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    run()
