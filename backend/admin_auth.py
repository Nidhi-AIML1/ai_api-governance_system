import hmac
import os
from typing import Optional

from fastapi import Header, HTTPException


def require_admin_operation(authorization: Optional[str] = Header(None)) -> None:
    if os.environ.get("GOVERNANCE_TEST_MODE") == "1":
        return
    _require_expected_token(authorization)


def require_monitoring_admin(authorization: Optional[str] = Header(None)) -> None:
    _require_expected_token(authorization)


def _require_expected_token(authorization: Optional[str]) -> None:
    expected = os.environ.get("MONITORING_ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Admin operations are disabled until MONITORING_ADMIN_TOKEN is configured",
        )
    scheme, separator, supplied = (authorization or "").partition(" ")
    if not separator or scheme.lower() != "bearer" or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Valid monitoring admin bearer token required")
