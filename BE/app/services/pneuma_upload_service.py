"""Streaming, partially successful pNEUMA recording uploads."""

import hashlib
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import (
    DATASET_UPLOAD_DIR,
    MAX_DATASET_UPLOAD_BATCH_BYTES,
    MAX_DATASET_UPLOAD_BYTES,
)
from app.crud import crud_dataset
from app.database.database import SessionLocal
from app.models.dataset import Dataset, DatasetFile, RecordingSession
from app.schemas.dataset import (
    DatasetBatchUploadResponse,
    DatasetUploadGroup,
    DatasetUploadJobResponse,
    RecordingUploadResult,
    UploadedRecordingSession,
)
from app.services.audit_log_service import record_audit_event
from app.services.dataset_multipart_service import StreamedUploadFile
from app.services.recording_time_service import resolve_zone, validate_timezone
from app.services.storage_service import (
    StorageUnavailableError,
    cleanup_failed_file,
    dataset_file_checksum,
    discard_local_file,
    persist_dataset_file,
)

FILENAME_PATTERN = re.compile(
    r"^(?P<day>\d{8})_(?P<drone>d\d+)_(?P<start>\d{4})_(?P<end>\d{4})\.csv$",
    re.IGNORECASE,
)
TUMDOT_PATTERN = re.compile(r"^tumdot_muc_part_[1-9][0-9]*\.csv$", re.IGNORECASE)
GENERIC_PART_SUFFIX = re.compile(r"(?:[_-]part[_-]?\d+|[_-]\d{4}[_-]\d{4})$", re.IGNORECASE)
GENERIC_DATE_TOKEN = re.compile(r"(?<!\d)(?P<year>20\d{2}|19\d{2})-?(?P<month>0[1-9]|1[0-2])-?(?P<day>0[1-9]|[12]\d|3[01])(?!\d)")
SUPPORTED_UPLOAD_EXTENSIONS = frozenset({".csv", ".tsv", ".parquet"})
CHUNK_SIZE = 1024 * 1024
ATHENS_TIMEZONE = ZoneInfo("Europe/Athens")
BERLIN_TIMEZONE = ZoneInfo("Europe/Berlin")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordingMetadata:
    dataset_name: str
    recording_date: date | None
    drone_id: str
    scheduled_start: datetime | None
    scheduled_end: datetime | None
    file_format: str = "CSV"
    timezone: str = "UTC"
    coordinate_system: str = "wgs84"
    dataset_profile: str = "generic"


@dataclass
class StagedRecording:
    metadata: RecordingMetadata
    filename: str
    path: Path | None
    size: int
    checksum: str | None
    result: RecordingUploadResult
    remote_reference: str | None = None


@dataclass
class PreparedBatch:
    total_files: int
    results: list[RecordingUploadResult]
    groups: dict[str, list[StagedRecording]]
    staged_files: list[StagedRecording]
    source: str | None = None
    location_name: str | None = None
    description: str | None = None
    group_name: str | None = None
    timezone: str | None = None
    coordinate_system: str | None = None
    sensor_id: str | None = None
    upload_mode: str = "auto"

    def cleanup(self) -> None:
        for item in self.staged_files:
            if item.path is not None:
                item.path.unlink(missing_ok=True)


def _sanitize_identifier(raw: str | None, fallback: str, max_len: int = 32) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (raw or "").strip()).strip("_-")
    return (cleaned or fallback)[:max_len]


def _extract_optional_date(stem: str) -> date | None:
    match = GENERIC_DATE_TOKEN.search(stem)
    if match is None:
        return None
    try:
        return date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None


def parse_recording_filename(
    filename: str,
    *,
    allow_generic: bool = False,
    group_name: str | None = None,
    source: str | None = None,
    sensor_id: str | None = None,
    timezone_name: str | None = None,
    coordinate_system: str | None = None,
) -> RecordingMetadata:
    if not filename or len(filename) > 255 or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError("Tên file không an toàn hoặc không hợp lệ")
    if TUMDOT_PATTERN.fullmatch(filename):
        tz_name = validate_timezone(timezone_name, default="Europe/Berlin")
        crs = (coordinate_system or "local_meters").strip().lower()
        return RecordingMetadata(
            dataset_name="TUMDOT-MUC",
            recording_date=None,
            drone_id="muc",
            scheduled_start=None,
            scheduled_end=None,
            file_format="CSV",
            timezone=tz_name,
            coordinate_system=crs if crs in {"wgs84", "local_meters"} else "local_meters",
            dataset_profile="tumdot",
        )
    match = FILENAME_PATTERN.fullmatch(filename)
    if match is not None:
        tz_name = validate_timezone(timezone_name, default="Europe/Athens")
        zone = resolve_zone(tz_name, fallback="Europe/Athens")
        try:
            recording_date = date(
                int(match["day"][:4]), int(match["day"][4:6]), int(match["day"][6:]),
            )
            start_hour, start_minute = int(match["start"][:2]), int(match["start"][2:])
            end_hour, end_minute = int(match["end"][:2]), int(match["end"][2:])
            start = datetime.combine(recording_date, datetime.min.time(), zone).replace(
                hour=start_hour, minute=start_minute,
            )
            end = datetime.combine(recording_date, datetime.min.time(), zone).replace(
                hour=end_hour, minute=end_minute,
            )
        except ValueError as exc:
            raise ValueError("Ngày hoặc giờ ghi hình trong tên file không hợp lệ") from exc
        if end <= start:
            raise ValueError("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày")
        drone_id = match["drone"].lower()
        crs = (coordinate_system or "wgs84").strip().lower()
        return RecordingMetadata(
            dataset_name=f"{match['day']}-{drone_id}",
            recording_date=recording_date,
            drone_id=drone_id,
            scheduled_start=start,
            scheduled_end=end,
            file_format="CSV",
            timezone=tz_name,
            coordinate_system=crs if crs in {"wgs84", "local_meters"} else "wgs84",
            dataset_profile="pneuma",
        )

    suffix = Path(filename).suffix.lower()
    is_non_csv_supported = suffix in {".tsv", ".parquet"}
    if not (allow_generic or is_non_csv_supported):
        raise ValueError("Tên file phải theo mẫu YYYYMMDD_dX_HHMM_HHMM.csv")
    if suffix not in SUPPORTED_UPLOAD_EXTENSIONS:
        raise ValueError(
            f"Định dạng không được hỗ trợ '{suffix or filename}'. "
            "Hỗ trợ: .csv, .tsv, .parquet"
        )

    stem = Path(filename).stem
    base_name = GENERIC_PART_SUFFIX.sub("", stem).strip("_- ") or stem
    rec_date = _extract_optional_date(stem)
    if group_name and group_name.strip():
        dataset_label = _sanitize_identifier(group_name, "dataset", max_len=96)
    elif source and source.strip():
        dataset_label = _sanitize_identifier(f"{source.strip()}-{base_name}", "dataset", max_len=96)
    else:
        dataset_label = _sanitize_identifier(base_name, "dataset", max_len=96)
    effective_sensor = _sanitize_identifier(sensor_id, "generic", max_len=32).lower()
    tz_name = validate_timezone(timezone_name, default="UTC")
    crs = (coordinate_system or "wgs84").strip().lower()
    return RecordingMetadata(
        dataset_name=dataset_label,
        recording_date=rec_date,
        drone_id=effective_sensor,
        scheduled_start=None,
        scheduled_end=None,
        file_format=suffix.lstrip(".").upper(),
        timezone=tz_name,
        coordinate_system=crs if crs in {"wgs84", "local_meters"} else "wgs84",
        dataset_profile="generic",
    )


def stage_recording(stream: BinaryIO, metadata: RecordingMetadata, filename: str) -> StagedRecording:
    if isinstance(stream, StreamedUploadFile):
        path, size, checksum = stream.claim()
        return StagedRecording(
            metadata=metadata, filename=filename, path=path, size=size,
            checksum=checksum,
            result=RecordingUploadResult(
                original_filename=filename,
                dataset_name=metadata.dataset_name,
                status="ERROR",
            ),
        )
    staging_dir = DATASET_UPLOAD_DIR / ".staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_UPLOAD_EXTENSIONS:
        suffix = ".csv"
    is_text = suffix in {".csv", ".tsv"}
    digest = hashlib.sha256()
    size = 0
    magic_head = b""
    path: Path | None = None
    try:
        with NamedTemporaryFile(mode="wb", prefix="upload-", suffix=suffix,
                                dir=staging_dir, delete=False) as target:
            path = Path(target.name)
            while chunk := stream.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_DATASET_UPLOAD_BYTES:
                    raise ValueError(f"File vượt quá {MAX_DATASET_UPLOAD_BYTES} byte")
                if len(magic_head) < 4:
                    magic_head += chunk[: 4 - len(magic_head)]
                if is_text and b"\x00" in chunk:
                    raise ValueError("Nội dung không phải CSV/TSV văn bản")
                digest.update(chunk)
                target.write(chunk)
        if size == 0:
            raise ValueError("File dữ liệu trống")
        if suffix == ".parquet" and magic_head != b"PAR1":
            raise ValueError("Nội dung không phải tệp Parquet hợp lệ (thiếu magic PAR1)")
        return StagedRecording(
            metadata=metadata, filename=filename, path=path, size=size,
            checksum=digest.hexdigest(),
            result=RecordingUploadResult(original_filename=filename,
                                         dataset_name=metadata.dataset_name, status="ERROR"),
        )
    except Exception:
        if path is not None:
            path.unlink(missing_ok=True)
        raise


def _persist_group(
    db: Session, name: str, staged: list[StagedRecording], creator_id: UUID,
    ip_address: str | None, source: str | None,
    location_name: str | None, description: str | None,
    group_name: str | None,
    file_processed: Callable[[], None] | None = None,
) -> DatasetUploadGroup:
    moved: list[Path] = []
    local_copies: list[tuple[Path, str]] = []
    persisted: list[str] = []
    committed = False
    commit_started = False
    pending: list[tuple[StagedRecording, RecordingSession]] = []
    try:
        crud_dataset.lock_dataset_upload(db, name)
        dataset = crud_dataset.get_dataset_by_name(db, name)
        metadata = staged[0].metadata
        is_tumdot = metadata.dataset_profile == "tumdot"
        is_pneuma = metadata.dataset_profile == "pneuma"
        default_source = "TUMDOT-MUC" if is_tumdot else ("pNEUMA" if is_pneuma else metadata.dataset_name)
        default_location = "Munich, Germany" if is_tumdot else ("Athens, Greece" if is_pneuma else "Unspecified")
        effective_source = dataset.source if dataset is not None else (source or default_source)
        effective_zone = resolve_zone(metadata.timezone, fallback="UTC")
        group = None
        if group_name is not None:
            group_name = group_name.strip()
            if not group_name:
                raise ValueError("Tên batch không được để trống")
            group = crud_dataset.get_named_upload_group(
                db, effective_source, metadata.drone_id, group_name, creator_id,
            )
        if group is None:
            group = crud_dataset.get_or_create_dataset_group(db, effective_source, metadata.drone_id)
            if group_name is not None:
                if ((group.name is not None and group.name.casefold() != group_name.casefold())
                        or crud_dataset.group_has_other_owners(db, group.id, creator_id)):
                    scope = hashlib.sha256(f"{creator_id}:{group_name.casefold()}".encode()).hexdigest()
                    group = crud_dataset.get_or_create_dataset_group(
                        db, effective_source, metadata.drone_id, upload_scope=scope,
                    )
                if group.name is None:
                    group.name = group_name
        if hasattr(group, "timezone"):
            group.timezone = metadata.timezone
        if hasattr(group, "coordinate_system"):
            group.coordinate_system = metadata.coordinate_system
        if hasattr(group, "dataset_profile"):
            group.dataset_profile = metadata.dataset_profile
        # The same recording may exist in separate named batches. Keep catalog
        # names unique without changing the original uploaded filename.
        if dataset is None or dataset.group_id != group.id:
            scoped_name = f"{name}--{group.id.hex}"
            scoped_dataset = crud_dataset.get_dataset_by_name(db, scoped_name)
            if dataset is not None or scoped_dataset is not None:
                name, dataset = scoped_name, scoped_dataset
        if dataset is not None and dataset.created_by != creator_id:
            raise ValueError("Dataset đã thuộc tài khoản khác; không thể thêm hoặc thay đổi dữ liệu")
        if dataset is not None and (
            (dataset.drone_id is None and dataset.source.lower() != "pneuma")
            or (dataset.recording_date or dataset.capture_date) != metadata.recording_date
            or dataset.drone_id not in (None, metadata.drone_id)
        ):
            raise ValueError("Ngày ghi hình hoặc drone trong tên file không khớp Dataset hiện có")
        if dataset is not None:
            dataset.recording_date = metadata.recording_date
            dataset.drone_id = metadata.drone_id
        if dataset is None:
            dataset_id = uuid4()
            dataset = Dataset(
                id=dataset_id, name=name, code=f"DATASET_{dataset_id.hex.upper()}",
                source=effective_source, location_name=location_name or default_location,
                description=description,
                capture_date=metadata.recording_date,
                recording_date=metadata.recording_date, drone_id=metadata.drone_id,
                timezone=metadata.timezone,
                coordinate_system=metadata.coordinate_system,
                group_id=group.id,
                created_by=creator_id,
            )
            db.add(dataset)
            db.flush()
        else:
            dataset.group_id = group.id
            if hasattr(dataset, "timezone") and not getattr(dataset, "timezone", None):
                dataset.timezone = metadata.timezone
            if hasattr(dataset, "coordinate_system") and not getattr(dataset, "coordinate_system", None):
                dataset.coordinate_system = metadata.coordinate_system
        existing = crud_dataset.get_recording_sessions(db, dataset.id)
        by_name = {item.original_filename: item for item in existing}
        by_checksum = {item.checksum: item for item in existing if item.checksum is not None}
        for item in staged:
            named = by_name.get(item.filename)
            # Browser-to-S3 uploads may have no stored SHA-256. Compare bytes
            # only on a filename retry; normal first uploads stay disk-free.
            if (named is not None and item.remote_reference != named.file_path
                    and (named.checksum is None or item.checksum is None)):
                try:
                    existing_checksum = named.checksum or dataset_file_checksum(
                        named.file_path, upload_root=DATASET_UPLOAD_DIR,
                    )
                    if item.checksum is None and item.remote_reference is not None:
                        item.checksum = dataset_file_checksum(
                            item.remote_reference, upload_root=DATASET_UPLOAD_DIR,
                        )
                    if item.checksum == existing_checksum:
                        named.checksum = existing_checksum
                        by_checksum[existing_checksum] = named
                except (OSError, StorageUnavailableError):
                    item.result.status = "ERROR"
                    item.result.error_message = "Không thể kiểm tra tệp đã có; vui lòng tải lại."
                    if file_processed is not None:
                        file_processed()
                    continue
            checked = by_checksum.get(item.checksum) if item.checksum is not None else None
            if (named is not None and (named.checksum is None or item.checksum is None)
                    and item.remote_reference != named.file_path):
                item.result.status = "CONFLICT"
                item.result.error_message = "Tên tệp đã tồn tại; giữ bản ghi hiện có, không ghi đè nội dung"
                if file_processed is not None:
                    file_processed()
                continue
            if named is not None and named.checksum != item.checksum:
                item.result.status = "CONFLICT"
                item.result.error_message = "Tên file đã tồn tại với nội dung khác"
                if file_processed is not None:
                    file_processed()
                continue
            if named is not None or checked is not None:
                item.result.status = "DUPLICATE"
                item.result.session_id = (named or checked).id
                if file_processed is not None:
                    file_processed()
                continue
            session_id = uuid4()
            ext = Path(item.filename).suffix.lower()
            if ext not in SUPPORTED_UPLOAD_EXTENSIONS:
                ext = ".csv"
            relative_path = f"{name}/{session_id}{ext}"
            session = RecordingSession(
                id=session_id, dataset_id=dataset.id, original_filename=item.filename,
                drone_id=item.metadata.drone_id,
                recording_date=item.metadata.recording_date,
                scheduled_start=item.metadata.scheduled_start,
                scheduled_end=item.metadata.scheduled_end,
                file_path=relative_path, file_size=item.size,
                file_format=item.metadata.file_format,
                timezone=item.metadata.timezone,
                checksum=item.checksum, upload_status="UPLOADED",
            )
            by_name[item.filename] = session
            if item.checksum is not None:
                by_checksum[item.checksum] = session
            pending.append((item, session))
        # Optional form hints matter only when adding new sessions. A retry of
        # existing files must remain DUPLICATE even if Swagger sent placeholders.
        if dataset is not None and pending:
            conflicts = []
            if source is not None and dataset.source.casefold() != source.casefold():
                conflicts.append("source")
            if location_name is not None and dataset.location_name != location_name:
                conflicts.append("location_name")
            if description is not None and dataset.description != description:
                conflicts.append("description")
            if conflicts:
                raise ValueError(
                    "Metadata không khớp Dataset hiện có: " + ", ".join(conflicts)
                    + ". Để trống các trường tùy chọn khi upload thêm Session."
                )
        file_id = None
        if pending:
            current_info = crud_dataset.get_dataset_latest_file(db, dataset.id)
            current_file = current_info[1] if current_info else None
            file_id = current_file.id if current_file else uuid4()
            first = pending[0][1]
            session_count = len(existing) + len(pending)
            single_file_path = first.file_path if session_count == 1 else None
            effective_format = metadata.file_format if session_count == 1 else (
                "PARQUET" if all(getattr(s, "file_format", "CSV") == "PARQUET" for _, s in pending) and not existing
                else metadata.file_format
            )
            dataset_file = current_file or DatasetFile(id=file_id, dataset_id=dataset.id)
            for field, value in {
                "csv_file_path": single_file_path if effective_format == "CSV" else None,
                "data_file_path": single_file_path,
                "parquet_file_path": single_file_path if effective_format == "PARQUET" else None,
                "original_filename": first.original_filename if session_count == 1 else None,
                "file_format": effective_format, "file_size_bytes": (
                    sum(session.file_size for session in existing)
                    + sum(session.file_size for _, session in pending)
                ),
                "approval_status": "PENDING",
            }.items():
                setattr(dataset_file, field, value)
            dataset_file.total_records = 0
            dataset_file.submitted_by = dataset_file.submitted_at = dataset_file.approved_by = dataset_file.approval_note = None
            db.add(dataset_file)
            for item, session in pending:
                if item.remote_reference is not None:
                    session.file_path = item.remote_reference
                else:
                    destination = DATASET_UPLOAD_DIR / session.file_path
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(item.path, destination)
                    moved.append(destination)
                    session.file_path = persist_dataset_file(destination, upload_root=DATASET_UPLOAD_DIR)
                    local_copies.append((destination, session.file_path))
                persisted.append(session.file_path)
                crud_dataset.add_recording_session(db, session)
                if file_processed is not None:
                    file_processed()
            if session_count == 1:
                dataset_file.data_file_path = first.file_path
                if effective_format == "CSV":
                    dataset_file.csv_file_path = first.file_path
                elif effective_format == "PARQUET":
                    dataset_file.parquet_file_path = first.file_path
            db.flush()
            crud_dataset.link_file_sessions(
                db, file_id, [session.id for session in existing]
                + [session.id for _, session in pending],
            )
        else:
            latest = crud_dataset.get_dataset_latest_file(db, dataset.id)
            file_id = latest[1].id if latest else None
        commit_started = True
        db.commit()
        committed = True
        for path, reference in local_copies:
            if reference.startswith("s3://"):
                discard_local_file(path)
        for item, session in pending:
            item.result.status = "UPLOADED"
            item.result.session_id = session.id
        if pending:
            record_audit_event(
                action="UPLOAD_DATASET", module="Dataset", status="SUCCESS",
                description="Recording sessions uploaded", user_id=creator_id,
                resource_id=file_id, ip_address=ip_address,
                details={"dataset_name": name, "file_count": len(pending)},
            )
        all_sessions = sorted(
            [*existing, *(session for _, session in pending)],
            key=lambda session: (
                session.scheduled_start is None,
                session.scheduled_start.timestamp() if session.scheduled_start is not None else 0.0,
                session.original_filename,
                str(session.id),
            ),
        )
        pending_ids = {session.id for _, session in pending}
        session_count = len(all_sessions)
        return DatasetUploadGroup(
            name=name, dataset_id=dataset.id, file_id=file_id,
            group_id=group.id, group_name=group.name,
            recording_date=metadata.recording_date, drone_id=metadata.drone_id,
            session_count=session_count,
            sessions=[UploadedRecordingSession(
                session_id=session.id,
                original_filename=session.original_filename,
                scheduled_start=session.scheduled_start.astimezone(effective_zone) if session.scheduled_start else None,
                scheduled_end=session.scheduled_end.astimezone(effective_zone) if session.scheduled_end else None,
                status="UPLOADED" if session.id in pending_ids else "EXISTING",
            ) for session in all_sessions],
        )
    except Exception:
        if not committed:
            db.rollback()
            if not commit_started:
                for reference in persisted:
                    cleanup_failed_file(reference, upload_root=DATASET_UPLOAD_DIR)
                for path in moved:
                    path.unlink(missing_ok=True)
        raise


def prepare_pneuma_batch(
    files: list[tuple[str, BinaryIO]], name: str | None = None,
    source: str | None = None, location_name: str | None = None,
    capture_date: date | None = None, description: str | None = None,
    group_name: str | None = None,
    *,
    timezone_name: str | None = None,
    coordinate_system: str | None = None,
    sensor_id: str | None = None,
    upload_mode: str = "auto",
) -> PreparedBatch:
    """Validate, hash, and stage files using bounded memory."""
    allow_generic = (
        upload_mode == "generic"
        or bool(timezone_name)
        or bool(coordinate_system)
        or bool(sensor_id)
    )
    if timezone_name:
        validate_timezone(timezone_name)
    # A batch may contain several dates or drones. In that case each filename
    # defines its own Dataset; the legacy single-Dataset hints cannot apply.
    parsed_metadata: list[RecordingMetadata | None] = []
    for filename, _stream in files:
        try:
            parsed_metadata.append(parse_recording_filename(
                filename,
                allow_generic=allow_generic,
                group_name=group_name,
                source=source,
                sensor_id=sensor_id,
                timezone_name=timezone_name,
                coordinate_system=coordinate_system,
            ))
        except ValueError:
            parsed_metadata.append(None)
    multiple_datasets = len({
        metadata.dataset_name for metadata in parsed_metadata if metadata is not None
    }) > 1
    if group_name is not None and len({
        metadata.drone_id for metadata in parsed_metadata if metadata is not None
    }) > 1:
        raise ValueError("group_name chỉ áp dụng khi các file thuộc cùng một drone")
    results: list[RecordingUploadResult] = []
    groups: dict[str, list[StagedRecording]] = {}
    staged_files: list[StagedRecording] = []
    total_bytes = 0
    try:
        for (filename, stream), parsed in zip(files, parsed_metadata, strict=True):
            try:
                metadata = parsed or parse_recording_filename(
                    filename,
                    allow_generic=allow_generic,
                    group_name=group_name,
                    source=source,
                    sensor_id=sensor_id,
                    timezone_name=timezone_name,
                    coordinate_system=coordinate_system,
                )
                if not multiple_datasets and metadata.dataset_profile == "pneuma" and (
                    (name is not None and name != metadata.dataset_name)
                    or (capture_date is not None and capture_date != metadata.recording_date)
                ):
                    raise ValueError("Metadata cung cấp mâu thuẫn với tên file pNEUMA")
                item = stage_recording(stream, metadata, filename)
                total_bytes += item.size
                if total_bytes > MAX_DATASET_UPLOAD_BATCH_BYTES:
                    item.path.unlink(missing_ok=True)
                    raise ValueError(f"Batch vượt quá {MAX_DATASET_UPLOAD_BATCH_BYTES} byte")
                staged_files.append(item)
                groups.setdefault(metadata.dataset_name, []).append(item)
                results.append(item.result)
            except (ValueError, OSError) as exc:
                results.append(RecordingUploadResult(
                    original_filename=filename, status="ERROR", error_message=str(exc),
                ))
        return PreparedBatch(
            len(files), results, groups, staged_files,
            source, location_name, description, group_name,
            timezone=timezone_name,
            coordinate_system=coordinate_system,
            sensor_id=sensor_id,
            upload_mode=upload_mode,
        )
    except Exception:
        for item in staged_files:
            item.path.unlink(missing_ok=True)
        raise


def finish_pneuma_batch(
    db: Session, prepared: PreparedBatch, creator_id: UUID,
    ip_address: str | None = None,
    progress: Callable[[int], None] | None = None,
) -> DatasetBatchUploadResponse:
    """Commit each dataset independently and clean staging files."""
    results, groups = prepared.results, prepared.groups
    processed = prepared.total_files - sum(len(items) for items in groups.values())

    def advance() -> None:
        nonlocal processed
        processed += 1
        if progress is not None:
            progress(processed)

    try:
        summaries = []
        for dataset_name, items in groups.items():
            group_end = processed + len(items)
            try:
                summaries.append(_persist_group(
                    db, dataset_name, items, creator_id, ip_address,
                    prepared.source, prepared.location_name, prepared.description,
                    prepared.group_name,
                    advance,
                ))
            except Exception as exc:
                if not isinstance(exc, ValueError):
                    logger.exception("Failed to persist pNEUMA dataset %s", dataset_name)
                for item in items:
                    item.result.status = "ERROR"
                    item.result.session_id = None
                    item.result.error_message = (
                        str(exc) if isinstance(exc, ValueError)
                        else "Không thể lưu Dataset; vui lòng thử lại"
                    )
            # Failures may stop a group before every file was attempted. Settle
            # the remaining files once, without counting transferred files twice.
            if processed < group_end:
                processed = group_end
                if progress is not None:
                    progress(processed)
        return DatasetBatchUploadResponse(
            group_id=_common_group_id(summaries),
            group_name=_common_group_name(summaries),
            total_files=prepared.total_files,
            uploaded_count=sum(item.status == "UPLOADED" for item in results),
            duplicate_count=sum(item.status == "DUPLICATE" for item in results),
            failed_count=sum(item.status in ("ERROR", "CONFLICT") for item in results),
            datasets=summaries, files=results,
        )
    finally:
        prepared.cleanup()


def _common_group_id(groups: list[DatasetUploadGroup]) -> UUID | None:
    """Only expose one top-level ID when every successful Dataset shares it."""
    if not groups or any(group.group_id is None for group in groups):
        return None
    ids = {group.group_id for group in groups}
    return next(iter(ids)) if len(ids) == 1 else None


def _common_group_name(groups: list[DatasetUploadGroup]) -> str | None:
    return groups[0].group_name if _common_group_id(groups) is not None else None


def upload_pneuma_batch(
    db: Session, files: list[tuple[str, BinaryIO]], creator_id: UUID,
    ip_address: str | None = None, name: str | None = None,
    source: str | None = None, location_name: str | None = None,
    capture_date: date | None = None, description: str | None = None,
    group_name: str | None = None,
    *,
    timezone_name: str | None = None,
    coordinate_system: str | None = None,
    sensor_id: str | None = None,
    upload_mode: str = "auto",
) -> DatasetBatchUploadResponse:
    """Synchronous path for small batches."""
    prepared = prepare_pneuma_batch(
        files, name, source, location_name, capture_date,
        description, group_name,
        timezone_name=timezone_name,
        coordinate_system=coordinate_system,
        sensor_id=sensor_id,
        upload_mode=upload_mode,
    )
    return finish_pneuma_batch(db, prepared, creator_id, ip_address)


def run_pneuma_upload_job(
    job_id: UUID, prepared: PreparedBatch, creator_id: UUID, ip_address: str | None,
) -> None:
    """Persist progress independently of each dataset's atomic transaction."""
    db = SessionLocal()
    job_db = SessionLocal()
    try:
        job = crud_dataset.get_upload_job(job_db, job_id)
        job.status = "RUNNING"
        job.processed_files = prepared.total_files - sum(len(group) for group in prepared.groups.values())
        crud_dataset.save_upload_job(job_db, job)

        def update_progress(count: int) -> None:
            job.processed_files = count
            # Never commit the dataset transaction just to publish progress.
            crud_dataset.save_upload_job(job_db, job)

        result = finish_pneuma_batch(db, prepared, creator_id, ip_address, update_progress)
        job.status = "FAILED" if result.failed_count == result.total_files else "COMPLETED"
        job.result = result.model_dump(mode="json")
        job.processed_files = prepared.total_files
        if job.status == "FAILED":
            job.error_message = "Tất cả file đều lỗi; xem result.files để biết chi tiết"
        crud_dataset.save_upload_job(job_db, job)
    except Exception:
        logger.exception("pNEUMA upload job %s failed", job_id)
        db.rollback()
        job_db.rollback()
        prepared.cleanup()
        job = crud_dataset.get_upload_job(job_db, job_id)
        if job is not None:
            job.status = "FAILED"
            job.error_message = "Upload thất bại; vui lòng thử lại"
            crud_dataset.save_upload_job(job_db, job)
    finally:
        db.close()
        job_db.close()


def get_pneuma_upload_job_response(
    db: Session, job_id: UUID, user_id: UUID,
) -> DatasetUploadJobResponse:
    """Show the persisted group IDs even for jobs saved before grouping existed."""
    job = crud_dataset.get_upload_job(db, job_id)
    if job is None or job.created_by != user_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy upload job")
    result = DatasetBatchUploadResponse.model_validate(job.result) if job.result else None
    if result is not None:
        missing_ids = [item.dataset_id for item in result.datasets
                       if item.dataset_id is not None and item.group_id is None]
        group_ids = crud_dataset.get_dataset_group_ids(db, missing_ids)
        for item in result.datasets:
            if item.group_id is None and item.dataset_id is not None:
                item.group_id = group_ids.get(item.dataset_id)
        result.group_id = _common_group_id(result.datasets)
        result.group_name = _common_group_name(result.datasets)
    return DatasetUploadJobResponse(
        group_id=result.group_id if result is not None else None,
        group_name=result.group_name if result is not None else None,
        job_id=job.id, status=job.status, total_files=job.total_files,
        processed_files=job.processed_files, result=result,
        error_message=job.error_message,
        stage=(getattr(job, 'upload_state', None) or {}).get('stage'),
    )
