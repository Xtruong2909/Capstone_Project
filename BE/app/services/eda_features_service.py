"""Feature engineering runs are isolated from training tables and raw datasets."""

import csv
import io
import json
import logging
import math
import sqlite3
import tempfile
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import blake2b
from itertools import islice
from pathlib import Path
from threading import Lock
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud import crud_eda_features
from app.models.dataset import Dataset
from app.models.user import User
from app.schemas.eda import EdaJob
from app.schemas.eda_features import (
    FeatureFlowRequest,
    FeatureTrajectoryRequest,
    SavedFeatureLine,
)
from app.services import eda_service as eda
from app.services.eda_feature_statistics import (
    OUTPUT_FIELDS,
    TRAFFIC_FIELDS,
    aggregate,
    column_mapping,
    minute,
    minute_label,
    observations,
    parse_number,
    read_timestamp,
    source_rows,
    with_gap_intervals,
)
from app.services.eda_profile_service import (
    CONTINUOUS_TIMELINES_AXES,
    CONTINUOUS_TIMELINES_FRAME_SECONDS,
    KST,
    _records,
    select_profile,
)
from app.services.lag_pearson_service import (
    MI_NEIGHBORS,
    MI_SETTINGS,
    CorrelationMethod,
    analyze_train_lags,
)
from app.services.lag_redundancy_service import analyze_train_redundancy
from app.services.lag_rq1_summary_service import summarize_rq1
from app.services.lag_window_service import HORIZONS
from app.services.raw_recording_service import parse_raw_recording, yingtian_frame_interval
from app.services.recording_time_service import (
    TRAFFIC_EXPERIMENT_SOURCES,
    recording_start_from_filename,
    traffic_recording_start,
)
from app.services.storage_service import StorageUnavailableError
from app.services.traffic_temporal_windows import observed_bins
from app.services.univariate_statistics import _observation

VERSION = "eda-features-v8"
logger = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-features")
active: set[Path] = set()
lock = Lock()
PREVIEW_TRACKS = 100
PREVIEW_POINTS = 256
PREVIEW_ROW_LIMIT = 150_000


class PreviewTrack:
    """Keep a bounded sample across the entire observed lifetime of a track."""

    def __init__(self) -> None:
        self.points: list[tuple[float, float, float, int]] = []
        self.last: tuple[float, float, float, int] | None = None
        self.count = 0
        self.stride = 1
        self.segment = 0

    def add(self, stamp: float, x: float, y: float) -> None:
        if self.last is not None and not 0 <= stamp - self.last[0] <= 2:
            self.segment += 1
        self.last = (stamp, x, y, self.segment)
        if self.count % self.stride == 0:
            self.points.append(self.last)
            if len(self.points) >= PREVIEW_POINTS:
                self.points = self.points[::2]
                self.stride *= 2
        self.count += 1

    def serialized(self) -> list[dict]:
        points = self.points if self.last == self.points[-1] else [*self.points, self.last]
        return [{"t": t, "x": x, "y": y, "segment": segment} for t, x, y, segment in sorted(points)]


def folder_for(user: User, file_id: UUID) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / VERSION / str(user.id) / str(file_id)


def _lines_folder(user: User, file_id: UUID) -> Path:
    return eda.DATASET_UPLOAD_DIR / ".eda" / "eda-features-v1" / str(user.id) / str(file_id) / "lines"


def _select(entries: list[dict], selection: list[UUID] | None) -> list[dict]:
    selected = set(map(str, selection or []))
    entries_by_id = {item["id"]: item for item in entries}
    if selected and (len(selected) != len(selection or []) or not selected <= entries_by_id.keys()):
        raise HTTPException(422, "Select distinct recordings from this dataset")
    chosen = [item for item in entries if not selected or item["id"] in selected]
    if not chosen or len(chosen) > 500:
        raise HTTPException(422, "Select 1–500 approved recordings")
    return chosen


def metadata(db: Session, user: User, dataset_id: UUID, file_id: UUID, session_id: UUID | None) -> dict:
    dataset, entries, _, aliases = eda._inputs(db, user, dataset_id, file_id, traffic_workflow=True)
    entry = _select(entries, [session_id] if session_id else None)[0]
    profile = select_profile(dataset.source, dataset.drone_id)
    directory = _lines_folder(user, file_id)
    saved_paths = sorted(directory.glob("*.json"), key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)
    lines = [json.loads(path.read_text(encoding="utf-8")) for path in saved_paths]
    mapping = column_mapping(profile, aliases, {})
    try:
        with _records(entry["path"], eda.DATASET_UPLOAD_DIR, profile) as (names, _, _):
            suggestions = {field: name for field, name in mapping.items() if name in names}
    except (StorageUnavailableError, FileNotFoundError):
        if not lines:
            raise
        # The saved line and its column mapping do not depend on raw CSV availability.
        config = lines[0].get("feature_request") or {}
        suggestions = {field: name for field, name in column_mapping(
            profile, aliases, config.get("columns") or {},
        ).items() if name}
        names = list(dict.fromkeys(suggestions.values()))
    return {"columns": names, "suggestions": suggestions, "profile": profile,
            "active_line": lines[0] if lines else None,
            "lines": sorted(lines, key=lambda line: line["name"]),
            "aggregations": [{"id": key, "location": location}
                             for key, location in crud_eda_features.published_sources(db, file_id)]}


def _validate_coordinates(mapping: dict, profile: str, coordinates: str) -> None:
    if profile == "swiftraj_yingtian" and (
        (mapping.get("x"), mapping.get("y"), mapping.get("timestamp"))
        != ("ground_x", "ground_y", "frame_index") or coordinates != "metres"
    ):
        raise HTTPException(422, "SWIFTraj-Yingtian requires ground_x/ground_y in metres and frame_index")
    if profile == "continuous_timelines" and (
        (mapping.get("x"), mapping.get("y")) != CONTINUOUS_TIMELINES_AXES or coordinates != "metres"
    ):
        raise HTTPException(422, "Continuous Timelines requires x_glob_UTM32N/y_glob_UTM32N in metres")
    if profile == "tumdot" and (
        (mapping["x"], mapping["y"]) != ("translation_x", "translation_y") or coordinates != "metres"
    ):
        raise HTTPException(422, "TUMDOT-MUC requires translation_x/translation_y in metres")
    if not mapping["x"] or not mapping["y"] or (
        mapping["x"] == mapping["y"] or any(mapping[axis].lower().startswith(("dimension_", "rotation_"))
                                            for axis in ("x", "y"))
    ):
        raise HTTPException(422, "Map distinct trajectory coordinates, not dimension/rotation")


def preview(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: FeatureTrajectoryRequest) -> dict:
    dataset, entries, _, aliases = eda._inputs(db, user, dataset_id, file_id, traffic_workflow=True)
    entry = _select(entries, [request.session_id])[0]
    profile = select_profile(dataset.source, dataset.drone_id)
    mapping = column_mapping(profile, aliases, request.columns.model_dump())
    _validate_coordinates(mapping, profile, request.coordinates)
    if request.audit_minute is not None or request.audit_tracks:
        return _read_preview(entry, profile, mapping, request)
    # Resolve permissions before every lookup. Only unchanged source files and
    # identical coordinate mappings share the bounded preview cache.
    revision = eda._source_revision(entry["path"])
    return _cached_preview(eda.DATASET_UPLOAD_DIR, entry["path"], entry["id"], revision,
                           profile, tuple(sorted(mapping.items())), request.model_dump_json(),
                           filename=entry.get("filename") if profile == "swiftraj_yingtian" else None)


@lru_cache(maxsize=12)
def _cached_preview(root: Path, path: str, session_id: str, revision: str, profile: str,
                    mapping: tuple[tuple[str, str], ...], parameters: str, *, filename: str | None = None) -> dict:
    return _read_preview({"path": path, "id": session_id, "start": None, "filename": filename}, profile, dict(mapping),
                         FeatureTrajectoryRequest.model_validate_json(parameters), root)


def _read_preview(entry: dict, profile: str, mapping: dict, request: FeatureTrajectoryRequest,
                  root: Path | None = None) -> dict:
    tracks: dict[str, PreviewTrack] = {}
    priorities: dict[str, bytes] = {}
    worst: str | None = None
    time_scale = .001 if request.timestamp_unit == "ms" and profile != "songdo" else 1
    if profile == "swiftraj_yingtian":
        time_scale = yingtian_frame_interval(entry["filename"])
    audit_tracks = set(request.audit_tracks)
    audit_start = 60 * request.audit_minute if request.audit_minute is not None else None
    base = 0.0
    if audit_start is not None:
        origin = entry["start"] if request.timestamp_origin == "relative" else None
        if profile == "songdo":
            recording = parse_raw_recording(entry["filename"])
            if recording and recording.recording_date:
                origin = datetime.combine(recording.recording_date, datetime.min.time(), KST)
        base = origin.timestamp() if origin is not None and origin.utcoffset() is not None else 0
    if audit_start is not None and not audit_tracks:
        return {"session_id": entry["id"], "tracks": []}
    with _records(entry["path"], root or eda.DATASET_UPLOAD_DIR, profile) as (names, records, wide):
        try:
            xi, yi, ti, si = (names.index(mapping[field]) for field in ("x", "y", "track", "timestamp"))
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, "Map X, Y, Track ID and Timestamp before viewing trajectories") from exc
        def candidate_records() -> Iterator[list[str]]:
            for record in records:
                track = _observation(record, ti)
                if not track or (audit_start is not None and track not in audit_tracks):
                    continue
                if worst is None or track in tracks or blake2b(track.encode(), digest_size=8).digest() < priorities[worst]:
                    yield record

        # In pNEUMA the track ID belongs to the row header, before the
        # repeated point fields. Reject an unselected track before expansion.
        source = candidate_records() if wide and ti < 4 else records
        if profile in {"continuous_timelines", "swiftraj_yingtian"} and audit_start is None and not audit_tracks:
            # The initial map is a sample; flow and audit still read the full recording.
            source = islice(source, PREVIEW_ROW_LIMIT)
        for row in observations(source, wide):
            track = _observation(row, ti)
            if not track or (audit_start is not None and track not in audit_tracks):
                continue
            if track not in tracks:
                priority = blake2b(track.encode(), digest_size=8).digest()
                if worst is not None and priority >= priorities[worst]:
                    continue
            x, y = (parse_number(row, index) for index in (xi, yi))
            stamp = read_timestamp(row, si, profile)
            if x is None or y is None or stamp is None:
                continue
            if request.coordinates == "geographic" and (abs(x) > 180 or abs(y) > 90):
                continue
            stamp *= time_scale
            if audit_start is not None:
                stamp += base - audit_start
                if not -2 <= stamp <= 62:
                    continue
            if track not in tracks:
                if worst is not None:
                    del tracks[worst]
                    del priorities[worst]
                tracks[track] = PreviewTrack()
                priorities[track] = priority
                if len(tracks) == PREVIEW_TRACKS:
                    worst = max(priorities, key=priorities.get)
            tracks[track].add(stamp, x, y)
    return {"session_id": entry["id"], "tracks": [
        {"id": track, "points": values.serialized()}
        for track, values in sorted(tracks.items())
    ]}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(payload, stream, ensure_ascii=False)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def persist_line(db: Session, user: User, dataset_id: UUID, file_id: UUID, line: SavedFeatureLine) -> dict:
    eda._inputs(db, user, dataset_id, file_id)
    payload = line.model_dump(mode="json", exclude={"feature_request"})
    if line.feature_request:
        payload["feature_request"] = line.feature_request.model_dump(mode="json", exclude_unset=True)
    _write_json(_lines_folder(user, file_id) / f"{eda._digest(line.name)}.json", payload)
    return payload


def delete_line(db: Session, user: User, dataset_id: UUID, file_id: UUID, name: str) -> None:
    eda._inputs(db, user, dataset_id, file_id)
    (_lines_folder(user, file_id) / f"{eda._digest(name)}.json").unlink(missing_ok=True)


def _archive_path(folder: Path, job_id: str) -> Path:
    return folder / f"{job_id}.sqlite"


def _reusable_flow(folder: Path, keys: tuple[str, ...]) -> EdaJob | None:
    running = None
    for key in keys:
        prior = eda._load(key, folder=folder)
        if prior is None:
            continue
        if prior.status == "COMPLETED" and _archive_path(folder, key).is_file():
            return prior
        if folder / key in active:
            running = running or prior
    return running


def _queue(folder: Path, job: EdaJob, worker: Callable, *args: object, aliases: tuple[str, ...] = ()) -> EdaJob:
    key = folder / job.id
    with lock:
        prior = _reusable_flow(folder, (job.id, *aliases))
        if prior:
            return prior
        if len(active) >= 6:
            raise HTTPException(503, "Feature engineering queue is busy")
        eda._save(job, folder=folder)
        active.add(key)
        executor.submit(_run, folder, job, worker, *args)
        return job.model_copy()


def _flow_cache_keys(request: FeatureFlowRequest, version: str, ids: list[str], mapping: dict,
                     published: list[dict] | None) -> tuple[str, ...]:
    config = request.model_dump(exclude={"session_ids", "cached_only"})
    if config.pop("capture_crossings"):
        config["crossing_archive_version"] = 2
    source = eda._digest(published) if published is not None else None
    key_parts = [VERSION, "flow", version, ids]
    # These fields were added after existing v8 results were saved. Unset fields
    # don't change the calculation and must not invalidate those results.
    columns = config["columns"]
    compatible = {**config, "columns": {
        name: value for name, value in columns.items()
        if value is not None or name not in {"velocity_x", "velocity_y"}
    }}
    return tuple(dict.fromkeys(
        eda._digest([*key_parts, candidate, mapping, source]) for candidate in (compatible, config)
    ))


def _restore_flow(folder: Path, dataset_id: UUID, file_id: UUID, identity: str, ids: list[str],
                  request: FeatureFlowRequest, mapping: dict, published: list[dict] | None) -> EdaJob:
    # Rebuild the cache key using the archived revision, not today's raw CSV availability.
    candidates = sorted(folder.glob("*.sqlite"), key=lambda path: path.stat().st_mtime_ns, reverse=True)
    for archive in candidates:
        job = eda._load(archive.stem, folder=folder)
        if (job and job.status == "COMPLETED" and (job.result or {}).get("kind") == "flow"
                and (job.dataset_id, job.file_id, job.source_identity) == (dataset_id, file_id, identity)
                and list(map(str, job.session_ids)) == ids):
            keys = _flow_cache_keys(request, job.version, ids, mapping, published)
            if not request.capture_crossings and job.result.get("crossing_archive"):
                capture_request = request.model_copy(update={"capture_crossings": True})
                keys += _flow_cache_keys(capture_request, job.version, ids, mapping, published)
            if job.id in keys:
                return job
    raise HTTPException(404, "Feature engineering result not found")


def start_flow(db: Session, user: User, dataset_id: UUID, file_id: UUID, request: FeatureFlowRequest) -> EdaJob:
    dataset, entries, identity, aliases = eda._inputs(db, user, dataset_id, file_id, traffic_workflow=True)
    chosen = _select(entries, request.session_ids)
    if request.line and len(chosen) > 1 and not request.confirm_coverage:
        raise HTTPException(422, "Confirm shared site and coordinate compatibility before reusing the line")
    profile = select_profile(dataset.source, dataset.drone_id)
    if profile in TRAFFIC_EXPERIMENT_SOURCES and request.line and not request.join_continuous_parts and not request.cached_only:
        request = request.model_copy(update={"capture_crossings": True})
    if profile == "swiftraj_yingtian" and request.join_continuous_parts:
        raise HTTPException(422, "SWIFTraj-Yingtian frame indices restart in each recording")
    if profile == "swiftraj_yingtian" and request.line and request.acceleration_unit is None:
        request = request.model_copy(update={"acceleration_unit": "m/s²"})
    if profile == "continuous_timelines" and request.line and request.frame_seconds is None:
        request = request.model_copy(update={"frame_seconds": CONTINUOUS_TIMELINES_FRAME_SECONDS})
    mapping = column_mapping(profile, aliases, request.columns.model_dump())
    if request.line:
        _validate_coordinates(mapping, profile, request.line.coordinates)
    ids = [entry["id"] for entry in chosen]
    published = _published_rows(db, file_id, request, ids) if request.aggregation_id else None
    folder = folder_for(user, file_id)
    if request.cached_only:
        return _restore_flow(folder, dataset_id, file_id, identity, ids, request, mapping, published)
    revisions = [eda._source_revision(entry["path"]) for entry in chosen]
    version = eda._digest([identity, revisions])
    key, *alternate_keys = _flow_cache_keys(request, version, ids, mapping, published)
    aliases_for_cache = tuple(alternate_keys)
    job = EdaJob(id=key, dataset_id=dataset_id, file_id=file_id, version=version, source_identity=identity,
                 scope="sessions" if request.session_ids else "dataset", session_ids=ids,
                 total_sessions=len(ids), status="QUEUED")
    if published is not None:
        return _queue(folder, job, _copy_published, published, chosen, request, dataset.group_id,
                      aliases=aliases_for_cache)
    snapshot = [{**entry, "revision": revision} for entry, revision in zip(chosen, revisions, strict=True)]
    return _queue(folder, job, _calculate_flow, snapshot, request, profile, mapping, dataset.group_id,
                  aliases=aliases_for_cache)


def _published_rows(db: Session, file_id: UUID, request: FeatureFlowRequest, ids: list[str]) -> list[dict]:
    stored = crud_eda_features.published_minutes(db, file_id, request.aggregation_id, request.location, ids)
    if not stored:
        raise HTTPException(422, "No published one-minute flow for the selected location and recordings")
    rows = []
    for row in stored:
        stamp = row.time_bucket.timestamp()
        bucket = minute(stamp)
        if not abs(stamp - bucket * 60) < 1e-6:
            raise HTTPException(422, "Published flow is not aligned to a one-minute boundary")
        q = float(row.traffic_flow) if row.eligible_for_training is True and row.traffic_flow is not None else None
        rows.append({"session_id": row.recording_session_id, "measurement_line_id": request.location,
                     "minute": bucket, "timestamp": minute_label(bucket, True), "absolute": True,
                     "traffic_flow": q, "flow_positive": None, "flow_negative": None,
                     "avg_speed": None, "speed_std": None, "avg_lateral_acceleration_magnitude": None,
                     "vehicle_count": row.vehicle_count, "traffic_density": None, "avg_acceleration": None,
                     "coverage_status": "complete" if q is not None else "incomplete"})
    return rows


def _copy_published(output: sqlite3.Connection, _folder: Path, job: EdaJob, _staging: Path,
                    rows: list[dict], entries: list[dict], request: FeatureFlowRequest, batch_id: UUID | None) -> dict:
    groups: dict[str, list[dict]] = {entry["id"]: [] for entry in entries}
    for row in rows:
        groups[row["session_id"]].append(row)
    overview = [_save_recording(output, job, batch_id, entry, iter(groups[entry["id"]])) for entry in entries]
    job.completed_sessions = job.total_sessions
    job.processed_rows = len(rows)
    return {"kind": "flow", "sessions": overview, "total": sum(item["minutes"] for item in overview),
            "location_id": request.location, "config": request.model_dump(mode="json")}


def _load_job(folder: Path, job_id: str) -> EdaJob:
    job = eda._load(job_id, folder=folder)
    if job is None:
        raise HTTPException(404, "Feature engineering result not found")
    return job


def status(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    _, _, identity, _ = eda._inputs(db, user, dataset_id, file_id, traffic_workflow=True)
    folder = folder_for(user, file_id)
    with lock:
        job = _load_job(folder, job_id)
        if (job.dataset_id, job.file_id) != (dataset_id, file_id):
            raise HTTPException(404, "Feature engineering result not found")
        if job.status in {"QUEUED", "RUNNING"} and folder / job_id not in active:
            job.status, job.error = "FAILED", "Run was interrupted; please start again"
            eda._save(job, folder=folder)
    if identity != job.source_identity and eda._inputs(db, user, dataset_id, file_id)[2] != job.source_identity:
        raise HTTPException(409, "Dataset version changed")
    return job


def _ready(job: EdaJob, kind: str | None = None) -> None:
    if job.status != "COMPLETED" or not job.result or (kind is not None and job.result["kind"] != kind):
        raise HTTPException(409, "Complete the required analysis first")


def saved_pneuma_training_flow(
    db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str, *, traffic_workflow: bool = False,
) -> tuple[EdaJob, Path, Dataset, list[dict]]:
    """Read the immutable EDA result for training without probing the original CSVs."""
    scope = {"traffic_workflow": True} if traffic_workflow else {}
    dataset, entries, identity, _ = eda._inputs(db, user, dataset_id, file_id, **scope)
    allowed = TRAFFIC_EXPERIMENT_SOURCES if traffic_workflow else {"pneuma"}
    if select_profile(dataset.source, dataset.drone_id) not in allowed:
        raise HTTPException(422, "This recording-date split is only available for pNEUMA")
    folder = folder_for(user, file_id)
    with lock:
        job = _load_job(folder, job_id)
    if (job.dataset_id, job.file_id) != (dataset_id, file_id):
        raise HTTPException(404, "Feature engineering result not found")
    if job.source_identity != identity and (
        not traffic_workflow or eda._inputs(db, user, dataset_id, file_id)[2] != job.source_identity
    ):
        raise HTTPException(409, "Dataset version changed")
    _ready(job, "flow")
    return job, folder, dataset, entries


def _run(folder: Path, job: EdaJob, worker: Callable, *args: object) -> None:
    try:
        job.status = "RUNNING"
        eda._save(job, folder=folder)
        with tempfile.TemporaryDirectory(prefix="features-", dir=folder) as staging:
            archive = Path(staging) / "result.sqlite"
            with closing(sqlite3.connect(archive)) as output:
                output.execute("CREATE TABLE rows(payload TEXT NOT NULL)")
                job.result = {**worker(output, folder, job, Path(staging), *args), "algorithm_version": VERSION}
                output.commit()
            archive.replace(_archive_path(folder, job.id))
        if job.result.get("crossing_archive"):
            # Import after the counting archive is committed; this service uses
            # the same archive reader for previously completed counting jobs.
            from app.services.traffic_temporal_aggregation import prepare_all

            prepare_all(job, folder)
        job.status = "COMPLETED"
    except ValueError as exc:
        job.status, job.result, job.error = "FAILED", None, str(exc)
    except Exception:
        logger.exception("Feature engineering failed")
        job.status, job.result, job.error = "FAILED", None, "Could not read or process the recordings"
    finally:
        with lock:
            eda._save(job, folder=folder)
            active.discard(folder / job.id)


def _save_recording(output: sqlite3.Connection, job: EdaJob, batch_id: UUID | None,
                    entry: dict, rows: Iterator[dict]) -> dict:
    summary = {"session_id": entry["id"], "filename": entry["filename"], "minutes": 0,
               "complete": 0, "valid": dict.fromkeys(TRAFFIC_FIELDS, 0), "crossing_examples": [],
               "positive": 0, "negative": 0, "coverage": {},
               "crossing_speed_sum": 0.0, "crossing_speed_samples": 0, "rejected_crossing_segments": 0,
               "start": None, "end": None}

    def serialize() -> Iterator[tuple[str]]:
        for row in with_gap_intervals(rows):
            duration = row.get("minute_count", 1)
            summary["minutes"] += duration
            summary["row_count"] = summary.get("row_count", 0) + 1
            summary["positive"] += row.get("observed_positive", 0)
            summary["negative"] += row.get("observed_negative", 0)
            summary["crossing_speed_sum"] += row.get("crossing_speed_sum", 0)
            summary["crossing_speed_samples"] += row.get("crossing_speed_samples", 0)
            summary["rejected_crossing_segments"] += row.get("rejected_crossing_segments", 0)
            status = row["coverage_status"]
            summary["coverage"][status] = summary["coverage"].get(status, 0) + duration
            if row.get("frame_seconds") is not None:
                summary["frame_seconds"] = row["frame_seconds"]
            if row["coverage_status"] == "complete":
                summary["complete"] += 1
            if summary["start"] is None:
                summary["start"] = row["timestamp"]
            summary["end"] = row.get("gap_end", row["timestamp"])
            for key in TRAFFIC_FIELDS:
                summary["valid"][key] += int(row[key] is not None)
            sample = row.get("crossing_examples", [])
            summary["crossing_examples"].extend(sample[:max(0, 80 - len(summary["crossing_examples"]))])
            yield (json.dumps({**row, "dataset_id": entry.get("dataset_id", str(job.dataset_id)),
                               "location_id": row["measurement_line_id"], "measurement_id": row["measurement_line_id"],
                               "batch_id": str(batch_id) if batch_id else None}, allow_nan=False),)

    output.executemany("INSERT INTO rows VALUES (?)", serialize())
    return summary


def _calculate_flow(output: sqlite3.Connection, folder: Path, job: EdaJob, staging: Path,
                    entries: list[dict], request: FeatureFlowRequest, profile: str, mapping: dict,
                    batch_id: UUID | None = None) -> dict:
    location_id = eda._digest(request.line.model_dump() if request.line else [request.location, mapping["flow"]])[:16]
    overview = []
    captures = profile in TRAFFIC_EXPERIMENT_SOURCES and request.capture_crossings and request.line is not None and not request.join_continuous_parts
    if captures:
        output.executescript("""
            CREATE TABLE crossing_events(session TEXT, track TEXT, direction TEXT, crossing REAL, confirmed REAL,
                                         PRIMARY KEY(session, track, direction, crossing, confirmed));
            CREATE TABLE observed_bins(session TEXT, start INTEGER, absolute INTEGER,
                                       PRIMARY KEY(session, start));
        """)
    groups = [entries] if request.join_continuous_parts else [[entry] for entry in entries]
    for group in groups:
        entry = group[0]
        session_request = request
        if profile == "swiftraj_yingtian" and request.line:
            session_request = request.model_copy(update={"frame_seconds": yingtian_frame_interval(entry["filename"])})
        offset = job.processed_rows
        scratch_path = staging / "observations.sqlite"

        def update(rows: int, base: int = offset) -> None:
            if base + rows - job.processed_rows >= 32_768:
                job.processed_rows = base + rows
                eda._save(job, folder=folder)

        with closing(sqlite3.connect(scratch_path)) as scratch:
            scratch.execute("PRAGMA temp_store=FILE")
            scratch.execute("CREATE TABLE supplied(t REAL, q REAL)")
            scratch.execute("""CREATE TABLE points(
                track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL
            )""")
            count = 0
            absolute = False
            if len(group) == 1:
                count, absolute = source_rows(scratch, entry, eda.DATASET_UPLOAD_DIR, profile, mapping, session_request, update)
            else:
                count, absolute, group = _load_continuous_parts(scratch, group, profile, mapping, request, update)
                entry = group[0]
            scratch.executescript("CREATE INDEX point_tracks ON points(track,t); CREATE INDEX point_frames ON points(t)")
            def record_crossing(track: str, direction: str, crossing: float, confirmed: float, sid: str = entry["id"]) -> None:
                output.execute("INSERT OR IGNORE INTO crossing_events VALUES (?,?,?,?,?)",
                               (sid, track, direction, crossing, confirmed))

            summary = _save_recording(output, job, batch_id, entry,
                                      aggregate(scratch, session_request, entry["id"], location_id, absolute,
                                                record_crossing if captures else None))
            if captures:
                output.executemany("INSERT INTO observed_bins VALUES (?,?,?)",
                                   ((entry["id"], stamp, int(absolute))
                                    for stamp in observed_bins(scratch, session_request)))
            summary["source_sessions"] = [item["id"] for item in group]
            if captures and (origin := traffic_recording_start(profile, entry["filename"], entry.get("display_start", entry["start"]))):
                summary["recording_start"] = origin.isoformat()
                summary["recording_profile"] = profile
            source_table = "supplied" if request.columns.flow else "points"
            raw_start, raw_end = scratch.execute(f"SELECT min(t),max(t) FROM {source_table}").fetchone()
            if raw_start is not None:
                limits = [datetime.fromtimestamp(t, UTC).isoformat() if absolute else f"{t:.6f}".rstrip("0").rstrip(".") + " s"
                          for t in (raw_start, raw_end)]
                summary["observed_start"], summary["observed_end"] = limits
            overview.append(summary)
        scratch_path.unlink()
        if any(eda._source_revision(item["path"]) != item["revision"] for item in group):
            raise ValueError("Source recording changed during aggregation")
        job.processed_rows = offset + count
        job.completed_sessions += len(group)
        eda._save(job, folder=folder)
    return {"kind": "flow", "location_id": location_id, "sessions": overview, "columns_mapping": mapping, "profile": profile,
            "crossing_archive": captures,
            "config": request.model_dump(mode="json"), "total": sum(session.get("row_count", 0) for session in overview)}


def _load_continuous_parts(
    scratch: sqlite3.Connection, entries: list[dict], profile: str, mapping: dict,
    request: FeatureFlowRequest, report: Callable[[int], None],
) -> tuple[int, bool, list[dict]]:
    scratch.execute("ALTER TABLE points RENAME TO joined_points")
    scratch.execute("CREATE TABLE points AS SELECT * FROM joined_points WHERE 0")
    ranges = []
    total = 0
    for entry in entries:
        count, absolute = source_rows(scratch, entry, eda.DATASET_UPLOAD_DIR, profile, mapping, request,
                                      lambda read: report(total + read))
        start, end = scratch.execute("SELECT min(t), max(t) FROM points").fetchone()
        if start is None:
            raise ValueError(f'{entry["filename"]}: no valid observations to verify continuity')
        ranges.append((start, end, absolute, entry))
        scratch.execute("INSERT INTO joined_points SELECT * FROM points")
        scratch.execute("DELETE FROM points")
        total += count
    ranges.sort(key=lambda item: item[0])
    for previous, following in zip(ranges, ranges[1:]):
        gap = following[0] - previous[1]
        if following[2] != previous[2] or not 0 < gap <= 1.5 * request.frame_seconds:
            raise ValueError("Parts overlap or have a time gap; process them separately")
    scratch.execute("DROP TABLE points")
    scratch.execute("ALTER TABLE joined_points RENAME TO points")
    return total, ranges[0][2], [item[3] for item in ranges]


def _rows(folder: Path, job_id: str, limit: int = -1, offset: int = 0,
          session_id: UUID | None = None) -> Iterator[dict]:
    path = _archive_path(folder, job_id)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        where = "WHERE json_extract(payload, '$.session_id') = ?" if session_id else ""
        params = (str(session_id), limit, offset) if session_id else (limit, offset)
        for (line,) in source.execute(f"SELECT payload FROM rows {where} ORDER BY rowid LIMIT ? OFFSET ?", params):
            yield json.loads(line)


def page(db: Session, user: User, dataset_id: UUID, file_id: UUID,
         job_id: str, limit: int, offset: int, session_id: UUID | None = None) -> dict:
    job = status(db, user, dataset_id, file_id, job_id)
    _ready(job)
    total = sum(item["minutes"] for item in job.result["sessions"] if not session_id or
                item["session_id"] == str(session_id))
    rows = _rows(folder_for(user, file_id), job.id, session_id=session_id)
    return {"total": total, "rows": list(_minute_rows(rows, limit=limit, offset=offset))}


FLOW_LAG_COUNT = 5  # Existing EDA lag configuration; used by both the preview and analysis.


def _flow_lag_samples(rows: Iterator[dict], lag_count: int = FLOW_LAG_COUNT) -> Iterator[dict]:
    window: deque[dict] = deque(maxlen=lag_count + max(HORIZONS))
    for row in rows:
        flow = row.get("traffic_flow")
        if flow is None or not math.isfinite(flow) or flow < 0:
            window.clear()
            continue
        if window and (row["session_id"] != window[-1]["session_id"] or row["minute"] != window[-1]["minute"] + 1):
            window.clear()
        window.append(row)
        if len(window) == window.maxlen:
            # As in pNEUMA training, lag 1 is the forecast origin's observed flow.
            yield {"session_id": row["session_id"], "timestamp": window[lag_count - 1]["timestamp"],
                   "lags": [window[index]["traffic_flow"] for index in reversed(range(lag_count))],
                   "targets": [window[lag_count - 1 + horizon]["traffic_flow"] for horizon in HORIZONS]}


def lag_page(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str,
             limit: int, offset: int, session_id: UUID | None = None) -> dict:
    job = status(db, user, dataset_id, file_id, job_id)
    _ready(job, "flow")
    samples = _flow_lag_samples(_rows(folder_for(user, file_id), job.id, session_id=session_id))
    rows = []
    total = 0
    for index, sample in enumerate(samples):
        if offset <= index < offset + limit:
            rows.append(sample)
        total += 1
    return {"total": total, "rows": rows}


PNEUMA_SPLIT_DATES = {
    "2018-10-24": "train", "2018-10-29": "train", "2018-10-30": "validation", "2018-11-01": "test",
}


def _dated_split(sessions: list[dict], samples: Iterator[dict]) -> dict:
    counts: dict[str, int] = {}
    for sample in samples:
        session_id = sample["session_id"]
        counts[session_id] = counts.get(session_id, 0) + 1
    recordings = []
    for session in sessions:
        start = recording_start_from_filename(session["filename"])
        date = start.date().isoformat() if start else None
        recordings.append({"session_id": session["session_id"], "filename": session["filename"],
                           "date": date, "partition": PNEUMA_SPLIT_DATES.get(date, "unassigned") if date else "unassigned",
                           "sample_count": counts.get(session["session_id"], 0)})
    return {"dates": PNEUMA_SPLIT_DATES, "recordings": sorted(recordings, key=lambda row: (row["date"] or "", row["filename"]))}


def _dated_split_context(db: Session, user: User, dataset_id: UUID, file_id: UUID,
                         job_id: str) -> tuple[EdaJob, str, Path, str]:
    job, folder, dataset, _ = saved_pneuma_training_flow(db, user, dataset_id, file_id, job_id)
    split_id = eda._digest([job.id, PNEUMA_SPLIT_DATES, FLOW_LAG_COUNT, HORIZONS])
    return job, dataset.name, folder, split_id


def _saved_date_split(job: EdaJob, folder: Path, split_id: str) -> dict:
    path = folder / f"split-{split_id}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    split = _dated_split(job.result["sessions"], _flow_lag_samples(_rows(folder, job.id)))
    _write_json(path, split)
    return split


def dated_split(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> dict:
    job, _, folder, split_id = _dated_split_context(db, user, dataset_id, file_id, job_id)
    return _saved_date_split(job, folder, split_id)


def _split_train_samples(job: EdaJob, folder: Path, split_id: str) -> tuple[dict, set[str], Iterator[dict]]:
    split = _saved_date_split(job, folder, split_id)
    train = {row["session_id"] for row in split["recordings"] if row["partition"] == "train"}
    rows = (row for row in _rows(folder, job.id) if row["session_id"] in train)
    return split, train, _flow_lag_samples(rows)


def _split_metadata(split: dict, split_id: str, train: set[str], dataset_id: UUID) -> dict:
    return {"split_id": split_id, "train_dates": sorted(date for date, partition in split["dates"].items()
                                                         if partition == "train"),
            "session_count": len(train), "dataset_id": str(dataset_id)}


def _lag_analysis_path(folder: Path, split_id: str, method: str) -> Path:
    cache_id = eda._digest([split_id, MI_SETTINGS, MI_NEIGHBORS]) if method in {"mi", "redundancy"} else split_id
    return folder / f"{method}-v1-{cache_id}.json"


def _saved_correlation(job: EdaJob, folder: Path, split_id: str, dataset_id: UUID, method: CorrelationMethod) -> dict:
    path = _lag_analysis_path(folder, split_id, method)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    split, train, samples = _split_train_samples(job, folder, split_id)
    result = analyze_train_lags(samples, train, FLOW_LAG_COUNT, HORIZONS, method)
    payload = {**result, **_split_metadata(split, split_id, train, dataset_id)}
    _write_json(path, payload)
    return payload


def dated_split_correlation(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str,
                            method: CorrelationMethod = "pearson") -> dict:
    job, dataset_name, folder, split_id = _dated_split_context(db, user, dataset_id, file_id, job_id)
    return {**_saved_correlation(job, folder, split_id, dataset_id, method), "dataset_name": dataset_name}


def dated_split_redundancy(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> dict:
    job, dataset_name, folder, split_id = _dated_split_context(db, user, dataset_id, file_id, job_id)
    path = _lag_analysis_path(folder, split_id, "redundancy")
    if path.is_file():
        return {**json.loads(path.read_text(encoding="utf-8")), "dataset_name": dataset_name}
    split, train, samples = _split_train_samples(job, folder, split_id)
    relevance = _saved_correlation(job, folder, split_id, dataset_id, "mi")
    result = analyze_train_redundancy(samples, train, FLOW_LAG_COUNT, relevance["rankings"])
    payload = {**result, **_split_metadata(split, split_id, train, dataset_id), "horizons": list(HORIZONS),
               "lag_version": job.id, "configuration": MI_SETTINGS, "estimator": "mutual_info_regression",
               "symmetry": "mean_of_both_directions", "unit": "nat"}
    _write_json(path, payload)
    return {**payload, "dataset_name": dataset_name}


def dated_split_rq1(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str, k: int | None) -> dict:
    job, dataset_name, folder, split_id = _dated_split_context(db, user, dataset_id, file_id, job_id)
    split_path = folder / f"split-{split_id}.json"
    paths = {method: _lag_analysis_path(folder, split_id, method)
             for method in ("pearson", "spearman", "mi", "redundancy")}
    missing = [name for name, path in {"date_split": split_path, **paths}.items() if not path.is_file()]
    if missing:
        raise HTTPException(409, {"code": "incomplete_analysis", "missing": missing})
    try:
        split = json.loads(split_path.read_text(encoding="utf-8"))
        saved = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in paths.items()}
        n_lags = len(saved["mi"]["lags"])
        selected = min(3, n_lags) if k is None else k
        if not 1 <= selected <= n_lags:
            raise HTTPException(422, "K must be within the available lag count")
        train = [row for row in split["recordings"] if row["partition"] == "train"]
        expected_meta = _split_metadata(split, split_id, {row["session_id"] for row in train}, dataset_id)
        if (any(saved["mi"].get(key) != expected for key, expected in expected_meta.items())
                or saved["mi"]["configuration"] != MI_SETTINGS
                or saved["mi"]["sample_count"] != sum(row["sample_count"] for row in train)
                or saved["mi"]["lags"] != list(range(1, FLOW_LAG_COUNT + 1))
                or saved["mi"]["horizons"] != list(HORIZONS)
                or split["dates"] != PNEUMA_SPLIT_DATES):
            raise ValueError("incompatible_analysis")
        cache_id = eda._digest([job.id, selected, split, saved])
        path = folder / f"rq1-v1-{cache_id}.json"
        if path.is_file():
            return {**json.loads(path.read_text(encoding="utf-8")), "dataset_name": dataset_name}
        result = summarize_rq1(saved, split, job.id, selected)
    except (ValueError, KeyError, IndexError, TypeError, FileNotFoundError) as exc:
        raise HTTPException(409, {"code": "incompatible_analysis"}) from exc
    _write_json(path, result)
    return {**result, "dataset_name": dataset_name}


def export(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str,
           session_id: UUID | None = None) -> Iterator[str]:
    job = status(db, user, dataset_id, file_id, job_id)
    _ready(job, "flow")
    folder = folder_for(user, file_id)

    def stream() -> Iterator[str]:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=OUTPUT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        yield buffer.getvalue()
        for row in _export_rows(folder, job.id, session_id):
            buffer.seek(0)
            buffer.truncate()
            writer.writerow(row)
            yield buffer.getvalue()

    return stream()


def _export_rows(folder: Path, job_id: str, session_id: UUID | None) -> Iterator[dict]:
    return _minute_rows(_rows(folder, job_id, session_id=session_id))


def _minute_rows(rows: Iterator[dict], *, limit: int | None = None, offset: int = 0) -> Iterator[dict]:
    """Expand missing spans lazily and skip entire spans before the requested page."""
    for row in rows:
        span = row.get("minute_count", 1)
        if offset >= span:
            offset -= span
            continue
        length = span - offset
        if limit is not None:
            length = min(length, limit)
        if "gap_end" not in row:
            yield row
        else:
            first = row["minute"] + offset
            for bucket in range(first, first + length):
                yield {**row, "minute": bucket, "minute_count": 1, "gap_end": None,
                       "timestamp": minute_label(bucket, row["absolute"])}
        offset = 0
        if limit is not None:
            limit -= length
            if not limit:
                break


def export_parquet(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str,
                   session_id: UUID | None = None) -> Iterator[bytes]:
    job = status(db, user, dataset_id, file_id, job_id)
    _ready(job, "flow")
    folder = folder_for(user, file_id)
    schema = pa.schema([(key, pa.float64() if key in TRAFFIC_FIELDS else pa.string()) for key in OUTPUT_FIELDS])

    def stream() -> Iterator[bytes]:
        with tempfile.TemporaryFile() as target:
            with pq.ParquetWriter(target, schema) as writer:
                rows = _export_rows(folder, job.id, session_id)
                while chunk := list(islice(rows, 4096)):
                    writer.write_table(pa.Table.from_pylist(
                        [{key: row.get(key) for key in OUTPUT_FIELDS} for row in chunk], schema=schema,
                    ))
            target.seek(0)
            while block := target.read(64 * 1024):
                yield block

    return stream()
