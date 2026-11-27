"""
Test historical anomaly preservation across multiple detection runs.

Verifies that:
1. Old anomaly occurrences remain after new detection runs
2. DetectionRun records are never deleted
3. Failed runs don't corrupt history
4. Insufficient_data runs are recorded properly
5. FK relationships remain valid across runs
"""

import os
import sys
from datetime import datetime, timedelta, timezone

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database

configure_test_database()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import SessionLocal, engine
import models
from models import ApiLog, Service, DetectionRun, AnomalyOccurrence
from ml_routes import save_detected_anomalies_with_history

# Ensure all tables exist
models.Base.metadata.create_all(bind=engine)


def _seed_service(db, name="hist-pres-svc"):
    svc = db.query(Service).filter_by(name=name).first()
    if svc is None:
        svc = Service(name=name, owner="test")
        db.add(svc)
        db.flush()
    db.refresh(svc)
    return svc


def _cleanup_test_data(db, service_name_prefix):
    """Clean up test data for a specific service to ensure test isolation."""
    # Find services matching the prefix
    services = db.query(Service).filter(Service.name.like(f"{service_name_prefix}%")).all()
    service_ids = [s.id for s in services]
    
    if not service_ids:
        return
    
    # Clean up in reverse FK dependency order
    db.query(AnomalyOccurrence).filter(AnomalyOccurrence.service_id.in_(service_ids)).delete(synchronize_session=False)
    # Note: DetectionRun doesn't have service_id FK, but occurrences referencing those runs are deleted above
    # We keep DetectionRun records as they may be referenced elsewhere
    db.commit()


# ---------------------------------------------------------------------------
# Test 1: Two consecutive successful runs preserve all occurrences
# ---------------------------------------------------------------------------
def test_two_successful_runs_preserve_history():
    """
    Run detection twice with different anomalies.
    Verify that occurrences from run1 remain after run2.
    """
    db = SessionLocal()
    try:
        svc = _seed_service(db, "hist-svc-1")
        base_time = datetime.now(timezone.utc) - timedelta(hours=4)
        
        # First detection run with 2 anomalies
        run1 = DetectionRun(
            started_at=base_time,
            completed_at=base_time + timedelta(seconds=5),
            status="completed",
            artifact_version="v1",
            windows_analyzed=20,
            anomalies_found=2,
        )
        db.add(run1)
        db.commit()
        db.refresh(run1)
        
        anomalies1 = [
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=10),
                "window_end": base_time + timedelta(minutes=15),
                "score": 0.75,
                "avg_response_ms": 1200.0,
                "error_rate": 0.3,
            },
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=20),
                "window_end": base_time + timedelta(minutes=25),
                "score": 0.68,
                "avg_response_ms": 1100.0,
                "error_rate": 0.25,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies1, run1.id)
        
        occ_count_after_run1 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        assert occ_count_after_run1 == 2, f"Expected 2 occurrences after run1, got {occ_count_after_run1}"
        
        # Second detection run with 3 anomalies (some overlap, some new)
        run2 = DetectionRun(
            started_at=base_time + timedelta(hours=1),
            completed_at=base_time + timedelta(hours=1, seconds=6),
            status="completed",
            artifact_version="v2",
            windows_analyzed=25,
            anomalies_found=3,
        )
        db.add(run2)
        db.commit()
        db.refresh(run2)
        
        anomalies2 = [
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=10),  # same as run1
                "window_end": base_time + timedelta(minutes=15),
                "score": 0.76,  # slightly different score
                "avg_response_ms": 1210.0,
                "error_rate": 0.31,
            },
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=30),  # new
                "window_end": base_time + timedelta(minutes=35),
                "score": 0.70,
                "avg_response_ms": 1300.0,
                "error_rate": 0.4,
            },
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=40),  # new
                "window_end": base_time + timedelta(minutes=45),
                "score": 0.65,
                "avg_response_ms": 1050.0,
                "error_rate": 0.2,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies2, run2.id)
        
        occ_count_after_run2 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        # Should have 2 from run1 + 3 from run2 = 5 total
        assert occ_count_after_run2 == 5, (
            f"Expected 5 total occurrences (2 from run1 + 3 from run2), got {occ_count_after_run2}"
        )
        
        # Verify run1 occurrences still exist
        run1_occurrences = db.query(AnomalyOccurrence).filter_by(detection_run_id=run1.id).count()
        assert run1_occurrences == 2, (
            f"Expected 2 occurrences from run1 to remain, got {run1_occurrences}"
        )
        
        # Verify both detection runs exist
        all_runs = db.query(DetectionRun).all()
        assert len(all_runs) >= 2, f"Expected at least 2 detection runs, got {len(all_runs)}"
        
        print(f"  PASS  Two runs preserved all occurrences: run1={2}, run2={3}, total={occ_count_after_run2}")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test 2: Failed run doesn't corrupt history
# ---------------------------------------------------------------------------
def test_failed_run_preserves_history():
    """
    Run detection successfully, then simulate a failed run.
    Verify that the failed run is recorded but doesn't delete existing occurrences.
    """
    db = SessionLocal()
    try:
        svc = _seed_service(db, "hist-svc-2")
        base_time = datetime.now(timezone.utc) - timedelta(hours=3)
        
        # Successful run with 2 anomalies
        run1 = DetectionRun(
            started_at=base_time,
            completed_at=base_time + timedelta(seconds=4),
            status="completed",
            artifact_version="v1",
            windows_analyzed=15,
            anomalies_found=2,
        )
        db.add(run1)
        db.commit()
        db.refresh(run1)
        
        anomalies1 = [
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=5),
                "window_end": base_time + timedelta(minutes=10),
                "score": 0.72,
                "avg_response_ms": 1150.0,
                "error_rate": 0.28,
            },
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=15),
                "window_end": base_time + timedelta(minutes=20),
                "score": 0.69,
                "avg_response_ms": 1080.0,
                "error_rate": 0.22,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies1, run1.id)
        
        occ_count_after_run1 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        assert occ_count_after_run1 == 2, f"Expected 2 occurrences after run1"
        
        # Failed run (no anomalies saved)
        run2 = DetectionRun(
            started_at=base_time + timedelta(hours=1),
            completed_at=base_time + timedelta(hours=1, seconds=1),
            status="failed",
            error_message="Simulated failure",
        )
        db.add(run2)
        db.commit()
        
        occ_count_after_run2 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        # Failed run should not create or delete occurrences
        assert occ_count_after_run2 == 2, (
            f"Failed run should not change occurrence count, expected 2, got {occ_count_after_run2}"
        )
        
        # Verify failed run is recorded
        failed_run = db.get(DetectionRun, run2.id)
        assert failed_run.status == "failed", f"Failed run status should be 'failed', got {failed_run.status}"
        
        print("  PASS  Failed run recorded without corrupting history")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test 3: Insufficient_data run is recorded properly
# ---------------------------------------------------------------------------
def test_insufficient_data_run_recorded():
    """
    Run detection successfully, then simulate an insufficient_data run.
    Verify that the insufficient_data run is recorded and doesn't affect history.
    """
    db = SessionLocal()
    try:
        svc = _seed_service(db, "hist-svc-3")
        base_time = datetime.now(timezone.utc) - timedelta(hours=2, minutes=30)
        
        # Successful run with 1 anomaly
        run1 = DetectionRun(
            started_at=base_time,
            completed_at=base_time + timedelta(seconds=3),
            status="completed",
            artifact_version="v1",
            windows_analyzed=10,
            anomalies_found=1,
        )
        db.add(run1)
        db.commit()
        db.refresh(run1)
        
        anomalies1 = [
            {
                "service_id": svc.id,
                "window_start": base_time + timedelta(minutes=8),
                "window_end": base_time + timedelta(minutes=13),
                "score": 0.68,
                "avg_response_ms": 950.0,
                "error_rate": 0.18,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies1, run1.id)
        
        occ_count_after_run1 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        assert occ_count_after_run1 == 1, "Expected 1 occurrence after run1"
        
        # Insufficient_data run
        run2 = DetectionRun(
            started_at=base_time + timedelta(hours=1),
            completed_at=base_time + timedelta(hours=1, seconds=1),
            status="insufficient_data",
            error_message="Not enough feature windows",
        )
        db.add(run2)
        db.commit()
        
        occ_count_after_run2 = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        # Insufficient_data run should not change occurrence count
        assert occ_count_after_run2 == 1, (
            f"Insufficient_data run should not change occurrence count, expected 1, got {occ_count_after_run2}"
        )
        
        # Verify run is recorded with correct status
        insuf_run = db.get(DetectionRun, run2.id)
        assert insuf_run.status == "insufficient_data", (
            f"Status should be 'insufficient_data', got {insuf_run.status}"
        )
        
        # Latest successful run should still be run1
        latest_successful = (
            db.query(DetectionRun)
            .filter_by(status="completed")
            .order_by(DetectionRun.completed_at.desc())
            .first()
        )
        assert latest_successful.id == run1.id, (
            f"Latest successful run should be run1 (id={run1.id}), got {latest_successful.id}"
        )
        
        print("  PASS  Insufficient_data run recorded; latest successful run unchanged")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test 4: FK relationships remain valid across runs
# ---------------------------------------------------------------------------
def test_fk_relationships_valid_across_runs():
    """
    Create multiple runs and verify all FK relationships remain valid.
    """
    db = SessionLocal()
    try:
        svc = _seed_service(db, "hist-svc-4")
        base_time = datetime.now(timezone.utc) - timedelta(hours=5)
        
        runs = []
        total_occurrences = 0
        
        # Create 3 detection runs
        for i in range(3):
            run = DetectionRun(
                started_at=base_time + timedelta(hours=i),
                completed_at=base_time + timedelta(hours=i, seconds=4),
                status="completed",
                artifact_version=f"v{i+1}",
                windows_analyzed=10 + i*5,
                anomalies_found=1 + i,
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            runs.append(run)
            
            anomalies = [
                {
                    "service_id": svc.id,
                    "window_start": base_time + timedelta(hours=i, minutes=j*10),
                    "window_end": base_time + timedelta(hours=i, minutes=j*10+5),
                    "score": 0.60 + j*0.05,
                    "avg_response_ms": 1000.0 + j*100,
                    "error_rate": 0.15 + j*0.05,
                }
                for j in range(1 + i)
            ]
            save_detected_anomalies_with_history(db, anomalies, run.id)
            total_occurrences += len(anomalies)
        
        # Verify total occurrence count for this service
        actual_occ_count = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        assert actual_occ_count == total_occurrences, (
            f"Expected {total_occurrences} occurrences, got {actual_occ_count}"
        )
        
        # Verify all FK relationships for this service
        all_occurrences = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).all()
        for occ in all_occurrences:
            # Verify detection_run_id FK
            run = db.get(DetectionRun, occ.detection_run_id)
            assert run is not None, f"Occurrence {occ.id} has invalid detection_run_id {occ.detection_run_id}"
            
            # Verify service_id FK
            service = db.get(Service, occ.service_id)
            assert service is not None, f"Occurrence {occ.id} has invalid service_id {occ.service_id}"
        
        # Verify all detection runs exist
        all_runs = db.query(DetectionRun).filter_by(status="completed").count()
        assert all_runs >= 3, f"Expected at least 3 completed runs, got {all_runs}"
        
        print(f"  PASS  All FK relationships valid across {len(runs)} runs and {total_occurrences} occurrences")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test 5: Repeated detection of same window creates new occurrences
# ---------------------------------------------------------------------------
def test_repeated_detection_creates_new_occurrences():
    """
    Detect the same window in multiple runs.
    Verify that each run creates a new occurrence (no updates).
    """
    db = SessionLocal()
    try:
        svc = _seed_service(db, "hist-svc-5")
        base_time = datetime.now(timezone.utc) - timedelta(hours=6)
        
        window_start = base_time + timedelta(minutes=15)
        window_end = base_time + timedelta(minutes=20)
        
        # Run 1: Detect window
        run1 = DetectionRun(
            started_at=base_time,
            completed_at=base_time + timedelta(seconds=2),
            status="completed",
            artifact_version="v1",
            anomalies_found=1,
        )
        db.add(run1)
        db.commit()
        db.refresh(run1)
        
        anomalies1 = [
            {
                "service_id": svc.id,
                "window_start": window_start,
                "window_end": window_end,
                "score": 0.70,
                "avg_response_ms": 1200.0,
                "error_rate": 0.3,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies1, run1.id)
        
        # Run 2: Detect same window again
        run2 = DetectionRun(
            started_at=base_time + timedelta(hours=1),
            completed_at=base_time + timedelta(hours=1, seconds=2),
            status="completed",
            artifact_version="v2",
            anomalies_found=1,
        )
        db.add(run2)
        db.commit()
        db.refresh(run2)
        
        anomalies2 = [
            {
                "service_id": svc.id,
                "window_start": window_start,  # same window
                "window_end": window_end,
                "score": 0.72,  # slightly different
                "avg_response_ms": 1210.0,
                "error_rate": 0.31,
            },
        ]
        save_detected_anomalies_with_history(db, anomalies2, run2.id)
        
        # Should have 2 occurrences for the same window (from this service only)
        occ_count = db.query(AnomalyOccurrence).filter_by(service_id=svc.id).count()
        assert occ_count == 2, f"Expected 2 occurrences (one per run), got {occ_count}"
        
        # Verify one occurrence per run for this service
        run1_occ = db.query(AnomalyOccurrence).filter_by(detection_run_id=run1.id, service_id=svc.id).count()
        run2_occ = db.query(AnomalyOccurrence).filter_by(detection_run_id=run2.id, service_id=svc.id).count()
        assert run1_occ == 1, f"Expected 1 occurrence for run1, got {run1_occ}"
        assert run2_occ == 1, f"Expected 1 occurrence for run2, got {run2_occ}"
        
        print("  PASS  Repeated detection of same window creates new occurrences (immutable)")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test Runner
# ---------------------------------------------------------------------------
def run():
    tests = [
        ("Two successful runs preserve all occurrences", test_two_successful_runs_preserve_history),
        ("Failed run doesn't corrupt history", test_failed_run_preserves_history),
        ("Insufficient_data run recorded properly", test_insufficient_data_run_recorded),
        ("FK relationships valid across runs", test_fk_relationships_valid_across_runs),
        ("Repeated detection creates new occurrences", test_repeated_detection_creates_new_occurrences),
    ]
    
    passed = failed = 0
    for name, fn in tests:
        try:
            print(f"\n[TEST] {name}")
            fn()
            passed += 1
        except AssertionError as exc:
            print(f"  FAIL: {exc}")
            failed += 1
        except Exception as exc:
            import traceback
            print(f"  ERROR: {exc}")
            traceback.print_exc()
            failed += 1
    
    print(f"\n{'=' * 60}")
    print(f"Historical preservation tests: {passed} passed, {failed} failed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    run()
