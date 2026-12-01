"""Data Scientist vehicle counts for normalized Dataset Files."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database.database import SessionLocal, get_db
from app.models.user import User
from app.schemas.traffic_aggregation import (
    CombinedTemporalAggregationResults,
    DatasetFileAggregationResults,
    DatasetFileAggregationStarted,
    GroupTemporalAggregationRequest,
)
from app.services.ds_temporal_aggregation_service import (
    create_group_temporal_aggregation,
    get_combined_temporal_aggregation_results,
    get_latest_group_temporal_aggregation,
    get_temporal_aggregation_results,
    run_group_temporal_aggregation,
    serialize_group_aggregation_run,
)

router = APIRouter()


@router.post(
    "",
    response_model=DatasetFileAggregationStarted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Tạo chuỗi dữ liệu theo Session; counting_line dùng cho Traffic Flow",
    description=(
        "group_id chọn các Dataset được cấp quyền; dùng Parquet APPROVED mới nhất. "
        "Khi có counting_line: đếm lượt xe qua đoạn A–B cả hai chiều, lưu phút đủ dữ liệu ở khoảng 60 giây. "
        "Khi không có counting_line: giữ API vehicle_count cũ để tương thích. "
        "Tất cả Dataset và Session có một aggregation_id chung; xử lý nền và trả PROCESSING. "
        "measurement và counting_line phân biệt hai loại dữ liệu khi tạo đặc trưng."
    ),
    responses={
        403: {"description": "Chưa được cấp quyền hoặc Dataset File chưa APPROVED"},
        404: {"description": "Dataset File không tồn tại"},
        409: {"description": "Thiếu dữ liệu chuẩn hóa hoặc aggregation đang chạy"},
    },
)
def create_ds_aggregation(
    payload: GroupTemporalAggregationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetFileAggregationStarted:
    jobs, results = create_group_temporal_aggregation(db, current_user, payload)
    background_tasks.add_task(
        run_group_temporal_aggregation,
        db_session_factory=SessionLocal,
        aggregation_id=jobs[0].id,
    )
    return serialize_group_aggregation_run(jobs, results)


@router.get(
    "/groups/{group_id}/latest",
    response_model=DatasetFileAggregationStarted | None,
    summary="Lấy lần tổng hợp theo phút đã lưu của batch",
)
def get_latest_ds_aggregation(
    group_id: UUID,
    measurement: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetFileAggregationStarted | None:
    if measurement is None:
        return get_latest_group_temporal_aggregation(db, current_user, group_id)
    return get_latest_group_temporal_aggregation(db, current_user, group_id, measurement=measurement)


@router.get(
    "/{aggregation_id}/results",
    response_model=DatasetFileAggregationResults,
    summary="Xem số phương tiện theo từng phút, tất cả hoặc một Session",
    description=(
        "Chỉ đọc kết quả đã lưu trong Database. Không truyền session_id để xem tất cả "
        "Session; dữ liệu sắp xếp theo session_id và timestamp tăng dần, có phân trang."
    ),
    responses={
        403: {"description": "Không được cấp quyền truy cập Dataset File"},
        404: {"description": "Aggregation hoặc Session không tồn tại"},
    },
)
def get_ds_aggregation_results(
    aggregation_id: UUID,
    session_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetFileAggregationResults:
    return get_temporal_aggregation_results(
        db, current_user, aggregation_id, session_id, page, page_size,
    )


@router.get(
    "/{aggregation_id}/combined-results",
    response_model=CombinedTemporalAggregationResults,
    summary="Tổng hợp số phương tiện mỗi phút của toàn bộ Recording Sessions",
    description=(
        "Chỉ cần aggregation_id. Trả toàn bộ time bin đã lưu của các Session, "
        "mỗi dòng có session_id và vehicle_count của chính Session đó. "
        "Sắp xếp theo thời gian; các Session trùng phút vẫn là các dòng riêng. "
        "Không tạo phút trống, không tính lại từ file gốc."
    ),
    responses={
        403: {"description": "Không được cấp quyền truy cập Dataset File"},
        404: {"description": "Aggregation không tồn tại"},
    },
)
def get_ds_combined_aggregation_results(
    aggregation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CombinedTemporalAggregationResults:
    return get_combined_temporal_aggregation_results(db, current_user, aggregation_id)


