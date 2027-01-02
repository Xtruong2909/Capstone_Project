"""Build shared pNEUMA labels from archived crossings and verified coverage."""

import json
import sqlite3
import tempfile
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.schemas.eda_features import TrafficTargetRequest
from app.services import eda_features_service as flows
from app.services import traffic_fixed_input_steps as inputs
from app.services.traffic_temporal_aggregation import dataset_details
from app.services.traffic_temporal_windows import STRIDE_SECONDS


def target_values(origin: int, horizon: int, width: int, bins: set[int], events: list[float]) -> dict:
    end = origin + horizon
    start = end - width
    first = start // STRIDE_SECONDS * STRIDE_SECONDS
    observed = (end - first <= len(bins) * STRIDE_SECONDS
                and all(bin_start in bins for bin_start in range(first, end, STRIDE_SECONDS)))
    volume = bisect_left(events, end) - bisect_left(events, start) if observed else None
    return {"volume": volume, "flow": volume * 60 / width if observed else None}


def _offset(origin: str | int, seconds: int) -> str | int:
    if isinstance(origin, int):
        return origin + seconds
    return (datetime.fromisoformat(origin) + timedelta(seconds=seconds)).isoformat()


def _targets(job: EdaJob, archive: Path, features: dict, width: int, horizons: list[int]) -> dict:
    origins = defaultdict(set)
    for config in features["configurations"]:
        for session in config["sessions"]:
            origins[session["id"]].update(sample["origin"] for sample in session["samples"])

    bins = defaultdict(set)
    events = defaultdict(list)
    direction = job.result["config"]["direction"]
    with closing(sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for session, start in db.execute("SELECT session,start FROM observed_bins"):
            bins[session].add(start)
        # Preserve the counting job's identity and direction policy; do not deduplicate distinct tracks.
        for session, crossing in db.execute("""
            SELECT session,crossing FROM crossing_events
            WHERE ? = 'both' OR direction = ? ORDER BY session,crossing
        """, (direction, direction)):
            events[session].append(crossing)

    valid = dict.fromkeys(horizons, 0)
    sessions = {}
    for session, times in origins.items():
        rows = []
        for origin in sorted(times, key=inputs._seconds):
            row = {"origin": origin, "values": {}}
            for horizon in horizons:
                values = target_values(inputs._seconds(origin), horizon, width, bins[session], events[session])
                values["start"] = _offset(origin, horizon - width)
                values["end"] = _offset(origin, horizon)
                valid[horizon] += values["volume"] is not None
                row["values"][horizon] = values
            rows.append(row)
        sessions[session] = rows
    total = sum(map(len, sessions.values()))
    return {"sessions": sessions, "summary": [
        {"horizon": horizon, "valid": valid[horizon], "invalid": total - valid[horizon]} for horizon in horizons
    ]}


def _merge(features: dict, targets: dict, horizons: list[int]) -> dict:
    labels = {(sid, row["origin"]): row["values"] for sid, rows in targets["sessions"].items() for row in rows}
    configurations = []
    keys = {h: [] for h in horizons}
    for config in features["configurations"]:
        valid = {h: set() for h in horizons}
        sessions = []
        for session in config["sessions"]:
            rows = []
            sid = session["id"]
            for sample in session["samples"]:
                values = labels[sid, sample["origin"]]
                targets_by_horizon = {h: values[str(h)]["flow"] for h in horizons}
                for horizon, flow in targets_by_horizon.items():
                    if flow is not None:
                        valid[horizon].add((sid, sample["origin"]))
                rows.append({**sample, "targets": targets_by_horizon})
            sessions.append({**session, "samples": rows})
        for horizon in horizons:
            keys[horizon].append(valid[horizon])
        configurations.append({**config, "sessions": sessions, "valid": {h: len(v) for h, v in valid.items()}})
    return {"configurations": configurations, "common": {
        horizon: [{"session_id": sid, "origin": t} for sid, t in sorted(set.intersection(*groups))]
        for horizon, groups in keys.items()
    }}


def execute(job: EdaJob, folder: Path, request: TrafficTargetRequest, action: str) -> dict:
    features = inputs.build(job, folder, request.input_steps, "saved")
    horizons = sorted(request.horizons)
    archive = flows._archive_path(folder, job.id)
    if not archive.is_file():
        raise HTTPException(409, "Không tìm thấy sự kiện qua đường đếm đã lưu.")
    config = {
        "dataset_id": str(job.dataset_id), "job_id": job.id, "method": features["method"],
        "input_steps": request.input_steps, "stride": features["stride"], "window": request.window,
        "horizons": horizons, "variable": "traffic_flow", "unit": "veh/min",
        "line": job.result["config"]["line"], "direction": job.result["config"]["direction"],
        "inputs": [{k: row[k] for k in ("resolution", "input_history")} for row in features["configurations"]],
    }
    if job.result.get("profile", "pneuma") != "pneuma":
        config.update(dataset_details(job))
    identifier = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    directory = folder / "traffic-target" / job.id
    draft = directory / f"{identifier}.targets.json"
    merged = directory / f"{identifier}.merged.json"
    saved = directory / f"{identifier}.zip"
    response = {"config": config, "saved": saved.is_file(), "id": identifier}
    if action == "validate":
        return response
    if action == "build" and not draft.is_file():
        flows._write_json(draft, _targets(job, archive, features, request.window, horizons))
    if not draft.is_file():
        raise HTTPException(409, "Hãy xây dựng Target trước.")
    targets = json.loads(draft.read_text(encoding="utf-8"))
    response["targets"] = targets
    if action == "build":
        return response
    if action == "merge":
        flows._write_json(merged, _merge(features, targets, horizons))
    if not merged.is_file():
        raise HTTPException(409, "Hãy ghép Input và Target trước khi lưu.")
    joined = json.loads(merged.read_text(encoding="utf-8"))
    if action == "save" and not saved.is_file():
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with ZipFile(temporary, "w", ZIP_DEFLATED) as output:
                for filename, data in {
                    "configuration.json": config, "targets.json": targets["sessions"],
                    "input-target.json": joined["configurations"], "common-origins.json": joined["common"],
                    "validation.json": {"targets": targets["summary"], "by_resolution": [
                        {"resolution": row["resolution"], "valid": row["valid"]} for row in joined["configurations"]
                    ]},
                }.items():
                    output.writestr(filename, json.dumps(data, ensure_ascii=False))
            temporary.replace(saved)
        finally:
            temporary.unlink(missing_ok=True)
    return {**response, "joined": joined, "saved": saved.is_file()}
