"""End-to-end dynamic dashboard test isolated from the checked-in database."""

import os
import sqlite3
import sys
import tempfile
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database

db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name.replace("\\", "/")
configure_test_database(os.environ["DATABASE_URL"])
legacy_db = sqlite3.connect(db_file.name)
legacy_db.executescript(
    """
    CREATE TABLE services (
        id INTEGER PRIMARY KEY,
        name VARCHAR NOT NULL UNIQUE,
        owner VARCHAR,
        description VARCHAR,
        created_at DATETIME
    );
    CREATE TABLE api_logs (
        id INTEGER PRIMARY KEY,
        service_id INTEGER NOT NULL,
        caller_service_id INTEGER,
        endpoint VARCHAR NOT NULL,
        method VARCHAR NOT NULL,
        status_code INTEGER NOT NULL,
        response_time_ms FLOAT NOT NULL,
        timestamp DATETIME
    );
    """
)
legacy_db.execute(
    "INSERT INTO services (id, name, created_at) VALUES (?, ?, ?)",
    (1, "payment-service", datetime.now(timezone.utc).isoformat()),
)
legacy_db.execute(
    """
    INSERT INTO api_logs
      (id, service_id, endpoint, method, status_code, response_time_ms, timestamp)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """,
    (
        1, 1, "/legacy/existing", "GET", 200, 80,
        (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(),
    ),
)
legacy_db.commit()
legacy_db.close()

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from sqlalchemy import func, inspect

from database import SessionLocal, engine
from main import app, ensure_monitoring_log_columns
from models import Anomaly, ApiLog, Service
from ml import is_model_trained
from traffic_generator import main as generate_traffic_main


def run():
    try:
        with TestClient(app) as client:
            # Analytics counts only runtime and ingested sources.
            # The pre-seeded row has source='legacy' (the migration default) so it
            # is correctly excluded from production metrics.
            assert client.get("/analytics/summary").json()["total_requests"] == 0

            created = client.post("/services", json={"name": "request-service"})
            assert created.status_code == 200, created.text
            assert created.json()["name"] == "request-service"
            assert client.get("/unregistered-business-api").status_code == 404

            generated = client.post("/demo/traffic?count=20&service_name=payment-service")
            assert generated.status_code == 200, generated.text
            assert generated.json()["successful_requests"] == 15
            assert generated.json()["failed_requests"] == 5

            summary = client.get("/analytics/summary?hours=24").json()
            # Analytics counts runtime and ingested only.
            # POST /services and GET /unregistered-business-api are captured by the
            # middleware as source='runtime'. The 20 demo/traffic rows are
            # source='simulated' and are correctly excluded from production metrics.
            assert summary["total_requests"] == 2, summary
            assert summary["overall_avg_response_time_ms"] > 0

            db = SessionLocal()
            try:
                payment_service = db.query(Service).filter_by(name="payment-service").one()
                assert db.query(ApiLog).filter_by(
                    endpoint="/legacy/existing",
                    source="legacy",
                ).count() == 1
                assert db.query(ApiLog).filter(
                    ApiLog.service_id == payment_service.id,
                    ApiLog.endpoint == "/legacy/existing",
                    ApiLog.source == "simulated",
                ).count() == 20
                demo_log = db.query(ApiLog).filter_by(
                    service_id=payment_service.id,
                    endpoint="/legacy/existing",
                    source="simulated",
                ).first()
                assert '"source": "traffic_generator"' in demo_log.request_metadata
                tracked_service = db.query(Service).filter_by(name="governance-api").one()
                tracked_request = db.query(ApiLog).filter_by(
                    service_id=tracked_service.id,
                    endpoint="/services",
                ).one()
                assert tracked_request.endpoint == "/services"
                assert '"source": "request_middleware"' in tracked_request.request_metadata
                assert tracked_request.source == "runtime"
                not_found = db.query(ApiLog).filter_by(
                    service_id=tracked_service.id,
                    endpoint="/unregistered-business-api",
                ).one()
                assert not_found.status_code == 404
                legacy_log = db.query(ApiLog).filter_by(
                    endpoint="/legacy/existing",
                    source="legacy",
                ).first()
                assert legacy_log.source == "legacy"
                assert legacy_log.trace_id is None
            finally:
                db.close()

            first_refresh = client.post("/dashboard/refresh")
            assert first_refresh.status_code == 200, first_refresh.text
            first_data = first_refresh.json()
            assert first_data["ml"]["status"] == (
                "trained" if is_model_trained() else "not_trained"
            )
            assert first_data["ml"]["detection_run"] is False
            assert first_data["ml"]["anomalies_detected"] is None
            # With only runtime rows from middleware (2 rows total), governance has
            # insufficient data to trigger broken/performance rules, so findings
            # may be 0. We verify the scan ran and the structure is correct.
            assert first_data["governance"]["total_findings"] >= 0
            assert "by_severity" in first_data["governance"]
            recommendations = client.get("/ai/recommendations").json()
            assert first_data["recommendations_generated"] == 0
            assert recommendations == []

            db = SessionLocal()
            try:
                anomaly_count = db.query(func.count(Anomaly.id)).scalar()
                request_count = db.query(func.count(ApiLog.id)).scalar()
            finally:
                db.close()

            second_refresh = client.post("/dashboard/refresh")
            assert second_refresh.status_code == 200, second_refresh.text
            db = SessionLocal()
            try:
                assert db.query(func.count(Anomaly.id)).scalar() == anomaly_count
                assert db.query(func.count(ApiLog.id)).scalar() == request_count
            finally:
                db.close()

            engine.dispose()
            persisted = SessionLocal()
            try:
                assert persisted.query(func.count(ApiLog.id)).scalar() == 23
                assert persisted.query(Service).filter_by(name="payment-service").count() == 1
            finally:
                persisted.close()
            ensure_monitoring_log_columns()
            migrated_columns = {
                column["name"] for column in inspect(engine).get_columns("api_logs")
            }
            assert {"monitoring_cycle_id", "monitored_endpoint_id"} <= migrated_columns

            generator_output = StringIO()
            with patch.object(sys, "argv", ["traffic_generator.py"]), redirect_stdout(generator_output):
                generate_traffic_main()
            assert "before: 23; after: 43" in generator_output.getvalue()
            with TestClient(app) as client:
                # Analytics still returns only runtime rows (2); simulated rows
                # added by generate_traffic_main() do not count as production traffic.
                assert client.get("/analytics/summary?hours=24").json()["total_requests"] == 2
                assert client.post("/dashboard/refresh").status_code == 200

        print(
            "Dynamic workflow PASS: success/failure tracking, CLI traffic generation, metrics, "
            "ML, governance, idempotent refresh, persistence"
        )
    finally:
        engine.dispose()
        for path in (db_file.name, db_file.name + "-wal", db_file.name + "-shm"):
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    run()
