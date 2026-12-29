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
from app.services.raw_recording_service import parse_raw_recording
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
CHUNK_SIZE = 1024 * 1024
ATHENS_TIMEZONE = ZoneInfo("Europe/Athens")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RecordingMetadata:
    dataset_name: str
    recording_date: date | None
    drone_id: str
    scheduled_start: datetime | None
    scheduled_end: datetime | None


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

    def cleanup(self) -> None:
        for item in self.staged_files:
            if item.path is not None:
                item.path.unlink(missing_ok=True)


def parse_recording_filename(filename: str) -> RecordingMetadata:
    if not filename or len(filename) > 255 or "/" in filename or "\\" in filename:
        raise ValueError("Tên file không an toàn hoặc không hợp lệ")
    if raw := parse_raw_recording(filename):
        return RecordingMetadata(raw.dataset_name, raw.recording_date, raw.sensor, None, None)
    match = FILENAME_PATTERN.fullmatch(filename)
    if match is None:
        raise ValueError("Tên CSV không khớp định dạng nguồn được hỗ trợ: pNEUMA, TUMDOT-MUC, TUMDOT-ING, Songdo, CityArtery hoặc SWIFTraj-Yingtian")
    try:
        recording_date = date(int(match["day"][:4]), int(match["day"][4:6]),
                              int(match["day"][6:]))
        start_hour, start_minute = int(match["start"][:2]), int(match["start"][2:])
        end_hour, end_minute = int(match["end"][:2]), int(match["end"][2:])
        start = datetime.combine(recording_date, datetime.min.time(), ATHENS_TIMEZONE).replace(
            hour=start_hour, minute=start_minute,
        )
        end = datetime.combine(recording_date, datetime.min.time(), ATHENS_TIMEZONE).replace(
            hour=end_hour, minute=end_minute,
        )
    except ValueError as exc:
        raise ValueError("Ngày hoặc giờ ghi hình trong tên file không hợp lệ") from exc
    if end <= start:
        raise ValueError("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày")
    drone_id = match["drone"].lower()
    return RecordingMetadata(
        dataset_name=f"{match['day']}-{drone_id}",
        recording_date=recording_date,
        drone_id=drone_id,
        scheduled_start=start,
        scheduled_end=end,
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
    digest = hashlib.sha256()
    size = 0
    path: Path | None = None
    try:
        with NamedTemporaryFile(mode="wb", prefix="upload-", suffix=".csv",
                                dir=staging_dir, delete=False) as target:
            path = Path(target.name)
            while chunk := stream.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_DATASET_UPLOAD_BYTES:
                    raise ValueError(f"File vượt quá {MAX_DATASET_UPLOAD_BYTES} byte")
                if b"\x00" in chunk:
                    raise ValueError("Nội dung không phải CSV văn bản")
                digest.update(chunk)
                target.write(chunk)
        if size == 0:
            raise ValueError("File CSV trống")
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
        raw = parse_raw_recording(staged[0].filename)
        default_location = raw.location if raw else "Athens, Greece"
        effective_source = raw.source if raw else dataset.source if dataset is not None else (source or "pNEUMA")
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
                group_id=group.id,
                created_by=creator_id,
            )
            db.add(dataset)
            db.flush()
        else:
            dataset.group_id = group.id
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
            relative_path = f"{name}/{session_id}.csv"
            session = RecordingSession(
                id=session_id, dataset_id=dataset.id, original_filename=item.filename,
                drone_id=item.metadata.drone_id,
                recording_date=item.metadata.recording_date,
                scheduled_start=item.metadata.scheduled_start,
                scheduled_end=item.metadata.scheduled_end,
                file_path=relative_path, file_size=item.size,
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
            dataset_file = current_file or DatasetFile(id=file_id, dataset_id=dataset.id)
            for field, value in {
                "csv_file_path": single_file_path,
                "data_file_path": single_file_path,
                "parquet_file_path": None,
                "original_filename": first.original_filename if session_count == 1 else None,
                "file_format": "CSV", "file_size_bytes": (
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
                dataset_file.csv_file_path = dataset_file.data_file_path = first.file_path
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
            key=lambda session: (session.scheduled_start, session.id),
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
                scheduled_start=session.scheduled_start.astimezone(ATHENS_TIMEZONE) if session.scheduled_start else None,
                scheduled_end=session.scheduled_end.astimezone(ATHENS_TIMEZONE) if session.scheduled_end else None,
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
) -> PreparedBatch:
    """Validate, hash, and stage files using bounded memory."""
    # A batch may contain several dates or drones. In that case each filename
    # defines its own Dataset; the legacy single-Dataset hints cannot apply.
    parsed_metadata: list[RecordingMetadata | None] = []
    for filename, _stream in files:
        try:
            parsed_metadata.append(parse_recording_filename(filename))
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
                metadata = parsed or parse_recording_filename(filename)
                if not multiple_datasets and (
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
        return PreparedBatch(len(files), results, groups, staged_files,
                             source, location_name, description, group_name)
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
) -> DatasetBatchUploadResponse:
    """Synchronous path for small batches."""
    prepared = prepare_pneuma_batch(files, name, source, location_name, capture_date,
                                    description, group_name)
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
