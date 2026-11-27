"""
Comprehensive tests for source filtering and 598/599 exclusion across
ML, Analytics, Governance, Graph, and AI Recommender modules.

All tests run against an isolated SQLite database; the checked-in governance.db
is never touched.
"""

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database
configure_test_database()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from sqlalchemy import func

from database import SessionLocal, engine
import models  # ensure all table classes are imported before create_all
import governance  # registers GovernanceScan, ApiCatalogEntry, DocumentedDependency tables
import ai_recommender  # registers Recommendation table
models.Base.metadata.create_all(bind=engine)

from ml import build_features_from_db, build_features_from_df
from models import ApiLog, Service
from governance import endpoint_stats, _collect
from graph import _build_graph
from ai_recommender import build_context

# Unique run prefix ensures services created in one test run never collide
# with rows from a previous run sharing the same temp DB.
_RUN_ID = uuid.uuid4().hex[:8]


def _add_log(db, service_id, source, status_code, response_time_ms, endpoint="/test",
             method="GET", caller_service_id=None, timestamp=None):
    """Helper to insert a single log row."""
    if timestamp is None:
        timestamp = datetime.now(timezone.utc)
    db.add(ApiLog(
        service_id=service_id,
        caller_service_id=caller_service_id,
        endpoint=endpoint,
        method=method,
        status_code=status_code,
        response_time_ms=response_time_ms,
        timestamp=timestamp,
        source=source,
        request_metadata=json.dumps({"source": f"test_{source}"}),
    ))
    db.commit()


def _seed_service(db, name="ml-src-test-svc"):
    full_name = f"{_RUN_ID}-{name}"
    svc = db.query(Service).filter_by(name=full_name).first()
    if svc is None:
        svc = Service(name=full_name, owner="test")
        db.add(svc)
        db.flush()
    db.refresh(svc)
    return svc


# ---------------------------------------------------------------------------
# ML Module Tests
# ---------------------------------------------------------------------------

def test_build_features_from_db_excludes_simulated():
    """build_features_from_db must exclude source='simulated' logs."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "ml-simulated-test")
        # Align to 5-minute boundary to ensure all logs land in same window
        base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        
        # 5 runtime logs
        for i in range(5):
            _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base + timedelta(seconds=i * 30))
        
        # 5 simulated logs in the same window — must be excluded
        for i in range(5):
            _add_log(db, svc.id, "simulated", 500, 5000.0, timestamp=base + timedelta(seconds=i * 10))
        
        features = build_features_from_db(db)
        svc_features = features[features["service_id"] == svc.id]
        
        assert not svc_features.empty, "Expected at least one feature window"
        for _, row in svc_features.iterrows():
            assert row["request_count"] == 5, f"Expected 5 runtime requests, got {row['request_count']}"
            assert row["avg_response_ms"] == 100.0, (
                f"Simulated rows leaked: avg_response_ms={row['avg_response_ms']}"
            )
            assert row["error_rate"] == 0.0, f"Simulated 500s leaked: error_rate={row['error_rate']}"
        
        print("  PASS  build_features_from_db excludes source='simulated'")
    finally:
        db.close()


def test_build_features_from_db_excludes_legacy():
    """build_features_from_db must exclude source='legacy' logs."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "ml-legacy-test")
        # Align to 5-minute boundary to ensure all logs land in same window
        base = datetime.now(timezone.utc).replace(minute=5, second=0, microsecond=0)
        
        # 4 ingested logs
        for i in range(4):
            _add_log(db, svc.id, "ingested", 200, 150.0, timestamp=base + timedelta(seconds=i * 30))
        
        # 4 legacy logs in the same window — must be excluded
        for i in range(4):
            _add_log(db, svc.id, "legacy", 503, 8000.0, timestamp=base + timedelta(seconds=i * 10))
        
        features = build_features_from_db(db)
        svc_features = features[features["service_id"] == svc.id]
        
        assert not svc_features.empty, "Expected at least one feature window"
        for _, row in svc_features.iterrows():
            assert row["request_count"] == 4, f"Expected 4 ingested requests, got {row['request_count']}"
            assert row["avg_response_ms"] == 150.0, (
                f"Legacy rows leaked: avg_response_ms={row['avg_response_ms']}"
            )
            assert row["error_rate"] == 0.0, f"Legacy 503s leaked: error_rate={row['error_rate']}"
        
        print("  PASS  build_features_from_db excludes source='legacy'")
    finally:
        db.close()


def test_build_features_from_db_excludes_monitoring():
    """build_features_from_db must exclude source='monitoring' logs."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "ml-monitoring-test")
        # Align to 5-minute boundary to ensure all logs land in same window
        base = datetime.now(timezone.utc).replace(minute=10, second=0, microsecond=0)
        
        # 3 runtime logs
        for i in range(3):
            _add_log(db, svc.id, "runtime", 200, 80.0, timestamp=base + timedelta(seconds=i * 30))
        
        # 10 monitoring logs in the same window — must be excluded
        for i in range(10):
            _add_log(db, svc.id, "monitoring", 598, 1000.0, timestamp=base + timedelta(seconds=i * 5))
        
        features = build_features_from_db(db)
        svc_features = features[features["service_id"] == svc.id]
        
        assert not svc_features.empty, "Expected at least one feature window"
        for _, row in svc_features.iterrows():
            assert row["request_count"] == 3, f"Expected 3 runtime requests, got {row['request_count']}"
            assert row["avg_response_ms"] == 80.0, (
                f"Monitoring rows leaked: avg_response_ms={row['avg_response_ms']}"
            )
            assert row["error_rate"] == 0.0, f"Monitoring 598s leaked: error_rate={row['error_rate']}"
        
        print("  PASS  build_features_from_db excludes source='monitoring'")
    finally:
        db.close()


def test_build_features_from_db_includes_runtime_and_ingested():
    """build_features_from_db must include both source='runtime' and source='ingested' logs."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "ml-allowlist-test")
        # Align to 5-minute boundary to ensure all logs land in same window
        base = datetime.now(timezone.utc).replace(minute=15, second=0, microsecond=0)
        
        # 2 runtime + 2 ingested = 4 total
        _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base + timedelta(seconds=10))
        _add_log(db, svc.id, "runtime", 200, 110.0, timestamp=base + timedelta(seconds=20))
        _add_log(db, svc.id, "ingested", 200, 120.0, timestamp=base + timedelta(seconds=30))
        _add_log(db, svc.id, "ingested", 200, 130.0, timestamp=base + timedelta(seconds=40))
        
        features = build_features_from_db(db)
        svc_features = features[features["service_id"] == svc.id]
        
        assert not svc_features.empty, "Expected at least one feature window"
        for _, row in svc_features.iterrows():
            assert row["request_count"] == 4, (
                f"Expected 4 requests (2 runtime + 2 ingested), got {row['request_count']}"
            )
            expected_avg = (100.0 + 110.0 + 120.0 + 130.0) / 4
            assert abs(row["avg_response_ms"] - expected_avg) < 0.1, (
                f"Expected avg ~{expected_avg}, got {row['avg_response_ms']}"
            )
        
        print("  PASS  build_features_from_db includes runtime and ingested")
    finally:
        db.close()


def test_build_features_from_df_excludes_598_from_error_count():
    """build_features_from_df must exclude status_code=598 from error_count."""
    t0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    rows = [
        {"service_id": 1, "response_time_ms": 100.0, "status_code": 200, "timestamp": t0},
        {"service_id": 1, "response_time_ms": 110.0, "status_code": 500, "timestamp": t0 + timedelta(seconds=10)},
        {"service_id": 1, "response_time_ms": 120.0, "status_code": 598, "timestamp": t0 + timedelta(seconds=20)},
        {"service_id": 1, "response_time_ms": 130.0, "status_code": 200, "timestamp": t0 + timedelta(seconds=30)},
    ]
    df = pd.DataFrame(rows)
    features = build_features_from_df(df)
    
    assert len(features) == 1, f"Expected 1 window, got {len(features)}"
    w = features.iloc[0]
    assert w["request_count"] == 4
    assert w["error_rate"] == 0.25, f"598 was counted as error: error_rate={w['error_rate']}"
    
    print("  PASS  build_features_from_df excludes 598 from error_count")


def test_build_features_from_df_excludes_599_from_error_count():
    """build_features_from_df must exclude status_code=599 from error_count."""
    t0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    rows = [
        {"service_id": 1, "response_time_ms": 100.0, "status_code": 200, "timestamp": t0},
        {"service_id": 1, "response_time_ms": 110.0, "status_code": 503, "timestamp": t0 + timedelta(seconds=10)},
        {"service_id": 1, "response_time_ms": 120.0, "status_code": 599, "timestamp": t0 + timedelta(seconds=20)},
        {"service_id": 1, "response_time_ms": 130.0, "status_code": 200, "timestamp": t0 + timedelta(seconds=30)},
    ]
    df = pd.DataFrame(rows)
    features = build_features_from_df(df)
    
    assert len(features) == 1, f"Expected 1 window, got {len(features)}"
    w = features.iloc[0]
    assert w["request_count"] == 4
    assert w["error_rate"] == 0.25, f"599 was counted as error: error_rate={w['error_rate']}"
    
    print("  PASS  build_features_from_df excludes 599 from error_count")


def test_build_features_from_df_includes_500_to_597():
    """build_features_from_df must count genuine 5xx errors (500–597) correctly."""
    t0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    rows = [
        {"service_id": 1, "response_time_ms": 100.0, "status_code": 200, "timestamp": t0},
        {"service_id": 1, "response_time_ms": 110.0, "status_code": 500, "timestamp": t0 + timedelta(seconds=10)},
        {"service_id": 1, "response_time_ms": 120.0, "status_code": 503, "timestamp": t0 + timedelta(seconds=20)},
        {"service_id": 1, "response_time_ms": 130.0, "status_code": 597, "timestamp": t0 + timedelta(seconds=30)},
        {"service_id": 1, "response_time_ms": 140.0, "status_code": 598, "timestamp": t0 + timedelta(seconds=40)},
        {"service_id": 1, "response_time_ms": 150.0, "status_code": 599, "timestamp": t0 + timedelta(seconds=50)},
    ]
    df = pd.DataFrame(rows)
    features = build_features_from_df(df)
    
    assert len(features) == 1, f"Expected 1 window, got {len(features)}"
    w = features.iloc[0]
    assert w["request_count"] == 6
    # 500, 503, 597 counted (3 genuine errors); 598, 599 excluded
    assert abs(w["error_rate"] - 0.5) < 0.0001, (
        f"Expected error_rate=0.5 (3 genuine errors / 6 calls), got {w['error_rate']}"
    )
    
    print("  PASS  build_features_from_df includes 500–597 in error_count")


# ---------------------------------------------------------------------------
# Analytics Module Tests
# ---------------------------------------------------------------------------

def test_analytics_summary_excludes_598_599():
    """Analytics /services/{id}/stats endpoint must exclude 598/599 from error rate."""
    from fastapi.testclient import TestClient
    from main import app

    db = SessionLocal()
    try:
        svc = _seed_service(db, "analytics-598-test")
        base = datetime.now(timezone.utc) - timedelta(hours=1)

        _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base)
        _add_log(db, svc.id, "runtime", 500, 200.0, timestamp=base + timedelta(seconds=10))
        _add_log(db, svc.id, "runtime", 598, 300.0, timestamp=base + timedelta(seconds=20))
        _add_log(db, svc.id, "runtime", 599, 400.0, timestamp=base + timedelta(seconds=30))
        svc_id = svc.id
    finally:
        db.close()

    with TestClient(app) as client:
        r = client.get(f"/analytics/services/{svc_id}/stats", params={"hours": 24})
        assert r.status_code == 200, r.text
        data = r.json()
        # 4 requests total, only 1 genuine error (500); 598 and 599 excluded
        assert data["total_requests"] == 4, (
            f"Expected 4 total requests, got {data['total_requests']}"
        )
        assert data["error_rate"] == 0.25, (
            f"Expected error_rate=0.25 (1/4), got {data['error_rate']}"
        )

    print("  PASS  Analytics /services/{id}/stats excludes 598/599 from error rate")


# ---------------------------------------------------------------------------
# Governance Module Tests
# ---------------------------------------------------------------------------

def test_governance_endpoint_stats_excludes_simulated_legacy_monitoring():
    """Governance endpoint_stats must use only runtime and ingested sources."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "gov-src-test")
        base = datetime.now(timezone.utc) - timedelta(hours=1)

        # 2 runtime + 2 ingested = 4 production
        _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base)
        _add_log(db, svc.id, "runtime", 200, 110.0, timestamp=base + timedelta(seconds=10))
        _add_log(db, svc.id, "ingested", 200, 120.0, timestamp=base + timedelta(seconds=20))
        _add_log(db, svc.id, "ingested", 200, 130.0, timestamp=base + timedelta(seconds=30))

        # Noise: simulated, legacy, monitoring — must be excluded
        _add_log(db, svc.id, "simulated", 500, 5000.0, timestamp=base + timedelta(seconds=40))
        _add_log(db, svc.id, "legacy", 503, 6000.0, timestamp=base + timedelta(seconds=50))
        _add_log(db, svc.id, "monitoring", 598, 7000.0, timestamp=base + timedelta(seconds=60))

        # Build stats using _collect which filters the whole DB; then narrow to our service
        names, rows, _, _ = _collect(db)
        svc_id = svc.id
    finally:
        db.close()

    # Filter stats to only the service under test
    stats = endpoint_stats(rows)
    key = (svc_id, "/test", "GET")

    assert key in stats, f"Expected stats for key {key}"
    s = stats[key]
    assert s["calls"] == 4, f"Expected 4 production calls, got {s['calls']}"
    assert s["avg_ms"] == 115.0, f"Non-production rows leaked: avg_ms={s['avg_ms']}"
    assert s["error_rate"] == 0.0, f"Non-production errors leaked: error_rate={s['error_rate']}"

    print("  PASS  Governance endpoint_stats excludes simulated/legacy/monitoring")


def test_governance_endpoint_stats_excludes_598_599_from_errors():
    """Governance endpoint_stats must exclude 598/599 from error_rate calculation."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "gov-598-test")
        base = datetime.now(timezone.utc) - timedelta(hours=1)

        _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base)
        _add_log(db, svc.id, "runtime", 500, 200.0, timestamp=base + timedelta(seconds=10))
        _add_log(db, svc.id, "runtime", 503, 300.0, timestamp=base + timedelta(seconds=20))
        _add_log(db, svc.id, "runtime", 598, 400.0, timestamp=base + timedelta(seconds=30))
        _add_log(db, svc.id, "runtime", 599, 500.0, timestamp=base + timedelta(seconds=40))

        names, rows, _, _ = _collect(db)
        svc_id = svc.id
    finally:
        db.close()

    stats = endpoint_stats(rows)
    key = (svc_id, "/test", "GET")

    assert key in stats, f"Expected stats for key {key}"
    s = stats[key]
    assert s["calls"] == 5
    # 2 genuine errors (500, 503), 2 monitoring markers (598, 599) excluded
    assert abs(s["error_rate"] - 0.4) < 0.0001, (
        f"Expected error_rate=0.4 (2 genuine errors / 5 calls), got {s['error_rate']}"
    )

    print("  PASS  Governance endpoint_stats excludes 598/599 from errors")


# ---------------------------------------------------------------------------
# Graph Module Tests
# ---------------------------------------------------------------------------

def test_graph_build_excludes_monitoring_and_598_599():
    """Graph _build_graph must exclude monitoring source and 598/599 from error counts."""
    db = SessionLocal()
    try:
        svc_a = _seed_service(db, "graph-svc-a")
        svc_b = _seed_service(db, "graph-svc-b")
        base = datetime.now(timezone.utc) - timedelta(hours=1)
        
        # svc_a calls svc_b: 3 runtime + 1 monitoring
        for i in range(3):
            _add_log(
                db, svc_b.id, "runtime", 200 if i < 2 else 500, 100.0,
                endpoint="/b", caller_service_id=svc_a.id,
                timestamp=base + timedelta(seconds=i * 30),
            )
        # monitoring call with 598 — must be excluded from edge
        _add_log(
            db, svc_b.id, "monitoring", 598, 1000.0,
            endpoint="/b", caller_service_id=svc_a.id,
            timestamp=base + timedelta(seconds=100),
        )
        
        # Need trace_id for the graph to include the edge
        db.query(ApiLog).filter(
            ApiLog.source == "runtime",
            ApiLog.caller_service_id == svc_a.id,
        ).update({"trace_id": "test-trace-123"}, synchronize_session=False)
        db.commit()
        
        G, id_name = _build_graph(db)
        
        # Edge from svc_a -> svc_b must exist
        assert G.has_edge(svc_a.id, svc_b.id), "Expected edge from graph-svc-a to graph-svc-b"
        edge_data = G[svc_a.id][svc_b.id]
        
        # Only 3 runtime calls counted (monitoring excluded)
        assert edge_data["call_count"] == 3, f"Expected 3 calls, got {edge_data['call_count']}"
        # 1 genuine error (500) out of 3 → error_rate ≈ 0.333; 598 excluded
        assert abs(edge_data["error_rate"] - 0.3333) < 0.01, (
            f"Expected error_rate ~0.33 (1 genuine error / 3 calls), got {edge_data['error_rate']}"
        )
        
        print("  PASS  Graph _build_graph excludes monitoring and 598/599")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# AI Recommender Module Tests
# ---------------------------------------------------------------------------

def test_ai_recommender_baseline_excludes_monitoring_and_598_599():
    """AI recommender baseline query must exclude monitoring source and 598/599 from error count."""
    db = SessionLocal()
    try:
        svc = _seed_service(db, "ai-rec-test")
        base = datetime.now(timezone.utc) - timedelta(hours=2)
        
        # 10 runtime logs: 8 success, 2 genuine errors
        for i in range(8):
            _add_log(db, svc.id, "runtime", 200, 100.0, timestamp=base + timedelta(minutes=i))
        _add_log(db, svc.id, "runtime", 500, 200.0, timestamp=base + timedelta(minutes=10))
        _add_log(db, svc.id, "runtime", 503, 300.0, timestamp=base + timedelta(minutes=11))
        
        # 5 monitoring logs with 598/599 — must be excluded
        for i in range(3):
            _add_log(db, svc.id, "monitoring", 598, 1000.0, timestamp=base + timedelta(minutes=12 + i))
        for i in range(2):
            _add_log(db, svc.id, "monitoring", 599, 2000.0, timestamp=base + timedelta(minutes=15 + i))
        
        # Create a fake anomaly dict
        anomaly = {
            "id": 1,
            "service_id": svc.id,
            "window_start": base + timedelta(hours=1),
            "window_end": base + timedelta(hours=1, minutes=5),
            "score": 0.75,
            "avg_response_ms": 500.0,
            "error_rate": 0.5,
        }
        
        ctx = build_context(db, anomaly)
        
        # Baseline should reflect only 10 runtime logs (2 errors out of 10 = 20%)
        assert ctx["normal"]["error_rate_pct"] == 20.0, (
            f"Expected baseline error_rate_pct=20.0, got {ctx['normal']['error_rate_pct']}"
        )
        
        print("  PASS  AI recommender baseline excludes monitoring and 598/599")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------

def run():
    tests = [
        ("ML: build_features_from_db excludes source='simulated'", test_build_features_from_db_excludes_simulated),
        ("ML: build_features_from_db excludes source='legacy'", test_build_features_from_db_excludes_legacy),
        ("ML: build_features_from_db excludes source='monitoring'", test_build_features_from_db_excludes_monitoring),
        ("ML: build_features_from_db includes runtime and ingested", test_build_features_from_db_includes_runtime_and_ingested),
        ("ML: build_features_from_df excludes 598 from error_count", test_build_features_from_df_excludes_598_from_error_count),
        ("ML: build_features_from_df excludes 599 from error_count", test_build_features_from_df_excludes_599_from_error_count),
        ("ML: build_features_from_df includes 500–597 in error_count", test_build_features_from_df_includes_500_to_597),
        ("Analytics: /services/{id}/stats excludes 598/599 from error rate", test_analytics_summary_excludes_598_599),
        ("Governance: endpoint_stats excludes simulated/legacy/monitoring", test_governance_endpoint_stats_excludes_simulated_legacy_monitoring),
        ("Governance: endpoint_stats excludes 598/599 from errors", test_governance_endpoint_stats_excludes_598_599_from_errors),
        ("Graph: _build_graph excludes monitoring and 598/599", test_graph_build_excludes_monitoring_and_598_599),
        ("AI Recommender: baseline excludes monitoring and 598/599", test_ai_recommender_baseline_excludes_monitoring_and_598_599),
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
    print(f"ML source exclusion tests: {passed} passed, {failed} failed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    run()
