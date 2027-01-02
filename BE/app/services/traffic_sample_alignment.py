"""Align saved pNEUMA input/target samples without recomputing them."""

import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services.traffic_fixed_input_steps import RESOLUTIONS, _seconds
from app.services.traffic_temporal_windows import STRIDE_SECONDS


def _covered(bins: set[int], start: int, end: int) -> bool:
    first = start // STRIDE_SECONDS * STRIDE_SECONDS
    return end - first <= len(bins) * STRIDE_SECONDS and all(
        stamp in bins for stamp in range(first, end, STRIDE_SECONDS)
    )


def align(config: dict, source: list[dict], coverage: dict[str, set[int]]) -> dict:
    steps = config["input_steps"]
    configs = {item["resolution"]: item for item in source}
    if len(source) != len(RESOLUTIONS) or set(configs) != set(RESOLUTIONS):
        raise HTTPException(409, "Bộ kết quả phải có đủ A1, A2 và A3.")

    indices = {}
    for width, item in configs.items():
        by_key = {}
        for session in item["sessions"]:
            sid = session["id"]
            bins = coverage.get(sid, set())
            for sample in session["samples"]:
                origin = _seconds(sample["origin"])
                start = _seconds(sample["start"])
                key = (sid, origin)
                if key in by_key:
                    raise HTTPException(409, "Có khóa mẫu trùng lặp trong dữ liệu Input và Target đã lưu.")
                lags = sample["lags"]
                if (len(lags) != steps or any(x is None or not math.isfinite(x) for x in lags)
                        or start != origin - width * steps or not _covered(bins, start, origin)):
                    raise HTTPException(409, "Phát hiện Lag thiếu hoặc lịch sử vượt vùng quan sát của phiên ghi.")
                by_key[key] = sample
        indices[width] = by_key

    results = []
    for horizon in config["horizons"]:
        by_resolution = {}
        targets = {}
        for width, index in indices.items():
            valid = {}
            for key, sample in index.items():
                target = sample["targets"].get(str(horizon))
                if target is None:
                    continue
                sid, origin = key
                end = origin + horizon
                if not math.isfinite(target) or not _covered(coverage[sid], end - config["window"], end):
                    raise HTTPException(409, "Target vượt vùng quan sát hoặc không hợp lệ. Hãy kiểm tra bước Target Construction.")
                if key in targets and targets[key] != target:
                    raise HTTPException(409, "Target khác nhau tại cùng khóa mẫu. Hãy kiểm tra lại bước Target Construction.")
                targets[key] = target
                valid[key] = sample
            by_resolution[width] = valid
        common = sorted(set.intersection(*(set(rows) for rows in by_resolution.values())), key=lambda key: (key[1], key[0]))
        result = {
            "horizon": horizon,
            "keys": [{"session_id": sid, "origin": by_resolution[30][sid, stamp]["origin"]} for sid, stamp in common],
            "configurations": [],
        }
        for width in RESOLUTIONS:
            valid = by_resolution[width]
            result["configurations"].append({
                "resolution": width, "before": len(valid), "after": len(common),
                "removed": len(valid) - len(common),
                "retention": 100 * len(common) / len(valid) if valid else None,
                "samples": [{"session_id": key[0], "origin": valid[key]["origin"], "lags": valid[key]["lags"],
                             "target": targets[key]} for key in common],
            })
        results.append(result)
    return {"config": config, "horizons": results}


def execute(job: EdaJob, folder: Path, target_id: str, action: str) -> dict:
    target_path = folder / "traffic-target" / job.id / f"{target_id}.zip"
    saved_path = folder / "traffic-alignment" / job.id / f"{target_id}.json"
    if not target_path.is_file():
        raise HTTPException(404, "Không tìm thấy bộ Input và Target đã lưu.")
    if saved_path.is_file():
        return json.loads(saved_path.read_text(encoding="utf-8"))
    with ZipFile(target_path) as bundle:
        config = json.loads(bundle.read("configuration.json"))
        if action == "source":
            return {"config": config, "saved": False}
        inputs = json.loads(bundle.read("input-target.json"))
    result = {**align(config, inputs, observed_coverage(job, folder)), "target_id": target_id, "saved": action == "save"}
    if action == "save":
        flows._write_json(saved_path, result)
    return result


def observed_coverage(job: EdaJob, folder: Path) -> dict[str, set[int]]:
    archive = flows._archive_path(folder, job.id)
    if not archive.is_file():
        raise HTTPException(409, "Không tìm thấy thông tin vùng quan sát của các phiên ghi.")
    coverage = defaultdict(set)
    with closing(sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for sid, start in db.execute("SELECT session,start FROM observed_bins"):
            coverage[sid].add(start)
    return coverage
