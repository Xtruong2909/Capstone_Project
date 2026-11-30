"""Opt-in local demonstration, disabled in ordinary deployments."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core import config
from app.database.database import get_db
from app.schemas.traffic_flow_preview import (
    FlowAuditRequest,
    FlowAuditResult,
    FlowPreviewRequest,
    FlowPreviewResult,
    FlowPreviewSource,
)
from app.services.traffic_flow_audit_service import get_flow_audit
from app.services.traffic_flow_preview_service import calculate_preview, get_preview_source


def require_local_preview() -> None:
    if not config.LOCAL_FLOW_PREVIEW_ENABLED:
        raise HTTPException(404, "Not found")


router = APIRouter(dependencies=[Depends(require_local_preview)])


@router.get("", response_model=FlowPreviewSource)
def source(session_id: UUID | None = None, db: Session = Depends(get_db)) -> FlowPreviewSource:
    return get_preview_source(db, session_id)


@router.post("/calculate", response_model=FlowPreviewResult)
def calculate(payload: FlowPreviewRequest, db: Session = Depends(get_db)) -> FlowPreviewResult:
    return calculate_preview(db, payload.session_id, payload.line)


@router.post("/audit", response_model=FlowAuditResult)
def audit(payload: FlowAuditRequest, db: Session = Depends(get_db)) -> FlowAuditResult:
    return get_flow_audit(db, payload)
