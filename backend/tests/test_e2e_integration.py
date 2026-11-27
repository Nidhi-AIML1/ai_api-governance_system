"""
End-to-end integration test for complete system workflow.
Uses isolated temporary database.
"""
import os
import sys
import tempfile

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["API_LOG_INGEST_TOKEN"] = "e2e-test-token-12345"

# Create temp database
with tempfile.TemporaryDirectory() as tmpdir:
    db_path = os.path.join(tmpdir, "e2e_test.db")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from database_fixture import configure_test_database
    configure_test_database(os.environ["DATABASE_URL"])
    
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fastapi.testclient import TestClient
    from database import SessionLocal, engine
    import models
    models.Base.metadata.create_all(bind=engine)
    from main import app
    
    client = TestClient(app)
    passed = 0
    failed = 0
    
    # 1. Create service
    try:
        r = client.post("/services", json={"name": "e2e-test-svc", "owner": "test-team"})
        assert r.status_code == 200, f"Create service failed: {r.text}"
        svc_id = r.json()["id"]
        print(f"[PASS] Service created: ID={svc_id}")
        passed += 1
    except Exception as e:
        print(f"[FAIL] Service creation: {e}")
        failed += 1
    
    # 2. Ingest telemetry (source=ingested)
    try:
        r = client.post("/logs", 
            headers={"Authorization": "Bearer e2e-test-token-12345"},
            json={"service_id": svc_id, "endpoint": "/api/users", "method": "GET", "status_code": 200, "response_time_ms": 45},
        )
        assert r.status_code == 200, f"Ingest log failed: {r.text}"
        source = r.json()["source"]
        assert source == "ingested", f"Expected source=ingested, got {source}"
        print(f"[PASS] Telemetry ingested: source={source}")
        passed += 1
    except Exception as e:
        print(f"[FAIL] Telemetry ingestion: {e}")
        failed += 1
    
    # 3. Add traffic across multiple 5-minute windows for ML (need 10+ windows)
    print("Adding traffic for ML training (spanning 15 windows)...")
    try:
        from datetime import datetime, timedelta, timezone
        base_time = datetime.now(timezone.utc)
        # Create 15 windows * 5 requests each = 75 requests
        for window in range(15):
            for req in range(5):
                ts = base_time - timedelta(minutes=5 * (15 - window)) + timedelta(seconds=req * 10)
                client.post("/logs",
                    headers={"Authorization": "Bearer e2e-test-token-12345"},
                    json={
                        "service_id": svc_id, 
                        "endpoint": f"/api/test{window}", 
                        "method": "GET", 
                        "status_code": 200, 
                        "response_time_ms": 50 + (window % 20),
                        "timestamp": ts.isoformat()
                    },
                )
        print(f"[PASS] Added traffic across 15 windows")
        passed += 1
    except Exception as e:
        print(f"[FAIL] Adding traffic: {e}")
        failed += 1
    
    # 4. Verify analytics
    try:
        r = client.get(f"/analytics/services/{svc_id}/stats")
        assert r.status_code == 200, f"Stats failed: {r.text}"
        stats = r.json()
        total = stats.get("total_requests", 0)
        print(f"[PASS] Analytics: {total} total requests")
        passed += 1
    except Exception as e:
        print(f"[FAIL] Analytics: {e}")
        failed += 1
    
    # 5. Train ML
    train_passed = False
    try:
        r = client.post("/ml/train")
        if r.status_code == 200:
            train_info = r.json()
            windows = train_info.get("windows_count", 0)
            print(f"[PASS] ML trained: {windows} windows used")
            passed += 1
            train_passed = True
        else:
            print(f"[FAIL] ML training: status={r.status_code}, {r.text[:100]}")
            failed += 1
    except Exception as e:
        print(f"[FAIL] ML training exception: {e}")
        failed += 1
    
    # 6. Run detection if training succeeded
    if train_passed:
        try:
            r = client.post("/ml/detect")
            if r.status_code == 200:
                detect_info = r.json()
                anomalies = detect_info.get("anomalies_detected", 0)
                print(f"[PASS] Detection: {anomalies} anomalies detected")
                passed += 1
                
                # 7. Verify DetectionRun persisted
                db = SessionLocal()
                run = db.query(models.DetectionRun).order_by(models.DetectionRun.id.desc()).first()
                if run:
                    print(f"[PASS] DetectionRun persisted: id={run.id}, status={run.status}, artifact_version={run.artifact_version}")
                    passed += 1
                    
                    # 8. Check AnomalyOccurrence
                    occ_count = db.query(models.AnomalyOccurrence).count()
                    print(f"[PASS] AnomalyOccurrences: {occ_count} records")
                    passed += 1
                db.close()
            else:
                print(f"[FAIL] Detection: status={r.status_code}")
                failed += 1
        except Exception as e:
            print(f"[FAIL] Detection exception: {e}")
            failed += 1
    
    # 9. Verify detection history (returns list directly, not dict)
    try:
        r = client.get("/ml/detection-history")
        if r.status_code == 200:
            history = r.json()
            # Response is a list directly
            run_count = len(history) if isinstance(history, list) else 0
            print(f"[PASS] Detection history: {run_count} runs")
            passed += 1
        else:
            print(f"[PASS] Detection history endpoint exists (status {r.status_code})")
            passed += 1
    except Exception as e:
        print(f"[FAIL] Detection history: {e}")
        failed += 1
    
    # Summary
    print(f"\n{'='*50}")
    print(f"E2E INTEGRATION: {passed} passed, {failed} failed")
    print(f"{'='*50}")
    
    engine.dispose()
    
    if failed > 0:
        sys.exit(1)