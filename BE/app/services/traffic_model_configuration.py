"""Validate and save pNEUMA experiment plans without fitting or predicting."""

import json
import math
from bisect import bisect_left
from hashlib import sha256
from itertools import product
from pathlib import Path
from random import Random

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.schemas.eda_features import TrafficModelConfigurationRequest
from app.services import eda_features_service as flows
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_fixed_input_steps import _crossing_confirmations, _seconds
from app.services.traffic_sample_alignment import _covered, observed_coverage


def field(default: list, description: str, rule: str) -> dict:
    return {"values": default, "description": description, "rule": rule}


COMMON = {
    "n_estimators": field([100, 200, 300], "Số cây hoặc vòng boosting.", "positive_int"),
    "random_state": field([42], "Seed của bộ ước lượng.", "seed"),
    "n_jobs": field([-1], "Số luồng; -1 dùng toàn bộ luồng khả dụng.", "threads"),
}
BOOSTING = {
    **COMMON,
    "learning_rate": field([0.01, 0.05, 0.1], "Mức đóng góp của mỗi cây mới.", "fraction"),
    "subsample": field([0.8, 1.0], "Tỷ lệ mẫu cho mỗi vòng.", "fraction"),
    "colsample_bytree": field([0.8, 1.0], "Tỷ lệ đặc trưng cho mỗi cây.", "fraction"),
    "reg_alpha": field([0, 0.1], "Hệ số chính quy hóa L1.", "nonnegative"),
}
PARAMETERS = {
    "rf": {
        **COMMON,
        "max_depth": field([5, 10, 20, None], "Giới hạn độ sâu; None không giới hạn.", "rf_depth"),
        "min_samples_split": field([2, 5, 10], "Số mẫu tối thiểu để chia nút.", "split_samples"),
        "min_samples_leaf": field([1, 2, 4], "Số mẫu tối thiểu ở lá.", "leaf_samples"),
        "max_features": field([0.5, 1.0], "Số hoặc tỷ lệ đặc trưng xét khi chia nút.", "features"),
        "bootstrap": field([True], "Lấy mẫu có hoàn lại.", "boolean"),
        "criterion": field(["squared_error"], "Tiêu chí chia nút hồi quy.", "squared_error|absolute_error|friedman_mse|poisson"),
    },
    "xgb": {
        **BOOSTING,
        "max_depth": field([3, 5, 7], "Giới hạn độ sâu; 0 không giới hạn với thuật toán hỗ trợ.", "nonnegative_int"),
        "min_child_weight": field([1, 3, 5], "Tổng trọng số bậc hai tối thiểu của nút con.", "nonnegative"),
        "reg_lambda": field([1, 10], "Hệ số chính quy hóa L2.", "nonnegative"),
        "objective": field(["reg:squarederror"], "Hàm mất mát hồi quy.", "reg:squarederror|reg:absoluteerror|reg:pseudohubererror"),
    },
    "lgbm": {
        **BOOSTING,
        "num_leaves": field([7, 15, 31], "Số lá tối đa của một cây.", "leaves"),
        "max_depth": field([3, 5, 7], "Giới hạn độ sâu; -1 không giới hạn.", "lgbm_depth"),
        "min_child_samples": field([10, 20, 30], "Số mẫu tối thiểu trong lá.", "nonnegative_int"),
        "subsample_freq": field([1], "Tần suất lấy mẫu; 0 tắt lấy mẫu.", "nonnegative_int"),
        "reg_lambda": field([0, 1], "Hệ số chính quy hóa L2.", "nonnegative"),
        "objective": field(["regression"], "Hàm mất mát hồi quy.", "regression|regression_l1|huber|fair|poisson"),
        "boosting_type": field(["gbdt"], "Cách kết hợp cây boosting.", "gbdt|dart|rf"),
    },
}
BASELINES = {
    "ha": {"fit_part": "train", "key": ["site", "direction", "target_start_clock", "target_end_clock"],
           "weekday": False, "fallback": "mean_train_same_site_direction", "record_fallback_count": True},
    "per": {"window_seconds": 60, "interval": "[origin-60,origin)", "source": "counting_archive",
            "same_session": True, "missing_is_zero": False},
}
MODEL_ORDER = ("ha", "per", "rf", "xgb", "lgbm")


def _valid(rule: str, value: object, features: int) -> bool:
    if "|" in rule:
        return isinstance(value, str) and value in rule.split("|")
    integer = type(value) is int
    numeric = (integer and abs(value) <= 2_147_483_647) or (type(value) is float and math.isfinite(value))
    fraction = numeric and 0 < value <= 1
    if rule == "boolean":
        return type(value) is bool
    if rule == "features":
        return value is None or value in ("sqrt", "log2") or (
            1 <= value <= features if integer else fraction
        )
    if rule == "rf_depth":
        return value is None or integer and value >= 1
    if rule == "split_samples":
        return value >= 2 if integer else fraction
    if rule == "leaf_samples":
        return value >= 1 if integer else fraction and value <= 0.5
    if rule == "fraction":
        return fraction
    if rule == "nonnegative":
        return numeric and value >= 0
    if not integer:
        return False
    return {
        "positive_int": 1 <= value <= 2_147_483_647,
        "nonnegative_int": 0 <= value <= 2_147_483_647,
        "seed": 0 <= value <= 2_147_483_647,
        "threads": -1 <= value <= 2_147_483_647 and value != 0,
        "leaves": 2 <= value <= 131_072,
        "lgbm_depth": value == -1 or 1 <= value <= 2_147_483_647,
    }[rule]


def normalize_value(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text.lower() in {"none", "null"}:
        return None
    if text.lower() in {"true", "false"}:
        return text.lower() == "true"
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def search_plan(model: str, values: dict, features: int, request: TrafficModelConfigurationRequest) -> tuple[list, list, int]:
    definitions = PARAMETERS[model]
    if set(values) != set(definitions):
        raise HTTPException(422, f"{model.upper()}: thiếu hoặc thừa siêu tham số.")
    values = {name: [normalize_value(value) for value in choices] for name, choices in values.items()}
    for name, definition in definitions.items():
        choices = values[name]
        if not choices or any(not _valid(definition["rule"], value, features) for value in choices):
            raise HTTPException(422, f"{model.upper()} · {name}: giá trị không hợp lệ.")
        distinct = {(type(value).__name__ if definition["rule"] in ("features", "split_samples", "leaf_samples")
                     else "", value) for value in choices}
        if len(distinct) != len(choices):
            raise HTTPException(422, f"{model.upper()} · {name}: có giá trị thử nghiệm trùng lặp.")
    size = math.prod(len(choices) for choices in values.values())
    if size > 100_000:
        raise HTTPException(422, f"{model.upper()}: lưới vượt giới hạn lưu 100.000 tổ hợp; hãy thu hẹp danh sách.")
    combinations = []
    for row in product(*(values[name] for name in definitions)):
        candidate = dict(zip(definitions, row, strict=True))
        if model == "lgbm":
            depth = candidate["max_depth"]
            if 0 < depth < (candidate["num_leaves"] - 1).bit_length():
                continue
            bagging = candidate["subsample_freq"] > 0 and candidate["subsample"] < 1
            if candidate["boosting_type"] == "rf" and not (bagging or candidate["colsample_bytree"] < 1):
                continue
            if request.early_stopping and candidate["boosting_type"] == "dart":
                continue
        combinations.append(candidate)
    budget = min(request.trials, len(combinations))
    selected = Random(request.seed).sample(combinations, budget) if request.search_method == "random" else combinations
    return combinations, selected, size - len(combinations)


def _baseline_checks(job: EdaJob, folder: Path, models: list[str], data: dict) -> list[str]:
    errors = []
    results = [row for row in data["after"] if row["resolution"] == 30]
    if "ha" in models:
        dated_sessions = {s["session_id"] for s in job.result["sessions"] if saved_traffic_recording_start(s)}
        if any(not stage["parts"]["train"]["y"] or any(row["session_id"] not in dated_sessions
               for row in stage["parts"]["train"]["metadata"]) for result in results for stage in result["stages"]):
            errors.append("HA: thiếu Target Train hoặc mốc giờ phiên để xác định cửa sổ lịch sử.")
    if "per" in models:
        keys = {(row["session_id"], _seconds(row["origin"])) for result in results for stage in result["stages"]
                for name, part in stage["parts"].items() if name != "train" for row in part["metadata"]}
        coverage = observed_coverage(job, folder)
        events = _crossing_confirmations(job, folder)
        times = {sid: [t for t, _ in rows] for sid, rows in events.items()}
        missing = 0
        for sid, origin in keys:
            stamps = times.get(sid, [])
            unconfirmed = events.get(sid, [])[bisect_left(stamps, origin - 60):bisect_left(stamps, origin)]
            if not _covered(coverage.get(sid, set()), origin - 60, origin) or any(t >= origin for _, t in unconfirmed):
                missing += 1
        if missing:
            errors.append(f"Persistence: {missing} mốc Validation/Test thiếu quan sát hợp lệ trong phút trước dự báo.")
    return errors


def execute(
    job: EdaJob, folder: Path, target_id: str, split_id: str, method: str, action: str,
    request: TrafficModelConfigurationRequest | None = None,
) -> dict:
    path = folder / "traffic-preprocessing" / job.id / target_id / split_id / f"{method}.json"
    if not path.is_file():
        raise HTTPException(404, "Hãy lưu kết quả tiền xử lý trước khi cấu hình mô hình.")
    data = json.loads(path.read_text(encoding="utf-8"))
    config = data["config"]
    expected = {(entry["resolution"], h) for entry in config["inputs"] for h in config["horizons"]}
    actual = {(entry["resolution"], entry["horizon"]) for entry in data["after"]}
    names = [[stage["name"] for stage in entry["stages"]] for entry in data["after"]]
    if (not data.get("ready_for_training") or not expected or actual != expected or len(actual) != len(names)
            or data["split_settings"].get("method") != "expanding_window" or len(names[0]) < 2
            or names[0][-1] != "Final" or any(row != names[0] for row in names)
            or any(not part["count"] for entry in data["after"] for stage in entry["stages"] for part in stage["parts"].values())):
        raise HTTPException(409, "Thiếu dữ liệu sẵn sàng huấn luyện hoặc các Fold không khớp Expanding Window.")
    folds = names[0][:-1]
    source = {"config": config, "preprocessing": method, "folds": folds, "parameters": PARAMETERS}
    if request is None:
        return source
    if len(set(request.models)) != len(request.models):
        raise HTTPException(422, "Danh sách mô hình có lựa chọn trùng.")
    models = [model for model in MODEL_ORDER if model in request.models]
    errors = _baseline_checks(job, folder, models, data)
    plan, rows = {}, []
    for model in models:
        if model not in PARAMETERS:
            rows.append({"model": model, "resolutions": None, "horizons": len(config["horizons"]),
                         "experiments": len(config["horizons"]), "fits": 0})
            continue
        valid, selected, excluded = search_plan(model, request.parameters.get(model, {}), config["input_steps"], request)
        if not selected:
            errors.append(f"{model.upper()}: không còn tổ hợp siêu tham số hợp lệ.")
        plan[model] = {"valid": valid, "selected": selected}
        rows.append({"model": model, "resolutions": len(config["inputs"]), "horizons": len(config["horizons"]),
                     "experiments": len(expected), "valid": len(valid), "trials": len(selected), "excluded": excluded,
                     "fits": len(expected) * len(selected) * len(folds)})
    result = {
        "rows": rows, "errors": errors, "saved": False,
        "total_experiments": sum(row["experiments"] for row in rows),
        "total_fits": sum(row["fits"] for row in rows),
        "final_models": sum(row["experiments"] for row in rows if row["model"] in PARAMETERS),
    }
    if action == "save" and not errors:
        settings = {
            "method": request.search_method, "trials": request.trials, "metric": "rmse",
            "validation": "expanding_window", "folds": folds, "seed": request.seed,
            "early_stopping": request.early_stopping, "test_for_selection": False,
        }
        saved = {
            "config": config, "target_id": target_id, "split_id": split_id, "preprocessing": method, "models": models,
            "baselines": {name: BASELINES[name] for name in models if name in BASELINES}, "search": settings,
            "space": {model: request.parameters[model] for model in plan}, "combinations": plan,
        }
        identifier = sha256(json.dumps(saved, sort_keys=True).encode()).hexdigest()
        destination = folder / "traffic-model-configuration" / job.id / target_id / split_id / method / f"{identifier}.json"
        if not destination.is_file():
            flows._write_json(destination, {**saved, "summary": result})
        result.update(saved=True, id=identifier)
    return result
