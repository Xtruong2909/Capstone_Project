"""Disk-backed extraction of recording-scoped traffic measurements."""

import math
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from itertools import chain, groupby, islice
from pathlib import Path

from app.schemas.eda_features import FeatureFlowRequest, FeatureLine
from app.services.eda_profile_service import (
    CHUNK,
    CONTINUOUS_TIMELINES_AXES,
    CONTINUOUS_TIMELINES_FRAME_SECONDS,
    KST,
    _finite,
    _records,
    songdo_clock_seconds,
)
from app.services.raw_recording_service import parse_raw_recording, yingtian_frame_interval
from app.services.univariate_statistics import _observation

SECONDS_PER_MINUTE = 60
DEAD_BAND_METRES = 0.5
MAX_CROSSING_GAP_SECONDS = 2
MAX_SPEED_METRES_PER_SECOND = 80
MIN_HEADING_SPEED = 0.1


class SpeedDeviation:
    """Population standard deviation over vehicle-level means."""

    def __init__(self) -> None:
        self.count = 0
        self.mean = 0.0
        self.m2 = 0.0

    def step(self, speed: float | None) -> None:
        if speed is not None:
            self.count += 1
            delta = speed - self.mean
            self.mean += delta / self.count
            self.m2 += delta * (speed - self.mean)

    def finalize(self) -> float | None:
        return math.sqrt(max(0.0, self.m2 / self.count)) if self.count else None


def column_mapping(profile: str, aliases: dict, overrides: dict) -> dict:
    defaults = {
        "pneuma": {"track": "track_id", "timestamp": "time", "x": "lon", "y": "lat",
                   "category": "type", "speed": "speed",
                   "acceleration": "lon_acc", "lateral_acceleration": "lat_acc"},
        "tumdot": {"track": "track_id", "timestamp": "timestamp", "x": "translation_x", "y": "translation_y",
                   "category": "category", "speed": "velocity_x", "speed_y": "velocity_y",
                   "acceleration": "acceleration_x", "acceleration_y": "acceleration_y",
                   "interpolated": "interpolated"},
        "songdo": {"track": "Vehicle_ID", "timestamp": "Local_Time", "x": "Longitude", "y": "Latitude",
                   "category": "Vehicle_Class", "speed": "Vehicle_Speed", "acceleration": "Vehicle_Acceleration"},
        "continuous_timelines": {
            "track": "track_id", "timestamp": "timestep", "x": CONTINUOUS_TIMELINES_AXES[0],
            "y": CONTINUOUS_TIMELINES_AXES[1], "category": "category", "speed": "abs_velocity",
            "velocity_x": "vel_x_glob", "velocity_y": "vel_y_glob",
        },
        "swiftraj_yingtian": {
            "track": "vehicle_id", "timestamp": "frame_index", "x": "ground_x", "y": "ground_y",
            "category": "vehicle_class", "speed": "frenet_s_speed", "speed_y": "frenet_d_speed",
            "acceleration": "frenet_s_accel", "acceleration_y": "frenet_d_accel",
        },
    }
    original = {target: source for source, target in aliases.items()}
    mapping = {
        field: original.get(name, name)
        for field, name in defaults.get(profile, {}).items()
    }
    if profile == "generic":
        for field, candidates in {
            "track": ("vehicle_id", "track_id"), "timestamp": ("timestamp", "time"),
            "x": ("translation_x", "x", "longitude", "lon"), "y": ("translation_y", "y", "latitude", "lat"),
            "category": ("category", "type"), "speed": ("speed",),
            "flow": ("traffic_flow",),
            "acceleration": ("lon_acc",),
            "lateral_acceleration": ("lat_acc",),
        }.items():
            if source := next((original[key] for key in candidates if key in original), None):
                mapping[field] = source
    mapping.update({field: name for field, name in overrides.items() if name is not None})
    return mapping


def observations(records: Iterator[list[str]], wide: bool) -> Iterator[list[str]]:
    for row in records:
        if not row or not any(value.strip() for value in row):
            continue
        if not wide:
            yield row
            continue
        while len(row) > 10 and (len(row) - 4) % 6 and not row[-1].strip():
            row.pop()
        for offset in range(4, len(row), 6):
            yield row[:4] + row[offset:offset + 6]


def parse_number(row: list[str], position: int | None) -> float | None:
    cell = _observation(row, position)
    return _finite(cell) if cell is not None else None


def source_rows(db: sqlite3.Connection, entry: dict, root: Path, profile: str, mapping: dict,
                request: FeatureFlowRequest, report: Callable[[int], None]) -> tuple[int, bool]:
    direct = bool(request.columns.flow)
    origin = entry["start"] if request.timestamp_origin == "relative" else None
    if origin is not None and origin.utcoffset() is None:
        origin = None
    base = origin.timestamp() if origin is not None else 0
    if profile == "songdo":
        recording = parse_raw_recording(entry["filename"])
        if recording is None or recording.recording_date is None:
            raise ValueError("Songdo Local_Time requires a recording date in the source filename")
        base = datetime.combine(recording.recording_date, datetime.min.time(), KST).timestamp()
    absolute = origin is not None or request.timestamp_origin == "unix" or profile == "songdo"
    scale = 0.001 if request.timestamp_unit == "ms" and profile != "songdo" else 1
    if profile == "swiftraj_yingtian":
        scale = yingtian_frame_interval(entry["filename"])
    with _records(entry["path"], root, profile) as (names, records, wide):
        indexes = {field: names.index(name) for field, name in mapping.items() if name in names}
        required = {"timestamp", "flow"} if direct else {"timestamp", "track", "x", "y"}
        if not required <= indexes.keys():
            raise ValueError(f'{entry["filename"]}: missing mappings for {", ".join(sorted(required-indexes.keys()))}')
        if request.vehicle_categories and "category" not in indexes:
            raise ValueError("Vehicle filtering requires a category column")
        if request.exclude_non_direct and (profile != "tumdot" or "interpolated" not in indexes):
            raise ValueError("Direct-only mode requires a known TUMDOT interpolation flag")
        categories = set(request.vehicle_categories)
        derive_acceleration = not direct and profile == "continuous_timelines"
        pending = []
        frames = []
        if not direct:
            db.execute("CREATE TABLE IF NOT EXISTS frames(t REAL PRIMARY KEY)")
        read = 0
        sql = "INSERT INTO supplied VALUES (?,?)" if direct else "INSERT INTO points VALUES (?,?,?,?,?,?,?)"
        if derive_acceleration:
            db.execute("CREATE TEMP TABLE velocity_points(track TEXT,t REAL,x REAL,y REAL,speed REAL,vx REAL,vy REAL)")
            sql = "INSERT INTO velocity_points VALUES (?,?,?,?,?,?,?)"
        for row in observations(records, wide):
            read += 1
            stamp = read_timestamp(row, indexes["timestamp"], profile)
            lower, upper = (-62_135_596_800, 253_402_300_000) if absolute else (-1e12, 1e12)
            if stamp is not None and lower <= stamp * scale + base < upper:
                stamp = stamp * scale + base
                if direct:
                    q = parse_number(row, indexes["flow"])
                    pending.append((stamp, q if q is not None and q >= 0 else None))
                elif point := trajectory_point(row, indexes, request):
                    frames.append((stamp,))
                    if (not categories or _observation(row, indexes["category"]) in categories) and (
                        not request.exclude_non_direct or parse_number(row, indexes["interpolated"]) == 0
                    ):
                        track, x, y, speed, acceleration, lateral = point
                        if derive_acceleration:
                            acceleration = parse_number(row, indexes.get("velocity_x"))
                            lateral = parse_number(row, indexes.get("velocity_y"))
                        pending.append((track, stamp, x, y, speed, acceleration, lateral))
            if read % CHUNK == 0:
                db.executemany(sql, pending)
                pending.clear()
                if not direct:
                    db.executemany("INSERT OR IGNORE INTO frames VALUES (?)", frames)
                    frames.clear()
                report(read)
        db.executemany(sql, pending)
        if not direct:
            db.executemany("INSERT OR IGNORE INTO frames VALUES (?)", frames)
        if derive_acceleration:
            _insert_accelerations(db, request.frame_seconds or CONTINUOUS_TIMELINES_FRAME_SECONDS)
    return read, absolute


def _insert_accelerations(db: sqlite3.Connection, frame_seconds: float) -> None:
    """Project backward velocity differences onto each vehicle's current heading."""
    ordered = db.execute("SELECT track,t,x,y,speed,vx,vy FROM velocity_points ORDER BY track,t")
    pending = []
    for _, track_rows in groupby(ordered, key=lambda row: row[0]):
        previous = None
        for stamp, tied in groupby(track_rows, key=lambda row: row[1]):
            first, *duplicates = islice(tied, 2)
            if duplicates:
                # Preserve the observations for flow; do not derive across an ambiguous frame.
                previous = None
                rows = chain((first, *duplicates), tied)  # noqa: B031 - continue after the lookahead.
                longitudinal = lateral = None
            else:
                rows = (first,)
                vx, vy = first[-2:]
                longitudinal = lateral = None
                if vx is None or vy is None:
                    previous = None
                else:
                    heading_speed = math.hypot(vx, vy)
                    if previous is not None and MIN_HEADING_SPEED <= heading_speed <= MAX_SPEED_METRES_PER_SECOND:
                        t0, vx0, vy0 = previous
                        elapsed = stamp - t0
                        if 0.5 * frame_seconds <= elapsed <= 1.5 * frame_seconds:
                            dx, dy = (vx - vx0) / elapsed, (vy - vy0) / elapsed
                            ux, uy = vx / heading_speed, vy / heading_speed
                            longitudinal, lateral = dx * ux + dy * uy, abs(dy * ux - dx * uy)
                    previous = (stamp, vx, vy) if heading_speed <= MAX_SPEED_METRES_PER_SECOND else None
            for row in rows:
                pending.append((*row[:5], longitudinal, lateral))
                if len(pending) >= CHUNK:
                    db.executemany("INSERT INTO points VALUES (?,?,?,?,?,?,?)", pending)
                    pending.clear()
    db.executemany("INSERT INTO points VALUES (?,?,?,?,?,?,?)", pending)
    db.execute("DROP TABLE velocity_points")


def read_timestamp(row: list[str], position: int, profile: str) -> float | None:
    if profile == "songdo":
        return songdo_clock_seconds(_observation(row, position) or "")
    stamp = parse_number(row, position)
    if profile == "swiftraj_yingtian" and stamp is not None and (stamp < 0 or not stamp.is_integer()):
        return None
    if profile == "continuous_timelines" and stamp is not None:
        # Vehicles in the same frame can differ in the last floating-point digits.
        return round(stamp, 6)
    return stamp


def trajectory_point(row: list[str], indexes: dict, request: FeatureFlowRequest) -> tuple | None:
    track = _observation(row, indexes["track"])
    x, y = (parse_number(row, indexes[axis]) for axis in ("x", "y"))
    if track is None or x is None or y is None:
        return None
    if request.line.coordinates == "geographic" and (abs(x) > 180 or abs(y) > 90):
        return None
    speed = parse_number(row, indexes.get("speed")) if request.speed_unit else None
    vx = speed
    vy = parse_number(row, indexes.get("speed_y"))
    if speed is not None and (request.columns.speed_y or "speed_y" in indexes):
        speed = math.hypot(speed, vy) if vy is not None else None
    if speed is not None and speed >= 0 and math.isfinite(speed):
        speed = speed / 3.6 if request.speed_unit == "km/h" else speed
        speed = speed if math.isfinite(speed) else None
    else:
        speed = None
    acceleration = parse_number(row, indexes.get("acceleration")) if request.acceleration_unit else None
    lateral = parse_number(row, indexes.get("lateral_acceleration")) if request.acceleration_unit else None
    if request.columns.acceleration_y or "acceleration_y" in indexes:
        ax, ay = acceleration, parse_number(row, indexes.get("acceleration_y"))
        velocity = math.hypot(vx, vy) if vx is not None and vy is not None else 0
        acceleration = None
        if ax is not None and ay is not None and velocity > 1e-9 and math.isfinite(velocity):
            dx, dy = vx / velocity, vy / velocity
            acceleration = ax * dx + ay * dy
            if lateral is None:
                lateral = -ax * dy + ay * dx
    scale = 3.6 if request.acceleration_unit == "km/h/s" else 1
    longitudinal = acceleration / scale if acceleration is not None and math.isfinite(acceleration) else None
    lateral_magnitude = abs(lateral) / scale if lateral is not None and math.isfinite(lateral) else None
    return track, x, y, speed, longitudinal, lateral_magnitude


def minute(stamp: float) -> int:
    return math.floor(stamp / SECONDS_PER_MINUTE)


def minute_label(bucket: int, absolute: bool) -> str:
    return datetime.fromtimestamp(bucket * SECONDS_PER_MINUTE, UTC).isoformat() if absolute else f"{bucket * 60} s"


def crossings(
    db: sqlite3.Connection, line: FeatureLine, max_gap: float = MAX_CROSSING_GAP_SECONDS,
    on_crossing: Callable[[str, str, float, float], None] | None = None,
) -> dict:
    # Same finite-segment, dead-band and continuity model as traffic flow preview;
    # stream points ordered by track on disk rather than loading a dataset DataFrame.
    ax, ay, sx, sy = line.projection()
    dx, dy = (line.b[0] - ax) * sx, (line.b[1] - ay) * sy
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or not 2 <= length <= 1000:
        raise ValueError("Counting line must be 2–1000 metres long")
    counts = defaultdict(lambda: {"positive": 0, "negative": 0, "events": [],
                                  "crossing_speed_sum": 0.0, "crossing_speed_samples": 0, "rejected": 0})
    ordered = db.execute("SELECT track,t,x,y,speed FROM points ORDER BY track,t")
    for track, track_rows in groupby(ordered, key=lambda row: row[0]):
        previous = None
        confirmed = None
        pending = None
        for stamp, tied in groupby(track_rows, key=lambda row: row[1]):
            _, _, x, y, speed = next(tied)
            if any(row[2:4] != (x, y) for row in tied):  # noqa: B031 - continue after consuming the first point.
                previous = None
                confirmed = pending = None
                continue
            x, y = (x - ax) * sx, (y - ay) * sy
            side = (dx * y - dy * x) / length
            point = (stamp, x, y, side, speed)
            if previous:
                elapsed = stamp - previous[0]
                if not 0 < elapsed <= max_gap or math.hypot(
                    x - previous[1], y - previous[2],
                ) > MAX_SPEED_METRES_PER_SECOND * elapsed:
                    if previous[3] * side < 0:
                        counts[minute(stamp)]["rejected"] += 1
                    confirmed = pending = None
                elif confirmed is not None and previous[3] != side and previous[3] * side <= 0:
                    position = intersection(previous, point, dx, dy)
                    pending = None
                    if position is not None:
                        fraction = (position[0] - previous[0]) / elapsed
                        before_speed = previous[4]
                        crossing_speed = (before_speed + (speed - before_speed) * fraction
                                          if before_speed is not None and speed is not None else None)
                        pending = (*position, crossing_speed)
            if abs(side) > DEAD_BAND_METRES:
                if confirmed is not None and side * confirmed < 0 and pending is not None:
                    when, crossing_x, crossing_y, crossing_speed = pending
                    direction = "positive" if side > 0 else "negative"
                    if on_crossing:
                        on_crossing(track, direction, when, stamp)
                    # Attribute a crossing to the minute it becomes observable.
                    # Backdating across a minute would leak a future observation.
                    bucket = counts[minute(stamp)]
                    bucket[direction] += 1
                    if crossing_speed is not None:
                        bucket["crossing_speed_sum"] += crossing_speed
                        bucket["crossing_speed_samples"] += 1
                    if len(bucket["events"]) < 8:
                        bucket["events"].append({"track": track, "direction": direction, "time": when,
                                                 "minute": minute(stamp),
                                                 "x": ax + crossing_x / sx, "y": ay + crossing_y / sy})
                confirmed, pending = side, None
            previous = point
    return counts


def intersection(previous: tuple, current: tuple, dx: float, dy: float) -> tuple | None:
    t0, x0, y0, _, _ = previous
    t1, x1, y1, _, _ = current
    dt = t1 - t0
    rx, ry = x1 - x0, y1 - y0
    denominator = rx * dy - ry * dx
    if not 0 < dt <= MAX_CROSSING_GAP_SECONDS or math.hypot(rx, ry) > MAX_SPEED_METRES_PER_SECOND * dt:
        return None
    if abs(denominator) <= 1e-9:
        return None
    t = (-x0 * dy + y0 * dx) / denominator
    u = (-x0 * ry + y0 * rx) / denominator
    if not 0 <= t <= 1 or not 0 <= u <= 1:
        return None
    return t0 + t * dt, x0 + t * rx, y0 + t * ry


def estimate_frame_interval(db: sqlite3.Connection, has_frames: bool) -> float | None:
    timestamps = "SELECT t FROM frames" if has_frames else "SELECT DISTINCT t FROM points"
    bins = db.execute(f"""
        WITH gaps AS (SELECT t - lag(t) OVER (ORDER BY t) AS gap FROM ({timestamps}))
        SELECT round(gap * 1000), count(*) FROM gaps WHERE gap > 0 GROUP BY 1 ORDER BY 1
    """).fetchall()
    total = sum(count for _, count in bins)
    if total < 30:
        return None
    running = 0
    for candidate, count in bins:
        running += count
        if running * 2 >= total:
            break
    if not 0 < candidate <= 1000:
        return None
    tolerance = max(1, candidate * .08)
    nearby = [(step, count) for step, count in bins if abs(step - candidate) <= tolerance]
    support = sum(count for _, count in nearby)
    return sum(step * count for step, count in nearby) / support / 1000 if support >= .8 * total else None


def coverage(db: sqlite3.Connection, frame_seconds: float | None, has_frames: bool) -> Iterator[tuple[int, bool]]:
    stamps = db.execute("SELECT t FROM frames ORDER BY t" if has_frames else "SELECT DISTINCT t FROM points ORDER BY t")
    for bucket, values in groupby(stamps, key=lambda row: minute(row[0])):
        first = last = next(values)[0]
        max_gap = first - bucket * 60
        frames = 1
        for (stamp,) in values:  # noqa: B031 - continue from the initial frame.
            max_gap = max(max_gap, stamp - last)
            last = stamp
            frames += 1
        max_gap = max(max_gap, (bucket + 1) * 60 - last)
        yield bucket, frame_seconds is not None and (
            frames * frame_seconds >= 59.9 and last - first + frame_seconds >= 59.9
            and max_gap <= 2.1 * frame_seconds + 1e-6
        )


TRAFFIC_FIELDS = (
    "traffic_flow", "flow_positive", "flow_negative", "vehicle_count",
    "avg_speed", "traffic_density", "avg_acceleration", "speed_std", "avg_lateral_acceleration_magnitude",
)
OUTPUT_FIELDS = (
    "dataset_id", "batch_id", "session_id", "location_id", "measurement_id", "measurement_line_id", "timestamp",
    *TRAFFIC_FIELDS, "coverage_status", "gap_end",
)


def aggregate(db: sqlite3.Connection, request: FeatureFlowRequest, session_id: str,
              line_id: str, absolute: bool,
              on_crossing: Callable[[str, str, float, float], None] | None = None) -> Iterator[dict]:
    common = {"session_id": session_id, "measurement_line_id": line_id, "absolute": absolute}
    empty = dict.fromkeys(TRAFFIC_FIELDS)
    if request.columns.flow:
        grouped = groupby(db.execute("SELECT t,q FROM supplied ORDER BY t"), key=lambda row: minute(row[0]))
        for bucket, minute_rows in grouped:
            stamp, value = next(minute_rows)
            duplicate = any(True for _ in minute_rows)
            q = value if not duplicate and abs(stamp - bucket * 60) < 1e-6 else None
            yield {**common, **empty, "minute": bucket, "timestamp": minute_label(bucket, absolute),
                   "traffic_flow": q, "coverage_status": "complete" if q is not None else "incomplete"}
        return

    has_frames = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'frames'").fetchone() is not None
    frame_seconds = request.frame_seconds or estimate_frame_interval(db, has_frames)
    max_gap = min(MAX_CROSSING_GAP_SECONDS, 1.5 * frame_seconds) if frame_seconds else MAX_CROSSING_GAP_SECONDS
    counts = crossings(db, request.line, max_gap, on_crossing)
    bounds = db.execute("SELECT min(x),max(x),min(y),max(y) FROM points").fetchone()
    visible = bounds[0] is not None and all(
        bounds[0] <= x <= bounds[1] and bounds[2] <= y <= bounds[3] for x, y in (request.line.a, request.line.b)
    )
    region = request.road_region
    region_visible = region is not None and bounds[0] is not None and (
        bounds[0] <= region[0] < region[2] <= bounds[1] and bounds[2] <= region[1] < region[3] <= bounds[3]
    )
    db.create_function("minute_bucket", 1, minute, deterministic=True)
    db.create_aggregate("speed_std", 1, SpeedDeviation)
    where = "x BETWEEN ? AND ? AND y BETWEEN ? AND ?" if region else "1"
    params = (region[0], region[2], region[1], region[3]) if region else ()
    per_vehicle = iter(db.execute(f"""
        SELECT bucket,count(*),avg(speed),avg(accel),count(speed),count(accel),speed_std(speed),avg(lateral)
        FROM (SELECT minute_bucket(t) bucket,track,avg(speed) speed,avg(accel) accel,avg(lateral) lateral
              FROM (SELECT t,track,avg(speed) speed,avg(acceleration) accel,avg(lateral_magnitude) lateral
                    FROM points WHERE {where} GROUP BY t,track)
              GROUP BY bucket,track)
        GROUP BY bucket ORDER BY bucket
    """, params))
    current = next(per_vehicle, None)
    density = {}
    if region_visible and request.road_length_m and request.confirm_coverage:
        stamps = "SELECT t FROM frames" if has_frames else "SELECT DISTINCT t FROM points"
        density = dict(db.execute(f"""
            WITH occupancy_frames AS (
                SELECT frames.t, minute_bucket(frames.t) AS bucket, coalesce(occupancy, 0) AS vehicles
                FROM ({stamps}) AS frames
                LEFT JOIN (SELECT t,count(DISTINCT track) occupancy FROM points WHERE {where} GROUP BY t) AS counts
                    ON frames.t = counts.t
            ), intervals AS (
                SELECT bucket, vehicles,
                       coalesce(lead(t) OVER within_minute, (bucket + 1) * 60) AS next_time,
                       row_number() OVER within_minute AS frame_number, t
                FROM occupancy_frames
                WINDOW within_minute AS (PARTITION BY bucket ORDER BY t)
            )
            SELECT bucket, sum(vehicles * (next_time - CASE WHEN frame_number = 1 THEN bucket * 60 ELSE t END)) / 60
            FROM intervals GROUP BY bucket
        """, params))
    for bucket, complete in coverage(db, frame_seconds, has_frames):
        count = counts.get(bucket, {"positive": 0, "negative": 0, "events": []})
        positive, negative = count["positive"], count["negative"]
        samples = count.get("crossing_speed_samples", 0)
        speed_sum = count.get("crossing_speed_sum", 0)
        selected_flow = positive + negative if request.direction == "both" else count[request.direction]
        location_observed = visible or positive + negative > 0
        covered = complete and location_observed
        zero_verified = visible and request.confirm_coverage
        status = ("outside_coverage" if not location_observed
                  else "unverified" if not frame_seconds or (covered and not selected_flow and not zero_verified)
                  else "complete" if covered
                  else "incomplete")
        if current and current[0] == bucket:
            _, vehicles, speed, accel, speed_n, accel_n, speed_std, lateral = current
            current = next(per_vehicle, None)
        else:
            vehicles, speed, accel, speed_n, accel_n, speed_std, lateral = 0, None, None, 0, 0, None, None
        yield {**common, "minute": bucket, "timestamp": minute_label(bucket, absolute),
               "traffic_flow": selected_flow if covered and (selected_flow or zero_verified) else None,
               "flow_positive": positive if covered and (positive or zero_verified) else None,
               "flow_negative": negative if covered and (negative or zero_verified) else None,
               "frame_seconds": frame_seconds,
               "observed_crossings": positive + negative if visible or positive + negative else None,
               "crossing_examples": count["events"],
               "observed_positive": positive, "observed_negative": negative,
               "crossing_speed_kmh": speed_sum * 3.6 / samples if samples else None,
               "crossing_speed_samples": samples, "crossing_speed_sum": speed_sum,
               "rejected_crossing_segments": count.get("rejected", 0),
               "coverage_status": status, "avg_speed": speed, "avg_acceleration": accel,
               "speed_std": speed_std,
               "avg_lateral_acceleration_magnitude": lateral,
               "speed_vehicle_count": speed_n, "acceleration_vehicle_count": accel_n,
               "vehicle_count": vehicles if vehicles or (covered and zero_verified and (not region or region_visible)) else None,
               "traffic_density": density[bucket] * 1000 / request.road_length_m
               if complete and bucket in density else None}


def with_gap_intervals(rows: Iterator[dict]) -> Iterator[dict]:
    """Represent unobserved runs without allocating a row for every absent minute."""
    previous = None
    for row in rows:
        if previous is not None and row["minute"] > previous + 1:
            start = previous + 1
            yield {**{key: row[key] for key in ("session_id", "measurement_line_id", "absolute")},
                   **dict.fromkeys(TRAFFIC_FIELDS), "minute": start, "coverage_status": "missing",
                   "timestamp": minute_label(start, row["absolute"]),
                   "minute_count": row["minute"] - start,
                   "gap_end": minute_label(row["minute"] - 1, row["absolute"])}
        yield row
        previous = row["minute"]
