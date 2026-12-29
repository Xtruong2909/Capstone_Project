"""Scoped quality jobs, independent of model work and EDA step 1 caches."""

import logging
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.eda import EdaJob, EdaQualityRequest
from app.services import eda_service as eda
from app.services.eda_profile_service import select_profile
from app.services.eda_quality_statistics import inspect_file
from app.services.storage_service import resolve_dataset_file

VERSION = "eda-quality-v5"
PREVIOUS_VERSION = "eda-quality-v4"
logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-quality")
_lock = Lock()
_running: set[Path] = set()


def _folder(user: User) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / VERSION / str(user.id)


def _load(folder: Path, job_id: str) -> EdaJob | None:
    return eda._load(job_id, folder=folder)


def _upgrade_binary_flags(job: EdaJob, job_id: str) -> EdaJob | None:
    """Reclassify exact, already counted 0/1/2 codes; rescan ambiguous inputs."""
    if job.status != "COMPLETED" or not job.result:
        return None
    files = job.result["files"]
    for item in files:
        flag = item["interpolation"]
        column = next((col for col in item["columns"] if col["name"] == "interpolated"), None)
        if not flag or not column:
            return None
        values = {row["value"]: row["count"] for row in flag["values"]}
        known = values.get("0", 0) + values.get("1", 0)
        unknown = values.get("2", 0)
        if (values.keys() - {"0", "1", "2"} or known + unknown != item["rows"]
                or (column["valid"], column["missing"], column["invalid"]) != (known, 0, unknown)
                or item["issues"].get("unsupported_interpolation_code", 0) != unknown
                or flag["count"] != values.get("1", 0)):
            return None
        column.update(invalid=0, unknown=unknown)
        flag.update(unknown=unknown, missing=0, invalid=0)
        item["issues"].pop("unsupported_interpolation_code", None)
        item["examples"].pop("unsupported_interpolation_code", None)
    return job.model_copy(update={"id": job_id, "result": aggregate(files, job.result["multiplier"])})


def start(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: EdaQualityRequest) -> EdaJob:
    dataset, entries, identity, aliases = eda._inputs(db, user, dataset_id, file_id)
    selected = set(map(str, request.session_ids or []))
    chosen = [item for item in entries if not selected or item["id"] in selected]
    if not chosen or len(chosen) > 500 or (selected and len(chosen) != len(request.session_ids)):
        raise HTTPException(422, "Invalid file scope for quality analysis")
    revisions = [eda._source_revision(item["path"]) for item in chosen]
    version = eda._digest([identity, revisions])
    profile_key = select_profile(dataset.source, dataset.drone_id)
    signature = [VERSION, version, file_id, sorted(selected), request.multiplier]
    if profile_key == "swiftraj_yingtian":
        signature.append("yingtian-frame-gaps-v1")
    job_id = eda._digest(signature)
    folder = _folder(user)
    key = folder / job_id
    with _lock:
        cached = _load(folder, job_id)
        if cached and cached.status == "COMPLETED":
            return cached
        if profile_key == "tumdot" and key not in _running:
            previous_id = eda._digest([PREVIOUS_VERSION, version, file_id, sorted(selected), request.multiplier])
            previous = _load(folder.parent.parent / PREVIOUS_VERSION / str(user.id), previous_id)
            if previous and previous.version == version:
                upgraded = _upgrade_binary_flags(previous, job_id)
                if upgraded:
                    eda._save(upgraded, folder=folder)
                    return upgraded
        if request.cached_only:
            raise HTTPException(404, "No saved quality result for this configuration")
        if request.profile_id is None:
            raise HTTPException(422, "Data Understanding is required to run quality analysis")
        profile = eda.get_analysis(db, user, dataset_id, file_id, request.profile_id)
        if profile.status != "COMPLETED" or not profile.result:
            raise HTTPException(409, "Data Understanding must be complete")
        if not {item["id"] for item in chosen} <= set(map(str, profile.session_ids)):
            raise HTTPException(422, "Invalid file scope for Data Understanding")
        if cached and key in _running:
            return cached
        if len(_running) >= 6:
            raise HTTPException(503, "Quality analysis queue is busy")
        job = EdaJob(id=job_id, dataset_id=dataset_id, file_id=file_id, version=version,
                     scope="sessions" if selected else "dataset", session_ids=[item["id"] for item in chosen],
                     status="QUEUED", total_sessions=len(chosen), source_identity=identity)
        eda._save(job, folder=folder)
        _running.add(key)
        columns = {row["session_id"]: row["columns"] for row in profile.result["sessions"]}
        _executor.submit(_run, job, folder, chosen, revisions, columns, aliases,
                         profile_key, request.multiplier)
    return job.model_copy()


def status(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    _, entries, identity, _ = eda._inputs(db, user, dataset_id, file_id)
    folder = _folder(user)
    with _lock:
        job = _load(folder, job_id)
        if not job or (job.dataset_id, job.file_id) != (dataset_id, file_id):
            raise HTTPException(404, "Quality analysis not found")
        if job.status in {"QUEUED", "RUNNING"} and folder / job_id not in _running:
            job.status, job.error = "FAILED", "Analysis interrupted"
            eda._save(job, folder=folder)
    if identity != job.source_identity:
        raise HTTPException(409, "Source data changed; start a new analysis")
    if job.status == "COMPLETED":
        selected = set(map(str, job.session_ids))
        current = [eda._source_revision(item["path"]) for item in entries if item["id"] in selected]
        if job.version != eda._digest([identity, current]):
            raise HTTPException(409, "Source data changed; start a new analysis")
    return job


def aggregate(files: list[dict], multiplier: float) -> dict:
    columns: dict[str, Counter] = defaultdict(Counter)
    issues: Counter = Counter()
    for file in files:
        for column in file["columns"]:
            columns[column["name"]].update({
                key: column.get(key, 0) for key in ("valid", "missing", "invalid", "unknown")
            })
        issues.update(file["issues"])
    flags = [file["interpolation"] for file in files if file["interpolation"] is not None]
    flag_counts: Counter = Counter()
    for flag in flags:
        flag_counts.update({entry["value"]: entry["count"] for entry in flag["values"]})
    return {
        "files": files, "multiplier": multiplier,
        "columns": [{"name": name, **counts} for name, counts in columns.items()],
        "rows": sum(file["rows"] for file in files), "missing_rows": sum(file["missing_rows"] for file in files),
        "duplicates": sum(file["duplicates"] for file in files), "issues": dict(issues),
        "interpolation": {**{key: sum(flag[key] for flag in flags)
                             for key in ("valid", "count", "unknown", "missing", "invalid")},
                          "tracks": flags[0]["tracks"] if len(files) == 1 else None,
                          "values": [{"value": value, "count": count}
                                     for value, count in flag_counts.most_common()]} if flags else None,
    }


def _run(job: EdaJob, folder: Path, entries: list[dict], revisions: list[str],
         columns: dict, aliases: dict, profile: str, multiplier: float) -> None:
    files = []
    try:
        job.status = "RUNNING"
        eda._save(job, folder=folder)
        for entry, revision in zip(entries, revisions, strict=True):
            base = job.processed_rows

            def progress(rows: int, offset: int = base) -> None:
                previous = job.processed_rows // 50000
                job.processed_rows = offset + rows
                if previous != job.processed_rows // 50000:
                    eda._save(job, folder=folder)

            with tempfile.TemporaryDirectory(prefix="quality-", dir=folder) as temporary:
                path = entry["path"]
                if profile == "swiftraj_yingtian" and path.startswith("s3://"):
                    path = str(resolve_dataset_file(path, upload_root=eda.DATASET_UPLOAD_DIR))
                result = inspect_file(path, eda.DATASET_UPLOAD_DIR, Path(temporary) / "quality.db",
                                      profile, columns[entry["id"]], aliases, multiplier, progress,
                                      filename=entry["filename"])
            if eda._source_revision(entry["path"]) != revision:
                raise RuntimeError("Source data changed during analysis")
            files.append({**result, "id": entry["id"], "filename": entry["filename"]})
            job.completed_sessions += 1
            eda._save(job, folder=folder)
        job.result = aggregate(files, multiplier)
        job.status = "COMPLETED"
        eda._save(job, folder=folder)
    except Exception:
        logger.exception("Quality analysis failed")
        job.status, job.error = "FAILED", "Could not analyze the selected files"
        eda._save(job, folder=folder)
    finally:
        with _lock:
            _running.discard(folder / job.id)
