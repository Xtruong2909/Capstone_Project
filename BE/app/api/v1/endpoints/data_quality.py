"""Group-scoped Data Quality Audit endpoints for the Data Engineer Pipeline Studio."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import require_data_engineer
from app.database.database import get_db
from app.models.user import User
from app.services.group_data_quality_service import (
    get_group_quality_issues,
    get_latest_group_quality_report,
    run_group_data_quality_check,
)

router = APIRouter()


@router.post(
    "/groups/{group_id}/quality-checks",
    summary="Chạy kiểm tra chất lượng dữ liệu quỹ đạo cho toàn bộ nhóm",
)
def run_group_quality_check_endpoint(
    group_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_data_engineer),
) -> dict[str, Any]:
    return run_group_data_quality_check(db, group_id=group_id, user=current_user)


@router.get(
    "/groups/{group_id}/quality-checks/latest",
    summary="Lấy báo cáo Data Quality mới nhất của nhóm",
)
def get_latest_group_quality_endpoint(
    group_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_data_engineer),
) -> dict[str, Any]:
    report = get_latest_group_quality_report(db, group_id=group_id, owner_id=current_user.id)
    if report is None:
        return {"check_id": None, "status": "not_run", "validation_status": None}
    return report


@router.get(
    "/groups/{group_id}/quality-checks/{check_id}/issues",
    summary="Xem danh sách lỗi/cảnh báo chi tiết của báo cáo Data Quality",
)
def list_group_quality_issues_endpoint(
    group_id: UUID,
    check_id: UUID,
    severity: Literal["error", "warning"] | None = None,
    issue_type: str | None = None,
    session_id: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_data_engineer),
) -> dict[str, Any]:
    return get_group_quality_issues(
        db,
        group_id=group_id,
        check_id=check_id,
        owner_id=current_user.id,
        severity=severity,
        issue_type=issue_type,
        session_id=session_id,
        page=page,
        page_size=page_size,
    )
