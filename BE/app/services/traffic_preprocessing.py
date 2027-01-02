"""Audit saved pNEUMA folds and optionally scale only their input features."""

import json
import math
from pathlib import Path

from fastapi import HTTPException
from sklearn.preprocessing import MinMaxScaler, StandardScaler

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_fixed_input_steps import _seconds

CHECKS = (
    "Missing Values", "Infinite Values", "Negative Values", "Data Type", "Feature Count",
    "Feature Order", "Sample Count", "Sample Alignment", "Duplicate Samples", "Empty Dataset", "Data Leakage",
)


def _key(row: dict) -> tuple[str, int]:
    return row["session_id"], _seconds(row["origin"])


def audit(split: dict, aligned: dict, session_days: dict[str, str]) -> dict:
    issues = []

    def issue(check: str, scope: dict, detail: str) -> None:
        issues.append({"check": check, **scope, "detail": detail})

    def check_value(value: object, scope: dict, position: str) -> None:
        if value is None or isinstance(value, float) and math.isnan(value):
            issue("Missing Values", scope, position)
        elif type(value) not in (int, float):
            issue("Data Type", scope, position)
        elif not math.isfinite(value):
            issue("Infinite Values", scope, position)
        elif value < 0:
            issue("Negative Values", scope, position)

    source = {
        (item["horizon"], group["resolution"]): {_key(row): row for row in group["samples"]}
        for item in aligned["horizons"] for group in item["configurations"]
    }
    counts = []
    comparison = {}
    combinations = set()
    folds = {fold["name"]: fold for fold in split["folds"]}
    test_days = set(folds["Final"]["test"])
    steps = split["config"]["input_steps"]
    if split["settings"]["shuffle"] is not False or split["config"] != aligned["config"]:
        issue("Data Leakage", {}, "Cấu hình nguồn không khớp hoặc dữ liệu chia đã bật Shuffle.")
    for name, fold in folds.items():
        evaluation = set(fold.get("test", fold.get("validation", [])))
        train = set(fold["train"])
        if not train or not evaluation or max(train) >= min(evaluation) or test_days & train or (
            name != "Final" and test_days & evaluation
        ):
            issue("Data Leakage", {"fold": name}, "Lịch Train, Validation hoặc Test bị chồng lấn hoặc sai thứ tự.")

    for result in split["results"]:
        width, horizon = result["resolution"], result["horizon"]
        group = {"resolution": width, "horizon": horizon}
        if (horizon, width) in combinations or (horizon, width) not in source:
            issue("Sample Alignment", group, "Tổ hợp độ phân giải và Horizon bị trùng hoặc không có trong nguồn.")
        combinations.add((horizon, width))
        originals = source.get((horizon, width), {})
        if sorted(stage["name"] for stage in result["stages"]) != sorted(folds):
            issue("Sample Alignment", group, "Danh sách Fold không khớp lịch chia.")
        for stage in result["stages"]:
            name = stage["name"]
            fold = folds.get(name, {})
            if set(stage["parts"]) != set(fold) - {"name"}:
                issue("Sample Alignment", {**group, "fold": name}, "Danh sách tập không khớp lịch chia.")
            for part, data in stage["parts"].items():
                scope = {**group, "fold": name, "part": part}
                x, y, metadata = data["x"], data["y"], data["metadata"]
                counts.append({**scope, "samples": len(x), "features": steps})
                if not x or not y:
                    issue("Empty Dataset", scope, "Tập không có X hoặc y.")
                if not len(x) == len(y) == len(metadata) == data["count"]:
                    issue("Sample Count", scope, f"X: {len(x)}, y: {len(y)}, metadata: {len(metadata)}.")
                days = set(fold.get(part, []))
                keys = []
                for index, row in enumerate(metadata, 1):
                    key = _key(row)
                    keys.append(key)
                    actual = session_days.get(key[0])
                    if actual != row["date"] or actual not in days:
                        issue("Data Leakage", scope, f"Dòng {index}: phiên hoặc ngày ghi không thuộc tập này.")
                if len(keys) != len(set(keys)):
                    issue("Duplicate Samples", scope, "Trùng khóa phiên ghi và mốc dự báo.")
                expected = sorted(
                    (key for key in originals if session_days.get(key[0]) in days),
                    key=lambda key: (session_days[key[0]], key[1], key[0]),
                )
                previous = comparison.setdefault((horizon, name, part), keys)
                if keys != expected or keys != previous:
                    issue("Sample Alignment", scope, "Khóa hoặc thứ tự mẫu không khớp nguồn hay cấu hình A1–A3.")
                for index, lags in enumerate(x, 1):
                    if not isinstance(lags, list) or len(lags) != steps:
                        issue("Feature Count", scope, f"Dòng {index} không có đúng {steps} Lag.")
                    if not isinstance(lags, list):
                        continue
                    for lag, value in enumerate(lags, 1):
                        check_value(value, scope, f"Dòng {index}, Lag {lag}.")
                    original = originals.get(keys[index - 1]) if index <= len(keys) else None
                    if original is not None and lags != original["lags"]:
                        issue("Feature Order", scope, f"Dòng {index}: giá trị hoặc thứ tự Lag khác nguồn đã đồng bộ.")
                for index, value in enumerate(y, 1):
                    check_value(value, scope, f"Dòng {index}, Target.")
                    original = originals.get(keys[index - 1]) if index <= len(keys) else None
                    if original is not None and value != original["target"]:
                        issue("Sample Alignment", scope, f"Dòng {index}: Target không khớp khóa mẫu nguồn.")
    if combinations != set(source):
        issue("Sample Alignment", {}, "Thiếu tổ hợp độ phân giải hoặc Horizon đã đồng bộ.")
    return {"valid": not issues, "issues": issues, "counts": counts, "checks": CHECKS}


def transform(results: list[dict], method: str) -> list[dict]:
    if method == "none":
        return results
    output = []
    for result in results:
        stages = []
        for stage in result["stages"]:
            scaler = MinMaxScaler() if method == "minmax" else StandardScaler()
            scaler.fit(stage["parts"]["train"]["x"])
            fields = ("data_min_", "data_max_", "scale_", "min_") if method == "minmax" else ("mean_", "var_", "scale_")
            parameters = {field: getattr(scaler, field).tolist() for field in fields}
            parts = {name: {**data, "x": scaler.transform(data["x"]).tolist()} for name, data in stage["parts"].items()}
            if any(not math.isfinite(value) for part in parts.values() for row in part["x"] for value in row):
                raise HTTPException(422, "Chuẩn hóa tạo giá trị không hữu hạn. Không có kết quả nào được lưu.")
            stages.append({**stage, "parts": parts, "scaler": {"fit_part": "train", "parameters": parameters}})
        output.append({**result, "stages": stages})
    return output


def execute(job: EdaJob, folder: Path, target_id: str, split_id: str, action: str, method: str = "none") -> dict:
    source_path = folder / "traffic-expanding-split" / job.id / target_id / f"{split_id}.json"
    alignment_path = folder / "traffic-alignment" / job.id / f"{target_id}.json"
    if not source_path.is_file() or not alignment_path.is_file():
        raise HTTPException(404, "Không tìm thấy bộ dữ liệu đã chia và đồng bộ.")
    split = json.loads(source_path.read_text(encoding="utf-8"))
    response = {"config": split["config"], "split_settings": split["settings"], "split_id": split_id}
    if action == "source":
        return response
    aligned = json.loads(alignment_path.read_text(encoding="utf-8"))
    session_days = {}
    for session in job.result["sessions"]:
        start = saved_traffic_recording_start(session)
        if start is not None:
            session_days[session["session_id"]] = start.date().isoformat()
    report = audit(split, aligned, session_days)
    response.update(audit=report, before=split["results"], method=method, saved=False)
    if action == "validate" or not report["valid"]:
        return response
    path = folder / "traffic-preprocessing" / job.id / target_id / split_id / f"{method}.json"
    if path.is_file():
        return {**json.loads(path.read_text(encoding="utf-8")), "before": split["results"]}
    response["after"] = transform(split["results"], method)
    if action == "save":
        response["saved"] = True
        flows._write_json(path, {
            **{key: value for key, value in response.items() if key != "before"},
            "features": [f"Lag {i + 1}" for i in range(split["config"]["input_steps"])],
            "ready_for_training": True, "target_id": target_id, "target_transformed": False,
        })
    return response
