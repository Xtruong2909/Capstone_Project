"""Predict on the saved independent pNEUMA test partition."""

import math
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services import traffic_final_training as final
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_final_baselines import archive
from app.services.traffic_fixed_input_steps import _seconds
from app.services.traffic_target import target_values


def _part(entries: list[dict], resolution: int, horizon: int) -> tuple[dict, dict | None]:
    for row in entries:
        if row["resolution"] == resolution and row["horizon"] == horizon:
            for stage in row["stages"]:
                if stage["name"] == "Final" and "test" in stage["parts"]:
                    return stage["parts"]["test"], stage.get("scaler")
    raise HTTPException(409, "Không tìm thấy đúng tập Test của độ phân giải và Horizon đã chọn.")


def _test_data(ctx: dict, resolution: int, horizon: int, sessions: dict[str, datetime]) -> tuple[np.ndarray, dict]:
    data = ctx["data"]
    test, scaler = _part(data["after"], resolution, horizon)
    raw, _ = _part(ctx["split"]["results"], resolution, horizon)
    days = set(next(row["test"] for row in ctx["split"]["folds"] if row["name"] == "Final"))
    metadata = test["metadata"]
    keys = {(row["session_id"], _seconds(row["origin"])) for row in metadata}
    if (not days or days.intersection(ctx["dates"]) or len(keys) != len(metadata)
            or metadata != raw["metadata"] or test["y"] != raw["y"]
            or not (0 < len(test["x"]) == len(test["y"]) == len(metadata) == test["count"])
            or any(row["session_id"] not in sessions
                   or row["date"] not in days
                   or row["date"] != sessions[row["session_id"]].date().isoformat() for row in metadata)):
        raise HTTPException(409, "Sai ngày, thứ tự, khóa hoặc số mẫu của tập Test đã lưu.")
    x = np.asarray(test["x"])
    raw_x = np.asarray(raw["x"])
    y = np.asarray(test["y"])
    count = data["config"]["input_steps"]
    if (data["features"] != [f"Lag {index + 1}" for index in range(count)]
            or x.shape != (len(metadata), count) or raw_x.shape != x.shape or y.shape != (len(metadata),)
            or any(a.dtype.kind not in "iuf" or not np.isfinite(a).all() for a in (x, raw_x, y))
            or (y < 0).any() or (raw_x < 0).any()):
        raise HTTPException(409, "Dữ liệu Test có giá trị không hợp lệ hoặc không đúng thứ tự Lag.")
    if data["method"] == "none":
        expected = raw_x
        if scaler is not None:
            raise HTTPException(409, "Cấu hình không chuẩn hóa nhưng có Scaler.")
    else:
        if not scaler or scaler.get("fit_part") != "train":
            raise HTTPException(409, "Thiếu Scaler đã fit trên Final Train.")
        parameters = scaler["parameters"]
        expected = (raw_x * parameters["scale_"] + parameters["min_"] if data["method"] == "minmax"
                    else (raw_x - parameters["mean_"]) / parameters["scale_"])
    if not np.allclose(x, expected, atol=1e-12, rtol=1e-12):
        raise HTTPException(409, "X_test không khớp thứ tự Lag và bộ tiền xử lý đã lưu.")
    return x, test


def _offset(origin: int | str, amount: int, recording: datetime) -> datetime:
    if isinstance(origin, int):
        return recording + timedelta(seconds=origin + amount)
    return datetime.fromtimestamp(_seconds(origin) + amount, recording.tzinfo)


def _ha_lookup(table: dict, config: dict) -> tuple[dict, float | None]:
    if table["window"] != config["window"] or table["unit"] != "veh/min":
        raise HTTPException(409, "Historical Average không khớp cửa sổ Target.")

    def matches(row: dict) -> bool:
        return row.get("site") == config["line"] and row.get("direction") == config["direction"]

    def valid(value: object) -> bool:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    by_clock = {(row["start"], row["end"]): row["mean"] for row in table["rows"]
                if matches(row) and row["count"] > 0 and valid(row["mean"])}
    fallback = table.get("fallback", {})
    value = fallback.get("mean")
    return by_clock, value if matches(fallback) and fallback.get("count", 0) > 0 and valid(value) else None


def _ha_prediction(by_clock: dict, fallback: float | None, start: datetime, end: datetime) -> tuple[float | None, str]:
    clock = start.strftime("%H:%M:%S"), end.strftime("%H:%M:%S")
    if clock in by_clock:
        return by_clock[clock], "history"
    return (fallback, "fallback") if fallback is not None else (None, "missing_history")


def _persistence_prediction(
    origin: int, observed: set[int], crossings: list[float], confirmations: list[float],
) -> tuple[float | None, str]:
    # All crossings must have been confirmed strictly before the forecast instant.
    value = target_values(origin, 0, 60, observed, crossings)["flow"]
    left, right = bisect_left(crossings, origin - 60), bisect_left(crossings, origin)
    if value is None or any(stamp >= origin for stamp in confirmations[left:right]):
        return None, "missing_observation"
    return value, "observed"


def _observations(job: EdaJob, folder: Path, direction: str, sessions: set[str]) -> dict:
    path = archive(job, folder)
    bins, crossings, confirmed = defaultdict(set), defaultdict(list), defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for sid, start in db.execute("SELECT session,start FROM observed_bins"):
            if sid in sessions:
                bins[sid].add(start)
        for sid, stamp, confirmation in db.execute("""
            SELECT session,crossing,confirmed FROM crossing_events
            WHERE ?='both' OR direction=? ORDER BY session,crossing
        """, (direction, direction)):
            if sid in sessions:
                crossings[sid].append(stamp)
                confirmed[sid].append(confirmation)
    return {sid: (bins[sid], crossings[sid], confirmed[sid]) for sid in sessions}


def _predict_ml(ctx: dict, group: dict, x: np.ndarray) -> tuple[list[tuple[float, str]], float]:
    result = group["result"]
    path = ctx["root"] / group["id"] / "model.joblib"
    if (not path.is_file() or result["sha256"] != final._hash(path) or result["references"] != ctx["refs"]
            or result["features"] != ctx["data"]["features"] or result["preprocessing"] != ctx["data"]["method"]
            or result["group"] != group["id"]):
        raise HTTPException(409, "Mô hình lưu không khớp bộ đặc trưng hoặc cấu hình thí nghiệm.")
    model = joblib.load(path)
    if not isinstance(model, final.tuning.ESTIMATORS[group["model"]]) or model.n_features_in_ != x.shape[1]:
        raise HTTPException(409, "Kiểu mô hình hoặc số đặc trưng khi dự báo không khớp.")
    start = perf_counter()
    predicted = np.asarray(model.predict(x))
    elapsed = perf_counter() - start
    if predicted.shape != (len(x),) or not np.isfinite(predicted).all():
        raise HTTPException(422, "Mô hình trả về dự báo sai số dòng hoặc không hữu hạn.")
    return [(float(value), "predicted") for value in predicted], elapsed


def _run(job: EdaJob, folder: Path, ctx: dict, snapshot: dict, choice: dict) -> dict:
    config = ctx["data"]["config"]
    sessions = {}
    for row in job.result["sessions"]:
        start = saved_traffic_recording_start(row)
        if start is not None:
            sessions[row["session_id"]] = start
    model, horizon = choice["model"], choice["horizon"]
    width = choice["resolution"] or config["inputs"][0]["resolution"]
    x, test = _test_data(ctx, width, horizon, sessions)
    if model in final.tuning.ESTIMATORS:
        group = next(row for row in snapshot["groups"] if row["id"] == choice["id"])
        predictions, elapsed = _predict_ml(ctx, group, x)
    else:
        for resolution in config["inputs"]:
            _, other = _test_data(ctx, resolution["resolution"], horizon, sessions)
            if other["metadata"] != test["metadata"] or other["y"] != test["y"]:
                raise HTTPException(409, "Không thể dùng chung Baseline: khóa hoặc Target Test không khớp giữa các độ phân giải.")
        predictions = []
        if model == "ha":
            if not ctx["ha_path"].is_file():
                raise HTTPException(409, "Không tìm thấy bảng Historical Average đã lưu từ Final Train.")
            table = final._read(ctx["ha_path"])
            if table["train_dates"] != ctx["dates"]:
                raise HTTPException(409, "Bảng Historical Average không thuộc ngày Final Train của thí nghiệm.")
            history, fallback = _ha_lookup(table, config)
            start = perf_counter()
            for row in test["metadata"]:
                recording = sessions[row["session_id"]]
                predictions.append(_ha_prediction(history, fallback, _offset(row["origin"], horizon - config["window"], recording),
                                                  _offset(row["origin"], horizon, recording)))
        else:
            path = ctx["root"] / "per.json"
            if not path.is_file():
                raise HTTPException(409, "Không tìm thấy cấu hình Persistence đã lưu.")
            persistence = final._read(path)
            if persistence["source_job_id"] != job.id or persistence["window_seconds"] != 60 or persistence["status"] != "ready":
                raise HTTPException(409, "Cấu hình Persistence chưa sẵn sàng hoặc khác nguồn sự kiện.")
            observed = _observations(job, folder, config["direction"], {row["session_id"] for row in test["metadata"]})
            start = perf_counter()
            for row in test["metadata"]:
                predictions.append(_persistence_prediction(_seconds(row["origin"]), *observed[row["session_id"]]))
        elapsed = perf_counter() - start
    rows = []
    for row, actual, (value, reason) in zip(test["metadata"], test["y"], predictions, strict=True):
        recording = sessions[row["session_id"]]
        rows.append({
            **row, "prediction_time": _offset(row["origin"], 0, recording).isoformat(),
            "target_start": _offset(row["origin"], horizon - config["window"], recording).isoformat(),
            "target_end": _offset(row["origin"], horizon, recording).isoformat(),
            "actual": actual, "predicted": value, "status": reason,
        })
    return {"choice": choice, "config": config, "preprocessing": ctx["data"]["method"],
            "seconds": elapsed, "rows": rows, "missing": sum(row["predicted"] is None for row in rows),
            "fallback": sum(row["status"] == "fallback" for row in rows), "references": ctx["refs"]}


def execute(
    job: EdaJob, folder: Path, ctx: dict, final_id: str, choice_id: str | None = None, *, run: bool = False,
) -> dict:
    snapshot_path = ctx["root"] / "results" / f"{final_id}.json"
    if not snapshot_path.is_file():
        raise HTTPException(404, "Không tìm thấy bộ kết quả huấn luyện cuối đã lưu.")
    snapshot = final._read(snapshot_path)
    config = ctx["data"]["config"]
    if snapshot["references"] != ctx["refs"] or snapshot["config"] != config:
        raise HTTPException(409, "Kết quả huấn luyện cuối không khớp bộ Test đã lưu.")
    choices = [{key: row[key] for key in ("id", "model", "horizon", "resolution", "history")}
               for row in snapshot["groups"] if row["result"]]
    choices.extend({"id": f"{model}-{horizon}", "model": model, "horizon": horizon, "resolution": None, "history": None}
                   for model, row in snapshot["baselines"].items() if row["path"] for horizon in config["horizons"])
    output = ctx["root"] / "test-prediction" / final_id
    if choice_id is None:
        test_days = next(row["test"] for row in ctx["split"]["folds"] if row["name"] == "Final")
        return {"config": config, "test_dates": test_days, "choices": [
            {**choice, "saved": (output / f"{choice['id']}.json").is_file()} for choice in choices
        ]}
    choice = next((row for row in choices if row["id"] == choice_id), None)
    if choice is None:
        raise HTTPException(404, "Mô hình hoặc Baseline này chưa được lưu cho tổ hợp đã chọn.")
    path = output / f"{choice['id']}.json"
    if path.is_file():
        return final._read(path)
    if not run:
        return {"choice": choice, "rows": None}
    output.mkdir(parents=True, exist_ok=True)
    lock = final.tuning._lock(output / "prediction.sqlite")
    if lock is None:
        raise HTTPException(409, "Một lượt dự báo của bộ kết quả này đang chạy.")
    with closing(lock):
        if path.is_file():
            return final._read(path)
        result = {**_run(job, folder, ctx, snapshot, choice), "final_id": final_id}
        flows._write_json(path, result)
    return result
