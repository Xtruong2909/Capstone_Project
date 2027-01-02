"""Run and checkpoint exhaustive pNEUMA searches on validation folds only."""

import json
import logging
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, pstdev
from threading import Thread
from time import perf_counter
from uuid import uuid4

import numpy as np
from fastapi import HTTPException
from lightgbm import LGBMRegressor
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor

from app.services import eda_features_service as flows

LOGGER = logging.getLogger(__name__)
ESTIMATORS = {"rf": RandomForestRegressor, "xgb": XGBRegressor, "lgbm": LGBMRegressor}


def context(folder: Path, job: str, target: str, split: str, method: str, config_id: str) -> tuple[Path, dict, Path]:
    base = Path(job) / target / split / method
    plan_path = folder / "traffic-model-configuration" / base / f"{config_id}.json"
    data_path = folder / "traffic-preprocessing" / base.with_suffix(".json")
    if not plan_path.is_file() or not data_path.is_file():
        raise HTTPException(404, "Không tìm thấy cấu hình mô hình hoặc bộ tiền xử lý đã lưu.")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return folder / "traffic-tuning" / base / config_id, plan, data_path


def groups(plan: dict) -> list[dict]:
    return [
        {"id": f"{model}-{row['resolution']}-{horizon}", "model": model,
         "resolution": row["resolution"], "history": row["input_history"], "horizon": horizon,
         "candidates": len(plan["combinations"][model]["valid"])}
        for model in plan["models"] if model in ESTIMATORS
        for row in plan["config"]["inputs"] for horizon in plan["config"]["horizons"]
    ]


def _data(path: Path, plan: dict) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("ready_for_training") or plan["config"] != data["config"] or data["split_settings"]["method"] != "expanding_window":
        raise HTTPException(409, "Dữ liệu tiền xử lý không khớp cấu hình hoặc chưa sẵn sàng.")
    names = plan["search"]["folds"]
    result = {}
    for entry in data["after"]:
        pair = (entry["resolution"], entry["horizon"])
        stages = {stage["name"]: stage for stage in entry["stages"] if stage["name"] != "Final"}
        if list(stages) != names or not names:
            raise HTTPException(409, "Các Fold Validation không khớp kế hoạch đã lưu.")
        result[pair] = {}
        for name, stage in stages.items():
            parts = stage["parts"]
            if set(parts) != {"train", "validation"}:
                raise HTTPException(409, "Fold không chứa đúng tập Train và Validation.")
            for part in parts.values():
                if not (0 < len(part["x"]) == len(part["y"]) == len(part["metadata"])):
                    raise HTTPException(409, "Fold có tập rỗng hoặc số dòng X, y không khớp.")
            result[pair][name] = parts
    return result


def evaluate(model: str, parameters: dict, train: dict, validation: dict) -> tuple[dict, list[dict]]:
    estimator = ESTIMATORS[model](**parameters)
    x_train, y_train = np.asarray(train["x"]), np.asarray(train["y"])
    x_val, y_val = np.asarray(validation["x"]), np.asarray(validation["y"])
    start = perf_counter()
    estimator.fit(x_train, y_train)
    training = perf_counter() - start
    start = perf_counter()
    predicted = estimator.predict(x_val)
    prediction = perf_counter() - start
    residual = y_val - predicted
    mae = float(np.mean(np.abs(residual)))
    rmse = float(np.sqrt(np.mean(np.square(residual))))
    if not math.isfinite(mae) or not math.isfinite(rmse):
        raise ValueError("Mô hình tạo dự báo hoặc chỉ số không hữu hạn.")
    metrics = {"mae": mae, "rmse": rmse, "training": training, "prediction": prediction,
               "train_samples": len(y_train), "validation_samples": len(y_val)}
    rows = [{**key, "actual": actual, "predicted": estimate} for key, actual, estimate in
            zip(validation["metadata"], y_val.tolist(), predicted.tolist(), strict=True)]
    return metrics, rows


def _now() -> float:
    return datetime.now(UTC).timestamp()


def _run_path(root: Path, run_id: str) -> Path:
    path = root / run_id / "run.sqlite"
    if not path.is_file():
        raise HTTPException(404, "Không tìm thấy lượt hiệu chỉnh.")
    return path


def _state(db: sqlite3.Connection) -> dict:
    return json.loads(db.execute("SELECT value FROM state").fetchone()[0])


def _set(db: sqlite3.Connection, state: dict) -> None:
    db.execute("UPDATE state SET value=?", (json.dumps(state),))


def _update(db: sqlite3.Connection, **changes: object) -> dict:
    db.execute("BEGIN IMMEDIATE")
    state = {**_state(db), **changes}
    _set(db, state)
    db.commit()
    return state


def _lock(path: Path) -> sqlite3.Connection | None:
    """A separate SQLite lock avoids two workers scoring the same run after reconnect."""
    db = sqlite3.connect(path.with_name("worker.sqlite"), timeout=0, check_same_thread=False)
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as error:
        db.close()
        if error.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return None
        raise
    return db


def _worker(path: Path, guard: sqlite3.Connection, plan: dict, data: dict) -> None:
    with closing(guard), closing(sqlite3.connect(path)) as db:
        try:
            state = _state(db)
            checkpoints = set(db.execute("SELECT group_id,candidate,fold FROM scores"))
            for group in groups(plan):
                group_id = group["id"]
                if group_id not in state["groups"]:
                    continue
                parts = data[group["resolution"], group["horizon"]]
                for number, parameters in enumerate(plan["combinations"][group["model"]]["valid"], 1):
                    for fold in plan["search"]["folds"]:
                        if (group_id, number, fold) in checkpoints:
                            continue
                        if _state(db)["stop_requested"]:
                            return
                        _update(db, current={"group": group_id, "candidate": number, "fold": fold})
                        try:
                            metrics, rows = evaluate(group["model"], parameters, parts[fold]["train"], parts[fold]["validation"])
                        except Exception as error:  # A failed estimator must not abort the rest of the grid.
                            metrics, rows = {"error": f"{type(error).__name__}: {error}"}, []
                        with db:
                            db.execute("INSERT INTO scores VALUES (?,?,?,?,?)",
                                       (group_id, number, fold, json.dumps(metrics), json.dumps(rows)))
            _update(db, status="complete")
        except Exception:
            LOGGER.exception("Could not finish pNEUMA validation run %s", path.parent.name)
            _update(db, status="failed", error="Lượt chạy bị gián đoạn. Có thể tiếp tục từ các Fold đã lưu.")
        finally:
            state = _state(db)
            status = "stopped" if state["status"] == "running" else state["status"]
            _update(db, status=status, current=None, elapsed=state["elapsed"] + _now() - state["started"], started=None)


def _launch(path: Path, plan: dict, data_path: Path) -> None:
    guard = _lock(path)
    if guard is None:
        raise HTTPException(409, "Lượt hiệu chỉnh này đang chạy.")
    try:
        with closing(sqlite3.connect(path)) as db:
            state = _state(db)
            if state["status"] == "complete" or state["saved"]:
                raise HTTPException(409, "Lượt hiệu chỉnh này đã hoàn thành.")
            data = _data(data_path, plan)
            _update(db, status="running", current=None, started=_now(), stop_requested=False, error=None)
        Thread(target=_worker, args=(path, guard, plan, data), daemon=True).start()
    except Exception:
        guard.close()
        raise


def start(root: Path, plan: dict, data: Path, selected: list[str]) -> str:
    available = {row["id"]: row for row in groups(plan)}
    if len(set(selected)) != len(selected) or any(key not in available or not available[key]["candidates"] for key in selected):
        raise HTTPException(422, "Danh sách nhóm hiệu chỉnh không hợp lệ.")
    identifier = uuid4().hex
    path = root / identifier / "run.sqlite"
    path.parent.mkdir(parents=True)
    state = {"id": identifier, "groups": selected, "status": "pending", "current": None, "started": None,
             "elapsed": 0, "stop_requested": False, "saved": False}
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE state (value TEXT NOT NULL);
            CREATE TABLE scores (group_id TEXT, candidate INTEGER, fold TEXT, metrics TEXT, predictions TEXT,
                                 PRIMARY KEY(group_id,candidate,fold));
        """)
        db.execute("INSERT INTO state VALUES (?)", (json.dumps(state),))
    _launch(path, plan, data)
    return identifier


def _statistics(folds: list[dict]) -> dict:
    return {
        **{f"{metric}_mean": mean(row[metric] for row in folds) for metric in ("mae", "rmse", "training", "prediction")},
        **{f"{metric}_std": pstdev(row[metric] for row in folds) for metric in ("mae", "rmse")},
    }


def report(root: Path, plan: dict, run_id: str, detail_group: str | None = None) -> dict:
    path = _run_path(root, run_id)
    with closing(sqlite3.connect(path)) as db:
        state = _state(db)
        if state["status"] == "running" and (guard := _lock(path)) is not None:
            # Worker was terminated (for example, during server restart); keep completed checkpoints.
            with closing(guard):
                state = _state(db)
                if state["status"] == "running":
                    state = _update(db, status="stopped", started=None, current=None)
        scores = db.execute("SELECT group_id,candidate,fold,metrics FROM scores").fetchall()
    scores_by_candidate = defaultdict(dict)
    for group_id, candidate, fold, metrics in scores:
        scores_by_candidate[group_id, candidate][fold] = {"name": fold, **json.loads(metrics)}
    total = 0
    overview = []
    details = []
    fold_names = plan["search"]["folds"]
    for group in groups(plan):
        group_id = group["id"]
        if group_id not in state["groups"]:
            overview.append({**group, "status": "pending", "best": None, "attempted": 0})
            continue
        rows = []
        total += group["candidates"] * len(fold_names)
        for index, params in enumerate(plan["combinations"][group["model"]]["valid"], 1):
            known = scores_by_candidate[group_id, index]
            folds = [known[name] for name in fold_names if name in known]
            current = state["current"]
            status = "failed" if any("error" in row for row in folds) else (
                "complete" if len(folds) == len(fold_names) else
                "running" if current and current["group"] == group_id and current["candidate"] == index else
                "stopped" if state["status"] == "stopped" else "pending"
            )
            rows.append({"id": f"C{index}", "parameters": params, "folds": folds, "status": status,
                         **(_statistics(folds) if status == "complete" else {})})
        ranking = sorted((row for row in rows if row["status"] == "complete"),
                         key=lambda row: (row["rmse_mean"], row["mae_mean"], row["training_mean"]))
        for index, row in enumerate(ranking, 1):
            row["rank"] = index
        attempted = sum(bool(row["folds"]) for row in rows)
        all_done = sum(len(row["folds"]) for row in rows) == group["candidates"] * len(fold_names)
        status = ("complete" if ranking else "failed") if all_done else (
            state["status"] if attempted or state["current"] and state["current"]["group"] == group_id else "pending"
        )
        overview.append({**group, "status": status, "best": ranking[0] if ranking else None, "attempted": attempted})
        if detail_group == group_id:
            details = sorted(rows, key=lambda row: row.get("rank", math.inf))
    elapsed = state["elapsed"] + (_now() - state["started"] if state["started"] is not None else 0)
    if detail_group and detail_group not in state["groups"]:
        details = candidates(plan, detail_group)
    return {**state, "elapsed": elapsed, "total": total, "completed": len(scores), "overview": overview,
            "detail_group": detail_group, "details": details}


def source(root: Path, plan: dict) -> dict:
    return {
        "config": plan["config"], "folds": plan["search"]["folds"], "groups": groups(plan),
        "runs": [path.parent.name for path in sorted(root.glob("*/run.sqlite"), key=lambda p: p.parent.stat().st_mtime,
                                                     reverse=True)],
    }


def candidates(plan: dict, group_id: str) -> list[dict]:
    group = next((row for row in groups(plan) if row["id"] == group_id), None)
    if group is None:
        raise HTTPException(404, "Không tìm thấy nhóm hiệu chỉnh.")
    return [{"id": f"C{index}", "parameters": params, "status": "pending", "folds": []}
            for index, params in enumerate(plan["combinations"][group["model"]]["valid"], 1)]


def action(root: Path, plan: dict, data: Path, run_id: str, operation: str) -> dict:
    path = _run_path(root, run_id)
    if operation == "resume":
        _launch(path, plan, data)
    elif operation == "stop":
        with closing(sqlite3.connect(path)) as db:
            _update(db, stop_requested=True)
    else:
        snapshot = report(root, plan, run_id)
        if snapshot["status"] != "complete":
            raise HTTPException(409, "Cần hoàn thành lượt hiệu chỉnh trước khi lưu kết quả.")
        with closing(sqlite3.connect(path)) as db:
            if not _state(db)["saved"]:
                for group in snapshot["groups"]:
                    rows = db.execute("SELECT candidate,fold,metrics,predictions FROM scores WHERE group_id=?", (group,))
                    output = report(root, plan, run_id, group)
                    flows._write_json(path.parent / f"{group}.json", {
                        "experiment": plan["config"], "preprocessing": plan["preprocessing"],
                        "target_id": plan.get("target_id"), "split_id": plan.get("split_id"),
                        "run_id": run_id, "execution_status": snapshot["status"],
                        "folds": plan["search"]["folds"], "metric": "rmse", "search": "exhaustive",
                        "group": next(row for row in output["overview"] if row["id"] == group),
                        "configurations": output["details"],
                        "evaluations": [{"candidate": f"C{idx}", "fold": fold, "metrics": json.loads(metrics),
                                         "predictions": json.loads(predictions)} for idx, fold, metrics, predictions in rows],
                    })
                _update(db, saved=True)
    return report(root, plan, run_id)
