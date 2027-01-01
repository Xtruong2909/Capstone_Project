"""Persist independently triggered Mayfly baseline, prediction, and scoring runs."""

import importlib.metadata
import logging
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from uuid import UUID, uuid4

import numpy as np
import pandas as pd
from fastapi import HTTPException

from app.schemas.mayfly_experiment import (
    ArimaSettings,
    EvaluationSettings,
    ForecastSettings,
    HistoricalSettings,
    Settings,
    Stage,
)
from app.services import mayfly_baselines as baseline
from app.services import mayfly_forest as forest
from app.services import mayfly_normalization as normalization
from app.services import mayfly_prediction as prediction

LOGGER = logging.getLogger(__name__)
LOCK = Lock()
ACTIVE: dict[Path, Event] = {}
SCHEMAS = {
    "ha": HistoricalSettings,
    "arima": ArimaSettings,
    "forecast": ForecastSettings,
    "evaluation": EvaluationSettings,
}


def root(base: Path) -> Path:
    return base / "evaluation_workflow"


def completed_evaluations(base: Path) -> list[dict]:
    items = []
    for path in root(base).glob("*/report.json"):
        report = forest.read(path)
        if report["stage"] != "evaluation" or report["status"] != "completed":
            continue
        context = report["context"]
        items.append({
            "id": report["id"],
            "anchor": report["configuration"]["anchor"],
            "detector": context["detector"],
            "completed_at": report["ended_at"] or report["created_at"],
            "saved": report["saved"],
            "samples": report["output"]["rows"],
            "models": list(report["output"]["models"]),
        })
    return sorted(items, key=lambda item: item["completed_at"], reverse=True)


def context_for(base: Path, anchor: UUID, verify_files: bool = True) -> dict:
    run = forest.get_experiment(forest.experiment_dir(base, anchor))
    if not run["confirmed"]:
        raise HTTPException(409, "Lưu mô hình và xác nhận kết quả Random Forest trước.")
    directory = forest.normalization_dir(base, UUID(run["normalization_id"]))
    report = normalization.report_for(directory)
    if normalization.digest(directory / "manifest.json") != run["data_version"]:
        raise ValueError("Phiên bản B7 không khớp với Random Forest.")
    summary = forest.read(normalization.SOURCE / "summary.json")
    target_config = forest.read(baseline.TARGETS / "target_config.json")
    split = summary["config"]
    detector = report["settings"]["detector"]
    if (
        split["target_minutes"] != target_config["output_minutes"]
        or split["target_manifest_sha256"]
        != normalization.digest(baseline.TARGETS / "summary.json")
        or detector not in target_config["input_detectors"]
    ):
        raise ValueError("Manifest Target không khớp với phiên bản chia tập.")
    if (
        verify_files
        and normalization.digest(baseline.VOLUME) != target_config["preprocessed_sha256"]
    ):
        raise ValueError("Nguồn Volume tiền xử lý không khớp manifest Target.")
    return {
        "anchor": str(anchor),
        "dataset": split["dataset"],
        "dataset_id": run["normalization_id"],
        "dataset_group_id": base.name,
        "detector": detector,
        "split": split,
        "horizon": split["target_minutes"],
        "stride": split["stride_seconds"],
        "normalization_id": run["normalization_id"],
        "data_version": run["data_version"],
        "target": target_config["target_window"],
        "target_sha256": normalization.digest(baseline.TARGETS / "target_data.parquet"),
        "volume_sha256": target_config["preprocessed_sha256"],
        "resolved": [row for row in summary["results"] if row["target_detector"] == detector],
    }


def directory(base: Path, run_id: UUID) -> Path:
    folder = root(base) / str(run_id)
    if not (folder / "report.json").is_file():
        raise HTTPException(404, "Không tìm thấy lượt thực hiện.")
    return folder


def status(folder: Path) -> dict:
    with LOCK:
        record = forest.read(folder / "report.json")
        if record["status"] in ("queued", "running"):
            event = ACTIVE.get(folder)
            if event is None:
                record["status"] = "interrupted"
            elif event.is_set():
                record["status"] = "stopping"
        return record


def same_data(a: dict, b: dict) -> bool:
    keys = ("data_version", "detector", "target", "target_sha256", "volume_sha256")
    return all(a[key] == b[key] for key in keys)


def previous(base: Path, run_id: UUID, stage: Stage, context: dict) -> tuple[Path, dict]:
    folder = directory(base, run_id)
    record = status(folder)
    if (
        record["stage"] != stage
        or not record["confirmed"]
        or record["status"] != "completed"
        or not same_data(context, record["context"])
    ):
        raise HTTPException(409, f"Kết quả {stage} phải được xác nhận và cùng phiên bản dữ liệu.")
    return folder, record


def history(base: Path, anchor: UUID) -> list[dict]:
    context = context_for(base, anchor, verify_files=False)
    records = (status(path.parent) for path in root(base).glob("*/report.json"))
    return sorted(
        (r for r in records if same_data(r["context"], context)),
        key=lambda r: r["created_at"],
        reverse=True,
    )


def dependencies(base: Path, config: Settings, context: dict) -> dict:
    if isinstance(config, ArimaSettings):
        previous(base, config.ha_id, "ha", context)
    if isinstance(config, ForecastSettings):
        ha = previous(base, config.ha_id, "ha", context)
        arima = previous(base, config.arima_id, "arima", context)
        return {"ha": ha, "arima": arima}
    if isinstance(config, EvaluationSettings):
        return {"prediction": previous(base, config.forecast_id, "forecast", context)}
    return {}


def check_interval(start: object, end: object, context: dict, side: str) -> None:
    lower, upper = baseline.calendar_range(context, side)
    if not lower <= baseline.local_time(start) < baseline.local_time(end) <= upper:
        raise ValueError(f"Khoảng thời gian phải nằm hoàn toàn trong {side.upper()}.")


def validate(
    base: Path,
    stage: Stage,
    payload: dict,
    detailed: bool = False,
) -> tuple[Settings, dict, dict, dict]:
    config = SCHEMAS[stage].model_validate(payload)
    context = context_for(base, config.anchor)
    resources = dependencies(base, config, context)
    checks = {}
    if isinstance(config, HistoricalSettings):
        check_interval(config.start, config.end, context, "train")
        if baseline.local_time(config.end) - baseline.local_time(config.start) < pd.Timedelta(
            minutes=context["horizon"]
        ):
            raise ValueError("Khoảng lịch sử ngắn hơn Forecast Horizon.")
    if isinstance(config, ArimaSettings):
        start, end = baseline.calendar_range(context, "train")
        if config.history_hours > (end - start).total_seconds() / 3600:
            raise ValueError("Input History vượt khoảng Train.")
        if (
            end - baseline.arima_history_start(config, context)
        ).total_seconds() / config.resolution <= config.p + config.d + config.q + 2:
            raise ValueError("Input History quá ngắn cho bậc ARIMA đã chọn.")
    if isinstance(config, ForecastSettings):
        check_interval(config.start, config.end, context, "test")
        prediction.forest_partitions(base, config, context)
        if detailed:
            actual, eligible, counts, _ = prediction.forecast_plan(
                base, config, context, **resources
            )
            checks = {
                "initial": len(actual),
                "eligible": int(eligible.all(axis=1).sum()),
                "counts": counts,
            }
    return config, context, resources, checks


def save_config(base: Path, stage: Stage, config: Settings) -> dict:
    folder = root(base) / "configs" / str(config.anchor)
    folder.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump(mode="json")
    forest.write(folder / f"{stage}.json", payload)
    return payload


def read_config(base: Path, stage: Stage, anchor: UUID) -> dict | None:
    path = root(base) / "configs" / str(anchor) / f"{stage}.json"
    return forest.read(path) if path.is_file() else None


def prepare(base: Path, stage: Stage, payload: dict) -> tuple:
    config, context, resources, _ = validate(base, stage, payload)
    run_id = str(uuid4())
    folder = root(base) / run_id
    event = Event()
    record = {
        "id": run_id,
        "stage": stage,
        "context": context,
        "configuration": config.model_dump(mode="json"),
        "status": "queued",
        "saved": False,
        "confirmed": False,
        "progress": None,
        "created_at": forest.now(),
        "started_at": None,
        "ended_at": None,
        "seconds": None,
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("statsmodels", "numpy", "pandas", "scikit-learn")
        },
    }
    with LOCK:
        if any(item.parent == folder.parent for item in ACTIVE):
            raise HTTPException(409, "Đang chạy một bước Mayfly cho nhóm này.")
        folder.mkdir(parents=True)
        forest.write(folder / "report.json", record)
        ACTIVE[folder] = event
    return base, folder, record, config, resources, event


def execute(
    base: Path, folder: Path, record: dict, config: Settings, resources: dict, event: Event
) -> None:
    def check() -> None:
        if event.is_set():
            raise InterruptedError("Đã yêu cầu dừng.")

    def progress(label: str, count: int) -> None:
        record["progress"] = {"label": label, "count": count}
        forest.write(folder / "report.json", record)

    def process() -> dict:
        if isinstance(config, HistoricalSettings):
            return baseline.historical(config, record["context"], folder, check)
        if isinstance(config, ArimaSettings):
            return baseline.fit_arima(config, record["context"], folder, check, progress)
        if isinstance(config, ForecastSettings):
            return prediction.predict(
                base, config, record["context"], folder, **resources, check=check, progress=progress
            )
        return prediction.evaluate(folder, resources["prediction"], config.metrics, check)

    started = perf_counter()
    record.update(status="running", started_at=forest.now())
    try:
        progress("Đọc dữ liệu và kiểm tra phiên bản", 0)
        check()
        record["output"] = process()
        check()
        record["status"] = "completed"
    except InterruptedError:
        record["status"] = "stopped"
    except Exception as exc:
        LOGGER.exception("Mayfly stage failed")
        record.update(status="failed", error=str(exc))
    finally:
        with LOCK:
            record.update(seconds=perf_counter() - started, ended_at=forest.now())
            try:
                forest.write(folder / "report.json", record)
            finally:
                ACTIVE.pop(folder, None)


def update(folder: Path, action: str) -> dict:
    with LOCK:
        record = forest.read(folder / "report.json")
        if action == "stop":
            if event := ACTIVE.get(folder):
                event.set()
                record["status"] = "stopping"
            return record
        if record["status"] != "completed":
            raise HTTPException(409, "Kết quả chưa hoàn thành.")
        if action == "save":
            record["saved"] = True
        else:
            if not record["saved"]:
                raise HTTPException(409, "Lưu kết quả trước khi xác nhận.")
            if record["stage"] == "arima" and not record["output"]["converged"]:
                raise HTTPException(409, "ARIMA chưa hội tụ; chỉnh cấu hình và chạy lại.")
            record["confirmed"] = True
        forest.write(folder / "report.json", record)
        return record


def result_frame(base: Path, folder: Path) -> pd.DataFrame:
    record = status(folder)
    if record["status"] != "completed":
        raise HTTPException(409, "Chưa có kết quả.")
    if record["stage"] == "ha":
        return pd.read_parquet(folder / "slots.parquet")
    if record["stage"] == "evaluation":
        folder = directory(base, UUID(record["output"]["prediction_id"]))
    if record["stage"] not in ("forecast", "evaluation"):
        raise HTTPException(422, "Bước này không có bảng dự báo.")
    return pd.read_parquet(folder / "predictions.parquet").reset_index()


def preview(
    base: Path,
    folder: Path,
    offset: int,
    limit: int,
    start: str | None,
    end: str | None,
    models: list[str],
    chart_model: str | None,
) -> dict:
    frame = result_frame(base, folder)
    if "Timestamp" in frame:
        if start:
            frame = frame.loc[frame.Timestamp >= baseline.local_time(start)]
        if end:
            frame = frame.loc[frame.Timestamp < baseline.local_time(end)]
        if models:
            frame = frame.loc[
                :,
                [
                    "Timestamp",
                    "Actual",
                    *(name for name in frame.columns if name in models and name != "Actual"),
                ],
            ]
    indexes = np.linspace(0, len(frame) - 1, min(len(frame), 500)).astype(int)
    chart = frame.iloc[indexes].copy()
    histogram = []
    if chart_model in frame and "Actual" in frame:
        errors = frame[chart_model] - frame.Actual
        chart["Error"] = chart[chart_model] - chart.Actual
        if len(errors):
            counts, edges = np.histogram(errors, bins=20)
            histogram = [
                {"lower": float(edges[i]), "upper": float(edges[i + 1]), "count": int(count)}
                for i, count in enumerate(counts)
            ]
    if "Timestamp" in frame:
        frame = frame.assign(Timestamp=frame.Timestamp.map(lambda t: t.isoformat()))
        chart = chart.assign(Timestamp=chart.Timestamp.map(lambda t: t.isoformat()))
    return {
        "rows": frame.iloc[offset : offset + limit].to_dict("records"),
        "total": len(frame),
        "columns": frame.columns.tolist(),
        "chart": chart.to_dict("records"),
        "histogram": histogram,
    }
