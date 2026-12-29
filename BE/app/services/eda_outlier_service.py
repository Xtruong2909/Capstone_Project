"""Versioned read-only outlier jobs with paginated SQLite details."""

import logging
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.eda import EdaJob, EdaOutlierRequest
from app.schemas.univariate import UnivariateRequest, UnivariateScope
from app.services import eda_service as eda
from app.services import univariate_service as uv
from app.services.eda_outlier_statistics import summarize
from app.services.eda_profile_service import select_profile
from app.services.storage_service import resolve_dataset_file
from app.services.univariate_statistics import ingest

VERSION = "eda-outliers-v1"
logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-outliers")
_lock = Lock()
_running: set[Path] = set()


def _folder(user: User) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / VERSION / str(user.id)


def start(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: EdaOutlierRequest) -> EdaJob:
    dataset, entries, identity, _ = eda._inputs(db, user, dataset_id, file_id)
    selected = str(request.session_id) if request.session_id else None
    entries = [entry for entry in entries if selected is None or selected == entry["id"]]
    if not entries or len(entries) > 500:
        raise HTTPException(422, "Select an available scope of at most 500 files")
    revisions = [eda._source_revision(entry["path"]) for entry in entries]
    version = eda._digest([identity, revisions])
    threshold = request.threshold if request.threshold is not None else (1.5 if request.method == "iqr" else 3.0)
    signature = [VERSION, file_id, version, selected, request.column, request.method, threshold]
    if select_profile(dataset.source, dataset.drone_id) == "swiftraj_yingtian":
        signature.append("yingtian-outlier-time-v1")
    job_id = eda._digest(signature)
    folder = _folder(user)
    key = folder / job_id
    with _lock:
        cached = eda._load(job_id, folder=folder)
        if cached and cached.status == "COMPLETED" and key.with_suffix(".sqlite").is_file():
            return cached
        if request.cached_only:
            raise HTTPException(404, "No saved outlier result for this configuration")
        if cached and key in _running:
            return cached

    if not request.profile_id:
        raise HTTPException(422, "Data Understanding is required")
    uv_request = UnivariateRequest(scopes=[UnivariateScope(
        dataset_id=dataset_id, file_id=file_id, profile_id=request.profile_id,
        session_ids=[request.session_id] if request.session_id else None, column=request.column,
    )])
    prepared = uv._prepare(db, user, uv_request)
    item = prepared[0]
    if item["column"]["kind"] != "numeric":
        raise HTTPException(422, "Outlier detection requires a quantitative variable")
    if item["identity"] != identity or [entry["revision"] for entry in item["entries"]] != revisions:
        raise HTTPException(409, "Source changed during preparation")
    prior = uv._load(uv._path(user.id, uv._identity(prepared, uv_request)))
    previous = None
    if prior and prior[0].status == "COMPLETED" and prior[0].result and prior[0].result["kind"] == "numeric":
        previous = prior[0].result["series"][0]

    with _lock:
        cached = eda._load(job_id, folder=folder)
        if cached and (key in _running or (cached.status == "COMPLETED" and key.with_suffix(".sqlite").is_file())):
            return cached
        if len(_running) >= 6:
            raise HTTPException(503, "Outlier analysis queue is busy")
        job = EdaJob(id=job_id, dataset_id=dataset_id, file_id=file_id, version=version,
                     scope="sessions" if selected else "dataset", session_ids=[entry["id"] for entry in entries],
                     status="QUEUED", total_sessions=len(entries), source_identity=identity)
        eda._save(job, folder=folder)
        _running.add(key)
        _executor.submit(_run, job, folder, item, request.method, threshold, previous)
    return job.model_copy()


def status(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    _, entries, identity, _ = eda._inputs(db, user, dataset_id, file_id)
    folder = _folder(user)
    with _lock:
        job = eda._load(job_id, folder=folder)
        if not job or (job.dataset_id, job.file_id) != (dataset_id, file_id):
            raise HTTPException(404, "Outlier analysis not found")
        if job.status in {"QUEUED", "RUNNING"} and folder / job_id not in _running:
            job.status, job.error = "FAILED", "Analysis interrupted; start it again"
            eda._save(job, folder=folder)
    if identity != job.source_identity:
        raise HTTPException(409, "Source data changed; start a new analysis")
    if job.status == "COMPLETED":
        selected = set(map(str, job.session_ids))
        current = [eda._source_revision(item["path"]) for item in entries if item["id"] in selected]
        if job.version != eda._digest([identity, current]):
            raise HTTPException(409, "Source data changed; start a new analysis")
    return job


def details(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str,
            session_id: UUID | None, side: str | None, page: int, limit: int) -> dict:
    job = status(db, user, dataset_id, file_id, job_id)
    if job.status != "COMPLETED":
        raise HTTPException(409, "Outlier analysis must be complete")
    files = {file["id"]: file for file in job.result["files"]}
    key = str(session_id) if session_id else None
    if key and key not in files:
        raise HTTPException(422, "File is not part of this analysis")
    filters = []
    params = []
    if key:
        filters.append("file_id=?")
        params.append(key)
    if side:
        filters.append("side=?")
        params.append(side)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    total = sum(file[side] if side else file["below"] + file["above"]
                for file in ([files[key]] if key else files.values()))
    path = _folder(user) / f"{job_id}.sqlite"
    if not path.is_file():
        raise HTTPException(409, "Details unavailable; run the analysis again")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as outliers:
        found = outliers.execute(f"""SELECT file_id,track,stamp,value,side,severity FROM outliers{where}
            ORDER BY severity DESC,rowid LIMIT ? OFFSET ?""", (*params, limit, (page - 1) * limit)).fetchall()
    return {"total": total, "page": page, "limit": limit, "items": [
        {"filename": files[file]["filename"], "track": track, "timestamp": stamp,
         "value": value, "side": direction, "severity": severity}
        for file, track, stamp, value, direction, severity in found
    ]}


def _calculate(job: EdaJob, folder: Path, item: dict, method: str, threshold: float, previous: dict | None) -> dict:
    files = []
    with tempfile.TemporaryDirectory(prefix="eda-outliers-", dir=folder) as temporary:
        work = Path(temporary)
        details_path = work / "details.sqlite"
        with closing(sqlite3.connect(work / "distribution.sqlite")) as combined:
            combined.execute("PRAGMA temp_store=FILE")
            combined.execute("CREATE TABLE distribution(series INTEGER, value REAL, track TEXT, stamp REAL, file_id TEXT)")
            for entry in item["entries"]:
                base = job.processed_rows

                def progress(rows: int, offset: int = base) -> None:
                    previous_block = job.processed_rows // 100_000
                    job.processed_rows = offset + rows
                    if job.processed_rows // 100_000 > previous_block:
                        eda._save(job, folder=folder)

                scratch = work / "file.sqlite"
                source_entry = entry
                if item["profile"] == "swiftraj_yingtian" and entry["path"].startswith("s3://"):
                    local = resolve_dataset_file(entry["path"], upload_root=eda.DATASET_UPLOAD_DIR)
                    source_entry = {**entry, "path": str(local)}
                with closing(sqlite3.connect(scratch)) as source:
                    excluded = ingest(source, source_entry, eda.DATASET_UPLOAD_DIR, item["profile"], item["aliases"],
                                      item["column"], 60, progress, track_column=item["track_column"],
                                      raw_only=True, keep_details=True)
                    valid = source.execute("SELECT count(*) FROM records").fetchone()[0]
                    source.commit()
                if eda._source_revision(entry["path"]) != entry["revision"]:
                    raise RuntimeError("Source changed during outlier analysis")
                combined.execute("ATTACH DATABASE ? AS part", (str(scratch),))
                combined.execute("INSERT INTO distribution SELECT 0,value,track,stamp,? FROM part.records", (entry["id"],))
                combined.commit()
                combined.execute("DETACH DATABASE part")
                scratch.unlink()
                files.append({"id": entry["id"], "filename": entry["filename"], "valid": valid,
                              "observations": job.processed_rows - base, **excluded})
                job.completed_sessions += 1
                eda._save(job, folder=folder)
            if previous is None:
                combined.execute("CREATE INDEX distribution_order ON distribution(series,value)")
            combined.execute("ATTACH DATABASE ? AS details", (str(details_path),))
            result = summarize(combined, files, method, threshold, previous)
            combined.commit()
        details_path.replace(folder / f"{job.id}.sqlite")
    return {**result, "column": item["column"]}


def _run(job: EdaJob, folder: Path, item: dict, method: str, threshold: float, previous: dict | None) -> None:
    try:
        job.status = "RUNNING"
        eda._save(job, folder=folder)
        job.result = _calculate(job, folder, item, method, threshold, previous)
        job.status = "COMPLETED"
        eda._save(job, folder=folder)
    except Exception:
        logger.exception("Outlier analysis failed")
        job.status, job.result, job.error = "FAILED", None, "Could not analyze the selected data"
        eda._save(job, folder=folder)
    finally:
        with _lock:
            _running.discard(folder / job.id)
