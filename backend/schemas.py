import re
from datetime import datetime
from typing import Optional
from urllib.parse import urlsplit
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ServiceCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "checkout-service",
                "owner": "commerce-team",
                "description": "Handles order checkout and payment orchestration",
            }
        }
    )
    name: str
    owner: Optional[str] = None
    description: Optional[str] = None


class ServiceOut(ServiceCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime


class LogCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "service_id": 2,
                "caller_service_id": 1,
                "endpoint": "/pay",
                "method": "POST",
                "status_code": 200,
                "response_time_ms": 142.5,
                "trace_id": "trace-demo-12345678",
            }
        }
    )
    service_id: int = Field(gt=0)
    caller_service_id: Optional[int] = None
    endpoint: str = Field(min_length=1, max_length=2048)
    method: str = Field(min_length=1, max_length=16)
    status_code: int = Field(ge=100, le=599)
    response_time_ms: float = Field(ge=0, le=3_600_000)
    timestamp: Optional[datetime] = None
    trace_id: Optional[str] = Field(default=None, min_length=1, max_length=128)

    @field_validator("method")
    @classmethod
    def normalize_method(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z-]+", value):
            raise ValueError("method must contain only HTTP method characters")
        return value

    @field_validator("endpoint", "trace_id")
    @classmethod
    def trim_nonempty_strings(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("value must not be blank")
        return value

    @field_validator("trace_id")
    @classmethod
    def validate_trace_id(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value):
            raise ValueError("trace_id contains unsupported characters")
        return value


class LogOut(LogCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    timestamp: datetime
    source: str


class MonitoredEndpointCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "service_id": 2,
                "name": "payment-status",
                "url": "http://127.0.0.1:8002/status",
                "method": "GET",
                "timeout_seconds": 3.0,
                "enabled": True,
            }
        }
    )
    service_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2048)
    method: str = "GET"
    timeout_seconds: float = Field(default=5.0, ge=0.1, le=30)
    token_env_var: Optional[str] = None
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("url must be an absolute HTTP or HTTPS URL")
        if parsed.username or parsed.password or parsed.fragment:
            raise ValueError("url must not contain credentials or a fragment")
        return value

    @field_validator("method")
    @classmethod
    def safe_method_only(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"GET", "HEAD"}:
            raise ValueError("Only GET and HEAD monitoring methods are currently supported")
        return value

    @field_validator("token_env_var")
    @classmethod
    def validate_token_env_var(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            value = value.strip()
            if not re.fullmatch(r"MONITORING_TARGET_TOKEN_[A-Z0-9_]{1,100}", value):
                raise ValueError("token_env_var must use the MONITORING_TARGET_TOKEN_ prefix")
        return value or None


class MonitoredEndpointUpdate(MonitoredEndpointCreate):
    pass


class MonitoredEndpointOut(MonitoredEndpointCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime


class MonitoringRegistrationEndpoint(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    health_check_path: str = Field(min_length=1, max_length=2048)
    method: str = "GET"
    timeout_seconds: float = Field(default=5.0, ge=0.1, le=30)
    token_env_var: Optional[str] = None

    @field_validator("name")
    @classmethod
    def trim_registration_endpoint_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @field_validator("health_check_path")
    @classmethod
    def validate_health_check_path(cls, value: str) -> str:
        value = value.strip()
        parsed = urlsplit(value)
        if (
            not value.startswith("/")
            or value.startswith("//")
            or parsed.scheme
            or parsed.netloc
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("health_check_path must be an absolute path without query or fragment")
        return value

    @field_validator("method")
    @classmethod
    def safe_registration_method_only(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"GET", "HEAD"}:
            raise ValueError("Only GET and HEAD monitoring methods are currently supported")
        return value

    @field_validator("token_env_var")
    @classmethod
    def validate_registration_token_env_var(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            value = value.strip()
            if not re.fullmatch(r"MONITORING_TARGET_TOKEN_[A-Z0-9_]{1,100}", value):
                raise ValueError("token_env_var must use the MONITORING_TARGET_TOKEN_ prefix")
        return value or None


class MonitoredServiceRegistration(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    owner: Optional[str] = None
    description: Optional[str] = None
    base_url: str = Field(min_length=1, max_length=2048)
    endpoints: list[MonitoringRegistrationEndpoint] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def trim_registration_service_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value

    @field_validator("base_url")
    @classmethod
    def validate_registration_base_url(cls, value: str) -> str:
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("base_url must be an absolute HTTP or HTTPS URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("base_url must not contain credentials, query, or fragment")
        try:
            parsed.port
        except ValueError as exc:
            raise ValueError("base_url contains an invalid port") from exc
        return value.rstrip("/")
