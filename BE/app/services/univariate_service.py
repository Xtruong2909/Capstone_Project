"""Univariate jobs share EDA provenance, permissions and source revisions."""

import json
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
from app.schemas.univariate import UnivariateJob, UnivariateRequest
from app.services import eda_service as eda
from app.services.eda_profile_service import PROFILES, select_profile
from app.services.univariate_statistics import histogram, ingest, numeric_stats

ALGORITHM = "univariate-v3"
PNEUMA_VARIABLES = {
    "avg_speed": ("Velocity", "vehicle"),
    "speed": ("Velocity", "observation"),
    "lon_acc": ("Acceleration", "observation"),
    "lat_acc": ("Acceleration", "observation"),
    "traveled_d": ("Distance", "vehicle"),
    "type": ("Vehicle Category", "vehicle"),
}
logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-univariate")
_lock = Lock()
_active: set[str] = set()


def columns_for(columns: list[dict], profile: str) -> list[dict]:
    groups = {"Time": "time", "Identifier": "identifier",
              "Vehicle Category": "category", "Data Quality": "quality"}
    result = []
    for column in columns:
        kind = groups.get(column["group"])
        if kind is None:
            kind = "numeric" if column["type"] in {"integer", "float"} else "category"
        result.append({**column, "kind": kind})
    spec = PROFILES.get(profile)
    axes = [next((c for c in result if c["name"].lower() == f"velocity_{axis}" and
                  c["group"] == "Velocity" and c["unit"] == "m/s"), None) for axis in "xy"]
    if spec and spec.crs and all(axes):
        result.append({"name": "@horizontal_speed", "meaning": "Horizontal velocity magnitude",
                       "type": "float", "group": "Velocity", "kind": "numeric", "unit": "m/s",
                       "components": [c["name"] for c in axes]})
    return result


def univariate_columns(columns: list[dict], profile: str) -> list[dict]:
    if profile != "pneuma":
        return columns_for(columns, profile)
    by_name = {column["name"].lower(): column for column in columns}
    fields = PROFILES["pneuma"].fields
    return [
        {**by_name[name], "group": group, "kind": "category" if name == "type" else "numeric",
         "type": fields[name].type, "unit": fields[name].unit, "meaning": fields[name].meaning,
         "observation_unit": unit}
        for name, (group, unit) in PNEUMA_VARIABLES.items() if name in by_name
    ]


def variable_options(
    db: Session, user: User, dataset_id: UUID, file_id: UUID, profile_id: str,
    session_ids: list[UUID] | None = None,
) -> list[dict]:
    job = eda.get_analysis(db, user, dataset_id, file_id, profile_id)
    if job.status != "COMPLETED" or not job.result:
        raise HTTPException(409, "Complete Data Understanding before selecting a variable")
    source = eda.get_source(db, user, dataset_id, file_id)
    selected = set(map(str, session_ids or []))
    if selected and not selected <= set(map(str, job.session_ids)):
        raise HTTPException(422, "Data Understanding must cover all selected files")
    variables = univariate_columns(_profile_columns(job.result, selected), source.profile)
    if selected:
        names_by_file = [
            {column["name"] for column in session["columns"]}
            for session in job.result["sessions"] if session["session_id"] in selected
        ]
        for variable in variables:
            names = set(variable.get("components", [variable["name"]]))
            variable["present_in_all"] = all(names <= names_in_file for names_in_file in names_by_file)
    return variables


def _profile_columns(result: dict, selected: set[str]) -> list[dict]:
    if not selected:
        return result["columns"]
    return list({
        column["name"]: column
        for session in result["sessions"] if session["session_id"] in selected
        for column in session["columns"]
    }.values())


def _prepare(db: Session, user: User, request: UnivariateRequest) -> list[dict]:
    prepared = []
    if request.mode != "records" or request.region or request.line or request.segment_km:
        raise HTTPException(422, "Univariate Analysis only supports raw observations")
    if len({(scope.dataset_id, scope.file_id, scope.column) for scope in request.scopes}) != 1:
        raise HTTPException(422, "Compare one variable within one dataset")
    for scope in request.scopes:
        dataset, entries, identity, aliases = eda._inputs(db, user, scope.dataset_id, scope.file_id)
        job = eda.get_analysis(db, user, scope.dataset_id, scope.file_id, scope.profile_id)
        if job.status != "COMPLETED" or not job.result:
            raise HTTPException(409, "A completed Data Understanding result is required")
        selected = set(map(str, scope.session_ids or []))
        if len(selected) != len(scope.session_ids or []):
            raise HTTPException(422, "Duplicate recording selections are not allowed")
        covered = set(map(str, job.session_ids))
        required = selected or {e["id"] for e in entries}
        if not required or not required <= covered:
            raise HTTPException(422, "Data Understanding must cover all selected files")
        profile = select_profile(dataset.source, dataset.drone_id)
        metadata = PROFILES.get(profile)
        columns = _profile_columns(job.result, selected)
        column = next((c for c in univariate_columns(columns, profile) if c["name"] == scope.column), None)
        if column is None:
            raise HTTPException(422, "The selected variable was not found in Data Understanding")
        chosen = [{**e, "revision": eda._source_revision(e["path"])}
                  for e in entries if e["id"] in required]
        axis = aliases.get(column["name"], column["name"].lower()).rsplit("_", 1)[-1]
        axis = axis if axis in {"x", "y", "z"} else None
        signature = (column["kind"], column["meaning"], column["unit"], axis)
        if column["group"] == "Position" or column.get("components"):
            signature += (metadata.crs if metadata else None,)
        track_column = next((c["name"] for c in columns if c["group"] == "Identifier"), None)
        if profile == "pneuma":
            aliases = {}  # Step 2 uses native pNEUMA names and units.
        batch = dataset.group.name if profile == "pneuma" and dataset.group else None
        prepared.append({"dataset": batch or dataset.name, "scope": scope, "entries": chosen, "track_column": track_column,
                         "identity": identity, "profile": profile, "aliases": aliases,
                         "column": column, "signature": signature})
    if len({(item["scope"].file_id, tuple(e["id"] for e in item["entries"]))
            for item in prepared}) != len(prepared):
        raise HTTPException(422, "Choose distinct datasets or files to compare")
    if len(prepared) > 1:
        signature = prepared[0]["signature"]
        if any(item["signature"] != signature for item in prepared):
            raise HTTPException(422, "The variable must have matching metadata in every file")
    if sum(len(item["entries"]) for item in prepared) > 500:
        raise HTTPException(422, "Analyze at most 500 files per request")
    return prepared


def _identity(prepared: list[dict], request: UnivariateRequest) -> str:
    return eda._digest([ALGORITHM, request.model_dump(exclude={"cached_only", "scopes"}), [
        [item["scope"].model_dump(exclude={"profile_id", "session_ids"}), item["identity"],
         [(e["id"], e["revision"]) for e in item["entries"]], item["signature"],
         *(["pneuma-vehicle-v1"] if item.get("profile") == "pneuma" else [])]
        for item in prepared
    ]])


def _path(owner: UUID, job_id: str) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / ALGORITHM / str(owner) / (job_id + ".json")


def _save(path: Path, job: UnivariateJob, request: UnivariateRequest) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
        temp.write(json.dumps([job.model_dump(mode="json"), request.model_dump(mode="json")], allow_nan=False))
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _load(path: Path) -> tuple[UnivariateJob, UnivariateRequest] | None:
    try:
        job, request = json.loads(path.read_text(encoding="utf-8"))
        if job.get("result") is not None:
            job["result"].pop("time_series", None)
        return UnivariateJob.model_validate(job), UnivariateRequest.model_validate(request)
    except FileNotFoundError:
        return None


def start(db: Session, user: User, request: UnivariateRequest) -> UnivariateJob:
    if request.mode == "records":
        request = request.model_copy(update={"interval": 60, "max_gap_seconds": 1.0})
    prepared = _prepare(db, user, request)
    job_id = _identity(prepared, request)
    path = _path(user.id, job_id)
    active_key = str(path)
    with _lock:
        saved = _load(path)
        if saved and saved[0].status == "COMPLETED":
            return saved[0]
        if request.cached_only:
            raise HTTPException(404, "No saved Univariate result for this configuration")
        if saved and active_key in _active:
            return saved[0]
        if len(_active) >= 6:
            raise HTTPException(503, "Univariate analysis queue is busy; retry later")
        path.parent.mkdir(parents=True, exist_ok=True)
        job = UnivariateJob(id=job_id, total_files=sum(len(item["entries"]) for item in prepared))
        _save(path, job, request)
        _active.add(active_key)
        _executor.submit(_run, path, job, request, prepared)
        return job.model_copy()


def status(db: Session, user: User, job_id: str) -> UnivariateJob:
    path = _path(user.id, job_id)
    with _lock:
        saved = _load(path)
        if not saved:
            raise HTTPException(404, "Univariate analysis not found")
        job, request = saved
        if job.status in {"QUEUED", "RUNNING"} and str(path) not in _active:
            job.status, job.error = "FAILED", "Analysis interrupted; start it again"
            _save(path, job, request)
    if request.mode != "records":
        raise HTTPException(404, "Univariate analysis not found")
    for scope in request.scopes:
        eda._inputs(db, user, scope.dataset_id, scope.file_id)
    if job.status == "COMPLETED" and _identity(_prepare(db, user, request), request) != job_id:
        raise HTTPException(409, "Source data changed; start a new analysis")
    return job


def _calculate(path: Path, job: UnivariateJob, request: UnivariateRequest, prepared: list[dict]) -> dict:
    with closing(sqlite3.connect("")) as combined:
        combined.execute("PRAGMA temp_store=FILE")
        combined.execute("CREATE TABLE distribution(series INTEGER, value, track TEXT)")
        summaries = []
        kind = prepared[0]["column"]["kind"]
        continuous = kind == "numeric"
        per_vehicle = prepared[0]["column"].get("observation_unit") == "vehicle"
        for series, item in enumerate(prepared):
            for entry in item["entries"]:
                base = job.rows_read

                def progress(rows: int, offset: int = base) -> None:
                    previous_block = job.rows_read // 100_000
                    job.rows_read = offset + rows
                    if job.rows_read // 100_000 > previous_block:
                        _save(path, job, request)

                with tempfile.TemporaryDirectory(prefix="eda-univariate-") as folder:
                    scratch = Path(folder) / "observations.sqlite"
                    with closing(sqlite3.connect(scratch)) as db:
                        db.execute("PRAGMA temp_store=FILE")
                        ingest(db, entry, eda.DATASET_UPLOAD_DIR, item["profile"], item["aliases"],
                               item["column"], request.interval, progress, track_column=item.get("track_column"),
                               raw_only=True, per_vehicle=per_vehicle)
                        projection = "value, track" if kind in {"category", "quality"} else "value, NULL"
                        sql = f"SELECT {projection} FROM records WHERE value IS NOT NULL"
                        if per_vehicle:
                            # Each scratch DB is one recording, so IDs in other sessions remain distinct.
                            sql = """SELECT value, NULL FROM records WHERE rowid IN (
                                SELECT coalesce(min(CASE WHEN value IS NOT NULL THEN rowid END), min(rowid))
                                FROM records WHERE track IS NOT NULL GROUP BY track
                            )"""
                        if kind != "identifier":
                            combined.executemany("INSERT INTO distribution VALUES (?, ?, ?)",
                                                 ((series, value, track) for value, track in db.execute(sql)))
                        else:
                            combined.execute("""INSERT INTO distribution VALUES (?, ?, ?)""", (
                                series, db.execute("SELECT count(value) FROM records").fetchone()[0],
                                db.execute("SELECT count(DISTINCT value) FROM records").fetchone()[0],
                            ))
                if eda._source_revision(entry["path"]) != entry["revision"]:
                    raise RuntimeError("Source changed during Univariate analysis")
                job.completed_files += 1
                _save(path, job, request)
        combined.execute("CREATE INDEX distribution_order ON distribution(series, value)")
        for series, item in enumerate(prepared):
            single = len(item["entries"]) == 1
            label = item["dataset"]
            if single:
                label += " · " + item["entries"][0]["filename"]
            if continuous:
                summary = numeric_stats(combined, series)
            elif kind == "identifier":
                count, distinct = combined.execute("SELECT sum(value), max(track) FROM distribution WHERE series=?",
                                                  (series,)).fetchone()
                summary = {"count": count, "distinct_tracks": int(distinct) if single else None}
            elif per_vehicle:
                total, classified = combined.execute(
                    "SELECT count(*), count(value) FROM distribution WHERE series=?", (series,),
                ).fetchone()
                groups = combined.execute("""SELECT value, count(*) FROM distribution
                    WHERE series=? AND value IS NOT NULL GROUP BY value ORDER BY count(*) DESC, value""",
                                          (series,)).fetchall()
                summary = {"count": total, "category_count": len(groups), "groups": [
                    {"value": value, "count": count, "percent": 100 * count / classified}
                    for value, count in groups
                ]}
            else:
                count = combined.execute("SELECT count(*) FROM distribution WHERE series=?", (series,)).fetchone()[0]
                summary = {"count": count}
                if kind in {"category", "quality"}:
                    groups = combined.execute("""SELECT value, count(*), count(DISTINCT track)
                        FROM distribution WHERE series=? GROUP BY value ORDER BY count(*) DESC, value LIMIT 51""",
                                              (series,)).fetchall()
                    summary.update({"truncated": len(groups) > 50, "groups": [
                        {"value": value, "count": amount, "percent": 100 * amount / count,
                         "tracks": tracks if single and tracks else None}
                        for value, amount, tracks in groups[:50]
                    ]})
            summaries.append({"label": label, **summary})
        distribution = histogram(combined, summaries) if continuous else None
        return {"kind": "numeric" if continuous else kind, "column": prepared[0]["column"],
                "mode": request.mode, "interval": request.interval, "series": summaries,
                "histogram": distribution}


def _run(path: Path, job: UnivariateJob, request: UnivariateRequest, prepared: list[dict]) -> None:
    try:
        job.status = "RUNNING"
        _save(path, job, request)
        job.result = _calculate(path, job, request, prepared)
        job.status = "COMPLETED"
        _save(path, job, request)
    except Exception:
        logger.exception("Univariate analysis failed")
        job.status, job.result, job.error = "FAILED", None, "Could not analyze the selected data"
        _save(path, job, request)
    finally:
        with _lock:
            _active.discard(str(path))
