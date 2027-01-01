"""User-controlled Random Forest training on a saved Mayfly normalization run."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from uuid import UUID, uuid4

import joblib
import numpy as np
import pandas as pd
import sklearn
from fastapi import HTTPException
from sklearn.ensemble import RandomForestRegressor

from app.schemas.mayfly_forest import ForestConfig
from app.services import mayfly_normalization

LOGGER = logging.getLogger(__name__)
LOCK = Lock()
ACTIVE: dict[Path, Event] = {}
INPUT_STEPS = 20
RESOLUTION_MINUTES = {"A1": 0.5, "A2": 5, "A3": 15}
MODEL_NAMES = {"A1": "RF_30s", "A2": "RF_5min", "A3": "RF_15min"}
BATCH_SIZE = 4


def now() -> str:
    return datetime.now(UTC).isoformat()


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    temporary = path.with_name(f".{uuid4()}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def normalization_dir(base: Path, run_id: UUID) -> Path:
    folder = base / "saved" / str(run_id)
    if not (folder / "manifest.json").is_file():
        raise HTTPException(404, "Chỉ dùng kết quả chuẩn hóa đã lưu.")
    return folder


def datasets(base: Path) -> list[dict]:
    output = []
    for path in sorted(
        (base / "saved").glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        manifest = read(path)
        output.append(
            {
                "id": path.parent.name,
                "detector": manifest["settings"]["detector"],
                "settings": manifest["settings"],
                "models": [
                    {
                        "id": row["configuration"],
                        "model": MODEL_NAMES[row["configuration"]],
                        "resolution": row["resolution"],
                        "train": row["partitions"]["train"]["after"][0],
                        "test": row["partitions"]["test"]["after"][0],
                        "features": row["partitions"]["train"]["after"][1],
                        "steps": INPUT_STEPS,
                        "history_minutes": INPUT_STEPS * RESOLUTION_MINUTES[row["configuration"]],
                        "horizon_minutes": 5,
                    }
                    for row in manifest["results"]
                ],
            }
        )
    return output


def validate(base: Path, config: ForestConfig) -> tuple[Path, dict, dict]:
    source = normalization_dir(base, config.normalization_id)
    manifest = mayfly_normalization.report_for(source)
    results = {row["configuration"]: row for row in manifest["results"]}
    for key, parameters in config.models.items():
        row = results.get(key)
        if not row:
            raise HTTPException(422, f"Không tìm thấy dữ liệu huấn luyện {key}.")
        samples, features = row["partitions"]["train"]["after"]
        if type(parameters.max_features) is int and parameters.max_features > features:
            raise HTTPException(422, f"{key}: max_features vượt quá {features} đặc trưng.")
        if type(parameters.max_samples) is int and parameters.max_samples > samples:
            raise HTTPException(422, f"{key}: max_samples vượt quá {samples} mẫu Train.")
        if not all(
            (source / key / file).is_file() for file in ("X_train.parquet", "y_train.parquet")
        ):
            raise HTTPException(409, f"{key}: Thiếu dữ liệu Train đã chuẩn hóa.")
    return source, manifest, results


def save_config(base: Path, config: ForestConfig) -> dict:
    validate(base, config)
    folder = base / "forest_configs"
    folder.mkdir(parents=True, exist_ok=True)
    snapshot = config.model_dump(mode="json")
    write(folder / f"{config.normalization_id}.json", snapshot)
    return snapshot


def load_config(base: Path, normalization_id: UUID) -> dict | None:
    path = base / "forest_configs" / f"{normalization_id}.json"
    return read(path) if path.is_file() else None


def prepare(base: Path, config: ForestConfig) -> tuple[Path, Path, dict, Event]:
    source, manifest, results = validate(base, config)
    experiment_id = str(uuid4())
    folder = base / "forest_experiments" / experiment_id
    event = Event()
    report = {
        "id": experiment_id,
        "name": config.name,
        "normalization_id": str(config.normalization_id),
        "normalization_settings": manifest["settings"],
        "data_version": mayfly_normalization.digest(source / "manifest.json"),
        "split_sha256": manifest["split_sha256"],
        "created_at": now(),
        "started_at": None,
        "ended_at": None,
        "seconds": None,
        "status": "queued",
        "confirmed": False,
        "versions": {
            "scikit-learn": sklearn.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "joblib": joblib.__version__,
        },
        "models": {
            key: {
                "name": MODEL_NAMES[key],
                "resolution": results[key]["resolution"],
                "params": params.model_dump(),
                "status": "queued",
                "trees": 0,
                "param_types": {
                    name: type(value).__name__ for name, value in params.model_dump().items()
                },
                "train": results[key]["partitions"]["train"]["after"],
                "started_at": None,
                "ended_at": None,
                "seconds": None,
                "bytes": None,
                "path": None,
                "saved": False,
                "error": None,
            }
            for key, params in config.models.items()
        },
    }
    with LOCK:
        if ACTIVE:
            raise HTTPException(
                409, "Đang có thí nghiệm Random Forest. Hãy đợi hoặc dừng lượt hiện tại."
            )
        folder.mkdir(parents=True)
        write(folder / "report.json", report)
        ACTIVE[folder] = event
    return folder, source, report, event


def stop_checkpoint(event: Event) -> None:
    if event.is_set():
        raise InterruptedError("Người dùng đã dừng huấn luyện.")


def fit_model(folder: Path, source: Path, key: str, report: dict, event: Event) -> None:
    item = report["models"][key]
    x_path = source / key / "X_train.parquet"
    y_path = source / key / "y_train.parquet"
    item["train_sha256"] = {
        path.name: mayfly_normalization.digest(path) for path in (x_path, y_path)
    }
    x = pd.read_parquet(x_path)
    target = pd.read_parquet(y_path)
    y = target["target_volume"].to_numpy()
    if (
        list(x.shape) != item["train"]
        or len(x) != len(y)
        or not np.isfinite(x.values).all()
        or not np.isfinite(y).all()
    ):
        raise ValueError(
            "Dữ liệu Train không khớp kích thước đã lưu hoặc chứa giá trị không hữu hạn."
        )
    params = item["params"]
    total = params["n_estimators"]
    forest = RandomForestRegressor(**params, warm_start=True)
    for first in range(0, total, BATCH_SIZE):
        stop_checkpoint(event)
        forest.set_params(n_estimators=min(first + BATCH_SIZE, total))
        forest.fit(x, y)
        item["trees"] = len(forest.estimators_)
        write(folder / "report.json", report)
    stop_checkpoint(event)
    forest.set_params(warm_start=False)
    item["effective_params"] = forest.get_params(deep=False)
    temporary = folder / f"{key}.tmp"
    joblib.dump(forest, temporary, compress=3)
    if event.is_set():
        temporary.unlink(missing_ok=True)
        stop_checkpoint(event)
    model = folder / f"{key}.joblib"
    temporary.replace(model)
    item["bytes"] = model.stat().st_size
    item["path"] = f"forest_experiments/{report['id']}/{model.name}"


def train(folder: Path, source: Path, report: dict, event: Event) -> None:
    started = perf_counter()
    report.update(status="running", started_at=now())
    try:
        for key, item in report["models"].items():
            if event.is_set():
                item["status"] = "stopped"
                continue
            model_started = perf_counter()
            item.update(status="running", started_at=now())
            write(folder / "report.json", report)
            try:
                fit_model(folder, source, key, report, event)
                item["status"] = "completed"
            except InterruptedError:
                item["status"] = "stopped"
            except Exception as exc:
                LOGGER.exception("Mayfly forest fit failed for %s/%s", report["id"], key)
                item.update(status="failed", error=str(exc))
            finally:
                (folder / f"{key}.tmp").unlink(missing_ok=True)
                item.update(ended_at=now(), seconds=perf_counter() - model_started)
                write(folder / "report.json", report)
    finally:
        with LOCK:
            states = {item["status"] for item in report["models"].values()}
            status = (
                "completed"
                if states == {"completed"}
                else "stopped"
                if event.is_set()
                else "failed"
            )
            report.update(status=status, ended_at=now(), seconds=perf_counter() - started)
            try:
                write(folder / "report.json", report)
            finally:
                ACTIVE.pop(folder, None)


def experiment_dir(base: Path, experiment_id: UUID) -> Path:
    folder = base / "forest_experiments" / str(experiment_id)
    if not (folder / "report.json").is_file():
        raise HTTPException(404, "Không tìm thấy thí nghiệm.")
    return folder


def get_experiment(folder: Path) -> dict:
    with LOCK:
        report = read(folder / "report.json")
        if report["status"] in {"queued", "running"} and folder not in ACTIVE:
            report["status"] = "interrupted"
            for model in report["models"].values():
                if model["status"] in {"queued", "running"}:
                    model["status"] = "interrupted"
        elif (event := ACTIVE.get(folder)) and event.is_set():
            report["status"] = "stopping"
        return report


def history(base: Path) -> list[dict]:
    folders = (path.parent for path in (base / "forest_experiments").glob("*/report.json"))
    return sorted(
        (get_experiment(folder) for folder in folders), key=lambda r: r["created_at"], reverse=True
    )


def stop(folder: Path) -> dict:
    with LOCK:
        event = ACTIVE.get(folder)
        if event:
            event.set()
    return get_experiment(folder)


def save_model(folder: Path, key: str) -> dict:
    with LOCK:
        if folder in ACTIVE:
            raise HTTPException(409, "Thí nghiệm chưa kết thúc.")
        report = read(folder / "report.json")
        model = report["models"].get(key)
        if not model or model["status"] != "completed" or not (folder / f"{key}.joblib").is_file():
            raise HTTPException(409, "Mô hình chưa huấn luyện xong.")
        model["saved"] = True
        write(folder / "report.json", report)
        return report


def confirm(folder: Path) -> dict:
    with LOCK:
        report = read(folder / "report.json")
        if report["status"] != "completed" or not all(
            m["saved"] for m in report["models"].values()
        ):
            raise HTTPException(409, "Chỉ xác nhận sau khi huấn luyện và lưu mọi mô hình đã chọn.")
        report["confirmed"] = True
        write(folder / "report.json", report)
        return report
