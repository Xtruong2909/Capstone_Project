"""EDA orchestration: permissions, immutable snapshots and bounded background work."""

import hashlib
import json
import logging
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import DATASET_UPLOAD_DIR
from app.crud import crud_dataset, crud_eda
from app.models.user import User
from app.schemas.eda import EdaJob, EdaRequest, EdaSessionSource, EdaSource
from app.services.dataset_consumer_service import (
    list_approved_group_datasets,
    require_approved_file,
)
from app.services.dataset_file_service import get_file_recording_sessions
from app.services.eda_profile_service import analyze_session, select_profile
from app.services.storage_service import StorageUnavailableError, dataset_csv_revision

logger = logging.getLogger(__name__)
ALGORITHM = "eda-understanding-v5"
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda")
_lock = Lock()
_active: set[str] = set()


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _folder() -> Path:
    return DATASET_UPLOAD_DIR / ".eda" / ALGORITHM


def _save(job: EdaJob, *, folder: Path | None = None) -> None:
    directory = folder or _folder()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{job.id}.json"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                     delete=False) as temp:
        temp_path = Path(temp.name)
        temp.write(job.model_dump_json())
    try:
        temp_path.replace(target)
    finally:
        temp_path.unlink(missing_ok=True)


def _load(job_id: str, *, folder: Path | None = None) -> EdaJob | None:
    if not re.fullmatch(r"[0-9a-f]{64}", job_id):
        return None
    try:
        return EdaJob.model_validate_json(((folder or _folder()) / f"{job_id}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _inputs(db: Session, user: User, dataset_id: UUID, file_id: UUID, *, traffic_workflow: bool = False) -> tuple:
    if user.role_id != "data_scientist":
        raise HTTPException(403, "EDA is available to Data Scientists only")
    require_approved_file(db, user, dataset_id, file_id)
    pair = crud_eda.get_source(db, dataset_id, file_id)
    if pair is None:
        raise HTTPException(404, "Dataset not found")
    dataset, file = pair
    profile = select_profile(dataset.source, dataset.drone_id)
    batch_scope = (profile == "pneuma" or traffic_workflow and profile == "swiftraj_yingtian") and dataset.group_id is not None
    sources = [(dataset, file)]
    if batch_scope:
        sources = []
        for item in list_approved_group_datasets(db, user, dataset.group_id).datasets:
            member = crud_eda.get_source(db, item.dataset_id, item.file_id)
            if member and select_profile(member[0].source, member[0].drone_id) == profile and (
                profile != "swiftraj_yingtian" or member[0].drone_id == dataset.drone_id
            ):
                sources.append(member)
    entries_by_id = {}
    file_versions = []
    for member, member_file in sources:
        file_versions.append((str(member_file.id), member_file.updated_at))
        for session in get_file_recording_sessions(db, member_file):
            if not session.original_filename.lower().endswith(".csv"):
                continue
            entries_by_id[str(session.id)] = {
                "id": str(session.id), "filename": session.original_filename, "size": session.file_size,
                "path": session.file_path, "checksum": session.checksum, "start": session.scheduled_start,
            }
            if batch_scope:
                entries_by_id[str(session.id)].update(dataset_id=str(member.id), file_id=str(member_file.id))
            if profile == "swiftraj_yingtian":
                # Keep frame-relative buckets and cache identity unchanged.
                entries_by_id[str(session.id)].update(
                    start=None, display_start=session.scheduled_start, display_end=session.scheduled_end,
                )
    entries = list(entries_by_id.values())
    entries.sort(key=lambda item: (item["start"] is None, item["start"], item["filename"], item["id"]))
    mapping = crud_dataset.get_dataset_column_mapping(db, dataset_id, file_id)
    if mapping is None:
        mapping = crud_dataset.get_latest_dataset_column_mapping(db, dataset_id)
    aliases = {}
    for row in (mapping.mappings or []) if mapping else ():
        source, target = row.get("source_column"), row.get("target_column")
        if isinstance(source, str) and isinstance(target, str):
            aliases[source] = target.strip().lower()
    identity_entries = entries
    if profile == "swiftraj_yingtian":
        identity_entries = [
            {key: value for key, value in entry.items() if key not in {"display_start", "display_end"}}
            for entry in entries
        ]
    key = [dataset.id, file.id, file.updated_at, dataset.source, dataset.drone_id, identity_entries, aliases]
    if batch_scope:
        key.extend(("pneuma-batch" if profile == "pneuma" else "yingtian-traffic-batch", sorted(file_versions)))
    if profile == "songdo":
        key.append("songdo-schema-v1")
    identity = _digest(key)
    return dataset, entries, identity, aliases


def get_source(db: Session, user: User, dataset_id: UUID, file_id: UUID, *, traffic_workflow: bool = False) -> EdaSource:
    dataset, entries, identity, _ = _inputs(db, user, dataset_id, file_id, traffic_workflow=traffic_workflow)
    profile = select_profile(dataset.source, dataset.drone_id)
    batch = dataset.group.name if dataset.group else None
    batch_scope = (profile == "pneuma" or traffic_workflow and profile == "swiftraj_yingtian") and dataset.group_id is not None
    return EdaSource(
        dataset_id=dataset_id, dataset_name=(batch or "pNEUMA") if batch_scope else dataset.name,
        source=dataset.source, batch=batch, batch_scope=batch_scope, format="CSV",
        profile=profile, version=identity,
        sessions=[EdaSessionSource(session_id=e["id"], filename=e["filename"], size=e["size"],
                                   scheduled_start=e.get("display_start", e["start"]),
                                   scheduled_end=e.get("display_end")) for e in entries],
    )


def _source_revision(path: str) -> str:
    try:
        return dataset_csv_revision(path, upload_root=DATASET_UPLOAD_DIR)
    except StorageUnavailableError as exc:
        raise HTTPException(503, "EDA could not inspect the source file; please retry") from exc


def _understanding_version(identity: str, entries: list[dict], revisions: list[str]) -> str:
    key = [identity, revisions]
    if any("display_start" in entry for entry in entries):
        key.extend(("yingtian-understanding-v1", [entry.get("display_start") for entry in entries]))
    return _digest(key)


def start_analysis(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: EdaRequest) -> EdaJob:
    dataset, entries, identity, aliases = _inputs(db, user, dataset_id, file_id)
    selected = {str(session_id) for session_id in request.session_ids or []}
    if request.session_ids and (len(selected) != len(request.session_ids)
                                or not selected <= {entry["id"] for entry in entries}):
        raise HTTPException(422, "Select unique recording sessions from this dataset")
    if selected:
        entries = [entry for entry in entries if entry["id"] in selected]
    if not entries:
        raise HTTPException(422, "No approved CSV recording sessions available for EDA")
    if len(entries) > 500:
        raise HTTPException(422, "Select up to 500 recording sessions")
    # Snapshot actual object revision (ETag/version for S3, stat for disk) even on a cache hit.
    for entry in entries:
        entry["revision"] = _source_revision(entry["path"])
    profile = select_profile(dataset.source, dataset.drone_id)
    version = _understanding_version(identity, entries, [entry["revision"] for entry in entries])
    job_id = _digest([ALGORITHM, user.id, file_id, version, sorted(selected)])
    with _lock:
        previous = _load(job_id)
        if request.cached_only:
            if previous and previous.status == "COMPLETED":
                return previous
            raise HTTPException(404, "No saved EDA result for the current data and scope")
        if previous and (previous.status == "COMPLETED" or job_id in _active):
            return previous
        if len(_active) >= 6:
            raise HTTPException(503, "EDA queue is busy; please retry")
        job = EdaJob(
            id=job_id, dataset_id=dataset_id, file_id=file_id, version=version, source_identity=identity,
            scope="sessions" if selected else "dataset", session_ids=[entry["id"] for entry in entries],
            status="QUEUED", total_sessions=len(entries),
        )
        # The owner is included in the cache key and checked on every status request.
        _save(job)
        _active.add(job_id)
        _executor.submit(_run, job, entries, profile, aliases)
    return job.model_copy()


def get_analysis(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    _, entries, identity, _ = _inputs(db, user, dataset_id, file_id)
    job = _load(job_id)
    if job is None or job.dataset_id != dataset_id or job.file_id != file_id:
        raise HTTPException(404, "EDA analysis not found")
    # Store ownership independently of file access: a recipient cannot guess another job ID.
    owner_key = _digest([ALGORITHM, user.id, file_id, job.version,
                         sorted(map(str, job.session_ids)) if job.scope == "sessions" else []])
    if owner_key != job_id:
        raise HTTPException(404, "EDA analysis not found")
    selected = {str(value) for value in job.session_ids}
    current = [entry for entry in entries if entry["id"] in selected]
    if len(current) != len(selected) or identity != job.source_identity:
        raise HTTPException(409, "Dataset version changed; run a new EDA analysis")
    if job.status == "COMPLETED" and _understanding_version(
        identity, current, [_source_revision(entry["path"]) for entry in current],
    ) != job.version:
        raise HTTPException(409, "Dataset version changed; run a new EDA analysis")
    with _lock:
        if job.status in ("QUEUED", "RUNNING") and job_id not in _active:
            # Reload under the lock in case a worker just finished.
            job = _load(job_id) or job
            if job.status in ("QUEUED", "RUNNING"):
                job.status = "FAILED"
                job.error = "Analysis was interrupted; run it again"
                _save(job)
    return job


def _continuity(sessions: list[dict]) -> list[dict]:
    boundaries = []
    for left, right in pairwise(sessions):
        previous, following = left["time"] or {}, right["time"] or {}
        status, seconds = "Unknown", None
        if previous.get("absolute_end") and following.get("absolute_start"):
            seconds = (datetime.fromisoformat(following["absolute_start"])
                       - datetime.fromisoformat(previous["absolute_end"])).total_seconds()
            steps = [value for value in (previous.get("step_seconds"), following.get("step_seconds")) if value]
            if steps:
                status = ("Overlapping" if seconds <= 0 else
                          "Gap detected" if seconds > 1.5 * max(steps) else "Continuous")
        boundaries.append({"from": left["filename"], "to": right["filename"], "status": status, "seconds": seconds})
    return boundaries


def _aggregate(sessions: list[dict], scope: str, profile: str = "generic") -> dict:
    columns: dict[str, dict] = {}
    for session in sessions:
        for column in session["columns"]:
            name = column["name"]
            if name not in columns:
                columns[name] = column.copy()
                continue
            combined = columns[name]
            if combined["type"] != column["type"]:
                kinds = {combined["type"], column["type"]} - {"unknown"}
                combined["type"] = (kinds.pop() if len(kinds) == 1 else
                                    "float" if kinds <= {"integer", "float"} else "mixed")
            for field in ("valid", "invalid", "missing", "unknown"):
                combined[field] = combined.get(field, 0) + column.get(field, 0)
    category_list = {item["category"] for session in sessions for item in session["categories"]}
    category_known = (any(s["category_count"] is not None for s in sessions)
                      and not any(s["category_truncated"] for s in sessions))
    return {
        "format": "CSV", "scope": scope, "file_count": len(sessions),
        "session_count": None if profile == "tumdot" else len(sessions),
        "total_bytes": sum(s["size"] for s in sessions), "rows": sum(s["rows"] for s in sessions),
        "observations": sum(s["observations"] for s in sessions), "column_count": len(columns),
        "track_count": sessions[0]["track_count"] if len(sessions) == 1 else None,
        "category_count": len(category_list) if category_known else None,
        "columns": list(columns.values()), "sessions": sessions, "continuity": _continuity(sessions),
    }


def _run(job: EdaJob, entries: list[dict], profile: str, aliases: dict[str, str]) -> None:
    completed = []
    try:
        job.status = "RUNNING"
        _save(job)
        for entry in entries:
            base = job.processed_rows

            def progress(rows: int, offset: int = base) -> None:
                previous = job.processed_rows
                job.processed_rows = offset + rows
                if job.processed_rows // 50000 > previous // 50000:
                    _save(job)

            with tempfile.TemporaryDirectory(prefix="eda-", dir=_folder()) as work:
                summary = analyze_session(
                    entry["path"], root=DATASET_UPLOAD_DIR, sqlite_path=Path(work) / "counts.sqlite",
                    profile_key=profile, scheduled_start=entry.get("display_start", entry["start"]), progress=progress,
                    mapped_columns=aliases, filename=entry["filename"],
                )
            if dataset_csv_revision(entry["path"], upload_root=DATASET_UPLOAD_DIR) != entry["revision"]:
                raise RuntimeError("Source file changed during analysis")
            completed.append({**summary, "session_id": entry["id"],
                              "filename": entry["filename"], "size": entry["size"]})
            job.completed_sessions = len(completed)
            _save(job)
        job.result = _aggregate(completed, job.scope, profile)
        job.status = "COMPLETED"
        _save(job)
    except Exception:
        logger.exception("EDA analysis failed", extra={"analysis_id": job.id})
        job.status = "FAILED"
        job.error = "Could not analyze the selected files. Check storage access and CSV format, then retry."
        _save(job)
    finally:
        with _lock:
            _active.discard(job.id)
