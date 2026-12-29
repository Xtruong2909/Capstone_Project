"""Dataset-neutral descriptive profiling of CSV records; no transformation of source files."""

import csv
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from itertools import chain
from pathlib import Path

from app.services.dataset_preview_service import _csv_dialect, _detect_csv_header
from app.services.dataset_review_service import _bounded_lines, _column_names
from app.services.raw_recording_service import parse_raw_recording, yingtian_frame_interval
from app.services.storage_service import open_dataset_csv

INTEGER = re.compile(r"[+-]?\d+")
DECIMAL_CODE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
NULLS = {"", "null", "none", "nan", "na", "n/a"}
CHUNK = 4096
TRACK_LIMIT = 8
POINT_LIMIT = 160
CATEGORY_LIMIT = 500


@dataclass(frozen=True)
class FieldSpec:
    type: str
    meaning: str
    group: str
    unit: str | None = None
    codes: frozenset[str] | None = None


PNEUMA = {
    "track_id": FieldSpec("integer", "Track ID", "Identifier"),
    "type": FieldSpec("string", "Vehicle class", "Vehicle Category"),
    "traveled_d": FieldSpec("float", "Track travel distance", "Position", "m"),
    "avg_speed": FieldSpec("float", "Track average speed", "Velocity", "km/h"),
    "lat": FieldSpec("float", "Latitude", "Position", "°"),
    "lon": FieldSpec("float", "Longitude", "Position", "°"),
    "speed": FieldSpec("float", "Speed", "Velocity", "km/h"),
    "lon_acc": FieldSpec("float", "Longitudinal acceleration", "Acceleration", "m/s²"),
    "lat_acc": FieldSpec("float", "Lateral acceleration", "Acceleration", "m/s²"),
    "time": FieldSpec("float", "Relative time", "Time", "s"),
}
TUMDOT = {
    "timestamp": FieldSpec("float", "Relative time", "Time", "s"),
    "track_id": FieldSpec("integer", "Track ID", "Identifier", "No unit"),
    "category": FieldSpec("integer", "Vehicle class code", "Vehicle Category", "No unit"),
    # Kutsch et al., 2024, Dataset Description (DOI 10.1007/s42421-024-00101-5).
    "interpolated": FieldSpec("boolean", "Interpolated observation", "Data Quality", "No unit",
                              codes=frozenset({"0", "1"})),
    **{
        f"{field}_{axis}": FieldSpec("float", meaning, group, unit)
        for field, meaning, group, unit in (
            ("translation", "Source position", "Position", "m"),
            ("dimension", "Object dimension", "Dimension", "m"),
            ("rotation", "Rotation vector component", "Rotation", None),
            ("velocity", "Velocity component", "Velocity", "m/s"),
            ("acceleration", "Acceleration component", "Acceleration", "m/s²"),
        )
        for axis in "xyz"
    },
}
SONGDO = {
    "vehicle_id": FieldSpec("integer", "Track ID", "Identifier"),
    "local_time": FieldSpec("string", "Korean local time", "Time", "HH:mm:ss.SSS (KST)"),
    "drone_id": FieldSpec("integer", "Drone ID", "Identifier"),
    "ortho_x": FieldSpec("float", "Orthophoto X", "Position", "px"),
    "ortho_y": FieldSpec("float", "Orthophoto Y", "Position", "px"),
    "local_x": FieldSpec("float", "Projected X", "Position", "m"),
    "local_y": FieldSpec("float", "Projected Y", "Position", "m"),
    "latitude": PNEUMA["lat"],
    "longitude": PNEUMA["lon"],
    "vehicle_length": FieldSpec("float", "Vehicle length", "Dimension", "m"),
    "vehicle_width": FieldSpec("float", "Vehicle width", "Dimension", "m"),
    "vehicle_class": FieldSpec("integer", "Vehicle class code", "Vehicle Category"),
    "vehicle_speed": PNEUMA["speed"],
    "vehicle_acceleration": FieldSpec("float", "Acceleration derived from speed", "Acceleration", "m/s²"),
    "road_section": FieldSpec("string", "Road section ID", "Identifier"),
    "lane_number": FieldSpec("integer", "Lane number", "Identifier"),
    "visibility": FieldSpec("boolean", "Full visibility flag", "Data Quality"),
    "is_interpolated": TUMDOT["interpolated"],
}
SONGDO_CLOCK = re.compile(r"([01]\d|2[0-3]):([0-5]\d):([0-5]\d(?:\.\d{1,6})?)")
KST = timezone(timedelta(hours=9))
CONTINUOUS_TIMELINES_AXES = ("x_glob_UTM32N", "y_glob_UTM32N")
CONTINUOUS_TIMELINES_FRAME_SECONDS = 1001 / 30000


def songdo_clock_seconds(value: str) -> float | None:
    match = SONGDO_CLOCK.fullmatch(value)
    return int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]) if match else None


@dataclass(frozen=True)
class Profile:
    fields: dict[str, FieldSpec]
    time: str | None = None
    track: str | None = None
    category: str | None = None
    axes: tuple[str, ...] = ()
    interpolation: str | None = None
    crs: str | None = None
    category_codes: frozenset[str] | None = None
    typical_step_seconds: float | None = None
    unique_track_timestamp: bool = False
    missing_tokens: frozenset[str] = frozenset()


PROFILES = {
    "pneuma": Profile(PNEUMA, "time", "track_id", "type", ("lon", "lat"),
                      crs="WGS 84 (EPSG:4326)", unique_track_timestamp=True),
    "tumdot": Profile(TUMDOT, "timestamp", "track_id", "category",
                      ("translation_x", "translation_y", "translation_z"), "interpolated"),
    "songdo": Profile(SONGDO, "local_time", "vehicle_id", "vehicle_class", ("longitude", "latitude"),
                      crs="WGS 84 (EPSG:4326)"),
    "continuous_timelines": Profile({
        "timestep": FieldSpec("float", "Relative time", "Time", "s"),
        "track_id": FieldSpec("string", "Track ID", "Identifier"),
        "category": FieldSpec("string", "Vehicle class", "Vehicle Category"),
        "abs_velocity": FieldSpec("float", "Speed", "Velocity", "m/s"),
        "vel_x_glob": FieldSpec("float", "Global X velocity", "Velocity", "m/s"),
        "vel_y_glob": FieldSpec("float", "Global Y velocity", "Velocity", "m/s"),
        **{axis.lower(): FieldSpec("float", axis, "Position", "m") for axis in CONTINUOUS_TIMELINES_AXES},
    }, "timestep", "track_id", "category", tuple(axis.lower() for axis in CONTINUOUS_TIMELINES_AXES),
        crs="WGS 84 / UTM zone 32N (EPSG:32632)", typical_step_seconds=CONTINUOUS_TIMELINES_FRAME_SECONDS),
}


YINGTIAN_UNDERSTANDING = Profile({
    "vehicle_id": FieldSpec("integer", "Track ID", "Identifier", "No unit"),
    "vehicle_class": FieldSpec("string", "Vehicle class", "Vehicle Category", "No unit"),
    "vehicle_width": FieldSpec("float", "Vehicle width", "Dimension", "m"),
    "vehicle_length": FieldSpec("float", "Vehicle length", "Dimension", "m"),
    "frame_index": FieldSpec("integer", "Frame index", "Time", "frame"),
    "frenet_s": FieldSpec("float", "Frenet position s", "Position", "m"),
    "frenet_d": FieldSpec("float", "Frenet position d", "Position", "m"),
    "frenet_s_speed": FieldSpec("float", "Frenet velocity s", "Velocity", "m/s"),
    "frenet_d_speed": FieldSpec("float", "Frenet velocity d", "Velocity", "m/s"),
    "frenet_s_accel": FieldSpec("float", "Frenet acceleration s", "Acceleration", "m/s²"),
    "frenet_d_accel": FieldSpec("float", "Frenet acceleration d", "Acceleration", "m/s²"),
    "lane_id": FieldSpec("integer", "Lane ID", "Identifier", "No unit"),
    "pixel_x": FieldSpec("float", "Image X", "Position", "px"),
    "pixel_y": FieldSpec("float", "Image Y", "Position", "px"),
    "ground_x": FieldSpec("float", "Ground X", "Position", "m"),
    "ground_y": FieldSpec("float", "Ground Y", "Position", "m"),
    "pixel_corners": FieldSpec("string", "Vehicle corners in image", "Position", "px"),
    "ground_corners": FieldSpec("string", "Vehicle corners on ground", "Position", "m"),
    "is_imputed": FieldSpec("boolean", "Imputed observation", "Data Quality", "No unit"),
}, "frame_index", "vehicle_id", "vehicle_class", ("ground_x", "ground_y"), "is_imputed",
    crs="Local ground coordinates (m)")


def select_profile(source: str, drone_id: str | None) -> str:
    # Ingestion reserves this identifier for the original TUMDOT-MUC parts.
    if drone_id == "muc":
        return "tumdot"
    if source.strip().lower() == "songdo" or (drone_id or "").startswith("songdo-"):
        return "songdo"
    if source.strip().lower() in {"pneuma", "pneuam", "pneuma uav swarm"}:
        return "pneuma"
    if source.strip().lower() in {"tumdot-ing", "continuous timelines"}:
        return "continuous_timelines"
    if source.strip().lower() == "swiftraj-yingtian":
        return "swiftraj_yingtian"
    return "generic"


def _finite(value: str) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def _type(value: str) -> str:
    if INTEGER.fullmatch(value):
        return "integer"
    if _finite(value) is not None:
        return "float"
    if value.lower() in {"true", "false"}:
        return "boolean"
    return "string"


def binary_code(value: str, *, allow_unknown: bool = False) -> str | None:
    """Read an exact numeric binary code without float rounding or truthiness."""
    if value in {"0", "1"} or (allow_unknown and value == "2"):
        return value
    if len(value) > 128 or not DECIMAL_CODE.fullmatch(value):
        return None
    try:
        number = Decimal(value)
        if number == 0:
            return "0"
        if number == 1:
            return "1"
        if allow_unknown and number == 2:
            return "2"
    except InvalidOperation:
        pass
    return None


def _valid(value: str, spec: FieldSpec, name: str) -> bool:
    if spec is SONGDO["local_time"]:
        return songdo_clock_seconds(value) is not None
    if spec.codes is not None:
        return binary_code(value) in spec.codes
    if spec.type == "integer":
        return INTEGER.fullmatch(value) is not None and (name != "frame_index" or not value.startswith("-"))
    if spec.type == "boolean":
        return value.lower() in {"0", "1", "true", "false"}
    if spec.type != "float":
        return True
    number = _finite(value)
    if number is None:
        return False
    if name in ("lat", "latitude"):
        return -90 <= number <= 90
    if name in ("lon", "longitude"):
        return -180 <= number <= 180
    return True


def unknown_interpolation(value: str, spec: FieldSpec) -> bool:
    return spec is TUMDOT["interpolated"] and binary_code(value, allow_unknown=True) == "2"


@contextmanager
def _records(stored_path: str, root: Path, profile_key: str) -> Iterator[
    tuple[list[str], Iterator[list[str]], bool]
]:
    # One S3/local stream is open at a time.
    with open_dataset_csv(stored_path, upload_root=root) as source:
        lines = _bounded_lines(source)
        first_line = next(lines, "")
        reader = csv.reader(chain([first_line], lines), _csv_dialect(first_line[:65536]), strict=True)
        first = next(reader, [])
        second = next(reader, None)
        expected = list(PNEUMA)
        first_names = [value.strip().lower() for value in first[:len(expected)]]
        wide_header = profile_key == "pneuma" and first_names == expected
        # Legacy pNEUMA files can have no header: recognize the trajectory layout,
        # requiring an integer ID, text category and a complete six-field point.
        wide_no_header = (
            profile_key == "pneuma" and len(first) >= 10
            and INTEGER.fullmatch(first[0].strip()) and _type(first[1].strip()) == "string"
            and all(_finite(value.strip()) is not None for value in first[2:10])
        )
        wide = bool(wide_header or wide_no_header)
        has_header, _ = _detect_csv_header(first, [second] if second else [])
        has_header = wide_header if wide else has_header
        width = min(512, len(first) if has_header else max(len(first), len(second or [])))
        names = expected if wide else _column_names(first if has_header else None, width, 0)
        yield names, chain([] if has_header else [first], [second] if second is not None else [], reader), wide


def _time_summary(db: sqlite3.Connection, start: datetime | None) -> dict:
    low, high, count = db.execute("SELECT min(t),max(t),count(*) FROM times").fetchone()
    step = None
    gaps = None
    if count > 1:
        # The temporary table is disk-backed, including the sort of positive deltas.
        db.execute("""CREATE TEMP TABLE deltas AS
            SELECT round(t - lag(t) OVER (ORDER BY t), 9) AS dt FROM times""")
        lower = (count - 2) // 2
        length = 1 if (count - 1) % 2 else 2
        step = db.execute("""SELECT avg(dt) FROM (
            SELECT dt FROM deltas WHERE dt IS NOT NULL ORDER BY dt LIMIT ? OFFSET ?)""",
            (length, lower)).fetchone()[0]
        if step and step > 0:
            gaps = db.execute("SELECT count(*) FROM deltas WHERE dt > ?", (1.5 * step,)).fetchone()[0]
    def absolute(value: float | None) -> str | None:
        if start is None or value is None:
            return None
        try:
            return (start.astimezone(UTC) + timedelta(seconds=value)).isoformat()
        except (OverflowError, ValueError):
            return None
    return {
        "minimum": low, "maximum": high, "duration_seconds": high - low if count else None,
        "distinct_timestamps": count, "step_seconds": step, "frequency_hz": 1 / step if step else None,
        "gaps": gaps, "absolute_start": absolute(low), "absolute_end": absolute(high),
    }


def analyze_session(
    path: str, *, root: Path, sqlite_path: Path, profile_key: str,
    scheduled_start: datetime | None, progress: Callable[[int], None] = lambda _: None,
    mapped_columns: dict[str, str] | None = None, filename: str | None = None,
) -> dict:
    yingtian = profile_key == "swiftraj_yingtian"
    profile = YINGTIAN_UNDERSTANDING if yingtian else PROFILES.get(profile_key, Profile({}))
    frame_seconds = yingtian_frame_interval(filename or Path(path).name) if yingtian else 1
    with _records(path, root, profile_key) as (names, records, wide):
        # For an unprofiled upload, a saved mapping may establish semantics, not units.
        aliases = {name: (name if profile_key == "songdo" or yingtian else (mapped_columns or {}).get(name, name)).lower()
                   for name in names}
        fields = dict(profile.fields)
        if profile_key == "generic" and mapped_columns:
            canonical = {**PNEUMA, **TUMDOT}
            fields = {target: FieldSpec(canonical[target].type, canonical[target].meaning,
                                        canonical[target].group)
                      for target in mapped_columns.values() if target in canonical}
            profile = Profile(fields, track="track_id", category="category")
            # A renamed timestamp cannot prove seconds, time origin or coordinate units.
        specs = {name: fields[name_alias] for name, name_alias in aliases.items() if name_alias in fields}
        semantic = {
            target: next((name for name, label in aliases.items() if label == target and name in specs), None)
            for target in (profile.time, profile.track, profile.category, profile.interpolation, *profile.axes)
        }
        counters = {name: Counter() for name in names}
        bounds: dict[str, list[float]] = {}
        trajectories: dict[str, list[dict]] = {}
        object_ids: set[str] = set()
        category_tracks: set[tuple[str, str]] = set()
        categories: Counter = Counter()
        timestamps: set[float] = set()
        raw_rows = observations = malformed = interpolated = interpolation_valid = 0
        with closing(sqlite3.connect(sqlite_path)) as db:
            db.execute("PRAGMA temp_store=FILE")
            db.executescript("""
                CREATE TABLE times(t REAL PRIMARY KEY);
                CREATE TABLE tracks(id TEXT PRIMARY KEY);
                CREATE TABLE categories(category TEXT PRIMARY KEY, records INTEGER NOT NULL);
                CREATE TABLE category_tracks(category TEXT, id TEXT, PRIMARY KEY(category,id));
            """)

            def flush() -> None:
                db.executemany("INSERT OR IGNORE INTO times VALUES (?)", ((t,) for t in timestamps))
                db.executemany("INSERT OR IGNORE INTO tracks VALUES (?)", ((i,) for i in object_ids))
                db.executemany("INSERT OR IGNORE INTO category_tracks VALUES (?,?)", category_tracks)
                db.executemany("""INSERT INTO categories VALUES (?,?)
                    ON CONFLICT(category) DO UPDATE SET records=records+excluded.records""", categories.items())
                timestamps.clear()
                object_ids.clear()
                category_tracks.clear()
                categories.clear()
                db.commit()

            for values in records:
                if not any(value.strip() for value in values):
                    continue
                raw_rows += 1
                if raw_rows % CHUNK == 0:
                    progress(raw_rows)
                if wide:
                    while len(values) > 10 and (len(values) - 4) % 6 and not values[-1].strip():
                        values.pop()
                    if len(values) < 10 or (len(values) - 4) % 6:
                        malformed += 1
                    chunks = (values[:4] + values[i:i + 6] for i in range(4, len(values), 6))
                else:
                    malformed += int(len(values) != len(names))
                    chunks = (values,)
                for values_for_row in chunks:
                    observations += 1
                    good = {}
                    for index, name in enumerate(names):
                        value = values_for_row[index].strip() if index < len(values_for_row) else ""
                        counter = counters[name]
                        if value.lower() in NULLS:
                            counter["missing"] += 1
                        elif name in specs and unknown_interpolation(value, specs[name]):
                            counter["unknown"] += 1
                            counter["boolean"] += 1
                        elif name in specs and not _valid(value, specs[name], aliases[name]):
                            counter["invalid"] += 1
                        else:
                            counter["valid"] += 1
                            spec = specs.get(name)
                            kind = spec.type if spec and spec.type in ("boolean", "string") else _type(value)
                            counter[kind] += 1
                            good[name] = value
                    track = good.get(semantic.get(profile.track))
                    category = good.get(semantic.get(profile.category))
                    timestamp = good.get(semantic.get(profile.time))
                    stamp = None
                    if timestamp is not None:
                        stamp = songdo_clock_seconds(timestamp) if profile_key == "songdo" else float(timestamp) * frame_seconds
                    if stamp is not None:
                        timestamps.add(stamp)
                    if track is not None:
                        object_ids.add(track)
                    if category is not None:
                        categories[category] += 1
                        if track is not None:
                            category_tracks.add((category, track))
                    flag = good.get(semantic.get(profile.interpolation))
                    if flag is not None:
                        interpolation_valid += 1
                        interpolated += int(binary_code(flag) == "1" or flag.lower() == "true")
                    coordinates = []
                    for axis in profile.axes:
                        value = good.get(semantic.get(axis))
                        coord = float(value) if value is not None else None
                        coordinates.append(coord)
                        if coord is not None:
                            axis_bounds = bounds.setdefault(axis, [coord, coord])
                            axis_bounds[0] = min(axis_bounds[0], coord)
                            axis_bounds[1] = max(axis_bounds[1], coord)
                    if (track is not None and len(coordinates) >= 2
                            and all(coord is not None for coord in coordinates[:2])):
                        if track not in trajectories and len(trajectories) < TRACK_LIMIT:
                            trajectories[track] = []
                        points = trajectories.get(track)
                        if points is not None and len(points) < POINT_LIMIT:
                            points.append({"x": coordinates[0], "y": coordinates[1], "time": stamp})
                    if observations % CHUNK == 0:
                        flush()
            flush()
            start = scheduled_start if profile_key == "pneuma" or yingtian else None
            if profile_key == "songdo":
                metadata = parse_raw_recording(filename or Path(path).name)
                if metadata and metadata.recording_date:
                    start = datetime.combine(metadata.recording_date, datetime.min.time(), KST)
            time = _time_summary(db, start)
            category_count = db.execute("SELECT count(*) FROM categories").fetchone()[0]
            category_rows = db.execute("""
                SELECT category, records, (SELECT count(*) FROM category_tracks t WHERE t.category=c.category)
                FROM categories c ORDER BY records DESC,category LIMIT ?""", (CATEGORY_LIMIT,)).fetchall()
            objects = db.execute("SELECT count(*) FROM tracks").fetchone()[0]

        progress(raw_rows)
        columns = []
        for name, counter in counters.items():
            observed = {kind for kind in ("integer", "float", "boolean", "string") if counter[kind]}
            inferred = ("unknown" if not observed else "integer" if observed == {"integer"}
                        else "float" if observed <= {"integer", "float"}
                        else "boolean" if observed == {"boolean"} else "string")
            spec = specs.get(name)
            columns.append({
                "name": name, "type": inferred,
                "meaning": spec.meaning if spec else None, "unit": spec.unit if spec else None,
                "group": spec.group if spec else "Other", "valid": counter["valid"],
                "invalid": counter["invalid"], "missing": counter["missing"], "unknown": counter["unknown"],
            })
        return {
            "rows": raw_rows, "observations": observations, "malformed_rows": malformed,
            "columns": columns, "track_count": objects if semantic.get(profile.track) else None,
            "category_count": category_count if semantic.get(profile.category) else None,
            "categories": [{"category": k, "records": n,
                            "tracks": tracks if semantic.get(profile.track) else None}
                           for k, n, tracks in category_rows],
            "category_truncated": category_count > CATEGORY_LIMIT,
            "time": time if semantic.get(profile.time) else None,
            "crs": profile.crs if bounds else None, "bounds": bounds,
            "axis_labels": list(profile.axes[:2]),
            "trajectories": [{"track_id": track, "points": sorted(
                points, key=lambda p: p["time"] if p["time"] is not None else 0,
            )} for track, points in trajectories.items()],
            "interpolated": ({"records": interpolated, "valid_flags": interpolation_valid,
                              **{key: counters[semantic[profile.interpolation]][key]
                                 for key in ("unknown", "missing", "invalid")
                                 if counters[semantic[profile.interpolation]][key]},
                              "ratio": interpolated / interpolation_valid if interpolation_valid else None}
                             if semantic.get(profile.interpolation) else None),
        }
