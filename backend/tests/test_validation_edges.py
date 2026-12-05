"""Edge-case validation tests for services, logs, monitored endpoints, and analytics."""

import os
import sys

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["MONITORING_ADMIN_TOKEN"] = "validation-edge-admin"
os.environ["API_LOG_INGEST_TOKEN"] = "validation-edge-ingest"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database

configure_test_database()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from database import engine
import models
from main import app

models.Base.metadata.create_all(bind=engine)


def run() -> None:
    admin_headers = {"Authorization": "Bearer validation-edge-admin"}

    with TestClient(app) as client:
        # 1. Empty analytics summary returns zeroed metrics
        empty_summary = client.get("/analytics/summary")
        assert empty_summary.status_code == 200, empty_summary.text
        assert empty_summary.json()["total_requests"] == 0
        assert empty_summary.json()["overall_error_rate"] == 0.0

        # 2. Duplicate service creation returns 400
        first = client.post("/services", json={"name": "edge-order-svc", "owner": "commerce"})
        assert first.status_code == 200, first.text
        svc_id = first.json()["id"]

        dup = client.post("/services", json={"name": "edge-order-svc", "owner": "commerce"})
        assert dup.status_code == 400, f"Expected 400 for duplicate service, got {dup.status_code}"

        # 3. Log source validation (422) and missing log lookup (404)
        bad_source = client.get("/logs", params={"source": "unknown_source"})
        assert bad_source.status_code == 422, bad_source.text

        missing_log = client.get("/logs/999999")
        assert missing_log.status_code == 404, missing_log.text

        # 4. Monitored endpoint safety validation (GET/HEAD only, HTTP(S) only, no creds, valid token prefix)
        bad_method = client.post(
            f"/services/{svc_id}/monitored-endpoints",
            headers=admin_headers,
            json={
                "service_id": svc_id,
                "name": "bad-method",
                "url": "http://127.0.0.1:8001/health",
                "method": "POST",
            },
        )
        assert bad_method.status_code == 422, bad_method.text

        bad_scheme = client.post(
            f"/services/{svc_id}/monitored-endpoints",
            headers=admin_headers,
            json={
                "service_id": svc_id,
                "name": "bad-scheme",
                "url": "ftp://127.0.0.1/health",
                "method": "GET",
            },
        )
        assert bad_scheme.status_code == 422, bad_scheme.text

        bad_creds = client.post(
            f"/services/{svc_id}/monitored-endpoints",
            headers=admin_headers,
            json={
                "service_id": svc_id,
                "name": "bad-creds",
                "url": "http://user:pass@127.0.0.1:8001/health",
                "method": "GET",
            },
        )
        assert bad_creds.status_code == 422, bad_creds.text

        bad_token_prefix = client.post(
            f"/services/{svc_id}/monitored-endpoints",
            headers=admin_headers,
            json={
                "service_id": svc_id,
                "name": "bad-token-var",
                "url": "http://127.0.0.1:8001/health",
                "method": "GET",
                "token_env_var": "SECRET_TOKEN_XYZ",
            },
        )
        assert bad_token_prefix.status_code == 422, bad_token_prefix.text

        # 5. Demo traffic rejects unknown service name with 404
        unknown_demo = client.post("/demo/traffic", params={"count": 10, "service_name": "does-not-exist"})
        assert unknown_demo.status_code == 404, unknown_demo.text

    print("Validation edge-case tests PASS")


if __name__ == "__main__":
    run()
