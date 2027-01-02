"""Build session-local pNEUMA lag vectors from persisted temporal windows."""

import json
import math
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services.traffic_temporal_aggregation import dataset_details, prepared_path, saved_path
from app.services.traffic_temporal_windows import STRIDE_SECONDS

RESOLUTIONS = (30, 60, 120)
METHOD = "fixed_input_steps"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _source(job: EdaJob, folder: Path) -> dict:
    for path in (prepared_path(folder, job), saved_path(folder, job)):
        if path.is_file():
            data = _load(path)
            if (data.get("source_job_id") == job.id and data.get("stride") == STRIDE_SECONDS
                    and {row["resolution"] for row in data["summary"]} == set(RESOLUTIONS)):
                return data
    raise HTTPException(409, "Cần kết quả tổng hợp đã lưu đủ A1, A2 và A3. Bước này không tính lại lưu lượng.")


def _directory(job: EdaJob, folder: Path) -> Path:
    return folder / "fixed-input-steps" / job.id


def available(job: EdaJob, folder: Path) -> dict:
    data = _source(job, folder)
    return {
        **dataset_details(job),
        "stride": STRIDE_SECONDS,
        "resolutions": list(RESOLUTIONS),
        "sessions": [{"id": session["id"], "filename": session["filename"]} for session in data["sessions"]],
        "saved_steps": sorted(int(path.stem) for path in _directory(job, folder).glob("*.json")
                              if path.stem.isdecimal()),
    }


def _seconds(value: int | str) -> int:
    return int(datetime.fromisoformat(value).timestamp()) if isinstance(value, str) else value


def session_features(
    windows: list[dict], width: int, steps: int, uncertain_crossings: list[tuple[float, float]] | None = None,
) -> tuple[list[dict], int]:
    by_end = {}
    for row in windows:
        start, end, value = _seconds(row["start"]), _seconds(row["end"]), row["flow"]
        if end - start == width and end % STRIDE_SECONDS == 0 and value is not None and math.isfinite(value) and value >= 0:
            by_end[end] = row
    consecutive: dict[int, int] = {}
    samples = []
    uncertain_crossings = uncertain_crossings or []
    crossing_times = [when for when, _ in uncertain_crossings]
    for origin in sorted(by_end):
        size = consecutive[origin] = consecutive.get(origin - width, 0) + 1
        if size >= steps:
            left = bisect_left(crossing_times, origin - steps * width)
            right = bisect_left(crossing_times, origin)
            if any(confirmed >= origin for _, confirmed in uncertain_crossings[left:right]):
                continue
            lags = [by_end[origin - i * width] for i in range(steps)]
            samples.append({
                "origin": lags[0]["end"], "start": lags[-1]["start"],
                "lags": [row["flow"] for row in lags],
            })
    return samples, max(consecutive.values(), default=0)


def _crossing_confirmations(job: EdaJob, folder: Path) -> dict[str, list[tuple[float, float]]]:
    # Audit availability only; never recount events or modify the saved flows.
    path = flows._archive_path(folder, job.id)
    if not path.is_file():
        raise HTTPException(409, "Không có lưu trữ sự kiện để kiểm tra thời điểm xác nhận lượt xe.")
    direction = job.result["config"]["direction"]
    events: dict[str, list[tuple[float, float]]] = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for session, when, confirmed in db.execute("""
            SELECT session,crossing,confirmed FROM crossing_events
            WHERE confirmed > crossing AND (? = 'both' OR direction = ?)
            ORDER BY session,crossing
        """, (direction, direction)):
            events[session].append((when, confirmed))
    return events


def build(job: EdaJob, folder: Path, steps: int, action: str) -> dict:
    temporal = _source(job, folder)
    filename = _directory(job, folder) / f"{steps}.json"
    if action == "saved":
        if not filename.is_file():
            raise HTTPException(404, "Chưa lưu bộ đặc trưng với số Input Steps này.")
        return _load(filename)

    configs = []
    origins = []
    events = _crossing_confirmations(job, folder)
    for width in RESOLUTIONS:
        sessions = []
        keys = set()
        for session in temporal["sessions"]:
            sid = session["id"]
            samples, longest = session_features(session["windows"].get(str(width), []), width, steps, events.get(sid))
            keys.update((sid, sample["origin"]) for sample in samples)
            sessions.append({
                "id": sid, "filename": session["filename"], "sample_count": len(samples),
                "longest_history": longest * width,
                **({"samples": samples} if action != "validate" else {}),
            })
        configs.append({
            "resolution": width, "input_history": width * steps, "feature_count": steps,
            "sample_count": len(keys), "sessions": sessions,
        })
        origins.append(keys)
    common = sorted(set.intersection(*origins), key=lambda key: (key[0], _seconds(key[1])))
    report = {
        "dataset_id": str(job.dataset_id), "source_job_id": job.id,
        "method": METHOD, "input_steps": steps, "stride": STRIDE_SECONDS, "unit": "veh/min",
        "configurations": configs, "common_count": len(common),
        "saved": action == "save" or filename.is_file(),
    }
    if action != "validate":
        report["common_origins"] = [{"session_id": sid, "origin": origin} for sid, origin in common]
    if action == "save":
        if not any(row["sample_count"] for row in configs):
            raise HTTPException(422, "Không có mẫu hợp lệ để lưu. Hãy kiểm tra thời lượng quan sát và Input Steps.")
        flows._write_json(filename, report)
    return report
