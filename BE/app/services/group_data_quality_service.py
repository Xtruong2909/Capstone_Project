"""Group-scoped streaming Data Quality audit for arbitrary trajectory datasets.

Supports CSV, TSV, Parquet, and pNEUMA wide-row trajectories using saved
column mappings and CanonicalMappingConfig (CRS, speed unit, time unit, timezone).
"""

from __future__ import annotations

import csv
import math
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pyarrow.parquet as pq
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DATASET_UPLOAD_DIR
from app.crud import crud_dataset
from app.models.data_quality import DataQualityCheck, DataQualityIssue
from app.models.dataset import Dataset, DatasetFile, RecordingSession
from app.models.user import User
from app.services.dataset_preview_service import _csv_dialect
from app.services.recording_time_service import (
    extract_date_from_filename,
    parse_flexible_timestamp,
    resolve_dataset_timezone,
    resolve_zone,
)
from app.services.storage_service import resolve_dataset_file
from app.services.trajectory_schema_service import (
    PNEUMA_HEADERS,
    detect_trajectory_layout,
    speed_to_kmh_factor,
    suggest_canonical_mapping,
)

MAX_STORED_ISSUES_PER_CHECK = 500
MAX_AUDITED_ROWS_PER_SESSION = 250_000
SPEED_OUTLIER_KMH = 250.0
NULL_TOKENS = frozenset({"", "null", "none", "nan"})


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and value.strip().lower() in NULL_TOKENS


def _parse_float(value: Any) -> float | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    try:
        num = float(value)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _iter_session_records(
    path: Path,
    *,
    max_rows: int = MAX_AUDITED_ROWS_PER_SESSION,
) -> tuple[list[str], str, Iterator[tuple[int, dict[str, Any]]]]:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        parquet_file = pq.ParquetFile(path)
        headers = list(parquet_file.schema_arrow.names)
        layout = detect_trajectory_layout(headers)

        def parquet_rows() -> Iterator[tuple[int, dict[str, Any]]]:
            try:
                row_num = 1
                for batch in parquet_file.iter_batches(batch_size=8192):
                    for item in batch.to_pylist():
                        yield row_num, item
                        row_num += 1
                        if row_num > max_rows:
                            return
            finally:
                parquet_file.close()

        return headers, layout, parquet_rows()

    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as probe:
        first_line = probe.readline(64 * 1024)
    dialect = _csv_dialect(first_line)
    headers = [str(v).strip() for v in next(csv.reader([first_line], dialect), [])]
    layout = detect_trajectory_layout(headers)

    def csv_rows() -> Iterator[tuple[int, dict[str, Any]]]:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
            reader = csv.reader(source, dialect)
            next(reader, None)
            row_num = 0
            if layout == "pneuma_trajectory":
                for raw in reader:
                    if not raw or not any(cell.strip() for cell in raw):
                        continue
                    while raw and not raw[-1].strip():
                        raw.pop()
                    if len(raw) == len(PNEUMA_HEADERS) and tuple(
                        c.strip().lower() for c in raw
                    ) == PNEUMA_HEADERS:
                        continue
                    points = max(0, (len(raw) - 4) // 6)
                    for idx in range(points):
                        start = 4 + idx * 6
                        row_num += 1
                        yield row_num, {
                            "track_id": raw[0],
                            "type": raw[1],
                            "traveled_d": raw[2],
                            "avg_speed": raw[3],
                            "lat": raw[start],
                            "lon": raw[start + 1],
                            "speed": raw[start + 2],
                            "lon_acc": raw[start + 3],
                            "lat_acc": raw[start + 4],
                            "time": raw[start + 5],
                        }
                        if row_num >= max_rows:
                            return
            else:
                for raw in reader:
                    if not raw or not any(cell.strip() for cell in raw):
                        continue
                    row_num += 1
                    record = {
                        headers[i]: (raw[i] if i < len(raw) else None)
                        for i in range(len(headers))
                    }
                    yield row_num, record
                    if row_num >= max_rows:
                        return

    return headers, layout, csv_rows()


def _resolve_role_column(
    headers: list[str],
    rename_map: dict[str, str],
    *candidates: str,
) -> str | None:
    target_set = {c.lower() for c in candidates}
    for header in headers:
        target = rename_map.get(header.lower(), header).lower()
        if target in target_set:
            return header
    for header in headers:
        if header.lower() in target_set:
            return header
    return None


def audit_single_file(
    path: Path,
    *,
    mappings: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    filename: str | None = None,
    max_rows: int = MAX_AUDITED_ROWS_PER_SESSION,
    max_issues: int = 200,
) -> dict[str, Any]:
    """Run a streaming trajectory quality audit on a single CSV/TSV/Parquet file."""
    headers, layout, rows_iter = _iter_session_records(path, max_rows=max_rows)
    rename_map = {k.strip().lower(): v.strip() for k, v in (mappings or {}).items() if v}

    sample_dicts: list[dict[str, Any]] = []
    buffered: list[tuple[int, dict[str, Any]]] = []
    for item in rows_iter:
        buffered.append(item)
        if len(sample_dicts) < 20:
            sample_dicts.append(item[1])
        if len(buffered) >= 20:
            break

    suggestion = suggest_canonical_mapping(
        [{"name": h} for h in headers], sample_dicts, filename=filename or path.name,
    )
    effective_cfg = dict(suggestion["suggested_config"])
    if isinstance(config, dict):
        for key, value in config.items():
            if value is not None:
                effective_cfg[key] = value

    crs = str(effective_cfg.get("coordinate_system") or "wgs84").lower()
    speed_unit = str(effective_cfg.get("source_speed_unit") or "km/h")
    speed_factor = speed_to_kmh_factor(speed_unit)
    time_unit = str(effective_cfg.get("source_time_unit") or "auto")
    fps = effective_cfg.get("frame_rate_fps")
    tz_name = str(effective_cfg.get("timezone") or "UTC")
    zone = resolve_zone(tz_name, fallback="UTC")
    ref_date = extract_date_from_filename(filename or path.name)

    track_col = _resolve_role_column(headers, rename_map, "track_id", "vehicle_id", "veh_id", "object_id", "id")
    time_col = _resolve_role_column(headers, rename_map, "time", "timestamp", "timestamp_ms", "datetime", "frame")
    lat_col = _resolve_role_column(headers, rename_map, "lat", "latitude")
    lon_col = _resolve_role_column(headers, rename_map, "lon", "lng", "longitude")
    x_col = _resolve_role_column(headers, rename_map, "x", "translation_x", "xcenter", "pos_x")
    y_col = _resolve_role_column(headers, rename_map, "y", "translation_y", "ycenter", "pos_y")
    speed_col = _resolve_role_column(headers, rename_map, "speed", "velocity")
    vx_col = effective_cfg.get("velocity_x_column")
    vy_col = effective_cfg.get("velocity_y_column")
    if vx_col and vx_col not in headers:
        vx_col = None
    if vy_col and vy_col not in headers:
        vy_col = None

    total_rows = 0
    error_rows = 0
    warning_rows = 0
    errors_by_type: Counter[str] = Counter()
    warnings_by_type: Counter[str] = Counter()
    issues: list[dict[str, Any]] = []
    seen_track_time: set[tuple[str, float]] = set()
    null_counts: Counter[str] = Counter()
    max_observed_speed_kmh: float | None = None
    min_observed_time: float | None = None
    max_observed_time: float | None = None
    truncated = False

    def record_issue(
        row_number: int,
        issue_type: str,
        severity: str,
        column_name: str | None,
        message: str,
        observed_value: Any = None,
    ) -> None:
        if severity == "error":
            errors_by_type[issue_type] += 1
        else:
            warnings_by_type[issue_type] += 1
        if len(issues) < max_issues:
            issues.append({
                "row_number": row_number,
                "issue_type": issue_type,
                "severity": severity,
                "column_name": column_name,
                "message": message,
                "observed_value": None if observed_value is None else str(observed_value)[:128],
            })

    def all_rows() -> Iterator[tuple[int, dict[str, Any]]]:
        yield from buffered
        yield from rows_iter

    for row_number, row in all_rows():
        total_rows += 1
        if total_rows >= max_rows:
            truncated = True
        row_has_error = False
        row_has_warning = False

        for col in headers:
            if _is_missing(row.get(col)):
                null_counts[col] += 1

        # Track ID check.
        track_val = None
        if track_col is not None:
            raw_track = row.get(track_col)
            if _is_missing(raw_track):
                row_has_error = True
                record_issue(row_number, "missing_track_id", "error", track_col, "Thiếu track_id")
            else:
                track_val = str(raw_track).strip()

        # Timestamp check.
        ts_val: float | None = None
        if time_col is not None:
            raw_time = row.get(time_col)
            if _is_missing(raw_time):
                row_has_error = True
                record_issue(row_number, "missing_timestamp", "error", time_col, "Thiếu giá trị thời gian")
            else:
                ts_val, _ = parse_flexible_timestamp(
                    raw_time, time_unit=time_unit, frame_rate_fps=fps,
                    tz=zone, reference_date=ref_date,
                )
                if ts_val is None:
                    row_has_error = True
                    record_issue(
                        row_number, "invalid_timestamp", "error", time_col,
                        f"Không parse được thời gian theo đơn vị '{time_unit}'", raw_time,
                    )
                else:
                    min_observed_time = ts_val if min_observed_time is None else min(min_observed_time, ts_val)
                    max_observed_time = ts_val if max_observed_time is None else max(max_observed_time, ts_val)

        # Duplicate (track_id, time) within session.
        if track_val is not None and ts_val is not None:
            key = (track_val, round(ts_val, 6))
            if key in seen_track_time:
                row_has_warning = True
                record_issue(
                    row_number, "duplicate_track_timestamp", "warning", time_col,
                    f"Trùng (track_id={track_val}, time={ts_val}); sẽ được khử trùng khi chuẩn hóa",
                    f"{track_val}@{ts_val}",
                )
            elif len(seen_track_time) < 250_000:
                seen_track_time.add(key)

        # Spatial validation according to declared CRS.
        if crs == "local_meters":
            for axis_col in (x_col, y_col):
                if axis_col is None:
                    continue
                raw_coord = row.get(axis_col)
                if _is_missing(raw_coord):
                    row_has_error = True
                    record_issue(row_number, "missing_coordinate", "error", axis_col, "Thiếu tọa độ cục bộ (m)")
                elif _parse_float(raw_coord) is None:
                    row_has_error = True
                    record_issue(
                        row_number, "invalid_coordinate", "error", axis_col,
                        "Tọa độ cục bộ không phải số hợp lệ", raw_coord,
                    )
        else:
            lat_num = _parse_float(row.get(lat_col)) if lat_col else None
            lon_num = _parse_float(row.get(lon_col)) if lon_col else None
            if lat_col is not None:
                if _is_missing(row.get(lat_col)):
                    row_has_error = True
                    record_issue(row_number, "missing_coordinate", "error", lat_col, "Thiếu vĩ độ (lat)")
                elif lat_num is None or not (-90.0 <= lat_num <= 90.0):
                    row_has_error = True
                    record_issue(
                        row_number, "out_of_range_lat", "error", lat_col,
                        "Vĩ độ nằm ngoài khoảng [-90, 90]", row.get(lat_col),
                    )
            if lon_col is not None:
                if _is_missing(row.get(lon_col)):
                    row_has_error = True
                    record_issue(row_number, "missing_coordinate", "error", lon_col, "Thiếu kinh độ (lon)")
                elif lon_num is None or not (-180.0 <= lon_num <= 180.0):
                    row_has_error = True
                    record_issue(
                        row_number, "out_of_range_lon", "error", lon_col,
                        "Kinh độ nằm ngoài khoảng [-180, 180]", row.get(lon_col),
                    )
            if lat_num is not None and lon_num is not None and abs(lat_num) < 1e-6 and abs(lon_num) < 1e-6:
                row_has_warning = True
                record_issue(
                    row_number, "null_island_coordinate", "warning", lat_col,
                    "Tọa độ (0, 0) có thể là lỗi GPS", "0,0",
                )

        # Speed validation after unit conversion to km/h.
        speed_kmh: float | None = None
        if speed_col is not None and not _is_missing(row.get(speed_col)):
            raw_speed = _parse_float(row.get(speed_col))
            if raw_speed is None:
                row_has_error = True
                record_issue(
                    row_number, "invalid_speed", "error", speed_col,
                    "Giá trị tốc độ không phải số hợp lệ", row.get(speed_col),
                )
            else:
                speed_kmh = raw_speed * speed_factor
        elif vx_col and vy_col:
            vx_num = _parse_float(row.get(vx_col))
            vy_num = _parse_float(row.get(vy_col))
            if vx_num is not None and vy_num is not None:
                speed_kmh = math.hypot(vx_num, vy_num) * speed_factor

        if speed_kmh is not None:
            if speed_kmh < 0:
                row_has_error = True
                record_issue(
                    row_number, "negative_speed", "error", speed_col,
                    "Tốc độ âm không hợp lệ", round(speed_kmh, 3),
                )
            elif speed_kmh > SPEED_OUTLIER_KMH:
                row_has_warning = True
                record_issue(
                    row_number, "speed_outlier", "warning", speed_col,
                    f"Tốc độ quy đổi {speed_kmh:.1f} km/h vượt ngưỡng {SPEED_OUTLIER_KMH:.0f} km/h; kiểm tra source_speed_unit",
                    round(speed_kmh, 2),
                )
            max_observed_speed_kmh = (
                speed_kmh if max_observed_speed_kmh is None else max(max_observed_speed_kmh, speed_kmh)
            )

        if row_has_error:
            error_rows += 1
        elif row_has_warning:
            warning_rows += 1

    total_errors = sum(errors_by_type.values())
    total_warnings = sum(warnings_by_type.values())
    status = "FAIL" if total_errors else ("WARNING" if total_warnings else "PASS")
    clean_ratio = round(((total_rows - error_rows) / total_rows) * 100.0, 2) if total_rows else 0.0

    remediation_hints: list[str] = []
    if errors_by_type["out_of_range_lat"] or errors_by_type["out_of_range_lon"]:
        remediation_hints.append(
            "Phát hiện tọa độ vượt biên [-90, 90] / [-180, 180]. Nếu dữ liệu dùng hệ mét cục bộ, hãy đổi coordinate_system sang 'local_meters'."
        )
    if warnings_by_type["speed_outlier"]:
        remediation_hints.append(
            f"Phát hiện {warnings_by_type['speed_outlier']} bản ghi có vận tốc > {SPEED_OUTLIER_KMH:.0f} km/h (max={max_observed_speed_kmh:.1f} km/h). Hãy kiểm tra lại source_speed_unit."
        )
    if warnings_by_type["duplicate_track_timestamp"]:
        remediation_hints.append(
            f"Phát hiện {warnings_by_type['duplicate_track_timestamp']} bản ghi trùng (track_id, time). Quá trình Normalize Canonical Parquet v2 sẽ tự động khử trùng lặp."
        )
    if track_col is None or time_col is None:
        remediation_hints.append(
            "Chưa ánh xạ đủ cột bắt buộc (track_id, time). Hãy hoàn thành bước Column Mapping trước khi chuẩn hóa."
        )
    if truncated:
        remediation_hints.append(
            f"Phiên có nhiều hơn {max_rows:,} dòng; báo cáo kiểm tra mẫu {max_rows:,} dòng đầu tiên."
        )

    return {
        "detected_layout": layout,
        "validation_status": status,
        "coordinate_system": crs,
        "timezone": tz_name,
        "source_speed_unit": speed_unit,
        "source_time_unit": time_unit,
        "total_rows": total_rows,
        "error_rows": error_rows,
        "warning_rows": warning_rows,
        "total_errors": total_errors,
        "total_warnings": total_warnings,
        "clean_ratio": clean_ratio,
        "truncated": truncated,
        "max_speed_kmh": round(max_observed_speed_kmh, 2) if max_observed_speed_kmh is not None else None,
        "min_time": min_observed_time,
        "max_time": max_observed_time,
        "errors_by_type": dict(errors_by_type),
        "warnings_by_type": dict(warnings_by_type),
        "null_counts": dict(null_counts),
        "remediation_hints": remediation_hints,
        "issues": issues,
    }


def _group_datasets(db: Session, group_id: UUID, owner_id: UUID) -> list[Dataset]:
    if crud_dataset.get_dataset_group_by_id(db, group_id) is None:
        raise HTTPException(404, "Không tìm thấy nhóm Dataset")
    datasets = crud_dataset.list_group_datasets(db, group_id, None, owner_id=owner_id)
    if not datasets:
        raise HTTPException(404, "Nhóm Dataset chưa có Dataset thuộc tài khoản của bạn")
    return datasets


def run_group_data_quality_check(
    db: Session,
    *,
    group_id: UUID,
    user: User,
) -> dict[str, Any]:
    """Run synchronous bounded streaming Data Quality audit across every session in a group."""
    datasets = _group_datasets(db, group_id, user.id)
    group = crud_dataset.get_dataset_group_by_id(db, group_id)
    check_id = uuid4()
    total_rows = total_errors = total_warnings = error_rows = warning_rows = 0
    errors_by_type: Counter[str] = Counter()
    warnings_by_type: Counter[str] = Counter()
    hints: list[str] = []
    session_reports: list[dict[str, Any]] = []
    all_issues: list[tuple[UUID | None, dict[str, Any]]] = []
    primary_file: DatasetFile | None = None
    primary_dataset: Dataset | None = None

    for dataset in datasets:
        pair = crud_dataset.get_dataset_latest_file(db, dataset.id)
        if pair is None:
            continue
        _, dataset_file = pair
        if primary_file is None:
            primary_file = dataset_file
            primary_dataset = dataset
        mapping = (
            crud_dataset.get_dataset_column_mapping(db, dataset.id, dataset_file.id)
            or crud_dataset.get_latest_dataset_column_mapping(db, dataset.id)
        )
        rename_map = {
            str(item["source_column"]): str(item["target_column"])
            for item in (getattr(mapping, "mappings", None) or [])
            if item.get("source_column") and item.get("target_column")
        }
        config = dict(getattr(mapping, "config", None) or {})
        if "timezone" not in config:
            config["timezone"] = resolve_dataset_timezone(group=group, dataset=dataset)
        if "coordinate_system" not in config:
            config["coordinate_system"] = (
                getattr(dataset, "coordinate_system", None)
                or getattr(group, "coordinate_system", None)
                or "wgs84"
            )
        sessions: list[RecordingSession] = crud_dataset.list_all_file_sessions(db, dataset_file.id)
        for session in sessions:
            try:
                path = resolve_dataset_file(session.file_path, upload_root=DATASET_UPLOAD_DIR)
            except FileNotFoundError as exc:
                raise HTTPException(404, f"Không tìm thấy tệp session: {session.original_filename}") from exc
            summary = audit_single_file(
                path,
                mappings=rename_map,
                config=config,
                filename=session.original_filename,
            )
            total_rows += summary["total_rows"]
            error_rows += summary["error_rows"]
            warning_rows += summary["warning_rows"]
            total_errors += summary["total_errors"]
            total_warnings += summary["total_warnings"]
            errors_by_type.update(summary["errors_by_type"])
            warnings_by_type.update(summary["warnings_by_type"])
            for hint in summary["remediation_hints"]:
                if hint not in hints:
                    hints.append(hint)
            session_reports.append({
                "dataset_id": str(dataset.id),
                "dataset_name": dataset.name,
                "session_id": str(session.id),
                "original_filename": session.original_filename,
                **{k: v for k, v in summary.items() if k != "issues"},
            })
            for issue in summary["issues"]:
                if len(all_issues) < MAX_STORED_ISSUES_PER_CHECK:
                    all_issues.append((session.id, issue))

    if primary_file is None or primary_dataset is None:
        raise HTTPException(404, "Nhóm chưa có Dataset File để kiểm tra chất lượng")

    validation_status = "FAIL" if total_errors else ("WARNING" if total_warnings else "PASS")
    clean_ratio = round(((total_rows - error_rows) / total_rows) * 100.0, 2) if total_rows else 0.0
    now = datetime.now(UTC)
    report = {
        "scope": "group",
        "group_id": str(group_id),
        "validation_status": validation_status,
        "total_datasets": len(datasets),
        "total_sessions": len(session_reports),
        "total_rows": total_rows,
        "error_rows": error_rows,
        "warning_rows": warning_rows,
        "total_errors": total_errors,
        "total_warnings": total_warnings,
        "clean_ratio": clean_ratio,
        "errors_by_type": dict(errors_by_type),
        "warnings_by_type": dict(warnings_by_type),
        "remediation_hints": hints,
        "sessions": session_reports,
    }

    check = DataQualityCheck(
        id=check_id,
        dataset_id=primary_dataset.id,
        dataset_file_id=primary_file.id,
        started_by=user.id,
        status="completed",
        progress_percent=100,
        processed_rows=total_rows,
        total_rows=total_rows,
        report=report,
        created_at=now,
        started_at=now,
        completed_at=now,
    )
    db.add(check)
    db.flush()
    for session_id, issue in all_issues:
        db.add(DataQualityIssue(
            check_id=check.id,
            recording_session_id=session_id,
            row_number=issue["row_number"],
            issue_type=issue["issue_type"],
            column_name=issue["column_name"],
            message=issue["message"],
            observed_value=issue["observed_value"],
        ))
    db.commit()
    return {
        "check_id": str(check.id),
        "status": check.status,
        "completed_at": now.isoformat(),
        **report,
    }


def _latest_group_check(db: Session, group_id: UUID, owner_id: UUID) -> DataQualityCheck | None:
    datasets = _group_datasets(db, group_id, owner_id)
    dataset_ids = [d.id for d in datasets]
    checks = (
        db.query(DataQualityCheck)
        .filter(DataQualityCheck.dataset_id.in_(dataset_ids))
        .order_by(DataQualityCheck.created_at.desc())
        .all()
    )
    for check in checks:
        if isinstance(check.report, dict) and check.report.get("group_id") == str(group_id):
            return check
    return None


def get_latest_group_quality_report(
    db: Session, *, group_id: UUID, owner_id: UUID,
) -> dict[str, Any] | None:
    check = _latest_group_check(db, group_id, owner_id)
    if check is None or not isinstance(check.report, dict):
        return None
    return {
        "check_id": str(check.id),
        "status": check.status,
        "completed_at": check.completed_at.isoformat() if check.completed_at else None,
        **check.report,
    }


def get_group_quality_issues(
    db: Session,
    *,
    group_id: UUID,
    check_id: UUID,
    owner_id: UUID,
    severity: str | None = None,
    issue_type: str | None = None,
    session_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    datasets = _group_datasets(db, group_id, owner_id)
    check = db.get(DataQualityCheck, check_id)
    if (
        check is None
        or check.dataset_id not in {d.id for d in datasets}
        or not isinstance(check.report, dict)
        or check.report.get("group_id") != str(group_id)
    ):
        raise HTTPException(404, "Không tìm thấy báo cáo Data Quality của nhóm này")
    query = db.query(DataQualityIssue).filter(DataQualityIssue.check_id == check_id)
    if session_id is not None:
        query = query.filter(DataQualityIssue.recording_session_id == session_id)
    if issue_type:
        query = query.filter(DataQualityIssue.issue_type == issue_type)
    warning_types = {"duplicate_track_timestamp", "null_island_coordinate", "speed_outlier", "outlier", "cross_session_overlap"}
    if severity == "warning":
        query = query.filter(DataQualityIssue.issue_type.in_(warning_types))
    elif severity == "error":
        query = query.filter(~DataQualityIssue.issue_type.in_(warning_types))
    total = query.count()
    items = (
        query.order_by(DataQualityIssue.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "check_id": str(check_id),
        "page": page,
        "page_size": page_size,
        "total": total,
        "issues": [
            {
                "row_number": item.row_number,
                "issue_type": item.issue_type,
                "severity": "warning" if item.issue_type in warning_types else "error",
                "column_name": item.column_name,
                "message": item.message,
                "observed_value": item.observed_value,
                "session_id": str(item.recording_session_id) if item.recording_session_id else None,
            }
            for item in items
        ],
    }
