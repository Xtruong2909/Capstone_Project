"""Authenticated Traffic Flow workspace for each accessible batch."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database.database import get_db
from app.models.user import User
from app.schemas.traffic_flow_preview import (
    FlowAuditRequest,
    FlowAuditResult,
    FlowPreviewRequest,
    FlowPreviewResult,
    FlowPreviewSource,
)
from app.services.batch_traffic_flow_service import accessible_batch_sources, select_batch_source
from app.services.traffic_flow_audit_service import get_flow_audit
from app.services.traffic_flow_preview_service import calculate_preview, get_preview_source

router = APIRouter()


@router.get("/groups/{group_id}", response_model=FlowPreviewSource)
def get_batch_source(
    group_id: UUID, session_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> FlowPreviewSource:
    name, sources = accessible_batch_sources(db, user, group_id)
    return get_preview_source(db, session_id, sources=sources, batch_name=name)


@router.post("/groups/{group_id}/calculate", response_model=FlowPreviewResult)
def calculate_batch_session(
    group_id: UUID, payload: FlowPreviewRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> FlowPreviewResult:
    _, sources = accessible_batch_sources(db, user, group_id)
    source = select_batch_source(sources, payload.session_id)
    return calculate_preview(db, payload.session_id, payload.line, source=source)


@router.post("/groups/{group_id}/audit", response_model=FlowAuditResult)
def audit_batch_session(
    group_id: UUID, payload: FlowAuditRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> FlowAuditResult:
    _, sources = accessible_batch_sources(db, user, group_id)
    return get_flow_audit(db, payload, source=select_batch_source(sources, payload.session_id))
