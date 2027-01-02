"""Prepare pNEUMA baselines without forecasting on Test."""

import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean

from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.services import eda_features_service as flows
from app.services.recording_time_service import saved_traffic_recording_start
from app.services.traffic_target import target_values


def archive(job: EdaJob, folder: Path) -> Path:
    path = flows._archive_path(folder, job.id)
    if not path.is_file() or not job.result.get("crossing_archive"):
        raise HTTPException(409, "Không có kho sự kiện qua đường đếm đã lưu.")
    return path


def persistence(job: EdaJob, folder: Path, config: dict) -> dict:
    if config.get("window_seconds") != 60 or config.get("source") != "counting_archive":
        raise HTTPException(409, "Cấu hình Persistence không phải cửa sổ quan sát 1 phút đã lưu.")
    path = archive(job, folder)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("SELECT session,crossing,confirmed,direction FROM crossing_events LIMIT 0")
        observed = db.execute("""
            SELECT 1 FROM observed_bins a JOIN observed_bins b
            ON b.session=a.session AND b.start=a.start+30 LIMIT 1
        """).fetchone()
    if observed is None:
        raise HTTPException(409, "Không có cửa sổ quan sát liên tục đủ 1 phút.")
    return {**config, "unit": "veh/min", "status": "ready", "source_job_id": job.id}


def historical_average(job: EdaJob, folder: Path, config: dict, train_days: list[str], baseline: dict) -> dict:
    path = archive(job, folder)
    starts = {}
    for row in job.result["sessions"]:
        origin = saved_traffic_recording_start(row)
        if origin and origin.date().isoformat() in train_days:
            starts[row["session_id"]] = origin
    width, stride = config["window"], config["stride"]
    phases = {(horizon - width) % stride for horizon in config["horizons"]}
    direction = config["direction"]
    windows = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for sid, origin in sorted(starts.items()):
            rows = db.execute("SELECT start,absolute FROM observed_bins WHERE session=? ORDER BY start", (sid,)).fetchall()
            if not rows:
                continue
            bins = {stamp for stamp, _ in rows}
            events = [stamp for (stamp,) in db.execute("""
                SELECT crossing FROM crossing_events WHERE session=? AND (?='both' OR direction=?) ORDER BY crossing
            """, (sid, direction, direction))]
            absolute = bool(rows[0][1])
            for bucket in sorted(bins):
                for phase in sorted(phases):
                    start = bucket + phase
                    observed = target_values(start, width, width, bins, events)["flow"]
                    if observed is None:
                        continue
                    begin = datetime.fromtimestamp(start, origin.tzinfo) if absolute else origin + timedelta(seconds=start)
                    end = datetime.fromtimestamp(begin.timestamp() + width, origin.tzinfo)
                    if begin.date() != origin.date() or end > datetime.combine(
                        origin.date() + timedelta(days=1), datetime.min.time(), origin.tzinfo
                    ):
                        continue
                    key = (begin, end)
                    if windows.setdefault(key, observed) != observed:
                        raise HTTPException(409, "Có hai phiên Final Train ghi cùng cửa sổ nhưng khác lưu lượng.")
    if not windows:
        raise HTTPException(409, "Final Train không có cửa sổ lịch sử quan sát đầy đủ.")
    grouped = defaultdict(list)
    for (start, end), value in windows.items():
        grouped[start.strftime("%H:%M:%S"), end.strftime("%H:%M:%S")].append(value)
    site = {"site": config["line"], "direction": direction}
    return {
        "status": "complete", "config": baseline, "train_dates": train_days, "window": width, "unit": "veh/min",
        "rows": [{**site, "start": start, "end": end, "mean": mean(values), "count": len(values)}
                 for (start, end), values in sorted(grouped.items())],
        "fallback": {**site, "mean": mean(windows.values()), "count": len(windows)},
    }
