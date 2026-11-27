"""Verify atomic service registration and preservation of historical records."""

import os
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database()

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["MONITORING_ADMIN_TOKEN"] = "monitoring-registration-test-admin"
os.environ["MONITORING_MAX_WORKERS"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import ai_recommender
from database import SessionLocal, engine
from main import app
from models import Anomaly, ApiLog, MonitoredEndpoint, Service


class RegistrationHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, _format, *_args):
        pass


def run():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RegistrationHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/api"
    headers = {"Authorization": "Bearer monitoring-registration-test-admin"}
    try:
        with TestClient(app) as client:
            payload = {
                "name": "atomic-registration-service",
                "owner": "test-owner",
                "description": "registered with two health checks",
                "base_url": base_url,
                "endpoints": [
                    {
                        "name": "readiness",
                        "health_check_path": "/ready",
                        "method": "GET",
                        "timeout_seconds": 1,
                    },
                    {
                        "name": "liveness",
                        "health_check_path": "/live",
                        "method": "HEAD",
                        "timeout_seconds": 1,
                    },
                ],
            }

            unauthorized = client.post("/monitoring/register", json=payload)
            assert unauthorized.status_code == 401, unauthorized.text
            invalid_method = {
                **payload,
                "name": "invalid-method-service",
                "endpoints": [{**payload["endpoints"][0], "method": "POST"}],
            }
            assert client.post(
                "/monitoring/register", headers=headers, json=invalid_method
            ).status_code == 422
            invalid_path = {
                **payload,
                "name": "invalid-path-service",
                "endpoints": [{**payload["endpoints"][0], "health_check_path": "//other/health"}],
            }
            assert client.post(
                "/monitoring/register", headers=headers, json=invalid_path
            ).status_code == 422

            duplicate_endpoint_names = {
                **payload,
                "name": "registration-rollback-service",
                "endpoints": [
                    payload["endpoints"][0],
                    {**payload["endpoints"][1], "name": payload["endpoints"][0]["name"]},
                ],
            }
            rollback_response = client.post(
                "/monitoring/register",
                headers=headers,
                json=duplicate_endpoint_names,
            )
            assert rollback_response.status_code == 409, rollback_response.text

            db = SessionLocal()
            try:
                assert db.query(Service).filter_by(
                    name="registration-rollback-service"
                ).count() == 0
                assert db.query(MonitoredEndpoint).join(Service).filter(
                    Service.name == "registration-rollback-service"
                ).count() == 0
            finally:
                db.close()

            registration = client.post(
                "/monitoring/register",
                headers=headers,
                json=payload,
            )
            assert registration.status_code == 201, registration.text
            registered = registration.json()
            service = registered["service"]
            endpoints = registered["endpoints"]
            assert service["name"] == payload["name"]
            assert len(endpoints) == 2
            assert {endpoint["url"] for endpoint in endpoints} == {
                f"{base_url}/ready",
                f"{base_url}/live",
            }
            assert all(endpoint["enabled"] for endpoint in endpoints)

            cycle_response = client.post("/monitoring/run", headers=headers)
            assert cycle_response.status_code == 200, cycle_response.text
            cycle = cycle_response.json()
            assert cycle["status"] == "completed", cycle
            assert cycle["configured_endpoints"] == 2, cycle
            assert cycle["apis_checked"] == 2, cycle
            assert all(row["outcome"] == "healthy" for row in cycle["endpoint_results"])
            assert all(row["status_code"] == 200 for row in cycle["endpoint_results"])
            for result in cycle["endpoint_results"]:
                timestamp = datetime.fromisoformat(result["timestamp"])
                assert timestamp.tzinfo is not None
                assert timestamp.utcoffset() == timezone.utc.utcoffset(timestamp)

            db = SessionLocal()
            try:
                monitoring_rows = db.query(ApiLog).filter(
                    ApiLog.monitoring_cycle_id == cycle["cycle_id"]
                ).all()
                assert len(monitoring_rows) == 2
                assert all(row.source == "monitoring" for row in monitoring_rows)
                assert all(row.status_code == 200 for row in monitoring_rows)

                anomaly = Anomaly(
                    service_id=service["id"],
                    window_start=datetime(2026, 11, 25, tzinfo=timezone.utc),
                    window_end=datetime(2026, 11, 25, 0, 5, tzinfo=timezone.utc),
                    score=0.81,
                    avg_response_ms=900,
                    error_rate=0.2,
                    detected_at=datetime(2026, 11, 25, 0, 6, tzinfo=timezone.utc),
                )
                db.add(anomaly)
                db.flush()
                recommendation = ai_recommender.Recommendation(
                    anomaly_id=anomaly.id,
                    service_id=service["id"],
                    source="rule-based",
                    priority="High",
                    summary="Preserve this recommendation",
                    probable_causes='["existing cause"]',
                    impact="existing impact",
                    suggested_fixes='["existing fix"]',
                    created_at=datetime(2026, 11, 25, 0, 7, tzinfo=timezone.utc),
                )
                db.add(recommendation)
                db.commit()
                anomaly_id = anomaly.id
                recommendation_id = recommendation.id
                api_log_count = db.query(ApiLog).count()
                recommendation_snapshot = (
                    recommendation.source,
                    recommendation.priority,
                    recommendation.summary,
                    recommendation.probable_causes,
                    recommendation.impact,
                    recommendation.suggested_fixes,
                    recommendation.created_at,
                )
                anomaly_snapshot = (
                    anomaly.score,
                    anomaly.avg_response_ms,
                    anomaly.error_rate,
                    anomaly.window_start,
                    anomaly.window_end,
                    anomaly.detected_at,
                )
            finally:
                db.close()

            refresh = client.post("/dashboard/refresh")
            assert refresh.status_code == 200, refresh.text
            assert refresh.json()["recommendations_generated"] == 0

            db = SessionLocal()
            try:
                assert db.query(ApiLog).count() == api_log_count
                saved_anomaly = db.get(Anomaly, anomaly_id)
                assert saved_anomaly is not None
                assert (
                    saved_anomaly.score,
                    saved_anomaly.avg_response_ms,
                    saved_anomaly.error_rate,
                    saved_anomaly.window_start,
                    saved_anomaly.window_end,
                    saved_anomaly.detected_at,
                ) == anomaly_snapshot
                saved_recommendation = db.get(
                    ai_recommender.Recommendation, recommendation_id
                )
                assert saved_recommendation is not None
                assert (
                    saved_recommendation.source,
                    saved_recommendation.priority,
                    saved_recommendation.summary,
                    saved_recommendation.probable_causes,
                    saved_recommendation.impact,
                    saved_recommendation.suggested_fixes,
                    saved_recommendation.created_at,
                ) == recommendation_snapshot
                assert db.query(ai_recommender.Recommendation).count() == 1
                assert db.query(Anomaly).count() == 1
            finally:
                db.close()

        print(
            "Monitoring registration PASS: authenticated atomic registration, validation, "
            "rollback, local endpoint checks, monitoring-source persistence, and unchanged "
            "API log/anomaly/recommendation history on dashboard refresh"
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        engine.dispose()


if __name__ == "__main__":
    run()
