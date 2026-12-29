"""Bounded-memory, disk-backed summaries of the selected observation column."""

import math
import sqlite3
from collections.abc import Callable
from pathlib import Path

from app.services.eda_profile_service import (
    CHUNK,
    INTEGER,
    NULLS,
    PROFILES,
    _finite,
    _records,
    _valid,
    binary_code,
    unknown_interpolation,
)
from app.services.raw_recording_service import yingtian_frame_interval

CHART_POINTS = 600
BIN_COUNT = 24


def _observation(values: list[str], index: int | None) -> str | None:
    if index is None or index >= len(values):
        return None
    value = values[index].strip()
    return None if value.lower() in NULLS else value


def ingest(
    db: sqlite3.Connection, entry: dict, root: Path, profile: str, aliases: dict,
    column: dict, interval: int, progress: Callable[[int], None], *, track_column: str | None = None,
    raw_only: bool = False, keep_details: bool = False, per_vehicle: bool = False,
) -> dict[str, int]:
    db.executescript("""
        CREATE TABLE records(value, bucket INTEGER, track TEXT, stamp REAL, x REAL, y REAL);
    """)
    spec = PROFILES.get(profile)
    yingtian_details = keep_details and profile == "swiftraj_yingtian"
    frame_step = None
    if yingtian_details:
        try:
            frame_step = yingtian_frame_interval(entry["filename"])
        except ValueError:
            pass  # Frame indices are not seconds; leave time unknown without a recognized cadence.
    with _records(entry["path"], root, profile) as (names, records, wide):
        index = {name: position for position, name in enumerate(names)}
        canonical = {aliases.get(name, name.lower()): position for name, position in index.items()}
        track_index = canonical.get(spec.track) if spec else index.get(track_column)
        time_index = canonical.get(spec.time) if spec and (not raw_only or keep_details) else None
        if yingtian_details:
            native = {name.lower(): position for name, position in index.items()}
            track_index = native.get("vehicle_id")
            time_index = native.get("frame_index") if frame_step is not None else None
        axes = tuple(canonical.get(axis) for axis in spec.axes[:2]) if spec and spec.axes and not raw_only else (None, None)
        indexes = [index.get(name) for name in column.get("components", [column["name"]])]
        field = spec.fields.get(aliases.get(column["name"], column["name"].lower())) if spec else None
        chunk = []
        read = missing = invalid = 0
        for record in records:
            if not any(value.strip() for value in record):
                continue
            if wide and per_vehicle:
                observations = (record[:4],)
            elif wide:
                while len(record) > 10 and (len(record) - 4) % 6 and not record[-1].strip():
                    record.pop()
                observations = (record[:4] + record[i:i + 6] for i in range(4, len(record), 6))
            else:
                observations = (record,)
            for observation in observations:
                read += 1
                timestamp = _observation(observation, time_index)
                seconds = _finite(timestamp) if timestamp is not None else None
                if yingtian_details and seconds is not None:
                    seconds = seconds * frame_step if seconds >= 0 and INTEGER.fullmatch(timestamp) else None
                bucket = math.floor(seconds / interval) if not raw_only and seconds is not None and abs(seconds) < 1e15 else None
                track = _observation(observation, track_index)
                if column.get("components"):
                    raw = [_observation(observation, item) for item in indexes]
                    is_missing = any(item is None for item in raw)
                    values = [_finite(item or "") for item in raw]
                    value = math.hypot(*values) if all(v is not None for v in values) else None
                else:
                    value = _observation(observation, indexes[0])
                    is_missing = value is None
                    unknown_flag = value is not None and field is not None and unknown_interpolation(value, field)
                    if value is not None and field and not unknown_flag and not _valid(value, field, column["name"].lower()):
                        value = None
                    if value is not None and column["kind"] in {"numeric", "time"}:
                        value = _finite(value)
                    if unknown_flag:
                        value = "2"
                    elif value is not None and column["kind"] == "quality" and column["type"] == "boolean":
                        value = "true" if binary_code(value) == "1" or value.lower() == "true" else "false"
                if keep_details:
                    if is_missing:
                        missing += 1
                    elif value is None or not math.isfinite(value):
                        invalid += 1
                        value = None
                if (value is not None or (bucket is not None and track is not None)
                        or (per_vehicle and column["kind"] == "category" and track is not None)):
                    x, y = (_finite(_observation(observation, axis) or "") for axis in axes)
                    if spec and spec.crs == "WGS 84 (EPSG:4326)" and (
                        x is None or y is None or abs(x) > 180 or abs(y) > 90
                    ):
                        x = y = None
                    chunk.append((value, bucket, track, seconds, x, y))
                if read % CHUNK == 0:
                    db.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)", chunk)
                    chunk.clear()
                    progress(read)
        db.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)", chunk)
        progress(read)
    return {"missing": missing, "invalid": invalid}


def summarize_time(db: sqlite3.Connection, kind: str, mode: str, interval: int,
                   *, region: tuple | None = None, segment_km: float | None = None,
                   line: tuple | None = None, max_gap: float = 1, point_limit: int = CHART_POINTS) -> dict:
    expression = ("count(DISTINCT track)" if mode == "vehicles" else
                  "count(value)" if kind == "time" else "avg(value)")
    condition = "track IS NOT NULL" if mode == "vehicles" else "value IS NOT NULL"
    if mode == "flow" and line:
        ax, ay, bx, by = line
        db.execute("""CREATE TEMP TABLE bins AS
            WITH points AS (SELECT rowid, bucket, stamp, track, x, y,
                    (? - ?) * (y - ?) - (? - ?) * (x - ?) AS side
                FROM records WHERE bucket IS NOT NULL AND track IS NOT NULL AND x IS NOT NULL AND y IS NOT NULL),
            pairs AS (SELECT *, lag(stamp) OVER w AS previous_stamp, lag(x) OVER w AS px,
                    lag(y) OVER w AS py, lag(side) OVER w AS ps
                FROM points WINDOW w AS (PARTITION BY track ORDER BY stamp, rowid)),
            crossing AS (SELECT bucket, stamp, previous_stamp, side, ps,
                     (x-px)*(?-py)-(y-py)*(?-px) AS a,
                     (x-px)*(?-py)-(y-py)*(?-px) AS b
                FROM pairs)
            SELECT bucket, sum(CASE WHEN stamp > previous_stamp AND stamp-previous_stamp <= ?
                AND side*ps < 0 AND a*b <= 0 THEN 1 ELSE 0 END) * (3600.0 / ?) AS value
            FROM crossing GROUP BY bucket""",
                   (bx, ax, ay, by, ay, ax, ay, ax, by, bx, max_gap, interval))
    elif mode == "density" and region and segment_km:
        low_x, low_y, high_x, high_y = region
        db.execute("""CREATE TEMP TABLE bins AS SELECT bucket, avg(vehicles) / ? AS value FROM (
            SELECT bucket, stamp, count(DISTINCT CASE WHEN x BETWEEN ? AND ? AND y BETWEEN ? AND ?
                THEN track END) AS vehicles
            FROM records WHERE bucket IS NOT NULL AND track IS NOT NULL AND x IS NOT NULL AND y IS NOT NULL
            GROUP BY bucket, stamp)
            GROUP BY bucket""", (segment_km, low_x, high_x, low_y, high_y))
    elif mode == "vehicles" and region:
        low_x, low_y, high_x, high_y = region
        db.execute("""CREATE TEMP TABLE bins AS SELECT bucket,
            count(DISTINCT CASE WHEN x BETWEEN ? AND ? AND y BETWEEN ? AND ? THEN track END) AS value
            FROM records WHERE bucket IS NOT NULL AND track IS NOT NULL AND x IS NOT NULL AND y IS NOT NULL
            GROUP BY bucket""", (low_x, high_x, low_y, high_y))
    else:
        db.execute(f"""CREATE TEMP TABLE bins AS SELECT bucket, {expression} AS value
            FROM records WHERE bucket IS NOT NULL AND {condition} GROUP BY bucket""")
    count = db.execute("SELECT count(*) FROM bins").fetchone()[0]
    stride = max(1, math.ceil(count / point_limit))
    points = db.execute("""SELECT bucket, value, block FROM (
        SELECT *, row_number() OVER (ORDER BY bucket) AS rownum,
               bucket-row_number() OVER (ORDER BY bucket) AS block FROM bins)
        WHERE (rownum - 1) % ? = 0 OR rownum = ? ORDER BY bucket""", (stride, count))
    return {"points": [{"x": bucket * interval, "y": value, "block": block} for bucket, value, block in points],
            "bucket_count": count, "stride": stride}


def numeric_stats(db: sqlite3.Connection, series: int) -> dict:
    count, low, high, mean = db.execute(
        "SELECT count(*), min(value), max(value), avg(value) FROM distribution WHERE series=?", (series,),
    ).fetchone()
    if not count:
        return {"count": 0}

    def quantile(fraction: float) -> float:
        offset = fraction * (count - 1)
        floor = math.floor(offset)
        values = db.execute(
            "SELECT value FROM distribution WHERE series=? ORDER BY value LIMIT 2 OFFSET ?", (series, floor),
        ).fetchall()
        lower = values[0][0]
        return lower if len(values) == 1 else lower + (values[1][0] - lower) * (offset - floor)

    scale = max(abs(high - mean), abs(low - mean))
    second, third = (0, 0)
    if scale:
        second, third = db.execute("""SELECT avg(d*d), avg(d*d*d)
            FROM (SELECT (value-?)/? AS d FROM distribution WHERE series=?)""",
                                   (mean, scale, series)).fetchone()
    q1, median, q3 = (quantile(q) for q in (.25, .5, .75))
    iqr = q3 - q1
    lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    whisker_low, whisker_high = db.execute(
        "SELECT min(value), max(value) FROM distribution WHERE series=? AND value BETWEEN ? AND ?",
        (series, lower, upper),
    ).fetchone()
    count_outliers = db.execute(
        "SELECT count(*) FROM distribution WHERE series=? AND (value < ? OR value > ?)",
        (series, lower, upper),
    ).fetchone()[0]
    outliers = [row[0] for row in db.execute(
        """SELECT DISTINCT value FROM distribution WHERE series=? AND (value < ? OR value > ?)
           ORDER BY value LIMIT 80""", (series, lower, upper),
    )]
    return {
        "count": count, "min": low, "max": high, "mean": mean, "median": median,
        "std": scale * math.sqrt(second), "q1": q1, "q3": q3, "iqr": iqr,
        "skewness": third / second**1.5 if second and count >= 3 else None,
        "whisker_low": whisker_low, "whisker_high": whisker_high,
        "outside_fences": count_outliers, "outside_values": outliers,
    }


def histogram(db: sqlite3.Connection, summaries: list[dict]) -> dict:
    populated = [item for item in summaries if item["count"]]
    if not populated:
        return {"bins": [], "counts": []}
    low = min(item["min"] for item in populated)
    high = max(item["max"] for item in populated)
    size = BIN_COUNT if high != low else 1
    width = (high - low) / size
    counts = [[0] * size for _ in summaries]
    for series, bucket, count in db.execute("""SELECT series,
        CASE WHEN ?=0 THEN 0 ELSE min(?, max(0, CAST((value-?)/? AS INTEGER))) END AS bin,
        count(*) FROM distribution GROUP BY series, bin""", (width, size - 1, low, width)):
        counts[series][bucket] = count
    return {"bins": [{"from": low + i * width, "to": high if i == size - 1 else low + (i + 1) * width}
                     for i in range(size)], "counts": counts}
