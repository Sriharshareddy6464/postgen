"""Health and readiness probe endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.schemas.api import HealthResponse, ReadinessResponse
from backend.app.services.queue import get_queue_client
from backend.app.services.storage import get_storage_service

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse)
def readiness(response: Response, db: Session = Depends(get_db)) -> ReadinessResponse:
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    try:
        storage_ok = get_storage_service().ping()
    except Exception:
        storage_ok = False

    try:
        queue_ok = get_queue_client().ping()
    except Exception:
        queue_ok = False

    checks = {"database": db_ok, "storage": storage_ok, "queue": queue_ok}
    all_ok = all(checks.values())
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="ready" if all_ok else "degraded", checks=checks)
