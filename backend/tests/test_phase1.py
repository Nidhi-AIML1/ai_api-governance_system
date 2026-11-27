"""Phase 1 ka quick test. Chalane ke liye (backend folder se):  python tests/test_phase1.py"""
import os
import sys
import tempfile

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
# Save original token value for restoration
_original_token = os.environ.get("API_LOG_INGEST_TOKEN")
# Explicitly set test token before any imports
os.environ["API_LOG_INGEST_TOKEN"] = "test-ingest-token-phase1"
db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name.replace("\\", "/")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database(os.environ["DATABASE_URL"])
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient
from database import engine
from main import app

client = TestClient(app)


def run():
    name = "test-service-" + os.urandom(3).hex()
    r = client.post("/services", json={"name": name, "owner": "team-a"})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]

    r = client.post("/services", json={"name": name})
    assert r.status_code == 400  # duplicate nahi banna chahiye

    r = client.post(
        "/logs",
        headers={"Authorization": "Bearer test-ingest-token-phase1"},
        json={"service_id": sid, "endpoint": "/pay", "method": "POST",
              "status_code": 200, "response_time_ms": 120},
    )
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "ingested"
    assert r.json()["trace_id"] is None

    r = client.post(
        "/logs",
        headers={"Authorization": "Bearer test-ingest-token-phase1"},
        json={"service_id": sid, "endpoint": "/pay", "method": "POST",
              "status_code": 200, "response_time_ms": -1},
    )
    assert r.status_code == 422

    r = client.post(
        "/logs",
        headers={"Authorization": "Bearer test-ingest-token-phase1"},
        json={"service_id": 99999, "endpoint": "/x", "method": "GET",
              "status_code": 200, "response_time_ms": 10},
    )
    assert r.status_code == 404  # galat service

    r = client.get("/logs", params={"service_id": sid})
    assert r.status_code == 200 and len(r.json()) == 1

    unauthorized = client.post(
        "/logs",
        json={"service_id": sid, "endpoint": "/pay", "method": "POST",
              "status_code": 200, "response_time_ms": 120},
    )
    assert unauthorized.status_code == 401
    print("Phase 1 tests PASS")
    
    # Cleanup
    engine.dispose()
    for path in (db_file.name, db_file.name + "-wal", db_file.name + "-shm"):
        if os.path.exists(path):
            os.remove(path)
    
    # Restore original token value
    if _original_token is None:
        os.environ.pop("API_LOG_INGEST_TOKEN", None)
    else:
        os.environ["API_LOG_INGEST_TOKEN"] = _original_token


if __name__ == "__main__":
    run()
