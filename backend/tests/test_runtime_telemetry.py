"""Isolated tests for runtime telemetry capture and log retrieval API."""

import json
import os
import sys
import tempfile

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["API_LOG_INGEST_TOKEN"] = "runtime-test-token"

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
from models import ApiLog, Service


def _log_count(db, **filters):
    return db.query(ApiLog).filter_by(**filters).count()


def run():
    try:
        with TestClient(app) as client:
            # ------------------------------------------------------------------ #
            # 1. Middleware captures a runtime log for a real service request.    #
            #    POST /services is not in the ignore list, so the middleware must  #
            #    write a row with source="runtime".                               #
            # ------------------------------------------------------------------ #
            svc_resp = client.post("/services", json={"name": "runtime-svc-a"})
            assert svc_resp.status_code == 200, svc_resp.text

            db = SessionLocal()
            try:
                log = (
                    db.query(ApiLog)
                    .filter_by(endpoint="/services", method="POST", source="runtime")
                    .order_by(ApiLog.id.desc())
                    .first()
                )
                assert log is not None, "No runtime log written for POST /services"
                assert log.status_code == 200
                assert log.response_time_ms >= 0
            finally:
                db.close()

            print("  PASS  middleware captures runtime log")

            # ------------------------------------------------------------------ #
            # 2. x-monitored-service header routes the log to the named service. #
            # ------------------------------------------------------------------ #
            svc_a_id = svc_resp.json()["id"]
            # Create a second service so the header can target it.
            svc_b_resp = client.post("/services", json={"name": "runtime-svc-b"})
            assert svc_b_resp.status_code == 200, svc_b_resp.text

            # Hit an endpoint that is tracked by the middleware while identifying
            # as runtime-svc-a via the header.
            client.post(
                "/services",
                json={"name": "runtime-svc-header-probe"},
                headers={"x-monitored-service": "runtime-svc-a"},
            )

            db = SessionLocal()
            try:
                svc_a = db.query(Service).filter_by(name="runtime-svc-a").one()
                routed_log = (
                    db.query(ApiLog)
                    .filter_by(service_id=svc_a.id, endpoint="/services", source="runtime")
                    .order_by(ApiLog.id.desc())
                    .first()
                )
                assert routed_log is not None, (
                    "Runtime log not routed to runtime-svc-a via x-monitored-service header"
                )
                meta = json.loads(routed_log.request_metadata)
                assert meta.get("source") == "request_middleware"
            finally:
                db.close()

            print("  PASS  x-monitored-service header routing")

            # ------------------------------------------------------------------ #
            # 3. Requests without x-monitored-service fall back to governance-api #
            # ------------------------------------------------------------------ #
            # We already made requests without the header above; governance-api
            # service must exist and have runtime logs.
            db = SessionLocal()
            try:
                gov_svc = db.query(Service).filter_by(name="governance-api").first()
                assert gov_svc is not None, "governance-api auto-created service not found"
                fallback_count = db.query(ApiLog).filter_by(
                    service_id=gov_svc.id, source="runtime"
                ).count()
                assert fallback_count >= 1, "No fallback runtime logs under governance-api"
            finally:
                db.close()

            print("  PASS  governance-api fallback for requests without x-monitored-service")

            # ------------------------------------------------------------------ #
            # 4. x-request-id propagated into request_metadata.                 #
            # ------------------------------------------------------------------ #
            custom_req_id = "my-custom-request-id-42"
            client.post(
                "/services",
                json={"name": "runtime-svc-req-id-probe"},
                headers={"x-request-id": custom_req_id},
            )

            db = SessionLocal()
            try:
                match = (
                    db.query(ApiLog)
                    .filter(
                        ApiLog.source == "runtime",
                        ApiLog.endpoint == "/services",
                        ApiLog.request_metadata.contains(custom_req_id),
                    )
                    .first()
                )
                assert match is not None, (
                    f"No runtime log found with request_id={custom_req_id!r} in metadata"
                )
                meta = json.loads(match.request_metadata)
                assert meta.get("request_id") == custom_req_id
            finally:
                db.close()

            print("  PASS  x-request-id propagated into request_metadata")

            # ------------------------------------------------------------------ #
            # 5. W3C traceparent header extracts trace_id correctly.             #
            # ------------------------------------------------------------------ #
            # Format: version-traceid-parentid-flags (all hex)
            trace_id_hex = "4bf92f3577b34da6a3ce929d0e0e4736"
            traceparent = f"00-{trace_id_hex}-00f067aa0ba902b7-01"
            client.post(
                "/services",
                json={"name": "runtime-svc-traceparent-probe"},
                headers={"traceparent": traceparent},
            )

            db = SessionLocal()
            try:
                traced_log = (
                    db.query(ApiLog)
                    .filter_by(source="runtime", trace_id=trace_id_hex)
                    .first()
                )
                assert traced_log is not None, (
                    f"No runtime log found with trace_id={trace_id_hex!r}"
                )
            finally:
                db.close()

            print("  PASS  W3C traceparent trace_id extraction")

            # ------------------------------------------------------------------ #
            # 6. Internal/ignored paths produce no new runtime log rows.         #
            # ------------------------------------------------------------------ #
            db = SessionLocal()
            try:
                count_before = db.query(ApiLog).filter_by(source="runtime").count()
            finally:
                db.close()

            ignored_calls = [
                ("GET",  "/services",             {}),
                ("GET",  "/analytics/summary",    {}),
                ("GET",  "/dashboard/analytics-only", {}),
                ("GET",  "/health",               {}),
                ("GET",  "/ml/status",            {}),
                ("GET",  "/ai/recommendations",   {}),
                ("GET",  "/",                     {}),
            ]
            for method, path, params in ignored_calls:
                getattr(client, method.lower())(path, params=params)

            db = SessionLocal()
            try:
                count_after = db.query(ApiLog).filter_by(source="runtime").count()
            finally:
                db.close()

            assert count_after == count_before, (
                f"Ignored paths wrote {count_after - count_before} unexpected runtime log(s)"
            )

            print("  PASS  ignored paths produce no runtime logs")

            # ------------------------------------------------------------------ #
            # 7. GET /logs?source=runtime returns only runtime logs.             #
            # ------------------------------------------------------------------ #
            # Ingest one log so there is at least one "ingested" row to contrast.
            svc_a_id = svc_resp.json()["id"]
            ingest_resp = client.post(
                "/logs",
                headers={"Authorization": "Bearer runtime-test-token"},
                json={
                    "service_id": svc_a_id,
                    "endpoint": "/source-filter-test",
                    "method": "POST",
                    "status_code": 201,
                    "response_time_ms": 55.0,
                },
            )
            assert ingest_resp.status_code == 200, ingest_resp.text

            runtime_logs = client.get("/logs", params={"source": "runtime"})
            assert runtime_logs.status_code == 200, runtime_logs.text
            runtime_data = runtime_logs.json()
            assert len(runtime_data) > 0, "Expected at least one runtime log"
            assert all(r["source"] == "runtime" for r in runtime_data), (
                "GET /logs?source=runtime returned a non-runtime row"
            )

            print("  PASS  GET /logs?source=runtime returns only runtime rows")

            # ------------------------------------------------------------------ #
            # 8. GET /logs?source=ingested returns only ingested logs.           #
            # ------------------------------------------------------------------ #
            ingested_logs = client.get("/logs", params={"source": "ingested"})
            assert ingested_logs.status_code == 200, ingested_logs.text
            ingested_data = ingested_logs.json()
            assert len(ingested_data) >= 1, "Expected at least one ingested log"
            assert all(r["source"] == "ingested" for r in ingested_data), (
                "GET /logs?source=ingested returned a non-ingested row"
            )

            print("  PASS  GET /logs?source=ingested returns only ingested rows")

            # ------------------------------------------------------------------ #
            # 9. GET /logs?source=<invalid> returns 422 with a clear message.    #
            # ------------------------------------------------------------------ #
            bad_source = client.get("/logs", params={"source": "fabricated"})
            assert bad_source.status_code == 422, (
                f"Expected 422 for invalid source, got {bad_source.status_code}"
            )
            detail = bad_source.json().get("detail", "")
            assert "fabricated" in detail, f"Error detail does not name the bad value: {detail!r}"
            assert any(v in detail for v in ("runtime", "ingested")), (
                f"Error detail does not list allowed values: {detail!r}"
            )

            print("  PASS  GET /logs?source=<invalid> returns 422 with clear message")

            # ------------------------------------------------------------------ #
            # 10. GET /logs/{id} returns the correct log record.                 #
            # ------------------------------------------------------------------ #
            ingested_log = ingested_data[0]
            log_id = ingested_log["id"]
            single = client.get(f"/logs/{log_id}")
            assert single.status_code == 200, single.text
            single_data = single.json()
            assert single_data["id"] == log_id
            assert single_data["endpoint"] == ingested_log["endpoint"]
            assert single_data["source"] == "ingested"
            # response_model=LogOut: must not expose raw request_metadata or
            # any auth/secret fields; check that the schema fields are present
            # and no bearer token or auth header value appears in the response.
            raw_text = single.text
            assert "Bearer" not in raw_text, "Response must not contain auth tokens"
            assert "runtime-test-token" not in raw_text, "Ingest token must not appear in log response"
            for field in ("id", "service_id", "endpoint", "method", "status_code",
                          "response_time_ms", "source"):
                assert field in single_data, f"Expected field {field!r} missing from GET /logs/{{id}}"

            print("  PASS  GET /logs/{id} returns correct record without sensitive headers")

            # ------------------------------------------------------------------ #
            # 11. GET /logs/{id} returns 404 for a nonexistent ID.               #
            # ------------------------------------------------------------------ #
            missing = client.get("/logs/9999999")
            assert missing.status_code == 404, (
                f"Expected 404 for nonexistent log id, got {missing.status_code}"
            )

            print("  PASS  GET /logs/{id} returns 404 for nonexistent ID")

            # ------------------------------------------------------------------ #
            # 12. GET /logs backward compatibility: no source param still works. #
            # ------------------------------------------------------------------ #
            all_logs = client.get("/logs")
            assert all_logs.status_code == 200, all_logs.text
            all_data = all_logs.json()
            sources_present = {r["source"] for r in all_data}
            assert len(sources_present) >= 2, (
                f"Expected mixed sources without filter, got: {sources_present}"
            )

            print("  PASS  GET /logs without source param returns all sources (backward compat)")

        print(
            "\nRuntime telemetry PASS: middleware capture, header routing, governance-api "
            "fallback, request-id/traceparent propagation, ignored-path filter, "
            "source filter, source validation, single-log retrieval, 404 handling, "
            "backward compatibility"
        )
    finally:
        engine.dispose()
        for path in (db_file.name, db_file.name + "-wal", db_file.name + "-shm"):
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    run()
