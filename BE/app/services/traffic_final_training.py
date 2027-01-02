"""Fit fresh pNEUMA models on saved Final Train and persist reproducible artifacts."""

import json
import logging
import sqlite3
import tempfile
from contextlib import closing
from hashlib import file_digest, sha256
from importlib.metadata import version
from pathlib import Path
from threading import Thread
from time import perf_counter

import joblib
import numpy as np
from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services import traffic_final_baselines as baselines
from app.services import traffic_tuning as tuning
from app.services.recording_time_service import saved_traffic_recording_start

LOGGER = logging.getLogger(__name__)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _hash(path: Path) -> str:
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def context(
    job: EdaJob, folder: Path, target_id: str, split_id: str, method: str, config_id: str, run_id: str,
) -> dict:
    root, plan, data_path = tuning.context(folder, job.id, target_id, split_id, method, config_id)
    run_path = tuning._run_path(root, run_id)
    with closing(sqlite3.connect(run_path)) as db:
        if not tuning._state(db)["saved"]:
            raise HTTPException(409, "Hãy lưu kết quả hiệu chỉnh trước khi huấn luyện cuối.")
    split_path = folder / "traffic-expanding-split" / job.id / target_id / f"{split_id}.json"
    if not split_path.is_file():
        raise HTTPException(409, "Không tìm thấy bộ chia Final Train đã lưu.")
    data = _read(data_path)
    split = _read(split_path)
    config = plan["config"]
    dates = next(fold for fold in split["folds"] if fold["name"] == "Final")
    if (data["config"] != config or split["config"] != config or data["method"] != method
            or not data["ready_for_training"] or not dates["train"] or not dates["test"]
            or max(dates["train"]) >= min(dates["test"])):
        raise HTTPException(409, "Bộ chia hoặc tiền xử lý không khớp thí nghiệm đã lưu.")
    references = {"split_id": split_id, "target_id": target_id, "model_config": config_id, "tuning_run": run_id,
                  "preprocessing_sha256": _hash(data_path), "split_sha256": _hash(split_path)}
    fingerprint = sha256(json.dumps(references, sort_keys=True).encode()).hexdigest()
    destination = folder / "traffic-final-training" / job.id / run_id / fingerprint
    ha_config = {"train": dates["train"], "window": config["window"], "stride": config["stride"],
                 "phases": sorted({(h - config["window"]) % config["stride"] for h in config["horizons"]})}
    ha_key = sha256(json.dumps(ha_config, sort_keys=True).encode()).hexdigest()
    return {"plan": plan, "data": data, "split": split, "dates": dates["train"], "refs": references,
            "root": destination, "tuning_root": run_path.parent, "dataset_root": folder,
            "ha_path": folder / "traffic-final-baselines" / job.id / f"{ha_key}.json"}


def _train_part(entries: list[dict], group: dict) -> tuple[dict, dict | None]:
    item = next((row for row in entries if row["resolution"] == group["resolution"] and row["horizon"] == group["horizon"]), None)
    stage = next((stage for stage in item["stages"] if stage["name"] == "Final"), None) if item else None
    if not stage or "train" not in stage["parts"]:
        raise ValueError("Thiếu tập Final Train cho nhóm đã chọn.")
    return stage["parts"]["train"], stage.get("scaler")


def training_data(ctx: dict, group: dict, job: EdaJob) -> tuple[np.ndarray, np.ndarray, dict | None]:
    data = ctx["data"]
    raw, _ = _train_part(ctx["split"]["results"], group)
    final, scaler = _train_part(data["after"], group)
    features = data["features"]
    names = [f"Lag {index + 1}" for index in range(data["config"]["input_steps"])]
    if (features != names or final["metadata"] != raw["metadata"] or final["y"] != raw["y"]
            or not (0 < len(final["x"]) == len(final["y"]) == len(final["metadata"]) == final["count"])):
        raise ValueError("Số mẫu, khóa, Target hoặc thứ tự Lag không khớp bộ chia Final Train.")
    recorded = {}
    for row in job.result["sessions"]:
        start = saved_traffic_recording_start(row)
        if start:
            recorded[row["session_id"]] = start.date().isoformat()
    keys = {(row["session_id"], row["origin"]) for row in final["metadata"]}
    if len(keys) != len(final["metadata"]) or any(row["date"] not in ctx["dates"]
           or recorded.get(row["session_id"]) != row["date"] for row in final["metadata"]):
        raise ValueError("Có mẫu trùng hoặc ngoài ngày Final Train.")
    x, y, raw_x = np.asarray(final["x"]), np.asarray(final["y"]), np.asarray(raw["x"])
    if (x.shape != (len(y), len(names)) or raw_x.shape != x.shape or y.ndim != 1
            or any(array.dtype.kind not in "iuf" or not np.isfinite(array).all() for array in (x, y, raw_x))
            or (y < 0).any() or (raw_x < 0).any()):
        raise ValueError("Final Train có dữ liệu thiếu, không hữu hạn hoặc không hợp lệ.")
    method = data["method"]
    if method == "none":
        if scaler is not None or not np.array_equal(x, raw_x):
            raise ValueError("Final Train đã bị đổi dù không chọn chuẩn hóa.")
    else:
        if not scaler or scaler.get("fit_part") != "train":
            raise ValueError("Không tìm thấy Scaler đã fit riêng trên Final Train.")
        parameters = scaler["parameters"]
        expected = (raw_x * parameters["scale_"] + parameters["min_"] if method == "minmax"
                    else (raw_x - parameters["mean_"]) / parameters["scale_"])
        if not np.allclose(x, expected, rtol=1e-12, atol=1e-12):
            raise ValueError("Final Train không khớp Scaler và thứ tự Lag đã lưu.")
    return x, y, scaler


def _versions(model: str) -> dict:
    packages = ["numpy", "scikit-learn", "joblib"]
    if model in {"xgb", "lgbm"}:
        packages.append({"xgb": "xgboost-cpu", "lgbm": "lightgbm"}[model])
    return {name: version(name) for name in packages}


def _artifact(ctx: dict, group: dict) -> Path:
    return ctx["root"] / group["id"] / "metadata.json"


def _fit(ctx: dict, group: dict, job: EdaJob) -> dict:
    x, y, scaler = training_data(ctx, group, job)
    best = group["best"]
    parameters = best["parameters"]
    model = tuning.ESTIMATORS[group["model"]](**parameters)
    start = perf_counter()
    model.fit(x, y)
    elapsed = perf_counter() - start
    metadata = _artifact(ctx, group)
    path = metadata.with_name("model.joblib")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        joblib.dump(model, temporary, compress=3)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    if scaler is not None:
        flows._write_json(path.with_name("scaler.json"), scaler)
    result = {
        "status": "complete", "path": path.relative_to(ctx["dataset_root"]).as_posix(),
        "training_time": elapsed, "samples": len(y), "features": ctx["data"]["features"],
        "group": group["id"], "model": group["model"], "resolution": group["resolution"], "horizon": group["horizon"],
        "training_dates": ctx["dates"], "config": ctx["data"]["config"], "versions": _versions(group["model"]),
        "references": ctx["refs"], "preprocessing": ctx["data"]["method"], "best": best,
        "random_state": parameters.get("random_state"), "sha256": _hash(path),
        "scaler": path.with_name("scaler.json").relative_to(ctx["dataset_root"]).as_posix() if scaler else None,
    }
    flows._write_json(metadata, result)
    return result


def _groups(ctx: dict) -> list[dict]:
    rows = []
    for group in tuning.groups(ctx["plan"]):
        path = ctx["tuning_root"] / f"{group['id']}.json"
        best = _read(path)["group"]["best"] if path.is_file() else None
        if best:
            try:
                index = int(best["id"][1:]) - 1
                expected = ctx["plan"]["combinations"][group["model"]]["valid"]
                if index < 0 or expected[index] != best["parameters"]:
                    best = None
            except (IndexError, ValueError):
                best = None
        train, _ = _train_part(ctx["data"]["after"], group)
        rows.append({**group, "best": best, "samples": train["count"]})
    return rows


def status(ctx: dict) -> dict:
    path = ctx["root"] / "state.sqlite"
    state = {}
    if path.is_file():
        with closing(sqlite3.connect(path)) as db:
            state = tuning._state(db)
            if state["status"] == "running" and (guard := tuning._lock(path)) is not None:
                with closing(guard):
                    state = tuning._state(db)
                    if state["status"] == "running":
                        state = tuning._update(db, status="stopped", current=None, started=None)
    rows = []
    for group in _groups(ctx):
        path = _artifact(ctx, group)
        result = _read(path) if path.is_file() and path.with_name("model.joblib").is_file() else None
        group_id = group["id"]
        errors = state.get("errors", {})
        stage = ("complete" if result else "failed" if group_id in errors else
                 "running" if group_id == state.get("current") else
                 "stopped" if state.get("status") == "stopped" and group_id in state.get("selected", []) else "pending")
        rows.append({**group, "status": stage, "result": result, "error": errors.get(group_id)})
    baseline_status = {}
    for model, baselines_config in ctx["plan"]["baselines"].items():
        path = ctx["ha_path"] if model == "ha" else ctx["root"] / "per.json"
        result = _read(path) if path.is_file() else None
        baseline_status[model] = {"status": result["status"] if result else "pending", "config": baselines_config,
                                  "path": path.relative_to(ctx["dataset_root"]).as_posix() if result else None}
    selected = [row for row in rows if row["id"] in state.get("selected", [])]
    started = state.get("started")
    result = {
        "config": ctx["data"]["config"], "method": ctx["data"]["method"], "features": ctx["data"]["features"],
        "dates": ctx["dates"], "status": state.get("status", "pending"), "current": state.get("current"),
        "stop_requested": state.get("stop_requested", False), "elapsed": state.get("elapsed", 0) + (tuning._now() - started if started else 0),
        "total": len(selected), "completed": sum(row["status"] == "complete" for row in selected),
        "processed": sum(row["status"] in {"complete", "failed"} for row in selected), "groups": rows,
        "baselines": baseline_status,
    }
    snapshot = _snapshot_path(ctx, result)
    return {**result, "saved": snapshot.is_file(), "snapshot_id": snapshot.stem if snapshot.is_file() else None}


def _snapshot_path(ctx: dict, result: dict) -> Path:
    inventory = {
        "groups": {row["id"]: [row["status"], row["result"]["sha256"] if row["result"] else row["error"]]
                   for row in result["groups"]},
        "baselines": result["baselines"],
    }
    name = sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
    return ctx["root"] / "results" / f"{name}.json"


def _worker(path: Path, guard: sqlite3.Connection, ctx: dict, job: EdaJob, selected: list[dict]) -> None:
    with closing(guard), closing(sqlite3.connect(path)) as db:
        try:
            errors = tuning._state(db)["errors"]
            for group in selected:
                gid = group["id"]
                if gid in errors or (_artifact(ctx, group).is_file() and _artifact(ctx, group).with_name("model.joblib").is_file()):
                    continue
                if tuning._state(db)["stop_requested"]:
                    break
                tuning._update(db, current=gid)
                try:
                    _fit(ctx, group, job)
                except Exception as error:
                    LOGGER.exception("Final training failed for %s", gid)
                    errors[gid] = f"{type(error).__name__}: {error}"
                    tuning._update(db, errors=errors)
            state = tuning._state(db)
            tuning._update(db, status="stopped" if state["stop_requested"] else "complete", current=None,
                           elapsed=state["elapsed"] + tuning._now() - state["started"], started=None)
        except Exception:
            LOGGER.exception("Final training interrupted")
            tuning._update(db, status="stopped", current=None, started=None)


def action(ctx: dict, job: EdaJob, folder: Path, operation: str, selected: list[str]) -> dict:
    root = ctx["root"]
    path = root / "state.sqlite"
    if operation in {"validate", "start", "resume"}:
        root.mkdir(parents=True, exist_ok=True)
        guard = tuning._lock(path)
        if guard is None:
            raise HTTPException(409, "Một lượt huấn luyện đang chạy.")
        handed_off = False
        try:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS state (value TEXT NOT NULL)")
                if db.execute("SELECT COUNT(*) FROM state").fetchone()[0] == 0:
                    db.execute("INSERT INTO state VALUES (?)", (json.dumps({"status": "pending"}),))
            with closing(sqlite3.connect(path)) as db:
                previous = tuning._state(db)
                if operation == "resume":
                    if previous["status"] not in {"stopped", "running"}:
                        raise HTTPException(409, "Không có lượt đang dừng để tiếp tục.")
                    selected = previous["selected"]
                available = {group["id"]: group for group in _groups(ctx)}
                if not selected or len(set(selected)) != len(selected) or any(
                    gid not in available or not available[gid]["best"] for gid in selected
                ):
                    raise HTTPException(422, "Hãy chọn nhóm có Best Hyperparameters; nhóm còn thiếu cần hiệu chỉnh trước.")
                chosen = [available[gid] for gid in selected]
                if operation == "validate":
                    for group in chosen:
                        try:
                            training_data(ctx, group, job)
                        except (ValueError, TypeError, KeyError) as error:
                            raise HTTPException(422, f"{group['id']}: {error}") from error
                else:
                    tuning._update(db, status="running", selected=selected, current=None, started=tuning._now(),
                                   stop_requested=False, elapsed=previous.get("elapsed", 0) if operation == "resume" else 0,
                                   errors=previous.get("errors", {}) if operation == "resume" else {})
                    Thread(target=_worker, args=(path, guard, ctx, job, chosen), daemon=True).start()
                    handed_off = True
        finally:
            if not handed_off:
                guard.close()
    elif operation == "stop":
        if path.is_file():
            with closing(sqlite3.connect(path)) as db:
                tuning._update(db, stop_requested=True)
    else:
        root.mkdir(parents=True, exist_ok=True)
        guard = tuning._lock(path)
        if guard is None:
            raise HTTPException(409, "Hãy dừng hoặc đợi huấn luyện hoàn tất trước.")
        with closing(guard):
            if operation == "ha":
                config = ctx["plan"]["baselines"].get("ha")
                if not config:
                    raise HTTPException(422, "Historical Average không được chọn trong cấu hình mô hình.")
                if not ctx["ha_path"].is_file():
                    flows._write_json(ctx["ha_path"], baselines.historical_average(
                        job, folder, ctx["data"]["config"], ctx["dates"], config,
                    ))
            elif operation == "per":
                config = ctx["plan"]["baselines"].get("per")
                if not config:
                    raise HTTPException(422, "Persistence không được chọn trong cấu hình mô hình.")
                if not (root / "per.json").is_file():
                    flows._write_json(root / "per.json", baselines.persistence(job, folder, config))
            else:
                # Read without the status lock probe while holding the exclusive worker lock.
                result = status(ctx)
                if result["status"] in {"running", "stopped"} or not (
                    any(row["result"] for row in result["groups"]) or
                    any(row["path"] for row in result["baselines"].values())
                ):
                    raise HTTPException(409, "Cần hoàn thành ít nhất một mô hình hoặc Baseline trước khi lưu.")
                snapshot = _snapshot_path(ctx, result)
                if not snapshot.is_file():
                    flows._write_json(snapshot, {**result, "saved": True, "snapshot_id": snapshot.stem, "references": ctx["refs"]})
    return status(ctx)
