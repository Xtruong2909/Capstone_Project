"""Count distinct vehicles per time bin in each normalized Recording Session."""

from __future__ import annotations

import csv
import logging
import math
from collections import deque
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud import crud_dataset
from app.crud import crud_traffic_aggregation as repo
from app.crud.crud_traffic_flow_preview import SessionSource
from app.models.dataset import DataCleaningHistory, DatasetFile, RecordingSession
from app.models.traffic import (
    TrafficAggregationJob,
    TrafficAggregationSessionResult,
    TrafficTimeSeries,
)
from app.models.user import User
from app.schemas.traffic_aggregation import (
    AggregationSessionRunStatus,
    CombinedTemporalAggregationDataPoint,
    CombinedTemporalAggregationResults,
    DatasetFileAggregationResults,
    DatasetFileAggregationStarted,
    GroupDatasetTemporalAggregationRequest,
    GroupTemporalAggregationRequest,
    TemporalAggregationDataPoint,
)
from app.schemas.traffic_flow_preview import CountingLine
from app.services.batch_traffic_flow_service import (
    FLOW_MEASUREMENT,
    flow_training_rows,
    validate_counting_line,
)
from app.services.dataset_access_service import check_dataset_access
from app.services.dataset_normalization_service import _csv_delimiter
from app.services.dataset_preview_service import (
    DatasetPreviewNotFoundError,
    resolve_stored_file_path,
)
from app.services.normalization_batch import FIELDS
from app.services.recording_time_service import (
    numeric_timestamp,
    recording_start_from_filename,
    recording_timestamp,
    resolve_dataset_timezone,
    resolve_session_start,
)
from app.services.temporal_aggregation_batch import (
    RecordBatchCursor,
    aggregate_numeric_batches,
    supports_batch_aggregation,
)

logger = logging.getLogger(__name__)
WORKFLOW_KEY = "ds_temporal_v1"
DEFAULT_BATCH_SIZE = 65_536
METERS_PER_SECOND_TO_KMH = 3.6


class SessionAggregationError(ValueError):
    """The normalized observations cannot be attributed or counted safely."""


def _saved_mean_speed(row: Any) -> float | None:
    value = getattr(row, "mean_speed", None)
    return float(value) if value is not None else None


def _saved_traffic_flow(row: Any, aggregation_interval: int) -> float:
    value = getattr(row, "traffic_flow", None)
    if value is not None:
        return float(value)
    return round(row.vehicle_count / (aggregation_interval / 60.0), 2)


def _source_sessions(
    db: Session, dataset_id: UUID, file_id: UUID, history: DataCleaningHistory,
) -> list[RecordingSession]:
    raw_ids = (history.parameters or {}).get("source_session_ids") or []
    if raw_ids:
        try:
            source_ids = [UUID(str(value)) for value in raw_ids]
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, "Invalid source session provenance") from exc
        sessions = repo.get_sessions_by_ids(db, dataset_id, source_ids)
        by_id = {session.id: session for session in sessions}
        if len(by_id) != len(source_ids):
            raise HTTPException(409, "A source Recording Session is missing")
        return [by_id[session_id] for session_id in source_ids]
    return [
        session for session in repo.get_file_sessions(db, file_id)
        if session.dataset_id == dataset_id
    ]


def _normalized_path(dataset_file: DatasetFile) -> Path:
    if dataset_file.file_format.upper() != "PARQUET":
        raise HTTPException(409, "Dataset File must be exported as normalized Parquet")
    try:
        return resolve_stored_file_path(dataset_file.parquet_file_path or dataset_file.data_file_path)
    except DatasetPreviewNotFoundError as exc:
        raise HTTPException(409, "Normalized Parquet file is missing") from exc


def create_temporal_aggregation(
    db: Session, user: User, payload: GroupDatasetTemporalAggregationRequest,
    *, persist: bool = True,
) -> tuple[TrafficAggregationJob, list[TrafficAggregationSessionResult]]:
    if user.role_id not in ("admin", "data_scientist"):
        raise HTTPException(403, "Data Scientist role required")
    dataset = crud_dataset.get_dataset_by_id(db, payload.dataset_id)
    if dataset is None or dataset.group_id != payload.group_id:
        raise HTTPException(404, "Dataset is not part of the selected group")
    check_dataset_access(user, dataset.id, db)
    pair = crud_dataset.get_dataset_latest_approved_file(db, dataset.id)
    if pair is None:
        raise HTTPException(403, "Dataset has no approved dataset_file")
    dataset, dataset_file = pair
    history = repo.get_cleaning_history(db, dataset_file.id)
    params = (history.parameters or {}) if history is not None else {}
    has_canonical_provenance = bool(
        params.get("is_pneuma")
        or params.get("canonical_schema_version")
        or params.get("source_session_row_counts")
    )
    if history is None or not has_canonical_provenance:
        raise HTTPException(409, "Dataset File has no normalized canonical trajectory provenance")
    # Validate metadata here; S3 download belongs to the background worker.
    if dataset_file.file_format.upper() != 'PARQUET':
        raise HTTPException(409, 'Dataset File must be exported as normalized Parquet')
    if not (dataset_file.parquet_file_path or dataset_file.data_file_path):
        raise HTTPException(409, 'Normalized Parquet file is missing')
    sessions = _source_sessions(db, dataset.id, dataset_file.id, history)
    if not sessions:
        raise HTTPException(409, "Dataset File has no Recording Sessions")
    active = repo.get_active_temporal_run(db, dataset_file.id, owner_id=user.id)
    if active is not None:
        raise HTTPException(409, f"Aggregation is already processing: {active.id}")

    group = getattr(dataset, "group", None)
    dataset_tz = resolve_dataset_timezone(
        group=group,
        dataset=dataset,
        mapping_config=params,
        filename=getattr(sessions[0], "original_filename", None) if sessions else None,
    )
    dataset_crs = (
        params.get("coordinate_system")
        or getattr(dataset, "coordinate_system", None)
        or getattr(group, "coordinate_system", None)
        or "wgs84"
    )
    aggregation_id = uuid4()
    job = TrafficAggregationJob(
        id=aggregation_id,
        dataset_id=dataset.id,
        dataset_file_id=dataset_file.id,
        aggregation_interval=payload.aggregation_interval,
        roi_identifier="ALL_TRAJECTORY_POINTS",
        replace_existing=False,
        status="PROCESSING",
        progress_percent=0,
        records_created=0,
        total_sessions=len(sessions),
        completed_sessions=0,
        failed_sessions=0,
        job_metadata={
            "workflow": WORKFLOW_KEY,
            "created_by": str(user.id),
            "group_id": str(payload.group_id),
            "session_ids": [str(session.id) for session in sessions],
            "source": "normalized_parquet",
            "timezone": dataset_tz,
            "coordinate_system": dataset_crs,
            "speed_unit": params.get("speed_unit"),
            "vehicle_count": "COUNT DISTINCT track_id per session and time bin",
        },
        created_at=datetime.now(UTC),
    )
    results = [
        TrafficAggregationSessionResult(
            aggregation_id=aggregation_id,
            session_id=session.id,
            status="QUEUED",
            time_bins=0,
            records_read=0,
        )
        for session in sessions
    ]
    if persist:
        repo.create_temporal_run(db, job, results)
    return job, results


def create_group_temporal_aggregation(
    db: Session, user: User, payload: GroupTemporalAggregationRequest,
) -> tuple[list[TrafficAggregationJob], list[TrafficAggregationSessionResult]]:
    """Create one durable child run per Dataset and one shared public run ID."""
    if user.role_id not in ("admin", "data_scientist"):
        raise HTTPException(403, "Data Scientist role required")
    if crud_dataset.get_dataset_group_by_id(db, payload.group_id) is None:
        raise HTTPException(404, "Dataset group not found")
    datasets = crud_dataset.list_group_datasets(
        db, payload.group_id, user.id if user.role_id == "data_scientist" else None,
    )
    if not datasets:
        raise HTTPException(404, "No Dataset found in this group")
    if payload.counting_line is not None:
        group = crud_dataset.get_dataset_group_by_id(db, payload.group_id)
        group_crs = getattr(group, "coordinate_system", None) or "wgs84"
        validate_counting_line(payload.counting_line, coordinate_system=group_crs)
        if payload.aggregation_interval != 60:
            raise HTTPException(422, "Traffic Flow yêu cầu khoảng thời gian 60 giây")
    jobs: list[TrafficAggregationJob] = []
    results: list[TrafficAggregationSessionResult] = []
    for dataset in datasets:
        child_payload = GroupDatasetTemporalAggregationRequest(
            group_id=payload.group_id,
            dataset_id=dataset.id,
            aggregation_interval=payload.aggregation_interval,
        )
        job, child_results = create_temporal_aggregation(
            db, user, child_payload, persist=False,
        )
        if payload.counting_line is not None:
            from app.services.traffic_flow_preview_service import FLOW_ALGORITHM_VERSION

            job.roi_identifier = "COUNTING_LINE_BOTH_DIRECTIONS"
            job.job_metadata = {
                **job.job_metadata,
                "measurement": FLOW_MEASUREMENT,
                "counting_line": payload.counting_line.model_dump(mode="json"),
                "algorithm_version": FLOW_ALGORITHM_VERSION,
                "direction": "both",
                "speed_unit": "km/h",
                "timezone": job.job_metadata.get("timezone") or "UTC",
            }
        jobs.append(job)
        results.extend(child_results)
    root_id = jobs[0].id
    job_ids = [str(job.id) for job in jobs]
    for job in jobs:
        job.job_metadata = {
            **job.job_metadata,
            "group_root_id": str(root_id),
            "group_job_ids": job_ids if job.id == root_id else None,
        }
    repo.create_group_temporal_runs(db, jobs, results)
    return jobs, results


def serialize_group_aggregation_run(
    jobs: list[TrafficAggregationJob],
    results: list[TrafficAggregationSessionResult],
) -> DatasetFileAggregationStarted:
    root = jobs[0]
    dataset_ids = {job.id: job.dataset_id for job in jobs}
    file_ids = {job.id: job.dataset_file_id for job in jobs}
    return DatasetFileAggregationStarted(
        aggregation_id=root.id,
        measurement=root.job_metadata.get("measurement", "area_vehicle_count"),
        counting_line=root.job_metadata.get("counting_line"),
        group_id=UUID(root.job_metadata["group_id"]),
        dataset_id=root.dataset_id if len(jobs) == 1 else None,
        dataset_file_id=root.dataset_file_id if len(jobs) == 1 else None,
        total_datasets=len(jobs),
        aggregation_interval=root.aggregation_interval,
        status=_group_status(jobs),
        total_sessions=sum(job.total_sessions for job in jobs),
        completed_sessions=sum(job.completed_sessions for job in jobs),
        failed_sessions=sum(job.failed_sessions for job in jobs),
        total_time_bins=sum(result.time_bins for result in results),
        sessions=[_group_session_status(
            result, dataset_ids[result.aggregation_id], file_ids[result.aggregation_id],
        ) for result in results],
    )


def get_latest_group_temporal_aggregation(
    db: Session, user: User, group_id: UUID,
    *, measurement: str | None = None,
) -> DatasetFileAggregationStarted | None:
    """Restore the most recent completed batch run, or the latest run if none completed."""
    if user.role_id not in ("admin", "data_scientist"):
        raise HTTPException(403, "Data Scientist role required")
    if crud_dataset.get_dataset_group_by_id(db, group_id) is None:
        raise HTTPException(404, "Dataset group not found")
    datasets = crud_dataset.list_group_datasets(
        db, group_id, user.id if user.role_id == "data_scientist" else None,
    )
    if not datasets:
        raise HTTPException(404, "No accessible Dataset found in this group")
    roots = repo.list_group_temporal_roots(db, group_id, [dataset.id for dataset in datasets])
    roots = [root for root in roots if temporal_job_visible(db, user, root)]
    if measurement is not None:
        roots = [root for root in roots if (root.job_metadata or {}).get("measurement") == measurement]
    if not roots:
        return None
    selected_root = roots[0]
    # A newer flow run must supersede its previous line immediately, including
    # while processing or failed; never silently restore an older successful line.
    if measurement is None:
        for root in roots:
            ids = [UUID(value) for value in (root.job_metadata or {}).get("group_job_ids") or []]
            jobs = repo.list_group_temporal_jobs(db, ids)
            if ids and len(jobs) == len(ids) and _group_status(jobs) == "COMPLETED":
                selected_root = root
                break
    jobs = _accessible_group_jobs(db, user, selected_root)
    return serialize_group_aggregation_run(jobs, _group_session_results(db, jobs))


def _group_status(jobs: list[TrafficAggregationJob]) -> str:
    if any(job.status in ("PROCESSING", "QUEUED", "RUNNING") for job in jobs):
        return "PROCESSING"
    if all(job.status == "COMPLETED" for job in jobs):
        return "COMPLETED"
    if any(job.completed_sessions for job in jobs):
        return "PARTIAL_SUCCESS"
    return "FAILED"


def _group_session_status(
    result: TrafficAggregationSessionResult, dataset_id: UUID, file_id: UUID,
) -> AggregationSessionRunStatus:
    return AggregationSessionRunStatus(
        **{
            **_session_status(result).model_dump(),
            "dataset_id": dataset_id,
            "dataset_file_id": file_id,
        },
    )


def run_group_temporal_aggregation(*, db_session_factory: Any, aggregation_id: UUID) -> None:
    db = db_session_factory()
    try:
        root = repo.get_aggregation_job(db, aggregation_id)
        if root is None:
            return
        job_ids = [UUID(value) for value in (root.job_metadata or {}).get("group_job_ids") or []]
    finally:
        db.close()
    for job_id in job_ids:
        run_temporal_aggregation(db_session_factory=db_session_factory, aggregation_id=job_id)


def _count_normalized_points(session: RecordingSession) -> int:
    """Recover row-boundary metadata for exports created before it was recorded.

    Source CSV is read only for the number of normalized points. Vehicle counts
    and timestamps always come from the exported normalized Parquet.
    """
    try:
        path = resolve_stored_file_path(session.file_path)
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
            first_line = source.readline()
            if not first_line:
                raise SessionAggregationError(f"Source Session {session.id} is empty")
            delimiter = _csv_delimiter(first_line)
            count = 0
            for row in csv.reader(source, delimiter=delimiter):
                if not row or not any(row):
                    continue
                if len(row) == len(FIELDS) and tuple(value.strip().lower() for value in row) == FIELDS:
                    continue
                while row and not row[-1].strip():
                    row.pop()
                count += max(0, (len(row) - 4) // 6)
            return count
    except (OSError, DatasetPreviewNotFoundError) as exc:
        raise SessionAggregationError(
            f"Session {session.id} has no row-boundary metadata and its source CSV cannot be read"
        ) from exc


def _session_row_counts(
    db: Session,
    history: DataCleaningHistory,
    sessions: list[RecordingSession],
    parquet_rows: int,
) -> list[int]:
    cached = (history.parameters or {}).get("source_session_row_counts") or {}
    if isinstance(cached, dict) and all(str(session.id) in cached for session in sessions):
        counts = [int(cached[str(session.id)]) for session in sessions]
    else:
        historical = repo.get_historical_session_row_counts(
            db, history.dataset_file_id, [session.id for session in sessions],
        )
        if historical is not None:
            counts = [historical[str(session.id)] for session in sessions]
        else:
            counts = [_count_normalized_points(session) for session in sessions]
    if any(count < 0 for count in counts) or sum(counts) != parquet_rows:
        raise SessionAggregationError(
            "Session row boundaries do not match the normalized Parquet row count"
        )
    if not (isinstance(cached, dict) and all(str(session.id) in cached for session in sessions)):
        repo.save_session_row_counts(
            db, history, {str(session.id): count for session, count in zip(sessions, counts)},
        )
    return counts


def _normalized_columns(parquet_file: pq.ParquetFile) -> tuple[str, str, str | None]:
    names = set(parquet_file.schema_arrow.names)
    track_column = next((name for name in ("track_id", "vehicle_id") if name in names), None)
    time_column = next((name for name in ("timestamp", "time", "datetime") if name in names), None)
    speed_column = next((name for name in ("speed", "avg_speed") if name in names), None)
    if track_column is None or time_column is None:
        raise SessionAggregationError("Normalized Parquet requires track_id and timestamp columns")
    return track_column, time_column, speed_column


def _normalized_pairs(
    parquet_file: pq.ParquetFile, track_column: str, time_column: str,
    speed_column: str | None,
) -> Iterator[tuple[Any, Any, Any]]:
    columns = [track_column, time_column, *([speed_column] if speed_column else [])]
    for batch in parquet_file.iter_batches(
        batch_size=DEFAULT_BATCH_SIZE, columns=columns,
    ):
        track_index = batch.schema.get_field_index(track_column)
        time_index = batch.schema.get_field_index(time_column)
        speed_values = (
            batch.column(batch.schema.get_field_index(speed_column)).to_pylist()
            if speed_column else [None] * batch.num_rows
        )
        yield from zip(
            batch.column(track_index).to_pylist(),
            batch.column(time_index).to_pylist(),
            speed_values,
        )


def _timestamp(value: Any, recording_start: datetime | None) -> datetime:
    timestamp = numeric_timestamp(value)
    if timestamp is None and isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value.strip())
        except ValueError:
            timestamp = None
    if timestamp is None:
        raise SessionAggregationError(f"Invalid normalized timestamp: {value!r}")
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    timestamp = timestamp.astimezone(UTC)
    if recording_start is not None:
        offset = timestamp - datetime(1970, 1, 1, tzinfo=UTC)
        if timedelta(0) <= offset < timedelta(days=1):
            timestamp = recording_start.astimezone(UTC) + offset
    return timestamp


def _resolve_speed_factor(history: DataCleaningHistory, parquet_file: pq.ParquetFile) -> float:
    params = getattr(history, "parameters", None) or {}
    speed_unit = params.get("speed_unit")
    if not speed_unit and parquet_file.schema_arrow.metadata:
        raw = parquet_file.schema_arrow.metadata.get(b"speed_unit")
        if raw:
            speed_unit = raw.decode("utf-8", errors="ignore")
    if speed_unit:
        cleaned = str(speed_unit).strip().lower()
        if cleaned in {"km/h", "kmh", "kph"}:
            return 1.0
        if cleaned in {"m/s", "ms"}:
            return METERS_PER_SECOND_TO_KMH
    # Legacy pre-v2 Parquet files without speed_unit metadata retain legacy scaling.
    return METERS_PER_SECOND_TO_KMH


def aggregate_normalized_rows(
    rows: Iterable[tuple[Any, ...]],
    *,
    aggregation_interval: int,
    recording_start: datetime | None,
    speed_factor: float = METERS_PER_SECOND_TO_KMH,
) -> tuple[list[dict[str, Any]], int]:
    """Return observed bins only; track IDs are unique within each session/bin."""
    bins: dict[datetime, dict[str, Any]] = {}
    records_read = 0

    @lru_cache(maxsize=65_536, typed=True)
    def time_bucket(time_value: Any) -> datetime:
        # pNEUMA repeats the same observation times across thousands of vehicles.
        timestamp = _timestamp(time_value, recording_start)
        epoch = math.floor(timestamp.timestamp() / aggregation_interval) * aggregation_interval
        return datetime.fromtimestamp(epoch, tz=UTC)

    for values in rows:
        track_value, time_value, *optional_speed = values
        records_read += 1
        if track_value is None or str(track_value).strip() == "":
            raise SessionAggregationError(f"Missing track_id at normalized row {records_read}")
        bucket = time_bucket(time_value)
        group = bins.get(bucket)
        if group is None:
            group = bins[bucket] = {"track_ids": set(), "speed_sum": 0.0, "speed_count": 0}
        group["track_ids"].add(str(track_value))
        if optional_speed and optional_speed[0] is not None:
            try:
                speed = float(optional_speed[0])
            except (TypeError, ValueError):
                speed = math.nan
            if math.isfinite(speed) and speed >= 0:
                group["speed_sum"] += speed * speed_factor
                group["speed_count"] += 1
    if not bins:
        raise SessionAggregationError("Recording Session contains no normalized observations")
    return [
        {
            "time_bucket": timestamp,
            "vehicle_count": len(group["track_ids"]),
            "traffic_flow": round(
                len(group["track_ids"]) / (aggregation_interval / 60.0), 2,
            ),
            "mean_speed": round(
                group["speed_sum"] / group["speed_count"], 2,
            ) if group["speed_count"] else None,
        }
        for timestamp, group in sorted(bins.items())
    ], records_read


def _session_status(result: TrafficAggregationSessionResult) -> AggregationSessionRunStatus:
    return AggregationSessionRunStatus(
        session_id=result.session_id,
        status=result.status,
        time_bins=result.time_bins,
        records_read=result.records_read,
        error_message=result.error_message,
    )


def serialize_aggregation_run(
    job: TrafficAggregationJob, results: list[TrafficAggregationSessionResult],
) -> DatasetFileAggregationStarted:
    return DatasetFileAggregationStarted(
        aggregation_id=job.id,
        group_id=(job.job_metadata or {}).get("group_id"),
        dataset_id=job.dataset_id,
        dataset_file_id=job.dataset_file_id,
        aggregation_interval=job.aggregation_interval,
        status=job.status,
        total_sessions=job.total_sessions,
        completed_sessions=job.completed_sessions,
        failed_sessions=job.failed_sessions,
        total_time_bins=sum(result.time_bins for result in results),
        sessions=[_session_status(result) for result in results],
    )


def _update_progress(db: Session, job: TrafficAggregationJob) -> None:
    job.progress_percent = int(
        100 * (job.completed_sessions + job.failed_sessions) / max(job.total_sessions, 1)
    )
    job.updated_at = datetime.now(UTC)
    db.add(job)
    db.commit()


def _fail_remaining_sessions(db: Session, job: TrafficAggregationJob, message: str) -> None:
    for result in repo.list_temporal_session_results(db, job.id):
        if result.status in ("QUEUED", "RUNNING"):
            result.status = "FAILED"
            result.error_message = message[:2000]
            result.completed_at = datetime.now(UTC)
            db.add(result)
            job.failed_sessions += 1
    db.commit()


def run_temporal_aggregation(*, db_session_factory: Any, aggregation_id: UUID) -> None:
    db = db_session_factory()
    try:
        job = repo.get_aggregation_job(db, aggregation_id)
        if job is None or (job.job_metadata or {}).get("workflow") != WORKFLOW_KEY:
            return
        if job.status in ("COMPLETED", "PARTIAL_SUCCESS", "FAILED"):
            return
        job.status = "RUNNING"
        job.started_at = job.started_at or datetime.now(UTC)
        db.commit()
        pair = repo.get_dataset_file(db, job.dataset_file_id)
        if pair is None:
            raise SessionAggregationError("Dataset File no longer exists")
        dataset, dataset_file = pair
        history = repo.get_cleaning_history(db, dataset_file.id)
        if history is None:
            raise SessionAggregationError("Normalized dataset provenance is missing")
        sessions = _source_sessions(db, dataset.id, dataset_file.id, history)
        by_id = {session.id: session for session in sessions}
        ordered_ids = [UUID(value) for value in job.job_metadata["session_ids"]]
        selected_sessions = [by_id[session_id] for session_id in ordered_ids]
        results_by_id = {
            result.session_id: result for result in repo.list_temporal_session_results(db, job.id)
        }
        # Completed session rows and their result are committed together. Rebuild
        # counters in case the worker stopped before committing job progress.
        job.completed_sessions = sum(result.status == "COMPLETED" for result in results_by_id.values())
        job.failed_sessions = sum(result.status == "FAILED" for result in results_by_id.values())
        job.records_created = sum(result.time_bins for result in results_by_id.values() if result.status == "COMPLETED")
        if (job.job_metadata or {}).get("measurement") == FLOW_MEASUREMENT:
            _run_flow_sessions(db, job, selected_sessions, results_by_id, history, dataset_file)
            return
        path = _normalized_path(dataset_file)
        with pq.ParquetFile(path) as parquet_file:
            counts = _session_row_counts(
                db, history, selected_sessions, parquet_file.metadata.num_rows,
            )
            track_column, time_column, speed_column = _normalized_columns(parquet_file)
            speed_factor = _resolve_speed_factor(history, parquet_file)
            columnar = supports_batch_aggregation(parquet_file.schema_arrow, track_column, time_column, speed_column)
            if columnar:
                cursor = RecordBatchCursor(parquet_file.iter_batches(batch_size=DEFAULT_BATCH_SIZE,
                    columns=[track_column, time_column, *([speed_column] if speed_column else [])]))
            else:
                normalized_rows = _normalized_pairs(parquet_file, track_column, time_column, speed_column)
            for session, row_count in zip(selected_sessions, counts):
                result = results_by_id[session.id]
                session_rows = cursor.take(row_count) if columnar else islice(normalized_rows, row_count)
                if result.status in ("COMPLETED", "FAILED"):
                    deque(session_rows, maxlen=0)
                    continue
                result.status = "RUNNING"
                db.commit()
                try:
                    resolved_start, _zone = resolve_session_start(
                        session,
                        dataset=dataset,
                        group=getattr(dataset, "group", None),
                        mapping_config=getattr(history, "parameters", None) or {},
                    )
                    options = {
                        'aggregation_interval': job.aggregation_interval,
                        'recording_start': resolved_start,
                        'speed_factor': speed_factor,
                    }
                    if columnar:
                        buckets, records_read = aggregate_numeric_batches(session_rows, track_column=track_column,
                            time_column=time_column, speed_column=speed_column, **options)
                    else:
                        buckets, records_read = aggregate_normalized_rows(session_rows, **options)
                    if records_read != row_count:
                        raise SessionAggregationError("Normalized Parquet ended before this Session")
                    rows = [
                        TrafficTimeSeries(
                            dataset_file_id=job.dataset_file_id,
                            aggregation_id=job.id,
                            recording_session_id=str(session.id),
                            time_bucket=bucket["time_bucket"],
                            aggregation_interval=job.aggregation_interval,
                            roi_identifier="ALL_TRAJECTORY_POINTS",
                            vehicle_count=bucket["vehicle_count"],
                            traffic_flow=bucket["traffic_flow"],
                            mean_speed=bucket["mean_speed"],
                        )
                        for bucket in buckets
                    ]
                    result.status = "COMPLETED"
                    result.time_bins = len(rows)
                    result.records_read = records_read
                    result.error_message = None
                    repo.save_temporal_session_result(db, result, rows)
                    job.records_created += len(rows)
                    job.completed_sessions += 1
                    logger.info(
                        "temporal aggregation session completed: aggregation=%s session=%s records=%s bins=%s",
                        job.id, session.id, records_read, len(rows),
                    )
                except Exception as exc:
                    db.rollback()
                    logger.exception("temporal aggregation session failed: %s", session.id)
                    failed = repo.get_temporal_session_result(db, job.id, session.id)
                    failed.status = "FAILED"
                    failed.error_message = str(exc)[:2000]
                    failed.completed_at = datetime.now(UTC)
                    db.add(failed)
                    job.failed_sessions += 1
                finally:
                    # A failed session must not shift the following Session's row boundary.
                    deque(session_rows, maxlen=0)
                    _update_progress(db, job)

        job.status = (
            "COMPLETED" if job.completed_sessions == job.total_sessions
            else "PARTIAL_SUCCESS" if job.completed_sessions else "FAILED"
        )
        job.completed_at = datetime.now(UTC)
        _update_progress(db, job)
    except Exception as exc:
        db.rollback()
        logger.exception("temporal aggregation run failed: %s", aggregation_id)
        job = repo.get_aggregation_job(db, aggregation_id)
        if job is not None:
            _fail_remaining_sessions(db, job, str(exc))
            job.status = "PARTIAL_SUCCESS" if job.completed_sessions else "FAILED"
            job.error_message = str(exc)[:2000]
            job.completed_at = datetime.now(UTC)
            _update_progress(db, job)
    finally:
        db.close()


def _run_flow_sessions(
    db: Session, job: TrafficAggregationJob, sessions: list[RecordingSession],
    results: dict[UUID, TrafficAggregationSessionResult], history: DataCleaningHistory,
    dataset_file: DatasetFile,
) -> None:
    from app.services.traffic_flow_preview_service import calculate_preview

    path = _normalized_path(dataset_file)
    with pq.ParquetFile(path) as file:
        counts = _session_row_counts(db, history, sessions, file.metadata.num_rows)
    line = CountingLine.model_validate(job.job_metadata["counting_line"])
    params = getattr(history, "parameters", None) or {}
    try:
        dataset = crud_dataset.get_dataset_by_id(db, job.dataset_id)
    except Exception:
        dataset = None
    group = getattr(dataset, "group", None) if dataset is not None else None
    offset = 0
    for session, count in zip(sessions, counts, strict=True):
        tz_name = resolve_dataset_timezone(
            group=group, dataset=dataset, session=session, mapping_config=params,
            filename=session.original_filename,
        )
        crs = (
            params.get("coordinate_system")
            or (getattr(dataset, "coordinate_system", None) if dataset is not None else None)
            or (getattr(group, "coordinate_system", None) if group is not None else None)
            or "wgs84"
        )
        source = SessionSource(
            session.id, "", session.original_filename, str(path), offset, count,
            timezone=tz_name,
            coordinate_system=crs,
            scheduled_start=getattr(session, "scheduled_start", None),
            speed_unit=params.get("speed_unit"),
            time_representation=params.get("time_representation"),
        )
        offset += count
        result = results[session.id]
        if result.status in ("COMPLETED", "FAILED"):
            continue
        result.status = "RUNNING"
        db.commit()
        try:
            preview = calculate_preview(db, session.id, line, source=source)
            rows = flow_training_rows(preview, job_id=job.id, file_id=job.dataset_file_id)
            result.status = "COMPLETED"
            result.time_bins, result.records_read = len(rows), count
            result.error_message = None
            repo.save_temporal_session_result(db, result, rows)
            job.completed_sessions += 1
            job.records_created += len(rows)
        except Exception as exc:
            db.rollback()
            logger.exception("Traffic Flow session failed: %s", session.id)
            result = repo.get_temporal_session_result(db, job.id, session.id)
            result.status, result.error_message = "FAILED", str(exc)[:2000]
            result.completed_at = datetime.now(UTC)
            job.failed_sessions += 1
        _update_progress(db, job)
    job.status = ("COMPLETED" if job.completed_sessions == job.total_sessions
                  else "PARTIAL_SUCCESS" if job.completed_sessions else "FAILED")
    job.completed_at = datetime.now(UTC)
    _update_progress(db, job)


def temporal_job_visible(db: Session, user: User, job: TrafficAggregationJob) -> bool:
    if user.role_id == "admin":
        return True
    metadata = job.job_metadata or {}
    owner_id = metadata.get("created_by")
    if owner_id is not None:
        return owner_id == str(user.id)
    root_id = UUID(metadata["group_root_id"]) if metadata.get("group_root_id") else job.id
    return user.id in repo.legacy_temporal_owner_ids(db, root_id)


def _accessible_run(db: Session, user: User, aggregation_id: UUID) -> TrafficAggregationJob:
    if user.role_id not in ("admin", "data_scientist"):
        raise HTTPException(403, "Data Scientist role required")
    job = repo.get_aggregation_job(db, aggregation_id)
    if job is None or (job.job_metadata or {}).get("workflow") != WORKFLOW_KEY:
        raise HTTPException(404, "Temporal aggregation run not found")
    if not temporal_job_visible(db, user, job):
        raise HTTPException(404, "Temporal aggregation run not found")
    check_dataset_access(user, job.dataset_id, db)
    pair = repo.get_dataset_file(db, job.dataset_file_id)
    if pair is None or pair[1].approval_status != "APPROVED":
        raise HTTPException(403, "Dataset File is not approved")
    return job


def _accessible_group_jobs(
    db: Session, user: User, root: TrafficAggregationJob,
) -> list[TrafficAggregationJob]:
    ids = [UUID(value) for value in (root.job_metadata or {}).get("group_job_ids") or []]
    jobs = repo.list_group_temporal_jobs(db, ids)
    if len(jobs) != len(ids) or not ids or root.id not in ids:
        raise HTTPException(409, "Aggregation group is incomplete")
    by_id = {job.id: job for job in jobs}
    ordered = [by_id[job_id] for job_id in ids]
    for job in ordered:
        if not temporal_job_visible(db, user, job):
            raise HTTPException(404, "Temporal aggregation run not found")
        if (job.job_metadata or {}).get("group_root_id") != str(root.id):
            raise HTTPException(409, "Aggregation group is inconsistent")
        check_dataset_access(user, job.dataset_id, db)
        pair = repo.get_dataset_file(db, job.dataset_file_id)
        if pair is None or pair[1].approval_status != "APPROVED":
            raise HTTPException(403, "Dataset File is not approved")
    return ordered


def get_accessible_temporal_jobs(
    db: Session, user: User, aggregation_id: UUID,
) -> list[TrafficAggregationJob]:
    """Resolve the public run ID and enforce access to every child Dataset."""
    root = _accessible_run(db, user, aggregation_id)
    if (root.job_metadata or {}).get("group_job_ids"):
        return _accessible_group_jobs(db, user, root)
    return [root]


def _group_session_results(
    db: Session, jobs: list[TrafficAggregationJob],
) -> list[TrafficAggregationSessionResult]:
    return [
        result for job in jobs for result in repo.list_temporal_session_results(db, job.id)
    ]


def _group_recording_starts(
    db: Session, jobs: list[TrafficAggregationJob],
    results: list[TrafficAggregationSessionResult],
) -> dict[UUID, datetime | None]:
    by_job: dict[UUID, list[UUID]] = {}
    for result in results:
        by_job.setdefault(result.aggregation_id, []).append(result.session_id)
    return {
        session.id: recording_start_from_filename(session.original_filename)
        for job in jobs
        for session in repo.get_sessions_by_ids(db, job.dataset_id, by_job.get(job.id, []))
    }


def _group_results(
    db: Session, user: User, root: TrafficAggregationJob,
    session_id: UUID | None, page: int, page_size: int,
) -> DatasetFileAggregationResults:
    jobs = _accessible_group_jobs(db, user, root)
    results = _group_session_results(db, jobs)
    selected = [result for result in results if result.session_id == session_id]
    if session_id is not None and not selected:
        raise HTTPException(404, "Session is not part of this aggregation run")
    relevant = selected if session_id is not None else results
    ids = [job.id for job in jobs]
    count = repo.count_group_temporal_series(db, ids, session_id)
    rows = repo.page_group_temporal_series(db, ids, session_id, page, page_size)
    starts = _group_recording_starts(db, jobs, relevant)
    job_by_id = {job.id: job for job in jobs}
    return DatasetFileAggregationResults(
        aggregation_id=root.id,
        measurement=root.job_metadata.get("measurement", "area_vehicle_count"),
        counting_line=root.job_metadata.get("counting_line"),
        group_id=UUID(root.job_metadata["group_id"]),
        dataset_id=jobs[0].dataset_id if len(jobs) == 1 else None,
        dataset_file_id=jobs[0].dataset_file_id if len(jobs) == 1 else None,
        total_datasets=len({job_by_id[result.aggregation_id].dataset_id for result in relevant}),
        aggregation_interval=root.aggregation_interval,
        status=selected[0].status if session_id is not None else _group_status(jobs),
        session_id=session_id,
        total_sessions=len(relevant),
        total_time_bins=count,
        total_records=count,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(count / page_size),
        sessions=[_group_session_status(
            result,
            job_by_id[result.aggregation_id].dataset_id,
            job_by_id[result.aggregation_id].dataset_file_id,
        ) for result in relevant],
        data=[TemporalAggregationDataPoint(
            dataset_id=job.dataset_id,
            session_id=UUID(row.recording_session_id),
            timestamp=recording_timestamp(
                row.time_bucket, starts.get(UUID(row.recording_session_id)),
            ),
            vehicle_count=row.vehicle_count,
            mean_speed=_saved_mean_speed(row),
            traffic_flow=_saved_traffic_flow(row, root.aggregation_interval),
        ) for row, job in rows],
    )


def _group_combined_results(
    db: Session, user: User, root: TrafficAggregationJob,
) -> CombinedTemporalAggregationResults:
    jobs = _accessible_group_jobs(db, user, root)
    results = _group_session_results(db, jobs)
    starts = _group_recording_starts(db, jobs, results)
    zone_names = {
        start.tzinfo.key for start in starts.values()
        if start is not None and isinstance(start.tzinfo, ZoneInfo)
    }
    timezone_name = (
        next(iter(zone_names)) if len(starts) == len(results)
        and all(start is not None for start in starts.values())
        and len(zone_names) == 1 else "UTC"
    )
    zone = ZoneInfo(timezone_name)
    rows = repo.list_group_temporal_series(db, [job.id for job in jobs])
    by_id = {job.id: job for job in jobs}
    return CombinedTemporalAggregationResults(
        aggregation_id=root.id,
        group_id=UUID(root.job_metadata["group_id"]),
        dataset_id=jobs[0].dataset_id if len(jobs) == 1 else None,
        dataset_file_id=jobs[0].dataset_file_id if len(jobs) == 1 else None,
        total_datasets=len(jobs),
        aggregation_interval=root.aggregation_interval,
        status=_group_status(jobs),
        timezone=timezone_name,
        total_sessions=sum(job.total_sessions for job in jobs),
        completed_sessions=sum(job.completed_sessions for job in jobs),
        failed_sessions=sum(job.failed_sessions for job in jobs),
        total_time_bins=len(rows),
        sessions=[_group_session_status(
            result,
            by_id[result.aggregation_id].dataset_id,
            by_id[result.aggregation_id].dataset_file_id,
        ) for result in results],
        data=[CombinedTemporalAggregationDataPoint(
            dataset_id=job.dataset_id,
            session_id=UUID(row.recording_session_id),
            timestamp=(row.time_bucket if row.time_bucket.tzinfo else
                       row.time_bucket.replace(tzinfo=UTC)).astimezone(zone),
            vehicle_count=row.vehicle_count,
            mean_speed=_saved_mean_speed(row),
            traffic_flow=_saved_traffic_flow(row, root.aggregation_interval),
        ) for row, job in rows],
    )


def get_temporal_aggregation_results(
    db: Session, user: User, aggregation_id: UUID,
    session_id: UUID | None, page: int, page_size: int,
) -> DatasetFileAggregationResults:
    job = _accessible_run(db, user, aggregation_id)
    if (job.job_metadata or {}).get("group_job_ids"):
        return _group_results(db, user, job, session_id, page, page_size)
    results = repo.list_temporal_session_results(db, job.id)
    selected = next((result for result in results if result.session_id == session_id), None)
    if session_id is not None and selected is None:
        raise HTTPException(404, "Session is not part of this aggregation run")
    total_records = repo.count_temporal_time_series(db, job.id, session_id)
    series = repo.page_temporal_time_series(db, job.id, session_id, page, page_size)
    page_session_ids = list({UUID(item.recording_session_id) for item in series})
    recording_starts = {
        session.id: recording_start_from_filename(session.original_filename)
        for session in repo.get_sessions_by_ids(db, job.dataset_id, page_session_ids)
    }
    return DatasetFileAggregationResults(
        aggregation_id=job.id,
        measurement=(job.job_metadata or {}).get("measurement", "area_vehicle_count"),
        counting_line=(job.job_metadata or {}).get("counting_line"),
        group_id=(job.job_metadata or {}).get("group_id"),
        dataset_id=job.dataset_id,
        dataset_file_id=job.dataset_file_id,
        aggregation_interval=job.aggregation_interval,
        status=selected.status if selected is not None else job.status,
        session_id=session_id,
        total_sessions=1 if selected is not None else job.total_sessions,
        total_time_bins=total_records,
        total_records=total_records,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total_records / page_size),
        sessions=[_session_status(selected)] if selected is not None else [
            _session_status(result) for result in results
        ],
        data=[
            TemporalAggregationDataPoint(
                session_id=UUID(item.recording_session_id),
                timestamp=recording_timestamp(
                    item.time_bucket,
                    recording_starts.get(UUID(item.recording_session_id)),
                ),
                vehicle_count=item.vehicle_count,
                mean_speed=_saved_mean_speed(item),
                traffic_flow=_saved_traffic_flow(item, job.aggregation_interval),
            )
            for item in series
        ],
    )


def get_combined_temporal_aggregation_results(
    db: Session, user: User, aggregation_id: UUID,
) -> CombinedTemporalAggregationResults:
    """Return every saved session bin, preserving its source Session ID."""
    job = _accessible_run(db, user, aggregation_id)
    if (job.job_metadata or {}).get("group_job_ids"):
        return _group_combined_results(db, user, job)
    results = repo.list_temporal_session_results(db, job.id)
    sessions = repo.get_sessions_by_ids(
        db, job.dataset_id, [result.session_id for result in results],
    )
    starts = [recording_start_from_filename(session.original_filename) for session in sessions]
    zone_names = {
        start.tzinfo.key
        for start in starts
        if start is not None and isinstance(start.tzinfo, ZoneInfo)
    }
    timezone_name = (
        next(iter(zone_names))
        if len(sessions) == len(results) and all(start is not None for start in starts)
        and len(zone_names) == 1
        else "UTC"
    )
    zone = ZoneInfo(timezone_name)
    rows = repo.list_temporal_time_series(db, job.id)
    data = []
    for row in rows:
        timestamp = row.time_bucket
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        data.append(CombinedTemporalAggregationDataPoint(
            session_id=UUID(row.recording_session_id),
            timestamp=timestamp.astimezone(zone),
            vehicle_count=row.vehicle_count,
            mean_speed=_saved_mean_speed(row),
            traffic_flow=_saved_traffic_flow(row, job.aggregation_interval),
        ))
    return CombinedTemporalAggregationResults(
        aggregation_id=job.id,
        group_id=(job.job_metadata or {}).get("group_id"),
        dataset_id=job.dataset_id,
        dataset_file_id=job.dataset_file_id,
        aggregation_interval=job.aggregation_interval,
        status=job.status,
        timezone=timezone_name,
        total_sessions=job.total_sessions,
        completed_sessions=job.completed_sessions,
        failed_sessions=job.failed_sessions,
        total_time_bins=len(data),
        sessions=[_session_status(result) for result in results],
        data=data,
    )
