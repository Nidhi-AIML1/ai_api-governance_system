"""Dashboard refresh workflow using the existing ML, governance, and AI modules."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import governance as gov
from database import get_db
from ml import is_model_trained
from models import Anomaly

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.post("/refresh")
def refresh_dashboard(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Refresh persisted analytics and governance without rerunning ML reconciliation."""
    ml_status = "trained" if is_model_trained() else "not_trained"

    scan = gov.run_scan(db, trigger="dashboard")

    return {
        "ml": {
            "status": ml_status,
            "detection_run": False,
            "anomalies_detected": None,
            "anomaly_records": db.query(Anomaly).count(),
            "updated_records": 0,
        },
        "governance": {
            "scan_id": scan["scan_id"],
            "total_findings": scan["summary"]["total_findings"],
            "by_severity": scan["summary"]["by_severity"],
        },
        "recommendations_generated": 0,
    }


@router.get("/analytics-only")
def analytics_only(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return current ML and governance state without running a new governance scan.

    This endpoint is used by the frontend 'Refresh Analytics' action, which must
    not require a monitoring admin token and must not trigger a monitoring cycle.
    It reads whatever is already stored (latest governance scan, anomaly count,
    model status, detection history) so the UI can stay current without side-effects.
    """
    from models import DetectionRun
    from ml import load_artifacts
    
    ml_status = "trained" if is_model_trained() else "not_trained"
    anomaly_records = db.query(Anomaly).count()
    
    # Get model info if trained
    model_info = None
    if ml_status == "trained":
        try:
            _, _, model_info = load_artifacts()
        except Exception:
            pass
    
    # Get latest detection run
    latest_detection = (
        db.query(DetectionRun)
        .filter(DetectionRun.status == "completed")
        .order_by(DetectionRun.completed_at.desc())
        .first()
    )
    
    latest_scan = gov.latest_scan(db)

    return {
        "ml": {
            "status": ml_status,
            "anomaly_records": anomaly_records,
            "last_training": model_info.get("trained_at") if model_info else None,
            "eligible_records": model_info.get("eligible_records") if model_info else None,
            "last_detection": latest_detection.completed_at.isoformat() if latest_detection else None,
            "last_detection_anomalies": latest_detection.anomalies_found if latest_detection else None,
        },
        "governance": {
            "scan_id": latest_scan["scan_id"] if latest_scan else None,
            "total_findings": latest_scan["summary"]["total_findings"] if latest_scan else None,
            "by_severity": latest_scan["summary"]["by_severity"] if latest_scan else None,
        },
    }
