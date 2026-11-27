from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text, UniqueConstraint
from database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Service(Base):
    __tablename__ = "services"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, nullable=False)
    owner = Column(String)
    description = Column(String)
    created_at = Column(DateTime, default=utcnow)


class ApiLog(Base):
    __tablename__ = "api_logs"
    id = Column(Integer, primary_key=True, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False, index=True)
    # Phase 3 (dependency graph) mein ye kaam aayega: kaun kisko call kar raha hai
    caller_service_id = Column(Integer, ForeignKey("services.id"), nullable=True)
    endpoint = Column(String, nullable=False)
    method = Column(String, nullable=False)
    status_code = Column(Integer, nullable=False)
    response_time_ms = Column(Float, nullable=False)
    timestamp = Column(DateTime, default=utcnow, index=True)
    trace_id = Column(String(128), nullable=True, index=True)
    source = Column(String(32), nullable=False, default="legacy", server_default="legacy")
    request_metadata = Column(Text, nullable=True)
    monitoring_cycle_id = Column(String(36), nullable=True, index=True)
    monitored_endpoint_id = Column(Integer, nullable=True)


class MonitoredEndpoint(Base):
    __tablename__ = "monitored_endpoints"
    __table_args__ = (
        UniqueConstraint("service_id", "name", name="uq_monitored_endpoint_service_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    url = Column(String(2048), nullable=False)
    method = Column(String(8), nullable=False, default="GET")
    timeout_seconds = Column(Float, nullable=False, default=5.0)
    token_env_var = Column(String(128), nullable=True)
    enabled = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class MonitoringCycle(Base):
    __tablename__ = "monitoring_cycles"

    id = Column(String(36), primary_key=True)
    started_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    completed_at = Column(DateTime, nullable=True)
    configured_count = Column(Integer, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="running")


class Anomaly(Base):
    __tablename__ = "anomalies"
    id = Column(Integer, primary_key=True, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False, index=True)
    window_start = Column(DateTime, nullable=False, index=True)
    window_end = Column(DateTime, nullable=False)
    score = Column(Float, nullable=False)
    avg_response_ms = Column(Float, nullable=False)
    error_rate = Column(Float, nullable=False)
    detected_at = Column(DateTime, default=utcnow)


class DetectionRun(Base):
    """
    Immutable history of every anomaly detection execution.
    Each run produces zero or more AnomalyOccurrence records.
    """
    __tablename__ = "detection_runs"
    id = Column(Integer, primary_key=True, index=True)
    started_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    completed_at = Column(DateTime, nullable=True)
    status = Column(String(32), nullable=False)  # running, completed, failed, insufficient_data
    artifact_version = Column(String(64), nullable=True)
    eligible_records = Column(Integer, nullable=True)
    windows_analyzed = Column(Integer, nullable=True)
    anomalies_found = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)


class AnomalyOccurrence(Base):
    """
    Immutable record of an anomaly detected during a specific detection run.
    Never deleted or overwritten. Recommendations link to these occurrences.
    """
    __tablename__ = "anomaly_occurrences"
    id = Column(Integer, primary_key=True, index=True)
    detection_run_id = Column(Integer, ForeignKey("detection_runs.id"), nullable=False, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False, index=True)
    window_start = Column(DateTime, nullable=False, index=True)
    window_end = Column(DateTime, nullable=False)
    score = Column(Float, nullable=False)
    avg_response_ms = Column(Float, nullable=False)
    error_rate = Column(Float, nullable=False)
    detected_at = Column(DateTime, nullable=False, default=utcnow)


class Recommendation(Base):
    """
    AI-generated recommendations for detected anomalies.
    Links to both legacy Anomaly table and immutable AnomalyOccurrence.
    """
    __tablename__ = "recommendations"
    id = Column(Integer, primary_key=True, index=True)
    anomaly_id = Column(Integer, unique=True, nullable=False, index=True)
    anomaly_occurrence_id = Column(Integer, ForeignKey("anomaly_occurrences.id"), nullable=True, index=True)
    service_id = Column(Integer, nullable=False)
    source = Column(String, nullable=False)
    priority = Column(String)
    summary = Column(Text)
    probable_causes = Column(Text)   # JSON list
    impact = Column(Text)
    suggested_fixes = Column(Text)   # JSON list
    created_at = Column(DateTime, default=utcnow)
