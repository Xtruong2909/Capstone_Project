"""Read-only source selection for the local Batch 01 preview."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.dataset import (
    DataCleaningHistory,
    Dataset,
    DatasetFile,
    DatasetGroup,
    RecordingSession,
)
from app.services.recording_time_service import resolve_dataset_timezone


@dataclass(frozen=True)
class SessionSource:
    session_id: UUID
    dataset_name: str
    filename: str
    stored_path: str
    offset: int
    count: int
    timezone: str | None = None
    coordinate_system: str | None = None
    scheduled_start: datetime | None = None
    speed_unit: str | None = None
    time_representation: str | None = None


def sources_for_file(db: Session, dataset: Dataset, file: DatasetFile) -> list[SessionSource]:
    """Resolve exact session slices from the selected normalized file's provenance."""
    history = db.query(DataCleaningHistory).filter(
        DataCleaningHistory.dataset_file_id == file.id,
    ).order_by(DataCleaningHistory.created_at.desc()).first()
    parameters = (history.parameters or {}) if history else {}
    ids = parameters.get("source_session_ids") or []
    counts = parameters.get("source_session_row_counts") or {}
    sessions = db.query(RecordingSession).filter(RecordingSession.dataset_id == dataset.id).all()
    by_id = {str(session.id): session for session in sessions}
    if not ids or any(str(key) not in by_id or str(key) not in counts for key in ids):
        return []
    if any(int(counts[str(key)]) <= 0 for key in ids):
        return []
    if sum(int(counts[str(key)]) for key in ids) != file.total_records:
        return []
    group = getattr(dataset, "group", None)
    crs = (
        parameters.get("coordinate_system")
        or getattr(dataset, "coordinate_system", None)
        or getattr(group, "coordinate_system", None)
        or "wgs84"
    )
    speed_unit = parameters.get("speed_unit")
    time_rep = parameters.get("time_representation")
    result: list[SessionSource] = []
    offset = 0
    for key in ids:
        session = by_id[str(key)]
        count = int(counts[str(key)])
        tz_name = resolve_dataset_timezone(
            group=group,
            dataset=dataset,
            session=session,
            mapping_config=parameters,
            filename=session.original_filename,
        )
        result.append(SessionSource(
            session.id,
            dataset.name,
            session.original_filename,
            file.parquet_file_path or file.data_file_path,
            offset,
            count,
            timezone=tz_name,
            coordinate_system=crs,
            scheduled_start=getattr(session, "scheduled_start", None),
            speed_unit=speed_unit,
            time_representation=time_rep,
        ))
        offset += count
    return result


def list_batch_one_sources(db: Session) -> list[SessionSource]:
    files = db.query(Dataset, DatasetFile).join(DatasetFile).join(
        DatasetGroup, DatasetGroup.id == Dataset.group_id,
    ).filter(
        DatasetGroup.name == "Batch 01", DatasetFile.approval_status == "APPROVED",
        DatasetFile.file_format == "PARQUET",
    ).order_by(Dataset.name).all()
    result: list[SessionSource] = []
    for dataset, file in files:
        history = db.query(DataCleaningHistory).filter(
            DataCleaningHistory.dataset_file_id == file.id,
        ).order_by(DataCleaningHistory.created_at.desc()).first()
        parameters = history.parameters if history else {}
        ids = (parameters or {}).get("source_session_ids") or []
        counts = (parameters or {}).get("source_session_row_counts") or {}
        sessions = db.query(RecordingSession).filter(
            RecordingSession.dataset_id == dataset.id,
        ).all()
        by_id = {str(session.id): session for session in sessions}
        if not ids or any(str(key) not in by_id or str(key) not in counts for key in ids):
            continue
        if sum(int(counts[str(key)]) for key in ids) != file.total_records:
            continue
        offset = 0
        for key in ids:
            session = by_id[str(key)]
            count = int(counts[str(key)])
            if count < 0:
                break
            result.append(SessionSource(session.id, dataset.name, session.original_filename,
                file.parquet_file_path or file.data_file_path, offset, count))
            offset += count
    return result
