"""Score already-saved pNEUMA forecasts and compare only like-for-like Test samples."""

import json
import math
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services import traffic_final_training as final
from app.services import traffic_test_prediction as predictions
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_fixed_input_steps import _seconds

BASELINES = {"ha", "per"}
UNIT = "veh/min"


def _number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _key(row: dict) -> tuple[str, int]:
    return row["session_id"], _seconds(row["origin"])


def validate_rows(result: dict, expected: dict, config: dict, choice: dict, recordings: dict[str, datetime]) -> list[dict]:
    expected_keys = {_key(row): (row, actual) for row, actual in zip(expected["metadata"], expected["y"], strict=True)}
    if len(expected_keys) != len(expected["metadata"]) or len(result["rows"]) != len(expected_keys):
        raise ValueError("Số mẫu dự báo hoặc khóa Test không khớp bộ chia.")
    if result["config"] != config or result["choice"] != choice or result["config"].get("unit") != UNIT:
        raise ValueError("Cấu hình, đối tượng dự báo hoặc đơn vị không khớp thí nghiệm (xe/phút).")
    seen = set()
    rows = []
    for row in result["rows"]:
        key = _key(row)
        if key in seen or key not in expected_keys:
            raise ValueError(f"Khóa Test trùng hoặc không thuộc bộ chia: {key[0]} · {row['origin']}.")
        seen.add(key)
        metadata, actual = expected_keys[key]
        recording = recordings[key[0]]
        horizon = choice["horizon"]
        expected_times = {
            "prediction_time": predictions._offset(row["origin"], 0, recording),
            "target_start": predictions._offset(row["origin"], horizon - config["window"], recording),
            "target_end": predictions._offset(row["origin"], horizon, recording),
        }
        if (metadata["date"] != row["date"] or not _number(row["actual"]) or row["actual"] != actual
                or any(datetime.fromisoformat(row[name]) != expected_time for name, expected_time in expected_times.items())):
            raise ValueError(f"Actual, ngày hoặc cửa sổ Target không khớp tại {key[0]} · {row['origin']}.")
        predicted = row["predicted"]
        if predicted is not None and not _number(predicted):
            raise ValueError(f"Dự báo không hữu hạn tại {key[0]} · {row['origin']}.")
        rows.append(row)
    return sorted(rows, key=lambda row: (_seconds(row["origin"]), row["session_id"]))


def measure(rows: list[dict]) -> dict:
    errors = []
    for row in rows:
        error = None if row["predicted"] is None else row["actual"] - row["predicted"]
        errors.append({**row, "error": error, "absolute_error": abs(error) if error is not None else None,
                       "squared_error": error * error if error is not None else None})
    return {**_metrics(errors), "errors": errors}


def _metrics(rows: list[dict]) -> dict:
    valid = [row for row in rows if row["error"] is not None]
    count = len(valid)
    return {"samples": count, "missing": len(rows) - count,
            "mae": math.fsum(row["absolute_error"] for row in valid) / count if count else None,
            "rmse": math.sqrt(math.fsum(row["squared_error"] for row in valid) / count) if count else None}


def _signature(rows: list[dict]) -> tuple:
    return tuple((_key(row), row["prediction_time"], row["target_start"], row["target_end"], row["actual"],
                  row["predicted"] is not None) for row in rows)


def _improvement(baseline: float | None, model: float | None) -> float | None:
    return (baseline - model) / baseline * 100 if baseline and model is not None else None


def _ranking(rows: list[dict]) -> list[dict]:
    ranked = sorted((row for row in rows if row["samples"]), key=lambda row: (row["rmse"], row["mae"], row["id"]))
    return [{"id": row["id"], "rank": rank, "mae": row["mae"], "rmse": row["rmse"]}
            for rank, row in enumerate(ranked, 1)]


def compare(results: list[dict], config: dict) -> dict:
    horizons = config["horizons"]
    resolutions = [row["resolution"] for row in config["inputs"]]
    grouped = {h: [row for row in results if row["horizon"] == h] for h in horizons}
    fairness = {}
    comparable_days = {}
    for horizon, rows in grouped.items():
        signatures = {_signature(row["errors"]) for row in rows}
        fairness[horizon] = len(signatures) == 1 and bool(rows[0]["samples"])
        if rows:
            comparable_days[horizon] = {frozenset(_key(sample) for sample in row["errors"] if sample["error"] is not None)
                                        for row in rows}
    same_across_horizons = len(set().union(*comparable_days.values())) <= 1
    by_model = []
    by_resolution = []
    improvements = []
    for horizon, rows in grouped.items():
        shared = [row for row in rows if row["model"] in BASELINES]
        for resolution in resolutions:
            cohort = [row for row in rows if row["resolution"] == resolution]
            if fairness[horizon]:
                by_model.append({"horizon": horizon, "resolution": resolution, "ranks": _ranking([*cohort, *shared])})
        for model in ("rf", "xgb", "lgbm"):
            cohort = [row for row in rows if row["model"] == model]
            if fairness[horizon]:
                by_resolution.append({"model": model, "horizon": horizon, "ranks": _ranking(cohort)})
            for row in cohort:
                baselines = {baseline["model"]: baseline for baseline in shared
                             if _signature(baseline["errors"]) == _signature(row["errors"])}
                improvements.append({**{key: row[key] for key in ("id", "model", "resolution", "horizon")},
                                     **{f"{metric}_{name}": _improvement(baselines.get(name, {}).get(metric), row[metric])
                                        for name in BASELINES for metric in ("mae", "rmse")}})
    return {"fairness": fairness, "same_across_horizons": same_across_horizons, "improvements": improvements,
            "model_ranking": by_model, "resolution_ranking": by_resolution}


def execute(job: EdaJob, folder: Path, ctx: dict, final_id: str, action: str) -> dict:
    source = predictions.execute(job, folder, ctx, final_id)
    available = [choice for choice in source["choices"] if choice["saved"]]
    path = ctx["root"] / "test-prediction" / final_id
    versions = {choice["id"]: final._hash(path / f"{choice['id']}.json") for choice in available}
    identifier = sha256(json.dumps(versions, sort_keys=True).encode()).hexdigest()
    saved = ctx["root"] / "model-evaluation" / final_id / f"{identifier}.json"
    config = source["config"]
    response = {**source, "saved": saved.is_file(), "id": identifier}
    if action == "source":
        return final._read(saved) if saved.is_file() else response
    recordings = {}
    for row in job.result["sessions"]:
        start = saved_traffic_recording_start(row)
        if start is not None:
            recordings[row["session_id"]] = start
    warnings = [{"id": row["id"], "reason": "Chưa lưu dự báo Test."} for row in source["choices"] if not row["saved"]]
    results = []
    for item in available:
        choice = {key: value for key, value in item.items() if key != "saved"}
        result = final._read(path / f"{choice['id']}.json")
        resolution = choice["resolution"] or config["inputs"][0]["resolution"]
        try:
            if result["references"] != ctx["refs"] or result["final_id"] != final_id:
                raise ValueError("Lượt dự báo không khớp phiên bản dữ liệu đã lưu.")
            expected, _ = predictions._part(ctx["split"]["results"], resolution, choice["horizon"])
            rows = validate_rows(result, expected, config, choice, recordings)
        except (KeyError, TypeError, ValueError, HTTPException) as error:
            warnings.append({"id": choice["id"], "reason": error.detail if isinstance(error, HTTPException) else str(error)})
            continue
        score = measure(rows)
        by_session = defaultdict(list)
        for row in score["errors"]:
            by_session[row["session_id"]].append(row)
        results.append({**choice, **score, "sessions": {sid: _metrics(samples) for sid, samples in by_session.items()}})
        if score["missing"]:
            warnings.append({"id": choice["id"], "reason": f"{score['missing']} mẫu không có dự báo; chỉ tính trên các mẫu hợp lệ, không cắt mẫu giữa mô hình."})
    comparisons = compare(results, config)
    response.update(validation=warnings, comparison=comparisons, references=ctx["refs"], prediction_versions=versions)
    if action != "validate":
        response["results"] = results
        response["resolution_comparison"] = {
            horizon: [{key: row[key] for key in ("model", "resolution", "samples", "mae", "rmse")}
                      for row in results if row["horizon"] == horizon] for horizon in config["horizons"]
        }
        response["horizon_comparison"] = {
            resolution["resolution"]: [{key: row[key] for key in ("model", "horizon", "samples", "mae", "rmse")}
                                       for row in results if row["resolution"] in (None, resolution["resolution"])]
            for resolution in config["inputs"]
        }
    if action == "save":
        if not any(row["samples"] for row in results):
            raise HTTPException(422, "Không có dự báo hợp lệ để lưu đánh giá.")
        response["saved"] = True
        if not saved.is_file():
            flows._write_json(saved, response)
    return response
