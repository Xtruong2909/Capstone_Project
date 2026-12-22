"""Authorized background jobs for EDA relationships."""

import json
import logging
import re
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import combinations_with_replacement, islice
from pathlib import Path
from threading import Lock
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.eda import EdaJob, EdaRelationshipRequest
from app.services import eda_service as eda
from app.services import univariate_service as uv
from app.services.eda_profile_service import NULLS, PROFILES, _records, _type, select_profile
from app.services.eda_relationship_statistics import analyze_pair, ingest

VERSION = "eda-relationships-v2"
logger = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-relationships")
lock = Lock()
active: set[Path] = set()


def _folder(user: User) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / VERSION / str(user.id)


def _eligible(column: dict) -> bool:
    # Opaque numeric keys/codes may lack semantic metadata in newly uploaded datasets.
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", column["name"])
    tokens = set(re.findall(r"[a-z]+", name.lower()))
    return column["kind"] == "numeric" and not column.get("components") and not tokens.intersection({
        "id", "identifier", "key", "code", "timestamp", "time", "category", "class", "label", "flag",
        "interpolated", "type", "uuid", "datetime", "date",
    })


def _scope(entries: list[dict], session_ids: list[UUID] | None) -> list[dict]:
    selected = set(map(str, session_ids or []))
    if selected and (len(selected) != len(session_ids or []) or not selected <= {entry["id"] for entry in entries}):
        raise HTTPException(422, "Select unique recording sessions from this dataset")
    return [entry for entry in entries if not selected or entry["id"] in selected]


def _columns(entry: dict, profile: str, aliases: dict) -> list[dict]:
    metadata = PROFILES.get(profile)
    # CSV has no declared types. Only probe a bounded sample from one recording
    # for columns without a known schema; never launch a Data Understanding job.
    with _records(entry["path"], eda.DATASET_UPLOAD_DIR, profile) as (names, records, _):
        fields = [metadata.fields.get(aliases.get(name, name.lower())) if metadata else None for name in names]
        sample = list(islice(records, 128)) if any(field is None for field in fields) else []
    columns = []
    for index, (name, field) in enumerate(zip(names, fields, strict=True)):
        if field:
            columns.append({"name": name, "type": field.type, "group": field.group,
                            "unit": field.unit, "meaning": field.meaning})
        else:
            types = {_type(row[index].strip()) for row in sample
                     if len(row) > index and row[index].strip().lower() not in NULLS}
            inferred = "float" if "float" in types else "integer"
            if types and types <= {"integer", "float"}:
                columns.append({"name": name, "type": inferred, "group": "Other", "unit": None})
    return [column for column in uv.columns_for(columns, profile)
            if _eligible(column) and _eligible({**column, "name": aliases.get(column["name"], column["name"])})]


def _reverse_result(result: dict) -> dict:
    return {**result, "trend": result["reverse_trend"], "reverse_trend": result["trend"],
            "x_domain": result["y_domain"], "y_domain": result["x_domain"]}


def variables(db: Session, user: User, dataset_id: UUID, file_id: UUID,
              session_ids: list[UUID] | None) -> list[dict]:
    dataset, entries, _, aliases = eda._inputs(db, user, dataset_id, file_id)
    chosen = _scope(entries, session_ids)
    return _columns(chosen[0], select_profile(dataset.source, dataset.drone_id), aliases) if chosen else []


def start(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: EdaRelationshipRequest) -> EdaJob:
    if (request.mode == "matrix" and len(set(request.columns)) != len(request.columns)
            or request.mode == "pair" and len(request.columns) != 2):
        raise HTTPException(422, "Invalid quantitative variable selection")
    dataset, all_entries, identity, aliases = eda._inputs(db, user, dataset_id, file_id)
    entries = _scope(all_entries, request.session_ids)
    if not entries or len(entries) > 500:
        raise HTTPException(422, "Select between 1 and 500 recording sessions")
    profile = select_profile(dataset.source, dataset.drone_id)
    revisions = [eda._source_revision(entry["path"]) for entry in entries]
    entries = [{**entry, "revision": rev} for entry, rev in zip(entries, revisions, strict=True)]
    version = eda._digest([identity, revisions])
    prepared = {"entries": entries, "profile": profile, "aliases": aliases}
    job_prefix = [VERSION, file_id, version, request.mode]
    entry_ids = [entry["id"] for entry in entries]
    job_id = eda._digest([*job_prefix, request.columns, entry_ids])
    folder = _folder(user)
    key = folder / job_id
    with lock:
        saved = eda._load(job_id, folder=folder)
        if saved and (saved.status == "COMPLETED" or key in active):
            return saved
        if request.mode == "pair" and request.columns[0] != request.columns[1]:
            reverse_id = eda._digest([*job_prefix, request.columns[::-1], entry_ids])
            reverse = eda._load(reverse_id, folder=folder)
            if reverse and reverse.status == "COMPLETED" and reverse.result:
                other = reverse.result["pairs"][0]
                pair = _reverse_result(other)
                pair.update(x=other["y"], y=other["x"],
                            points=[{"x": point["y"], "y": point["x"]} for point in other["points"]])
                saved = reverse.model_copy(update={"id": job_id, "result": {
                    "columns": reverse.result["columns"][::-1], "pairs": [pair],
                }})
                eda._save(saved, folder=folder)
                return saved
        if request.cached_only:
            raise HTTPException(404, "No saved relationship analysis")
    choices = {column["name"]: column for column in _columns(entries[0], profile, aliases)}
    if any(name not in choices for name in request.columns):
        raise HTTPException(422, "Select quantitative observation columns")
    columns = [choices[name] for name in request.columns]
    with lock:
        saved = eda._load(job_id, folder=folder)
        if saved and (saved.status == "COMPLETED" or key in active):
            return saved
        if len(active) >= 6:
            raise HTTPException(503, "Relationship analysis queue is busy")
        job = EdaJob(id=job_id, dataset_id=dataset_id, file_id=file_id, version=version,
                     source_identity=identity, scope="sessions" if request.session_ids else "dataset",
                     session_ids=[entry["id"] for entry in entries], status="QUEUED", total_sessions=len(entries))
        eda._save(job, folder=folder)
        active.add(key)
        executor.submit(_run, job, folder, prepared, columns, request.mode)
        return job.model_copy()


def status(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    _, entries, identity, _ = eda._inputs(db, user, dataset_id, file_id)
    folder = _folder(user)
    with lock:
        job = eda._load(job_id, folder=folder)
        if not job or (job.dataset_id, job.file_id) != (dataset_id, file_id):
            raise HTTPException(404, "Relationship analysis not found")
        if job.status in {"QUEUED", "RUNNING"} and folder / job_id not in active:
            job.status, job.error = "FAILED", "Analysis interrupted; start it again"
            eda._save(job, folder=folder)
    if identity != job.source_identity:
        raise HTTPException(409, "Source data changed; start a new analysis")
    if job.status == "COMPLETED":
        selected = set(map(str, job.session_ids))
        revisions = [eda._source_revision(entry["path"]) for entry in entries if entry["id"] in selected]
        if job.version != eda._digest([identity, revisions]):
            raise HTTPException(409, "Source data changed; start a new analysis")
    return job


def _run(job: EdaJob, folder: Path, prepared: dict, columns: list[dict], mode: str) -> None:
    try:
        job.status = "RUNNING"
        eda._save(job, folder=folder)
        scope_key = eda._digest([job.version, job.session_ids])
        with (
            closing(sqlite3.connect(folder / "pair_cache.sqlite")) as cache,
            tempfile.TemporaryDirectory(prefix="relationships-", dir=folder) as storage,
            closing(sqlite3.connect(Path(storage) / "observations.sqlite")) as db,
        ):
            cache.execute("CREATE TABLE IF NOT EXISTS pairs (key TEXT PRIMARY KEY, result TEXT NOT NULL)")
            db.execute("PRAGMA temp_store=FILE")
            fields = ",".join(f"c{index} REAL" for index in range(len(columns)))
            db.execute(f"CREATE TABLE observations({fields})")
            indices = [(0, 1)] if mode == "pair" else combinations_with_replacement(range(len(columns)), 2)
            pairs = []
            planned = []
            for x, y in indices:
                names = (columns[x]["name"], columns[y]["name"])
                key = eda._digest([scope_key, sorted(names)])
                previous = cache.execute("SELECT result FROM pairs WHERE key=?", (key,)).fetchone()
                planned.append((x, y, names, key, json.loads(previous[0]) if previous else None))
            if mode == "pair" or any(previous is None for *_, previous in planned):
                _read_recordings(db, job, folder, prepared, columns)
            else:
                job.completed_sessions = job.total_sessions
                first = planned[0][-1]["result"]
                job.processed_rows = first["valid"] + first["excluded"]
            for x, y, names, key, previous in planned:
                if previous:
                    cached = previous["result"]
                    if previous["x"] != names[0]:
                        cached = _reverse_result(cached)
                else:
                    cached = None
                result = analyze_pair(db, x, y, job.processed_rows, scatter=mode == "pair", cached=cached)
                if previous is None:
                    cache.execute("INSERT OR REPLACE INTO pairs VALUES (?,?)",
                                  (key, json.dumps({"x": names[0], "result": {**result, "points": []}})))
                pairs.append({"x": names[0], "y": names[1], **result})
            cache.commit()
        job.result = {"columns": columns, "pairs": pairs}
        job.status = "COMPLETED"
        eda._save(job, folder=folder)
    except Exception:
        logger.exception("Relationship analysis failed")
        job.status, job.result, job.error = "FAILED", None, "Could not analyze the selected data"
        eda._save(job, folder=folder)
    finally:
        with lock:
            active.discard(folder / job.id)


def _read_recordings(db: sqlite3.Connection, job: EdaJob, folder: Path,
                     prepared: dict, columns: list[dict]) -> None:
    for entry in prepared["entries"]:
        previous = job.processed_rows

        def report(count: int, offset: int = previous) -> None:
            if offset + count - job.processed_rows >= 32_768:
                job.processed_rows = offset + count
                eda._save(job, folder=folder)

        count = ingest(db, entry, eda.DATASET_UPLOAD_DIR, prepared["profile"], prepared["aliases"], columns, report)
        job.processed_rows = previous + count
        db.commit()
        if entry["revision"] != eda._source_revision(entry["path"]):
            raise RuntimeError("Source changed during analysis")
        job.completed_sessions += 1
        eda._save(job, folder=folder)
