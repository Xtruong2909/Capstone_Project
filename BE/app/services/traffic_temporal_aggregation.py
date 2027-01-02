"""Persist and read pNEUMA temporal aggregation for a completed counting job."""

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.eda import EdaJob
from app.schemas.eda_features import FeatureFlowRequest, TemporalAggregationRequest
from app.services import eda_features_service as flows
from app.services.recording_time_service import TRAFFIC_EXPERIMENT_SOURCES
from app.services.traffic_temporal_windows import STRIDE_SECONDS, windows


def source(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> tuple[EdaJob, Path]:
    job, folder, _, _ = flows.saved_pneuma_training_flow(db, user, dataset_id, file_id, job_id, traffic_workflow=True)
    config = job.result.get("config", {})
    if not config.get("line") or config.get("join_continuous_parts"):
        raise HTTPException(409, "Cần kết quả đếm qua đường A–B riêng theo từng phiên.")
    return job, folder


def capture(db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str) -> EdaJob:
    job, _ = source(db, user, dataset_id, file_id, job_id)
    if job.result.get("crossing_archive"):
        return job
    config = FeatureFlowRequest.model_validate({
        **job.result["config"], "session_ids": job.session_ids, "capture_crossings": True, "cached_only": False,
    })
    return flows.start_flow(db, user, dataset_id, file_id, config)


def dataset_details(job: EdaJob) -> dict:
    label, zone = TRAFFIC_EXPERIMENT_SOURCES[job.result.get("profile", "pneuma")]
    return {"dataset_label": label, "time_zone": zone}


def saved_path(folder: Path, job: EdaJob) -> Path:
    return folder / f"{job.id}.temporal.json"


def prepared_path(folder: Path, job: EdaJob) -> Path:
    return folder / f"{job.id}.temporal-prepared.json"


def prepare_all(job: EdaJob, folder: Path) -> dict:
    path = prepared_path(folder, job)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    request = TemporalAggregationRequest(resolutions={30, 60, 120}, confirmed=True)
    prepared = aggregate(job, folder, request, "run")
    flows._write_json(path, prepared)
    return prepared


def overview(job: EdaJob, folder: Path) -> dict:
    saved = saved_path(folder, job)
    ready = bool(job.result.get("crossing_archive"))
    return {
        **dataset_details(job),
        "ready": ready,
        "sessions": [{"id": s["session_id"], "filename": s["filename"]} for s in job.result["sessions"]],
        "saved": json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else None,
        "prepared": prepare_all(job, folder) if ready else None,
    }


def aggregate(job: EdaJob, folder: Path, request: TemporalAggregationRequest, action: str) -> dict:
    if not job.result.get("crossing_archive"):
        raise HTTPException(409, "Lượt đếm cũ chưa lưu sự kiện. Hãy chạy lại bước đếm với cấu hình đã lưu.")
    if action != "validate" and not request.confirmed:
        raise HTTPException(422, "Hãy xác nhận cấu hình trước khi tổng hợp.")
    resolutions = sorted(request.resolutions)
    if action == "validate":
        return {"resolutions": resolutions, "stride": STRIDE_SECONDS}
    prepared = prepared_path(folder, job)
    if prepared.is_file():
        result = json.loads(prepared.read_text(encoding="utf-8"))
        result["summary"] = [row for row in result["summary"] if row["resolution"] in resolutions]
        for session in result["sessions"]:
            session["windows"] = {str(width): session["windows"][str(width)] for width in resolutions}
    else:
        result = _calculate(job, folder, resolutions)
    if action == "save":
        if not any(count["windows"] for count in result["summary"]):
            raise HTTPException(409, "Không có cửa sổ hợp lệ để lưu.")
        flows._write_json(saved_path(folder, job), result)
    return result


def _calculate(job: EdaJob, folder: Path, resolutions: list[int]) -> dict:
    counts = {width: {"resolution": width, "sessions": 0, "windows": 0} for width in resolutions}
    result = {"source_job_id": job.id, "stride": STRIDE_SECONDS, "summary": list(counts.values()), "sessions": []}
    direction = job.result["config"]["direction"]
    allow_zero = job.result["config"].get("confirm_coverage", False)
    with closing(sqlite3.connect(flows._archive_path(folder, job.id).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        bins: dict[str, list[int]] = defaultdict(list)
        absolute: dict[str, bool] = {}
        for session, start, is_absolute in db.execute("SELECT session,start,absolute FROM observed_bins ORDER BY session,start"):
            bins[session].append(start)
            absolute[session] = bool(is_absolute)
        events: dict[str, list[float]] = defaultdict(list)
        for session, timestamp in db.execute("""
            SELECT session,crossing FROM crossing_events
            WHERE ? = 'both' OR direction = ? ORDER BY session,crossing
        """, (direction, direction)):
            events[session].append(timestamp)
        for session in job.result["sessions"]:
            sid = session["session_id"]
            data = {}
            for width in resolutions:
                rows = [row for row in windows(bins[sid], events[sid], width) if allow_zero or row["volume"] > 0]
                counts[width]["sessions"] += bool(rows)
                counts[width]["windows"] += len(rows)
                if absolute.get(sid):
                    for row in rows:
                        for field in ("start", "end"):
                            row[field] = datetime.fromtimestamp(row[field], UTC).isoformat()
                data[str(width)] = rows
            result["sessions"].append({"id": sid, "filename": session["filename"], "windows": data})
    return result
