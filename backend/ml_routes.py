"""
ML Anomaly Detection Router – Phase 4 + Detection History
Endpoints:
    POST /ml/train
    POST /ml/detect              (preserves historical anomalies, persists detection runs)
    GET  /ml/anomalies?service_id=&limit=
    GET  /ml/model-info
    GET  /ml/detection-history?limit=10
"""

from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database import get_db
from models import Anomaly, AnomalyOccurrence, DetectionRun, Service
from ml import (
    ML_ARTIFACT_LOCK,
    detect_anomalies,
    is_model_trained,
    load_artifacts,
    train_and_save_model,
)
from admin_auth import require_admin_operation

router = APIRouter(prefix="/ml", tags=["ml"])


def _window_key(service_id: int, window_start: datetime) -> tuple[int, datetime]:
    if window_start.tzinfo is not None:
        window_start = window_start.replace(tzinfo=None)
    return service_id, window_start


def save_detected_anomalies_with_history(
    db: Session,
    detected: List[Dict[str, Any]],
    detection_run_id: int,
) -> List[int]:
    """
    Reconcile the anomaly snapshot (legacy Anomaly table for backwards compatibility)
    AND persist immutable AnomalyOccurrence records linked to the detection run.
    
    Historical AnomalyOccurrence records are NEVER deleted.
    The Anomaly table is updated/pruned for quick "latest anomalies" queries.
    """
    # 1. Persist immutable AnomalyOccurrence records for this detection run
    occurrence_ids: List[int] = []
    for item in detected:
        start = item["window_start"]
        end = item["window_end"]
        if hasattr(start, "to_pydatetime"):
            start = start.to_pydatetime()
        if hasattr(end, "to_pydatetime"):
            end = end.to_pydatetime()
        
        occurrence = AnomalyOccurrence(
            detection_run_id=detection_run_id,
            service_id=item["service_id"],
            window_start=start,
            window_end=end,
            score=item["score"],
            avg_response_ms=item["avg_response_ms"],
            error_rate=item["error_rate"],
            detected_at=datetime.now(timezone.utc),
        )
        db.add(occurrence)
        db.flush()
        occurrence_ids.append(occurrence.id)
    
    # 2. Update the legacy Anomaly snapshot table (for backwards compatibility with existing UI/AI code)
    from ai_recommender import Recommendation
    
    existing_rows = db.query(Anomaly).all()
    existing = {
        _window_key(row.service_id, row.window_start): row
        for row in existing_rows
    }
    changed_ids: List[int] = []
    detected_keys = set()
    
    for item in detected:
        start = item["window_start"]
        end = item["window_end"]
        if hasattr(start, "to_pydatetime"):
            start = start.to_pydatetime()
        if hasattr(end, "to_pydatetime"):
            end = end.to_pydatetime()
        key = _window_key(item["service_id"], start)
        detected_keys.add(key)
        row = existing.get(key)
        if row is None:
            row = Anomaly(
                service_id=item["service_id"],
                window_start=start,
                window_end=end,
                score=item["score"],
                avg_response_ms=item["avg_response_ms"],
                error_rate=item["error_rate"],
            )
            db.add(row)
            db.flush()
            existing[key] = row
            changed_ids.append(row.id)
            continue

        updated = (
            row.window_end != end
            or abs(row.score - item["score"]) > 0.0001
            or abs(row.avg_response_ms - item["avg_response_ms"]) > 0.01
            or abs(row.error_rate - item["error_rate"]) > 0.0001
        )
        if updated:
            row.window_end = end
            row.score = item["score"]
            row.avg_response_ms = item["avg_response_ms"]
            row.error_rate = item["error_rate"]
            row.detected_at = datetime.now(timezone.utc)
            changed_ids.append(row.id)

    stale_ids = [
        row.id
        for key, row in existing.items()
        if key not in detected_keys
    ]
    if stale_ids:
        db.query(Recommendation).filter(Recommendation.anomaly_id.in_(stale_ids)).delete(
            synchronize_session=False
        )
        db.query(Anomaly).filter(Anomaly.id.in_(stale_ids)).delete(synchronize_session=False)

    db.commit()
    return changed_ids


@router.post("/train", dependencies=[Depends(require_admin_operation)])
def train(
    contamination: Optional[float] = Query(None, description="Expected proportion of anomalies"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Build 5-minute features from api_logs, train Isolation Forest model,
    save model & scaler to models_store/.
    """
    try:
        if contamination is not None:
            info = train_and_save_model(db, contamination=contamination)
        else:
            info = train_and_save_model(db)
        return {
            "message": "Model trained and saved successfully",
            "windows_used": info["windows_count"],
            "contamination": info["contamination"],
            "trained_at": info["trained_at"],
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Training failed: {e}")


@router.post("/detect", dependencies=[Depends(require_admin_operation)])
def detect(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Run anomaly detection on all log windows, persist immutable detection history,
    and reconcile the anomaly snapshot. Failed or insufficient-data runs are recorded
    but do not replace the latest successful run.
    """
    if not is_model_trained():
        raise HTTPException(
            status_code=400,
            detail="Model has not been trained yet. Please call POST /ml/train first.",
        )

    # Create detection run record
    run = DetectionRun(
        started_at=datetime.now(timezone.utc),
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        with ML_ARTIFACT_LOCK:
            # Load model info to get artifact version
            _, _, info = load_artifacts()
            artifact_version = info.get("artifact_version", "unknown")

            # Run detection
            anomalies, features_df = detect_anomalies(db)

            # Update detection run with success metrics
            run.completed_at = datetime.now(timezone.utc)
            run.status = "completed"
            run.artifact_version = artifact_version
            run.eligible_records = info.get("eligible_records", None)
            run.windows_analyzed = len(features_df)
            run.anomalies_found = len(anomalies)
            db.commit()

            # Persist anomaly occurrences and update snapshot
            changed_ids = save_detected_anomalies_with_history(db, anomalies, run.id)

            return {
                "message": "Anomaly detection completed",
                "detection_run_id": run.id,
                "anomalies_detected": len(anomalies),
                "anomalies_updated": len(changed_ids),
                "windows_analyzed": len(features_df),
            }
    except ValueError as exc:
        # Insufficient data scenario
        db.rollback()
        run = db.query(DetectionRun).filter_by(id=run.id).first()
        if run:
            run.completed_at = datetime.now(timezone.utc)
            run.status = "insufficient_data"
            run.error_message = str(exc)
            db.commit()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        run = db.query(DetectionRun).filter_by(id=run.id).first()
        if run:
            run.completed_at = datetime.now(timezone.utc)
            run.status = "failed"
            run.error_message = str(exc)[:500]
            db.commit()
        raise HTTPException(status_code=500, detail=f"Detection failed: {exc}")


@router.get("/anomalies")
def get_anomalies(
    service_id: Optional[int] = Query(None, description="Filter by service_id"),
    hours: Optional[int] = Query(None, ge=1, le=87600, description="Only return anomalies from the last N hours"),
    limit: int = Query(100, ge=1, le=1000, description="Max anomalies to return"),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """
    List detected anomalies, highest score first.
    Returns clear 400 error if model is not trained yet.
    """
    if not is_model_trained():
        raise HTTPException(
            status_code=400,
            detail="Model has not been trained yet. Please call POST /ml/train first.",
        )

    query = (
        db.query(Anomaly, Service.name.label("service_name"))
        .join(Service, Anomaly.service_id == Service.id)
    )

    if service_id is not None:
        query = query.filter(Anomaly.service_id == service_id)
    if hours is not None:
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        query = query.filter(Anomaly.window_start >= since)

    rows = query.order_by(Anomaly.score.desc()).limit(limit).all()

    results = []
    for anom, sname in rows:
        results.append({
            "id": anom.id,
            "service_id": anom.service_id,
            "service_name": sname,
            "window_start": anom.window_start.isoformat() if anom.window_start else None,
            "window_end": anom.window_end.isoformat() if anom.window_end else None,
            "score": anom.score,
            "avg_response_ms": anom.avg_response_ms,
            "error_rate": anom.error_rate,
            "detected_at": anom.detected_at.isoformat() if anom.detected_at else None,
        })

    return results


@router.get("/model-info")
def get_model_info() -> Dict[str, Any]:
    """
    Returns metadata about the currently trained model:
    training date, number of windows, contamination, features used,
    artifact version, eligible records, source filter.
    """
    if not is_model_trained():
        raise HTTPException(
            status_code=404,
            detail="Model has not been trained yet. Please call POST /ml/train first.",
        )

    _, _, info = load_artifacts()
    return info


@router.get("/detection-history")
def get_detection_history(
    limit: int = Query(10, ge=1, le=100, description="Max detection runs to return"),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """
    List recent detection runs, most recent first.
    Shows status, timestamps, and metrics for each run.
    """
    runs = (
        db.query(DetectionRun)
        .order_by(DetectionRun.started_at.desc())
        .limit(limit)
        .all()
    )
    
    results = []
    for run in runs:
        results.append({
            "id": run.id,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "status": run.status,
            "artifact_version": run.artifact_version,
            "eligible_records": run.eligible_records,
            "windows_analyzed": run.windows_analyzed,
            "anomalies_found": run.anomalies_found,
            "error_message": run.error_message,
        })
    
    return results
