"""Partition saved aligned samples by pNEUMA recording day."""

import json
import math
from datetime import datetime, time, timedelta
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.schemas.eda_features import TrafficExpandingSplitRequest
from app.services import eda_features_service as flows
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_fixed_input_steps import RESOLUTIONS, _seconds
from app.services.traffic_sample_alignment import _covered, observed_coverage


def schedule(days: list[str], request: TrafficExpandingSplitRequest) -> list[dict]:
    development = days[:-request.test_days]
    initial = request.initial_train_days
    validation = request.validation_days
    if initial + validation > len(development):
        raise HTTPException(422, "Không đủ ngày để tạo một Fold và giữ riêng các ngày Test.")
    folds = [
        {"name": f"Fold {index}", "train": development[:end], "validation": development[end:end + validation]}
        for index, end in enumerate(range(initial, len(development) - validation + 1, request.expansion_step), 1)
    ]
    return [*folds, {"name": "Final", "train": development, "test": days[-request.test_days:]}]


def _source(job: EdaJob, folder: Path, target_id: str) -> tuple[dict, dict[str, datetime], list[dict]]:
    path = folder / "traffic-alignment" / job.id / f"{target_id}.json"
    if not path.is_file():
        raise HTTPException(404, "Hãy lưu kết quả đồng bộ trước khi chia dữ liệu.")
    aligned = json.loads(path.read_text(encoding="utf-8"))
    recordings = {}
    for session in job.result["sessions"]:
        start = saved_traffic_recording_start(session)
        if start is None:
            raise HTTPException(409, f"Không xác định được ngày ghi của phiên {session['filename']}.")
        recordings[session["session_id"]] = start
    days = {}
    for start in sorted(recordings.values()):
        day = start.date().isoformat()
        row = days.setdefault(day, {"date": day, "sessions": 0, "samples": dict.fromkeys(aligned["config"]["horizons"], 0)})
        row["sessions"] += 1
    for item in aligned["horizons"]:
        for key in item["keys"]:
            start = recordings.get(key["session_id"])
            if start is None:
                raise HTTPException(409, "Có mẫu đồng bộ không thuộc các phiên ghi nguồn.")
            days[start.date().isoformat()]["samples"][item["horizon"]] += 1
    return aligned, recordings, list(days.values())


def partition(aligned: dict, recordings: dict[str, datetime], coverage: dict, folds: list[dict], include_data: bool) -> dict:
    config = aligned["config"]
    errors = []
    results = []
    for item in aligned["horizons"]:
        horizon = item["horizon"]
        keys = {(row["session_id"], _seconds(row["origin"])) for row in item["keys"]}
        if len(keys) != len(item["keys"]) or sorted(group["resolution"] for group in item["configurations"]) != sorted(RESOLUTIONS):
            raise HTTPException(409, "Bộ mẫu đồng bộ thiếu cấu hình hoặc có khóa mẫu trùng.")
        targets = {}
        for group in item["configurations"]:
            width = group["resolution"]
            samples = []
            seen = set()
            for row in group["samples"]:
                sid = row["session_id"]
                stamp = _seconds(row["origin"])
                key = (sid, stamp)
                value = row["target"]
                lags = row["lags"]
                if (key in seen or sid not in recordings or len(lags) != config["input_steps"] or value is None
                        or not math.isfinite(value) or any(x is None or not math.isfinite(x) for x in lags)):
                    raise HTTPException(409, "Có mẫu trùng, thiếu phiên ghi, thiếu Lag hoặc thiếu Target trong dữ liệu đồng bộ.")
                if targets.setdefault(key, value) != value:
                    raise HTTPException(409, "Target khác nhau tại cùng khóa mẫu giữa A1–A3.")
                seen.add(key)
                recording = recordings[sid]
                day = recording.date()
                history = stamp - width * config["input_steps"]
                end = stamp + horizon
                bins = coverage.get(sid, set())
                local_start = datetime.combine(day, time.min, recording.tzinfo).timestamp()
                local_end = datetime.combine(day + timedelta(days=1), time.min, recording.tzinfo).timestamp()
                offset = 0 if isinstance(row["origin"], str) else recording.timestamp()
                if (not local_start <= history + offset < end + offset <= local_end
                        or not _covered(bins, history, stamp) or not _covered(bins, end - config["window"], end)):
                    raise HTTPException(409, "Input hoặc Target nằm ngoài ngày hoặc vùng quan sát của phiên ghi.")
                samples.append((day.isoformat(), stamp, row))
            if seen != keys:
                raise HTTPException(409, "Danh sách khóa mẫu không giống nhau giữa A1–A3.")
            samples.sort(key=lambda sample: (sample[0], sample[1], sample[2]["session_id"]))
            stages = []
            for fold in folds:
                parts = {}
                for name in (part for part in ("train", "validation", "test") if part in fold):
                    days = set(fold[name])
                    rows = [(day, row) for day, _, row in samples if day in days]
                    if not rows and width == RESOLUTIONS[0]:
                        errors.append(f"Horizon {horizon} giây · {fold['name']} · {name}: không có mẫu hợp lệ.")
                    parts[name] = {"count": len(rows)}
                    if include_data:
                        parts[name].update(
                            x=[row["lags"] for _, row in rows], y=[row["target"] for _, row in rows],
                            metadata=[{"date": day, "session_id": row["session_id"], "origin": row["origin"]}
                                      for day, row in rows],
                        )
                stages.append({"name": fold["name"], "parts": parts})
            results.append({"horizon": horizon, "resolution": width, "stages": stages})
    return {"results": results, "errors": errors, "valid": not errors}


def execute(
    job: EdaJob, folder: Path, target_id: str, action: str, request: TrafficExpandingSplitRequest | None = None,
) -> dict:
    aligned, recordings, days = _source(job, folder, target_id)
    source = {"config": aligned["config"], "days": days}
    if request is None:
        return source
    folds = schedule([row["date"] for row in days], request)
    settings = {**request.model_dump(), "method": "expanding_window", "unit": "recording_day", "shuffle": False}
    identifier = sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    path = folder / "traffic-expanding-split" / job.id / target_id / f"{identifier}.json"
    if path.is_file() and action != "validate":
        return json.loads(path.read_text(encoding="utf-8"))
    result = {**source, **partition(aligned, recordings, observed_coverage(job, folder), folds, action != "validate"),
              "folds": folds, "settings": settings, "id": identifier, "target_id": target_id, "saved": False}
    if action == "save":
        if not result["valid"]:
            raise HTTPException(422, "Không thể lưu khi có tập rỗng. " + " ".join(result["errors"]))
        result["saved"] = True
        flows._write_json(path, result)
    return result
