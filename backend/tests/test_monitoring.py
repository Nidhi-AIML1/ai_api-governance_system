"""Verify real endpoint monitoring on a local stub server and isolated SQLite DB."""

import os
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database()

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["MONITORING_MAX_WORKERS"] = "1"
os.environ["MONITORING_ADMIN_TOKEN"] = "monitoring-test-admin"
os.environ["MONITORING_TARGET_TOKEN_TEST"] = "target-test-token"
os.environ["MONITORING_TARGET_TOKEN_MISSING"] = "configured-before-cycle"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from database import SessionLocal, engine
import governance
from main import app
from models import ApiLog, MonitoredEndpoint, MonitoringCycle, Service


class MonitoringHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.2)
            self.respond(200)
        elif self.path == "/client":
            self.respond(429)
        elif self.path == "/server":
            self.respond(503)
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
        elif self.path == "/auth":
            self.respond(204 if self.headers.get("Authorization") == "Bearer target-test-token" else 401)
        else:
            self.respond(200)

    def do_HEAD(self):
        self.respond(200)

    def respond(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, _format, *_args):
        pass


def unused_local_port():
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def run():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MonitoringHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer monitoring-test-admin"}
    try:
        with TestClient(app) as client:
            assert client.post("/monitoring/run").status_code == 401
            service_response = client.post(
                "/services",
                json={"name": "monitoring-test-service", "owner": "test"},
            )
            assert service_response.status_code == 200, service_response.text
            service_id = service_response.json()["id"]

            endpoints = [
                {"name": "healthy-get", "url": f"{base_url}/ok", "method": "GET", "timeout_seconds": 1},
                {"name": "healthy-head", "url": f"{base_url}/head", "method": "HEAD", "timeout_seconds": 1},
                {"name": "client-error", "url": f"{base_url}/client", "method": "GET", "timeout_seconds": 1},
                {"name": "server-error", "url": f"{base_url}/server", "method": "GET", "timeout_seconds": 1},
                {"name": "redirect", "url": f"{base_url}/redirect", "method": "GET", "timeout_seconds": 1},
                {"name": "timeout", "url": f"{base_url}/slow", "method": "GET", "timeout_seconds": 0.1},
                {"name": "connection-error", "url": f"http://127.0.0.1:{unused_local_port()}/closed", "method": "GET", "timeout_seconds": 0.2},
                {"name": "authorized-target", "url": f"{base_url}/auth", "method": "GET", "timeout_seconds": 1, "token_env_var": "MONITORING_TARGET_TOKEN_TEST"},
                {"name": "configuration-error", "url": f"{base_url}/config", "method": "GET", "timeout_seconds": 1, "token_env_var": "MONITORING_TARGET_TOKEN_MISSING"},
            ]
            created = []
            for endpoint in endpoints:
                response = client.post(
                    f"/services/{service_id}/monitored-endpoints",
                    headers=headers,
                    json={"service_id": service_id, **endpoint},
                )
                assert response.status_code == 200, response.text
                created.append(response.json())

            os.environ.pop("MONITORING_TARGET_TOKEN_MISSING")
            disabled_response = client.post(
                f"/services/{service_id}/monitored-endpoints",
                headers=headers,
                json={
                    "service_id": service_id,
                    "name": "disabled-endpoint",
                    "url": f"{base_url}/disabled",
                    "method": "GET",
                    "enabled": False,
                },
            )
            assert disabled_response.status_code == 200, disabled_response.text

            rejected_method = client.post(
                f"/services/{service_id}/monitored-endpoints",
                headers=headers,
                json={
                    "service_id": service_id,
                    "name": "unsafe-post",
                    "url": f"{base_url}/ok",
                    "method": "POST",
                },
            )
            assert rejected_method.status_code == 422, rejected_method.text

            generated_runs = []
            for expected_total in (len(endpoints), len(endpoints) * 2):
                result = client.post("/monitoring/run", headers=headers)
                assert result.status_code == 200, result.text
                cycle = result.json()
                assert cycle["apis_checked"] == len(endpoints), cycle
                assert cycle["configured_endpoints"] == len(endpoints), cycle
                assert cycle["healthy_apis"] == 3, cycle
                assert cycle["failed_apis"] == len(endpoints) - 3, cycle
                results_by_endpoint = {
                    item["endpoint_id"]: item for item in cycle["endpoint_results"]
                }
                assert results_by_endpoint[created[5]["id"]]["outcome"] == "timeout", cycle
                connection_outcome = results_by_endpoint[created[6]["id"]]["outcome"]
                assert connection_outcome in {"connection_error", "timeout"}, cycle
                assert cycle["timeout_apis"] == 1 + (connection_outcome == "timeout"), cycle
                assert cycle["connection_errors"] == (connection_outcome == "connection_error"), cycle
                assert cycle["http_4xx_errors"] == 1, cycle
                assert cycle["http_5xx_errors"] == 1, cycle
                assert cycle["configuration_errors"] == 1, cycle
                assert cycle["last_cycle_timestamp"] is not None
                timestamps = [
                    cycle["started_at"],
                    cycle["completed_at"],
                    cycle["last_cycle_timestamp"],
                    *(item["timestamp"] for item in cycle["endpoint_results"]),
                ]
                for timestamp in timestamps:
                    parsed_timestamp = datetime.fromisoformat(timestamp)
                    assert parsed_timestamp.tzinfo is not None
                    assert parsed_timestamp.utcoffset() == timezone.utc.utcoffset(parsed_timestamp)
                generated_runs.append(cycle)
                db = SessionLocal()
                try:
                    total = db.query(ApiLog).filter(ApiLog.source == "monitoring").count()
                    assert total == expected_total, total
                    rows = (
                        db.query(ApiLog)
                        .filter(ApiLog.monitoring_cycle_id == cycle["cycle_id"])
                        .all()
                    )
                    assert len(rows) == len(endpoints)
                    assert all(row.timestamp is not None for row in rows)
                    assert all(row.response_time_ms >= 0 for row in rows)
                    assert all(row.request_metadata for row in rows)
                    assert all(row.monitored_endpoint_id is not None for row in rows)
                    assert all(row.source == "monitoring" for row in rows)
                    by_name = {
                        item["endpoint_id"]: item for item in cycle["endpoint_results"]
                    }
                    outcomes = {
                        item["outcome"] for item in cycle["endpoint_results"]
                    }
                    assert {
                        "healthy", "http_4xx", "http_5xx", "http_failure",
                        "timeout", "configuration_error",
                    } <= outcomes
                    assert connection_outcome in outcomes
                    assert len(by_name) == len(endpoints)
                    result_by_name = {
                        item["endpoint_id"]: item for item in cycle["endpoint_results"]
                    }
                    assert result_by_name[created[3]["id"]]["status_code"] == 503
                    assert result_by_name[created[5]["id"]]["status_code"] == 598
                    assert result_by_name[created[8]["id"]]["status_code"] == 599
                    assert result_by_name[created[8]["id"]]["outcome"] == "configuration_error"
                finally:
                    db.close()

            history = client.get(
                f"/monitoring/endpoints/{created[0]['id']}/history",
                headers=headers,
            )
            assert history.status_code == 200 and len(history.json()) == 2
            assert all(row["source"] == "monitoring" for row in history.json())
            for row in history.json():
                parsed_timestamp = datetime.fromisoformat(row["timestamp"])
                assert parsed_timestamp.tzinfo is not None
                assert parsed_timestamp.utcoffset() == timezone.utc.utcoffset(parsed_timestamp)
            assert client.get("/monitoring/latest").json()["cycle_id"] == generated_runs[-1]["cycle_id"]

            db = SessionLocal()
            try:
                assert db.query(MonitoringCycle).count() == 2
                assert db.query(MonitoredEndpoint).count() == len(endpoints) + 1
                control_route_logs = db.query(ApiLog).filter(
                    ApiLog.source == "runtime",
                    ApiLog.endpoint.in_([
                        "/monitoring/run",
                        "/monitoring/latest",
                        "/monitoring/endpoints",
                        "/services/{service_id}/monitored-endpoints",
                    ]),
                ).count()
                assert control_route_logs == 0
            finally:
                db.close()

            summary = client.get("/analytics/summary").json()
            assert summary["total_requests"] == 1, summary
            db = SessionLocal()
            try:
                service_names, governance_rows, _, _ = governance._collect(db)
                assert service_id in service_names
                assert not any(
                    row[0] == service_id and row[2] in {"/ok", "/head", "/client", "/server", "/slow", "/auth", "/config"}
                    for row in governance_rows
                )
            finally:
                db.close()

        print(
            "Monitoring PASS: protected configuration/run, safe method validation, GET/HEAD, "
            "2xx/3xx/4xx/5xx, timeout, connection error, bearer env reference, history, "
            "configuration error, source isolation, UTC timestamps, and one persisted event "
            "per enabled endpoint per cycle"
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        engine.dispose()


if __name__ == "__main__":
    run()
