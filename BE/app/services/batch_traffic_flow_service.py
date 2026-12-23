"""Authorize per-batch trajectory access and persist line-based training measurements."""

import math
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud import crud_dataset
from app.crud.crud_traffic_flow_preview import SessionSource, sources_for_file
from app.models.traffic import TrafficAggregationJob, TrafficTimeSeries
from app.models.user import User
from app.schemas.traffic_flow_preview import CountingLine, FlowPreviewResult
from app.services.dataset_access_service import check_dataset_access

FLOW_MEASUREMENT = "line_crossings_per_minute"


def training_measurement(row: TrafficTimeSeries, job: TrafficAggregationJob) -> int:
    """Keep legacy area-count models separate from line-flow models."""
    if (getattr(job, "job_metadata", None) or {}).get("measurement") != FLOW_MEASUREMENT:
        return row.vehicle_count
    if row.eligible_for_training is not True or row.traffic_flow is None:
        raise ValueError("Traffic Flow minute is not eligible for training")
    value = float(row.traffic_flow)
    if not math.isfinite(value) or value < 0 or not value.is_integer():
        raise ValueError("Traffic Flow at 60-second intervals must be a nonnegative passage count")
    return int(value)


def accessible_batch_sources(
    db: Session, user: User, group_id: UUID,
) -> tuple[str, list[SessionSource]]:
    if user.role_id not in ("admin", "data_scientist"):
        raise HTTPException(403, "Data Scientist role required")
    group = crud_dataset.get_dataset_group_by_id(db, group_id)
    if group is None:
        raise HTTPException(404, "Batch không tồn tại")
    datasets = crud_dataset.list_group_datasets(
        db, group_id, user.id if user.role_id == "data_scientist" else None,
    )
    if not datasets:
        raise HTTPException(404, "Không có dataset được cấp quyền trong batch")
    sources: list[SessionSource] = []
    for dataset in datasets:
        check_dataset_access(user, dataset.id, db)
        pair = crud_dataset.get_dataset_latest_approved_file(db, dataset.id)
        if pair is None or pair[1].file_format.upper() != "PARQUET":
            raise HTTPException(409, "Mỗi dataset cần Parquet đã duyệt trước khi tính Traffic Flow")
        selected = sources_for_file(db, *pair)
        if not selected:
            raise HTTPException(409, f"{dataset.name}: thiếu ranh giới session trong Parquet")
        sources.extend(selected)
    return group.name, sources


def select_batch_source(sources: list[SessionSource], session_id: UUID) -> SessionSource:
    source = next((item for item in sources if item.session_id == session_id), None)
    if source is None:
        raise HTTPException(404, "Session không thuộc batch được cấp quyền")
    return source


def validate_counting_line(
    line: CountingLine,
    *,
    coordinate_system: str = "wgs84",
) -> None:
    if (coordinate_system or "wgs84").lower() == "local_meters":
        length = math.hypot(line.b.lng - line.a.lng, line.b.lat - line.a.lat)
    else:
        if not (-90 <= line.a.lat <= 90 and -90 <= line.b.lat <= 90):
            raise HTTPException(422, "Vĩ độ đường đếm phải nằm trong [-90, 90]")
        if not (-180 <= line.a.lng <= 180 and -180 <= line.b.lng <= 180):
            raise HTTPException(422, "Kinh độ đường đếm phải nằm trong [-180, 180]")
        # Geographic inputs use explicit lat/lng, never positional coordinate arrays.
        length = math.hypot((line.b.lat-line.a.lat)*111_320,
            (line.b.lng-line.a.lng)*111_320*math.cos(math.radians(line.a.lat)))
    if not 2 <= length <= 1000:
        raise HTTPException(422, "Đường đếm phải dài từ 2 đến 1.000 m")


def flow_training_rows(
    result: FlowPreviewResult, *, job_id: UUID, file_id: UUID,
) -> list[TrafficTimeSeries]:
    if not result.line_intersects_observed_extent:
        raise ValueError("Đường A–B nằm ngoài phạm vi phiên; hãy chọn mặt cắt chung phù hợp")
    # Only complete observed minutes enter the training series. Missing/partial
    # minutes stay gaps; build_training_windows rejects windows spanning gaps.
    usable = [minute for minute in result.minutes if minute.complete and minute.traffic_flow is not None]
    if not usable:
        raise ValueError("Phiên không có phút đủ dữ liệu để tạo Traffic Flow")
    return [TrafficTimeSeries(
        dataset_file_id=file_id, aggregation_id=job_id,
        recording_session_id=str(result.session_id), time_bucket=datetime.fromisoformat(minute.timestamp),
        aggregation_interval=60, roi_identifier="COUNTING_LINE_BOTH_DIRECTIONS",
        vehicle_count=minute.vehicle_count, traffic_flow=minute.traffic_flow,
        mean_speed=minute.mean_speed_kmh, coverage_seconds=60,
        bin_status="COMPLETE", eligible_for_training=True,
    ) for minute in usable]
