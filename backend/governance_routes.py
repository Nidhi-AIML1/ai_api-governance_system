"""API Governance endpoints: /governance/..."""
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

import governance as gov
from database import get_db
from admin_auth import require_admin_operation

router = APIRouter(prefix="/governance", tags=["governance"])

# Server start hote hi autonomous scan ka timer chalu (GOVERNANCE_AUTOSCAN=0 se band hota hai)
gov.start_autoscan()


@router.get("/status")
def status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return governance setup status, auto-scan configuration, and latest scan timestamp."""
    last = gov.list_scans(db, 1)
    return {
        "setup": gov.is_setup(db),
        "auto_scan_enabled": gov.autoscan_enabled(),
        "auto_scan_minutes": gov.scan_interval_minutes(),
        "last_scan_at": last[0]["created_at"] if last else None,
        "last_scan_trigger": last[0]["trigger"] if last else None,
    }


@router.get("/report")
def report(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return the latest governance scan report, triggering an initial scan if configured."""
    setup = gov.is_setup(db)
    scan = gov.latest_scan(db)
    if scan is None and setup:
        scan = gov.run_scan(db, trigger="auto")
    return {"setup": setup, "scan": scan}


@router.post("/scan", dependencies=[Depends(require_admin_operation)])
def scan_now(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Run an immediate manual governance scan."""
    return gov.run_scan(db, trigger="manual")


@router.get("/scans")
def scans(limit: int = 10, db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    """Return recent governance scan summaries (score, grade, and finding counts)."""
    return gov.list_scans(db, limit)


@router.post("/seed-demo", dependencies=[Depends(require_admin_operation)])
def seed_demo(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Seed a demo API catalog, documented architecture, and sample issues, then run a scan."""
    try:
        info = gov.seed_demo(db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    scan = gov.run_scan(db, trigger="manual")
    return {"seeded": info, "summary": scan["summary"]}


@router.delete("/seed-demo", dependencies=[Depends(require_admin_operation)])
def remove_demo(db: Session = Depends(get_db)) -> Dict[str, int]:
    """Remove seeded demo catalog, documented dependencies, scans, and demo endpoints."""
    return gov.remove_demo(db)