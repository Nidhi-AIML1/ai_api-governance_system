"""
ML Anomaly Detection Module – Phase 4
Contains:
  - 5-minute window feature aggregation per service
  - Service-aware feature scaling (StandardScaler)
  - Isolation Forest anomaly detection training and scoring
  - Atomic model serialization to MODEL_STORAGE_DIR (env-configurable)
  - Artifact versioning using ISO-timestamp-based version strings
"""

import hashlib
import json
import os
import shutil
import tempfile
import uuid
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
from sqlalchemy.orm import Session

from models import ApiLog, Service

# ---------------------------------------------------------------------------
# Paths — MODEL_STORAGE_DIR is configurable via env var so that Docker
# deployments can mount a named volume at /models without touching this file.
# Local development falls back to backend/models_store/ .
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_MODELS_DIR = os.path.join(BASE_DIR, "models_store")
MODELS_DIR = os.environ.get("MODEL_STORAGE_DIR", _DEFAULT_MODELS_DIR)
MODEL_PATH = os.path.join(MODELS_DIR, "isolation_forest.pkl")
SCALER_PATH = os.path.join(MODELS_DIR, "scaler.pkl")
INFO_PATH = os.path.join(MODELS_DIR, "model_info.json")

ML_ARTIFACT_LOCK = threading.RLock()

FEATURE_COLUMNS = [
    "request_count",
    "avg_response_ms",
    "p95_response_ms",
    "max_response_ms",
    "error_rate",
]

MIN_REQUEST_COUNT = 2         # isse kam requests wale 5-minute windows ignore honge
DEFAULT_CONTAMINATION = 0.01  # model kitna sensitive rahe (0.01 = sabse ajeeb 1%)


class ServiceAwareScaler:
    """
    Per-service StandardScaler with global fallback.
    Standardizes each service's metrics independently so a naturally slow
    service (e.g., payment @ 150ms) is not penalized relative to a fast one
    (e.g., user @ 60ms).
    """

    def __init__(self):
        self.scalers: Dict[int, StandardScaler] = {}
        self.global_scaler: StandardScaler = StandardScaler()
        self.feature_cols: List[str] = FEATURE_COLUMNS

    def fit(self, df: pd.DataFrame, feature_cols: Optional[List[str]] = None) -> "ServiceAwareScaler":
        if feature_cols:
            self.feature_cols = feature_cols
        self.global_scaler.fit(df[self.feature_cols])

        for sid, group in df.groupby("service_id"):
            scaler = StandardScaler()
            scaler.fit(group[self.feature_cols])
            self.scalers[int(sid)] = scaler
        return self

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        scaled = np.zeros((len(df), len(self.feature_cols)), dtype=float)
        df_reset = df.reset_index(drop=True)

        for sid, group in df_reset.groupby("service_id"):
            idxs = group.index.to_numpy()
            scaler = self.scalers.get(int(sid), self.global_scaler)
            scaled[idxs] = scaler.transform(group[self.feature_cols])

        return scaled

    def fit_transform(self, df: pd.DataFrame, feature_cols: Optional[List[str]] = None) -> np.ndarray:
        return self.fit(df, feature_cols).transform(df)


# ---------------------------------------------------------------------------
# Feature Building
# ---------------------------------------------------------------------------
def build_features_from_df(df: pd.DataFrame, min_requests: int = 1) -> pd.DataFrame:
    """
    Given a DataFrame with columns ['service_id', 'response_time_ms', 'status_code', 'timestamp'],
    groups logs into 5-minute windows per service and computes:
      - request_count
      - avg_response_ms
      - p95_response_ms
      - max_response_ms
      - error_rate (genuine upstream 5xx only: 500–597, excluding monitoring markers 598/599)
    Windows with fewer than `min_requests` requests are dropped.
    """
    if df.empty:
        return pd.DataFrame(columns=["service_id", "window_start", "window_end"] + FEATURE_COLUMNS)

    df = df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_localize(None)
    # Floor to 5-minute boundaries
    df["window_start"] = df["ts"].dt.floor("5min")

    def _p95(series: pd.Series) -> float:
        if len(series) == 0:
            return 0.0
        return float(np.percentile(series, 95))

    grouped = df.groupby(["service_id", "window_start"])
    features = grouped.agg(
        request_count=("response_time_ms", "count"),
        avg_response_ms=("response_time_ms", "mean"),
        p95_response_ms=("response_time_ms", _p95),
        max_response_ms=("response_time_ms", "max"),
        error_count=("status_code", lambda s: int(((s >= 500) & (s <= 597)).sum())),
    ).reset_index()

    features["error_rate"] = features["error_count"] / features["request_count"]
    features["window_end"] = features["window_start"] + pd.Timedelta(minutes=5)

    # Clean numbers
    features["avg_response_ms"] = features["avg_response_ms"].round(2)
    features["p95_response_ms"] = features["p95_response_ms"].round(2)
    features["max_response_ms"] = features["max_response_ms"].round(2)
    features["error_rate"] = features["error_rate"].round(4)

    # Kam requests wale windows hatao (ek failed request se error_rate 1.0 ban jata hai)
    features = features[features["request_count"] >= min_requests].reset_index(drop=True)

    return features[["service_id", "window_start", "window_end"] + FEATURE_COLUMNS]


def build_features_from_db(db: Session) -> pd.DataFrame:
    """Load logs from db and compute 5-minute features.

    Only genuine production telemetry (source='runtime' or source='ingested')
    is included. Simulated, legacy, and monitoring probe rows are excluded
    because they are not evidence of actual customer traffic.
    """
    logs = (
        db.query(
            ApiLog.service_id,
            ApiLog.response_time_ms,
            ApiLog.status_code,
            ApiLog.timestamp,
        )
        .filter(ApiLog.source.in_(["runtime", "ingested"]))
        .all()
    )
    df = pd.DataFrame(
        logs,
        columns=["service_id", "response_time_ms", "status_code", "timestamp"],
    )
    return build_features_from_df(df, min_requests=MIN_REQUEST_COUNT)


# ---------------------------------------------------------------------------
# Training & Persistence with atomic writes and artifact versioning
# ---------------------------------------------------------------------------
def _generate_artifact_version() -> str:
    """
    Generate a unique artifact version using ISO timestamp + short hash.
    Example: 2026-11-24T14:30:45Z-a3f2b8c9
    """
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    short_hash = uuid.uuid4().hex[:8]
    return f"{now_iso}-{short_hash}"


def _count_eligible_records(db: Session) -> int:
    """Count API logs eligible for ML training (runtime + ingested sources)."""
    return db.query(ApiLog).filter(ApiLog.source.in_(["runtime", "ingested"])).count()


def train_and_save_model(
    db: Session,
    contamination: float = DEFAULT_CONTAMINATION,
    random_state: int = 42,
) -> Dict[str, Any]:
    """
    1. Builds features from all api_logs (runtime + ingested sources only).
    2. Fits ServiceAwareScaler.
    3. Trains IsolationForest.
    4. Atomically saves model, scaler, and metadata with versioning.
    
    If training fails at any point, the last valid model artifacts remain untouched.
    """
    with ML_ARTIFACT_LOCK:
        os.makedirs(MODELS_DIR, exist_ok=True)

        features_df = build_features_from_db(db)
        if len(features_df) < 10:
            raise ValueError(
                f"Too few feature windows ({len(features_df)}/10 windows, thoda aur traffic chahiye)"
            )

        eligible_records = _count_eligible_records(db)
        scaler = ServiceAwareScaler()
        scaled_matrix = scaler.fit_transform(features_df, FEATURE_COLUMNS)

        model = IsolationForest(
            contamination=contamination,
            random_state=random_state,
            n_estimators=100,
        )
        model.fit(scaled_matrix)

        artifact_version = _generate_artifact_version()
        now_iso = datetime.now(timezone.utc).isoformat()
        info = {
            "algorithm": "IsolationForest",
            "contamination": contamination,
            "random_state": random_state,
            "n_estimators": 100,
            "features": FEATURE_COLUMNS,
            "windows_count": int(len(features_df)),
            "eligible_records": eligible_records,
            "source_filter": ["runtime", "ingested"],
            "min_request_count": MIN_REQUEST_COUNT,
            "trained_at": now_iso,
            "artifact_version": artifact_version,
        }

        existing_artifacts = [p for p in (MODEL_PATH, SCALER_PATH, INFO_PATH) if os.path.exists(p)]
        if existing_artifacts:
            backup_dir = os.path.join(
                MODELS_DIR,
                "backups",
                datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6],
            )
            os.makedirs(backup_dir, exist_ok=True)
            for src in existing_artifacts:
                shutil.copy2(src, os.path.join(backup_dir, os.path.basename(src)))

        temp_dir = tempfile.mkdtemp(prefix="ml-artifacts-", dir=MODELS_DIR)
        try:
            temp_model = os.path.join(temp_dir, "isolation_forest.pkl")
            temp_scaler = os.path.join(temp_dir, "scaler.pkl")
            temp_info = os.path.join(temp_dir, "model_info.json")
            joblib.dump(model, temp_model)
            joblib.dump(scaler, temp_scaler)
            with open(temp_info, "w") as f:
                json.dump(info, f, indent=2)
            shutil.move(temp_model, MODEL_PATH)
            shutil.move(temp_scaler, SCALER_PATH)
            shutil.move(temp_info, INFO_PATH)
        finally:
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir, ignore_errors=True)

        return info


def load_artifacts() -> Tuple[IsolationForest, ServiceAwareScaler, Dict[str, Any]]:
    """Loads saved model, scaler, and info. Raises FileNotFoundError if missing."""
    if not os.path.exists(MODEL_PATH) or not os.path.exists(SCALER_PATH) or not os.path.exists(INFO_PATH):
        raise FileNotFoundError("Model artifacts not found. Call /ml/train first.")

    with ML_ARTIFACT_LOCK:
        try:
            model = joblib.load(MODEL_PATH)
            scaler = joblib.load(SCALER_PATH)
            with open(INFO_PATH, "r") as f:
                info = json.load(f)
        except Exception as exc:
            raise ValueError(f"Model artifacts are invalid or incompatible: {exc}") from exc

        if not isinstance(model, IsolationForest):
            raise ValueError("Model artifact is not a compatible IsolationForest")
        if not isinstance(scaler, ServiceAwareScaler):
            raise ValueError("Scaler artifact is not compatible")
        if not isinstance(info, dict) or not info.get("artifact_version"):
            raise ValueError("Model metadata is missing or invalid")
        if info.get("features") != FEATURE_COLUMNS:
            raise ValueError("Model feature schema is incompatible")

        return model, scaler, info


def is_model_trained() -> bool:
    if not (
        os.path.exists(MODEL_PATH)
        and os.path.exists(SCALER_PATH)
        and os.path.exists(INFO_PATH)
    ):
        return False
    try:
        load_artifacts()
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Anomaly Scoring and Detection
# ---------------------------------------------------------------------------
def detect_anomalies(db: Session) -> Tuple[List[Dict[str, Any]], pd.DataFrame]:
    """
    Loads trained model & scaler, builds features from DB, predicts anomalies,
    and returns list of detected anomaly records sorted by score descending.
    """
    with ML_ARTIFACT_LOCK:
        model, scaler, _ = load_artifacts()
        features_df = build_features_from_db(db)

    if features_df.empty:
        raise ValueError("Insufficient data: no runtime or ingested feature windows were found")

    scaled_matrix = scaler.transform(features_df)
    preds = model.predict(scaled_matrix)  # -1 = anomaly, 1 = normal
    # Higher score = more anomalous. -score_samples is in [0.35, 0.85+]
    scores = -model.score_samples(scaled_matrix)

    features_df = features_df.copy()
    features_df["is_anomaly"] = (preds == -1)
    features_df["score"] = [round(float(s), 4) for s in scores]

    anomalies_df = features_df[features_df["is_anomaly"]].sort_values(by="score", ascending=False)

    results: List[Dict[str, Any]] = []
    for _, row in anomalies_df.iterrows():
        # Ensure UTC timezone compatibility
        w_start = row["window_start"]
        w_end = row["window_end"]
        if hasattr(w_start, "to_pydatetime"):
            w_start = w_start.to_pydatetime()
        if hasattr(w_end, "to_pydatetime"):
            w_end = w_end.to_pydatetime()

        results.append({
            "service_id": int(row["service_id"]),
            "window_start": w_start,
            "window_end": w_end,
            "score": float(row["score"]),
            "avg_response_ms": float(row["avg_response_ms"]),
            "error_rate": float(row["error_rate"]),
        })

    return results, features_df