"""Compare saved models on the intersection of compatible Test forecast origins."""

import importlib.metadata
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from uuid import UUID

import joblib
import numpy as np
import pandas as pd

from app.schemas.mayfly_experiment import ForecastSettings
from app.services import mayfly_baselines as baseline
from app.services import mayfly_forest as forest


def forest_partitions(base: Path, cfg: ForecastSettings, context: dict) -> dict:
    output = {}
    for key, identifier in cfg.forests.items():
        directory = forest.experiment_dir(base, identifier)
        report = forest.get_experiment(directory)
        model = report["models"].get(key)
        if (
            not report["confirmed"]
            or not model
            or not model["saved"]
            or model["status"] != "completed"
        ):
            raise ValueError(f"{key}: chỉ dùng Random Forest đã lưu và xác nhận.")
        if (
            report["data_version"] != context["data_version"]
            or report["normalization_id"] != context["normalization_id"]
        ):
            raise ValueError(f"{key}: phiên bản dữ liệu chuẩn hóa không khớp thí nghiệm.")
        output[key] = (directory, report, model)
    return output


def forecast_plan(
    base: Path,
    cfg: ForecastSettings,
    context: dict,
    ha: tuple[Path, dict],
    arima: tuple[Path, dict],
) -> tuple[pd.Series, pd.DataFrame, dict, dict]:
    targets = baseline.target_series(context["detector"])
    interval = pd.Timedelta(minutes=context["horizon"])
    start, end = baseline.local_time(cfg.start), baseline.local_time(cfg.end)
    actual = targets.loc[(targets.index >= start) & (targets.index + interval <= end)]
    eligible = pd.DataFrame(index=actual.index)
    counts = {}
    if cfg.include_ha:
        eligible["HA"] = np.isfinite(baseline.historical_predict(*ha, actual.index))
    if cfg.include_arima:
        resolution = arima[1]["configuration"]["resolution"]
        origin = baseline.local_time(arima[1]["output"]["start"])
        eligible["ARIMA"] = (actual.index - origin).total_seconds() % resolution == 0
    partitions = forest_partitions(base, cfg, context)
    source = forest.normalization_dir(base, UUID(context["normalization_id"]))
    for key, (_, _, model) in partitions.items():
        train = pd.read_parquet(source / key / "y_train.parquet").target_volume
        test = pd.read_parquet(source / key / "y_test.parquet").target_volume
        train_start, train_end = baseline.calendar_range(context, "train")
        test_start, test_end = baseline.calendar_range(context, "test")
        if (
            not train.index.is_unique
            or not test.index.is_unique
            or not train.index.is_monotonic_increasing
            or not test.index.is_monotonic_increasing
            or len(train.index.intersection(test.index))
            or train.index.min() < train_start
            or train.index.max() + interval > train_end
            or test.index.min() < test_start
            or test.index.max() + interval > test_end
            or not np.array_equal(test.values, targets.reindex(test.index).values)
        ):
            raise ValueError(f"{key}: phát hiện Target sai, trùng hoặc vượt ranh giới Train/Test.")
        counts[model["name"]] = {
            "test_samples": len(test),
            "outside_requested_period": int((~test.index.isin(actual.index)).sum()),
        }
        eligible[model["name"]] = actual.index.isin(test.index)
    for model in eligible:
        counts.setdefault(model, {"test_samples": len(actual)})
        counts[model]["eligible"] = int(eligible[model].sum())
        counts[model]["excluded"] = int((~eligible[model]).sum())
        counts[model]["reason"] = {
            "HA": "Thiếu khung giờ lịch sử",
            "ARIMA": "Không thuộc lưới thời gian ARIMA",
        }.get(model, "Không có đủ đặc trưng ở độ phân giải này")
    return actual, eligible, counts, partitions


def predict(
    base: Path,
    cfg: ForecastSettings,
    context: dict,
    folder: Path,
    ha: tuple[Path, dict],
    arima: tuple[Path, dict],
    check: Callable[[], None],
    progress: Callable[[str, int], None],
) -> dict:
    actual, eligibility, counts, partitions = forecast_plan(base, cfg, context, ha, arima)
    origins = eligibility.index[eligibility.all(axis=1)]
    if not len(origins):
        raise ValueError("Không có mốc dự báo tương thích chung.")
    source = forest.normalization_dir(base, UUID(context["normalization_id"]))
    table = actual.reindex(origins).rename("Actual").to_frame()
    models = {}
    for index, name in enumerate(eligibility.columns):
        check()
        progress(f"Dự báo {name}", index)
        started = perf_counter()
        if name == "HA":
            predictions = baseline.historical_predict(*ha, origins)
            metadata = {
                "id": ha[1]["id"],
                "configuration": ha[1]["configuration"],
                "train_seconds": ha[1]["seconds"],
                "versions": ha[1]["versions"],
            }
        elif name == "ARIMA":
            if not arima[1]["output"]["converged"]:
                raise ValueError("ARIMA chưa hội tụ.")
            if arima[1]["versions"]["statsmodels"] != importlib.metadata.version("statsmodels"):
                raise ValueError("Phiên bản statsmodels không khớp lượt fit ARIMA đã lưu.")
            predictions = baseline.arima_predict(*arima, context, origins, check)
            metadata = {
                "id": arima[1]["id"],
                "configuration": arima[1]["configuration"],
                "train_seconds": arima[1]["seconds"],
                "versions": arima[1]["versions"],
            }
        else:
            key = next(key for key, value in forest.MODEL_NAMES.items() if value == name)
            directory, report, model = partitions[key]
            for filename, checksum in model.get("train_sha256", {}).items():
                if forest.mayfly_normalization.digest(source / key / filename) != checksum:
                    raise ValueError(f"{name}: dữ liệu Train khác phiên bản đã fit.")
            if report["versions"]["scikit-learn"] != forest.sklearn.__version__:
                raise ValueError(
                    f"{name}: phiên bản scikit-learn không khớp mô hình đã huấn luyện."
                )
            data = pd.read_parquet(source / key / "X_test.parquet")
            target = pd.read_parquet(source / key / "y_test.parquet")
            expected_columns = context["split"]["feature_columns"]
            if (
                len(data) != len(target)
                or list(data.columns) != expected_columns
                or not np.isfinite(data.values).all()
            ):
                raise ValueError(f"{name}: X_test không tương thích với B7.")
            locs = target.index.get_indexer(origins)
            fitted = joblib.load(directory / f"{key}.joblib")
            predictions = np.concatenate(
                [
                    predict_batch(fitted, data.iloc[locs[offset : offset + 1024]], check)
                    for offset in range(0, len(locs), 1024)
                ]
            )
            seconds = next(
                item["resolution_seconds"]
                for item in context["resolved"]
                if item["configuration"] == key
            )
            steps = next(
                item["input_steps"] for item in context["resolved"] if item["configuration"] == key
            )
            metadata = {
                "id": report["id"],
                "resolution": model["resolution"],
                "configuration": model["params"],
                "parameter_types": model.get("param_types"),
                "versions": report["versions"],
                "train_seconds": model["seconds"],
                "features": model["train"][1],
                "steps": steps,
                "history_minutes": steps * seconds / 60,
                "test_samples": len(target),
                "test_set_id": forest.mayfly_normalization.digest(source / key / "y_test.parquet"),
            }
        table[name] = predictions
        invalid = ~np.isfinite(predictions)
        models[name] = {
            **metadata,
            "predict_seconds": perf_counter() - started,
            "invalid": int(invalid.sum()),
        }
    check()
    table = table.replace([np.inf, -np.inf], np.nan).dropna()
    if table.empty:
        raise ValueError("Không có dự báo hữu hạn chung.")
    table.index.name = "Timestamp"
    table.to_parquet(folder / "predictions.parquet")
    return {
        "initial": len(actual),
        "eligible": len(origins),
        "rows": len(table),
        "start": table.index[0].isoformat(),
        "end": table.index[-1].isoformat(),
        "counts": counts,
        "models": models,
        "artifact": "predictions.parquet",
    }


def predict_batch(model: object, values: pd.DataFrame, check: Callable[[], None]) -> np.ndarray:
    check()
    return model.predict(values)


def evaluate(
    folder: Path,
    prediction: tuple[Path, dict],
    metrics: list[str],
    check: Callable[[], None],
) -> dict:
    source, report = prediction
    frame = pd.read_parquet(source / "predictions.parquet")
    actual = frame.Actual.to_numpy()
    nonzero = actual != 0
    total = np.abs(actual).sum()
    variation = np.square(actual - actual.mean()).sum()
    results = {}
    for model, timing in report["output"]["models"].items():
        check()
        error = frame[model].to_numpy() - actual
        absolute = np.abs(error)
        mse = np.square(error).mean()
        values = {
            "mae": float(absolute.mean()),
            "mse": float(mse),
            "rmse": float(np.sqrt(mse)),
            "mape": float(100 * np.mean(absolute[nonzero] / np.abs(actual[nonzero])))
            if nonzero.any()
            else None,
            "wape": float(100 * absolute.sum() / total) if total else None,
            "r2": float(1 - np.square(error).sum() / variation) if variation else None,
            "train_seconds": timing["train_seconds"],
            "predict_seconds": timing["predict_seconds"],
        }
        results[model] = {metric: values[metric] for metric in metrics}
    (folder / "metrics.csv").write_text(
        pd.DataFrame(results).T.rename_axis("Model").to_csv(), encoding="utf-8"
    )
    return {
        "rows": len(frame),
        "zero_actual": int((~nonzero).sum()),
        "metrics": list(dict.fromkeys(metrics)),
        "scores": results,
        "models": report["output"]["models"],
        "prediction_id": report["id"],
        "artifact": "metrics.csv",
    }
