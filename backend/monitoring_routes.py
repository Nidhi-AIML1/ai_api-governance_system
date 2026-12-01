"""Configuration and execution routes for real endpoint monitoring."""

import os
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

import models
import schemas
from database import get_db
from monitoring import (
    compute_incident_history,
    compute_service_uptime,
    latest_monitoring_cycle,
    run_monitoring_cycle,
    utc_isoformat,
)
from admin_auth import require_monitoring_admin

router = APIRouter(tags=["monitoring"])


@router.get("/monitoring/latest")
def get_latest_monitoring_cycle(db: Session = Depends(get_db)):
    return latest_monitoring_cycle(db)


@router.get("/monitoring/incidents")
def get_monitoring_incidents(limit: int = 50, db: Session = Depends(get_db)):
    if not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 200")
    return compute_incident_history(db, limit=limit)


@router.get("/monitoring/uptime")
def get_monitoring_uptime(
    hours: Optional[int] = Query(None, ge=1, le=87600),
    db: Session = Depends(get_db),
):
    return compute_service_uptime(db, hours=hours)


@router.post("/monitoring/run", dependencies=[Depends(require_monitoring_admin)])
def run_monitoring(db: Session = Depends(get_db)):
    return run_monitoring_cycle(db)


@router.post(
    "/monitoring/register",
    status_code=201,
    dependencies=[Depends(require_monitoring_admin)],
)
def register_monitored_service(
    data: schemas.MonitoredServiceRegistration,
    db: Session = Depends(get_db),
):
    if db.query(models.Service).filter_by(name=data.name).first():
        raise HTTPException(status_code=409, detail="Service already exists")

    configured_endpoints = []
    for endpoint_data in data.endpoints:
        if endpoint_data.token_env_var and not os.environ.get(endpoint_data.token_env_var):
            raise HTTPException(
                status_code=400,
                detail=f"Configured token environment variable {endpoint_data.token_env_var} is not set",
            )
        url = f"{data.base_url}{endpoint_data.health_check_path}"
        if len(url) > 2048:
            raise HTTPException(status_code=422, detail="Composed endpoint URL exceeds 2048 characters")
        configured_endpoints.append((endpoint_data, url))

    service = models.Service(
        name=data.name,
        owner=data.owner,
        description=data.description,
    )
    try:
        db.add(service)
        db.flush()
        endpoints = [
            models.MonitoredEndpoint(
                service_id=service.id,
                name=endpoint_data.name,
                url=url,
                method=endpoint_data.method,
                timeout_seconds=endpoint_data.timeout_seconds,
                token_env_var=endpoint_data.token_env_var,
                enabled=1,
            )
            for endpoint_data, url in configured_endpoints
        ]
        db.add_all(endpoints)
        db.flush()
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Service or endpoint name already exists",
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        raise

    return {
        "service": {
            "id": service.id,
            "name": service.name,
            "owner": service.owner,
            "description": service.description,
        },
        "endpoints": [
            {
                "id": endpoint.id,
                "service_id": endpoint.service_id,
                "service_name": service.name,
                "name": endpoint.name,
                "url": endpoint.url,
                "method": endpoint.method,
                "timeout_seconds": endpoint.timeout_seconds,
                "token_env_var": endpoint.token_env_var,
                "enabled": bool(endpoint.enabled),
            }
            for endpoint in endpoints
        ],
    }


@router.get(
    "/monitoring/endpoints",
    dependencies=[Depends(require_monitoring_admin)],
)
def list_monitored_endpoints(db: Session = Depends(get_db)):
    rows = (
        db.query(models.MonitoredEndpoint, models.Service.name)
        .join(models.Service)
        .order_by(models.Service.name, models.MonitoredEndpoint.id)
        .all()
    )
    return [
        {
            "id": endpoint.id,
            "service_id": endpoint.service_id,
            "service_name": service_name,
            "name": endpoint.name,
            "url": endpoint.url,
            "method": endpoint.method,
            "timeout_seconds": endpoint.timeout_seconds,
            "token_env_var": endpoint.token_env_var,
            "enabled": bool(endpoint.enabled),
        }
        for endpoint, service_name in rows
    ]


@router.post(
    "/services/{service_id}/monitored-endpoints",
    dependencies=[Depends(require_monitoring_admin)],
)
def create_monitored_endpoint(
    service_id: int,
    data: schemas.MonitoredEndpointCreate,
    db: Session = Depends(get_db),
):
    if service_id != data.service_id:
        raise HTTPException(status_code=422, detail="service_id must match the URL")
    service = db.get(models.Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    if data.token_env_var and not os.environ.get(data.token_env_var):
        raise HTTPException(
            status_code=400,
            detail=f"Configured token environment variable {data.token_env_var} is not set",
        )
    duplicate = db.query(models.MonitoredEndpoint).filter_by(
        service_id=service_id, name=data.name
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="Endpoint name already exists for this service")

    endpoint = models.MonitoredEndpoint(
        service_id=service_id,
        name=data.name,
        url=data.url,
        method=data.method,
        timeout_seconds=data.timeout_seconds,
        token_env_var=data.token_env_var,
        enabled=data.enabled,
    )
    db.add(endpoint)
    db.commit()
    db.refresh(endpoint)
    return {
        "id": endpoint.id,
        "service_id": endpoint.service_id,
        "service_name": service.name,
        "name": endpoint.name,
        "url": endpoint.url,
        "method": endpoint.method,
        "timeout_seconds": endpoint.timeout_seconds,
        "token_env_var": endpoint.token_env_var,
        "enabled": bool(endpoint.enabled),
    }


@router.put(
    "/monitoring/endpoints/{endpoint_id}",
    dependencies=[Depends(require_monitoring_admin)],
)
def update_monitored_endpoint(
    endpoint_id: int,
    data: schemas.MonitoredEndpointUpdate,
    db: Session = Depends(get_db),
):
    endpoint = db.get(models.MonitoredEndpoint, endpoint_id)
    if endpoint is None:
        raise HTTPException(status_code=404, detail="Monitored endpoint not found")
    service = db.get(models.Service, data.service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    if data.token_env_var and not os.environ.get(data.token_env_var):
        raise HTTPException(
            status_code=400,
            detail=f"Configured token environment variable {data.token_env_var} is not set",
        )
    duplicate = db.query(models.MonitoredEndpoint).filter(
        models.MonitoredEndpoint.service_id == data.service_id,
        models.MonitoredEndpoint.name == data.name,
        models.MonitoredEndpoint.id != endpoint_id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="Endpoint name already exists for this service")

    for field in (
        "service_id", "name", "url", "method", "timeout_seconds", "token_env_var", "enabled"
    ):
        setattr(endpoint, field, getattr(data, field))
    db.commit()
    db.refresh(endpoint)
    return {
        "id": endpoint.id,
        "service_id": endpoint.service_id,
        "service_name": service.name,
        "name": endpoint.name,
        "url": endpoint.url,
        "method": endpoint.method,
        "timeout_seconds": endpoint.timeout_seconds,
        "token_env_var": endpoint.token_env_var,
        "enabled": bool(endpoint.enabled),
    }


@router.get(
    "/monitoring/endpoints/{endpoint_id}/history",
    dependencies=[Depends(require_monitoring_admin)],
)
def get_monitored_endpoint_history(
    endpoint_id: int,
    limit: int = 50,
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 200")
    if db.get(models.MonitoredEndpoint, endpoint_id) is None:
        raise HTTPException(status_code=404, detail="Monitored endpoint not found")
    rows = (
        db.query(models.ApiLog)
        .filter(models.ApiLog.monitored_endpoint_id == endpoint_id)
        .order_by(models.ApiLog.timestamp.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": row.id,
            "service_id": row.service_id,
            "endpoint": row.endpoint,
            "method": row.method,
            "status_code": row.status_code,
            "response_time_ms": row.response_time_ms,
            "timestamp": utc_isoformat(row.timestamp) if row.timestamp else None,
            "source": row.source,
            "monitoring_cycle_id": row.monitoring_cycle_id,
            "request_metadata": row.request_metadata,
        }
        for row in rows
    ]
