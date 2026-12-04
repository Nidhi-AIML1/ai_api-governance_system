"""Isolated test ensuring seed_presentation.py populates services, ML, AI, and governance."""

import atexit
import os
import shutil
import sys
import tempfile

os.environ["GOVERNANCE_AUTOSCAN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from database_fixture import configure_test_database

configure_test_database()

_models_tmp = tempfile.mkdtemp(prefix="governance-seed-models-")
os.environ["MODEL_STORAGE_DIR"] = _models_tmp
atexit.register(lambda: shutil.rmtree(_models_tmp, ignore_errors=True))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import seed_presentation
from database import SessionLocal, engine
import governance as gov
from models import Anomaly, DetectionRun, MonitoredEndpoint, Recommendation, Service


def run() -> None:
    rc = seed_presentation.main()
    assert rc == 0, f"Expected seed_presentation.main() to return 0, got {rc}"

    db = SessionLocal()
    try:
        assert db.query(Service).count() == 6
        assert db.query(MonitoredEndpoint).count() == 3
        assert db.query(DetectionRun).count() == 1
        assert db.query(Anomaly).count() > 0
        assert db.query(Recommendation).count() == 5
        scan = gov.latest_scan(db)
        assert scan is not None and scan["summary"]["total_findings"] > 0
        assert os.path.exists(os.path.join(_models_tmp, "isolation_forest.pkl"))
    finally:
        db.close()
        engine.dispose()

    print("Seed presentation test PASS")


if __name__ == "__main__":
    run()
