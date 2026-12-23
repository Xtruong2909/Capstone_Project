"""Canonical trajectory schema registry, alias auto-detection, and unit helpers.

Single source of truth reused across Preview, Column Mapping, Data Quality,
Canonical Parquet v2 Normalization, and Traffic Flow / Aggregation.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from app.services.recording_time_service import (
    infer_timezone_from_coordinates,
    recording_start_from_filename,
)

CANONICAL_SCHEMA_VERSION = "2.0"
CANONICAL_SPEED_UNIT = "km/h"

SPEED_UNIT_TO_KMH: dict[str, float] = {
    "km/h": 1.0,
    "kmh": 1.0,
    "kph": 1.0,
    "derived_kmh": 1.0,
    "m/s": 3.6,
    "ms": 3.6,
    "derived_ms": 3.6,
    "mph": 1.609344,
    "ft/s": 1.09728,
    "fps": 1.09728,
}


@dataclass(frozen=True)
class CanonicalField:
    name: str
    data_type: str
    unit: str | None
    required: bool
    group: str
    description: str
    aliases: tuple[str, ...]


CANONICAL_FIELDS: tuple[CanonicalField, ...] = (
    CanonicalField(
        name="track_id",
        data_type="int64 | string",
        unit=None,
        required=True,
        group="identity",
        description="Unique vehicle or object trajectory identifier within a session",
        aliases=(
            "track_id", "trackid", "vehicle_id", "vehicleid", "veh_id", "vehid",
            "object_id", "objectid", "agent_id", "agentid", "id", "tid", "car_id",
            "participant_id", "traj_id", "trajectory_id", "uid",
        ),
    ),
    CanonicalField(
        name="vehicle_type",
        data_type="string",
        unit=None,
        required=False,
        group="identity",
        description="Vehicle or road-user class label (e.g. Car, Bus, Motorcycle, Truck)",
        aliases=(
            "vehicle_type", "vehicletype", "veh_type", "type", "class", "vehicle_class",
            "category", "obj_class", "object_class", "label", "class_name", "v_class",
            "user_type", "agent_type", "mode", "kind",
        ),
    ),
    CanonicalField(
        name="time",
        data_type="float64",
        unit="s",
        required=True,
        group="temporal",
        description="Observation timestamp normalized to seconds (relative or Unix epoch)",
        aliases=(
            "time", "timestamp", "timestamp_s", "timestamp_sec", "timestamp_ms",
            "timestamp_us", "timestamp_ns", "time_s", "time_ms", "ts", "datetime",
            "date_time", "event_time", "recorded_at", "global_time", "local_time",
            "time_of_day", "epoch", "epoch_ms", "t", "frame", "frame_id", "frame_index",
        ),
    ),
    CanonicalField(
        name="lat",
        data_type="float64",
        unit="deg",
        required=False,
        group="spatial_wgs84",
        description="WGS84 latitude in decimal degrees [-90, 90]",
        aliases=(
            "lat", "latitude", "y_wgs84", "gps_lat", "lat_deg", "vehicle_lat", "pos_lat",
        ),
    ),
    CanonicalField(
        name="lon",
        data_type="float64",
        unit="deg",
        required=False,
        group="spatial_wgs84",
        description="WGS84 longitude in decimal degrees [-180, 180]",
        aliases=(
            "lon", "lng", "longitude", "long", "x_wgs84", "gps_lon", "gps_lng",
            "lon_deg", "vehicle_lon", "pos_lon", "pos_lng",
        ),
    ),
    CanonicalField(
        name="x",
        data_type="float64",
        unit="m",
        required=False,
        group="spatial_local",
        description="Local Cartesian X coordinate in meters",
        aliases=(
            "x", "pos_x", "x_pos", "xcenter", "x_center", "translation_x",
            "local_x", "utm_x", "easting", "cx", "x_m",
        ),
    ),
    CanonicalField(
        name="y",
        data_type="float64",
        unit="m",
        required=False,
        group="spatial_local",
        description="Local Cartesian Y coordinate in meters",
        aliases=(
            "y", "pos_y", "y_pos", "ycenter", "y_center", "translation_y",
            "local_y", "utm_y", "northing", "cy", "y_m",
        ),
    ),
    CanonicalField(
        name="z",
        data_type="float64",
        unit="m",
        required=False,
        group="spatial_local",
        description="Elevation or local Z coordinate in meters",
        aliases=("z", "pos_z", "translation_z", "altitude", "alt", "elevation", "z_m"),
    ),
    CanonicalField(
        name="speed",
        data_type="float64",
        unit="km/h",
        required=False,
        group="kinematics",
        description="Instantaneous scalar speed normalized to km/h",
        aliases=(
            "speed", "velocity", "vel", "v", "v_vel", "speed_kmh", "speed_kph",
            "speed_ms", "speed_mps", "speed_mph", "speed_fps", "inst_speed",
            "current_speed", "veh_speed", "vehicle_speed", "v_kmh", "v_ms",
        ),
    ),
    CanonicalField(
        name="avg_speed",
        data_type="float64",
        unit="km/h",
        required=False,
        group="kinematics",
        description="Track-level average speed in km/h",
        aliases=("avg_speed", "average_speed", "mean_speed", "avgspeed"),
    ),
    CanonicalField(
        name="traveled_d",
        data_type="float64",
        unit="m",
        required=False,
        group="kinematics",
        description="Cumulative traveled distance along the track in meters",
        aliases=("traveled_d", "distance", "traveled_distance", "dist", "total_distance"),
    ),
    CanonicalField(
        name="lon_acc",
        data_type="float64",
        unit="m/s^2",
        required=False,
        group="kinematics",
        description="Longitudinal acceleration (m/s^2)",
        aliases=(
            "lon_acc", "longitudinal_acceleration", "ax", "acc_x", "xacceleration",
            "lon_acceleration", "accel_lon", "a_lon",
        ),
    ),
    CanonicalField(
        name="lat_acc",
        data_type="float64",
        unit="m/s^2",
        required=False,
        group="kinematics",
        description="Lateral acceleration (m/s^2)",
        aliases=(
            "lat_acc", "lateral_acceleration", "ay", "acc_y", "yacceleration",
            "lat_acceleration", "accel_lat", "a_lat",
        ),
    ),
    CanonicalField(
        name="heading",
        data_type="float64",
        unit="deg",
        required=False,
        group="kinematics",
        description="Heading / yaw orientation angle",
        aliases=("heading", "yaw", "orientation", "bearing", "course", "angle", "rotation_z"),
    ),
    CanonicalField(
        name="length",
        data_type="float64",
        unit="m",
        required=False,
        group="geometry",
        description="Vehicle bounding-box length in meters",
        aliases=("length", "veh_length", "vehicle_length", "box_length", "dimension_x", "l"),
    ),
    CanonicalField(
        name="width",
        data_type="float64",
        unit="m",
        required=False,
        group="geometry",
        description="Vehicle bounding-box width in meters",
        aliases=("width", "veh_width", "vehicle_width", "box_width", "dimension_y", "w"),
    ),
)

CANONICAL_FIELD_BY_NAME: dict[str, CanonicalField] = {f.name: f for f in CANONICAL_FIELDS}
VELOCITY_X_ALIASES = frozenset({"vx", "vel_x", "velocity_x", "xvelocity", "speed_x"})
VELOCITY_Y_ALIASES = frozenset({"vy", "vel_y", "velocity_y", "yvelocity", "speed_y"})
PNEUMA_HEADERS = (
    "track_id", "type", "traveled_d", "avg_speed",
    "lat", "lon", "speed", "lon_acc", "lat_acc", "time",
)


def _normalize_token(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _compact_token(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.strip().lower())


def speed_to_kmh_factor(source_speed_unit: str | None) -> float:
    """Return multiplication factor converting ``source_speed_unit`` to km/h."""
    key = (source_speed_unit or "km/h").strip().lower()
    return SPEED_UNIT_TO_KMH.get(key, 1.0)


def canonical_field_specs() -> list[dict[str, Any]]:
    """Serialize canonical fields for API responses and Frontend selectors."""
    return [
        {
            "name": field.name,
            "data_type": field.data_type,
            "unit": field.unit,
            "required": field.required,
            "group": field.group,
            "description": field.description,
        }
        for field in CANONICAL_FIELDS
    ]


def _numeric_samples(rows: list[dict[str, Any]], column: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        raw = row.get(column)
        if raw is None or raw == "":
            continue
        try:
            num = float(raw)
            if math.isfinite(num):
                values.append(num)
        except (TypeError, ValueError):
            continue
    return values


def _match_canonical_field(col_name: str) -> tuple[str | None, float, str | None]:
    token = _normalize_token(col_name)
    compact = _compact_token(col_name)
    # Exact canonical name match.
    for field in CANONICAL_FIELDS:
        if token == field.name or compact == _compact_token(field.name):
            return field.name, 1.0, f"Exact canonical match for '{field.name}'"
    # Exact alias match.
    for field in CANONICAL_FIELDS:
        for alias in field.aliases:
            if token == _normalize_token(alias) or compact == _compact_token(alias):
                return field.name, 0.92, f"Matched known alias '{alias}' -> '{field.name}'"
    # Substring / token hint fallback for common compound headers.
    tokens = set(token.split("_"))
    if "latitude" in token or (tokens & {"lat"} and not (tokens & {"acc", "accel", "acceleration"})):
        return "lat", 0.72, "Inferred latitude from column name"
    if "longitude" in token or (tokens & {"lon", "lng"} and not (tokens & {"acc", "accel", "acceleration"})):
        return "lon", 0.72, "Inferred longitude from column name"
    if tokens & {"track", "veh", "vehicle", "agent"} and tokens & {"id", "uid", "num"}:
        return "track_id", 0.72, "Inferred track identifier from column name"
    if tokens & {"timestamp", "datetime", "time"} and not (tokens & {"travel", "dwell", "wait"}):
        return "time", 0.7, "Inferred timestamp from column name"
    if tokens & {"speed", "velocity"} and not (tokens & {"avg", "mean", "x", "y", "z", "limit"}):
        return "speed", 0.68, "Inferred speed from column name"
    if tokens & {"vehicle", "veh", "object", "obj"} and tokens & {"type", "class", "category"}:
        return "vehicle_type", 0.72, "Inferred vehicle class from column name"
    return None, 0.0, None


def detect_trajectory_layout(headers: list[str]) -> str:
    """Classify a header list into pneuma_trajectory, tidy_trajectory, or generic_tabular."""
    lower = tuple(h.strip().lower() for h in headers)
    if len(lower) >= len(PNEUMA_HEADERS) and lower[: len(PNEUMA_HEADERS)] == PNEUMA_HEADERS:
        return "pneuma_trajectory"
    roles: set[str] = set()
    has_vx = has_vy = False
    for header in headers:
        tok = _normalize_token(header)
        if tok in VELOCITY_X_ALIASES:
            has_vx = True
        if tok in VELOCITY_Y_ALIASES:
            has_vy = True
        target, conf, _ = _match_canonical_field(header)
        if target and conf >= 0.7:
            roles.add(target)
    has_coords = ({"lat", "lon"} <= roles) or ({"x", "y"} <= roles)
    if "track_id" in roles and "time" in roles and has_coords:
        return "tidy_trajectory"
    if "track_id" in roles and (has_coords or (has_vx and has_vy)):
        return "tidy_trajectory"
    return "generic_tabular"


def _detect_speed_unit(
    source_speed_col: str | None,
    vx_col: str | None,
    vy_col: str | None,
    sample_rows: list[dict[str, Any]],
) -> str:
    if source_speed_col:
        tok = _normalize_token(source_speed_col)
        if any(k in tok for k in ("mph",)):
            return "mph"
        if any(k in tok for k in ("fps", "ft_s", "ftps")):
            return "ft/s"
        if any(k in tok for k in ("kmh", "kph", "km_h")):
            return "km/h"
        if tok.endswith("_ms") or "_ms_" in tok or any(k in tok for k in ("mps", "m_s", "velocity")):
            return "m/s"
        samples = _numeric_samples(sample_rows, source_speed_col)
        if samples and max(samples) <= 45.0:
            # Heuristic only when unit isn't declared in header.
            return "km/h"
        return "km/h"
    if vx_col and vy_col:
        return "derived_ms"
    return "km/h"


def _detect_time_unit(source_time_col: str | None, sample_rows: list[dict[str, Any]]) -> str:
    if not source_time_col:
        return "auto"
    tok = _normalize_token(source_time_col)
    if "frame" in tok:
        return "frame"
    if tok.endswith("_ns") or "nanosec" in tok:
        return "nanoseconds"
    if tok.endswith("_us") or "microsec" in tok:
        return "microseconds"
    if tok.endswith("_ms") or "millisec" in tok:
        return "milliseconds"
    if "datetime" in tok or "iso" in tok:
        return "iso"
    # Inspect sample values.
    non_empty = [
        str(row.get(source_time_col)).strip()
        for row in sample_rows
        if row.get(source_time_col) is not None and str(row.get(source_time_col)).strip() != ""
    ]
    if not non_empty:
        return "auto"
    numeric_vals = _numeric_samples(sample_rows, source_time_col)
    if len(numeric_vals) < max(1, len(non_empty) // 2):
        # Mostly non-numeric strings -> likely ISO-8601 datetime strings.
        return "iso"
    max_abs = max(abs(v) for v in numeric_vals)
    if max_abs >= 1e17:
        return "nanoseconds"
    if max_abs >= 1e14:
        return "microseconds"
    if max_abs >= 1e11:
        return "milliseconds"
    return "seconds"


def suggest_canonical_mapping(
    columns: list[dict[str, Any]],
    sample_rows: list[dict[str, Any]] | None = None,
    *,
    filename: str | None = None,
    current_timezone: str | None = None,
) -> dict[str, Any]:
    """Generate per-column canonical target suggestions and inferred MappingConfig."""
    rows = sample_rows or []
    headers = [str(col.get("name") or col.get("source_column") or "") for col in columns]
    layout = detect_trajectory_layout(headers)

    used_targets: set[str] = set()
    suggestions: dict[str, dict[str, Any]] = {}
    candidate_matches: list[tuple[float, str, str, str]] = []
    vx_col: str | None = None
    vy_col: str | None = None

    for name in headers:
        tok = _normalize_token(name)
        if tok in VELOCITY_X_ALIASES and vx_col is None:
            vx_col = name
        if tok in VELOCITY_Y_ALIASES and vy_col is None:
            vy_col = name
        target, confidence, reason = _match_canonical_field(name)
        if target and reason:
            candidate_matches.append((confidence, name, target, reason))

    # Assign highest-confidence column uniquely per canonical target.
    for confidence, name, target, reason in sorted(
        candidate_matches, key=lambda item: (-item[0], item[1])
    ):
        if target in used_targets:
            continue
        used_targets.add(target)
        suggestions[name] = {
            "suggested_column": target,
            "confidence": round(confidence, 2),
            "reason": reason,
        }

    # Resolve source columns for inferred roles.
    role_to_source = {info["suggested_column"]: src for src, info in suggestions.items()}
    lat_col = role_to_source.get("lat")
    lon_col = role_to_source.get("lon")
    x_col = role_to_source.get("x")
    y_col = role_to_source.get("y")
    time_col = role_to_source.get("time")
    speed_col = role_to_source.get("speed")

    coordinate_system = "wgs84"
    lat_samples = _numeric_samples(rows, lat_col) if lat_col else []
    lon_samples = _numeric_samples(rows, lon_col) if lon_col else []
    x_samples = _numeric_samples(rows, x_col) if x_col else []
    y_samples = _numeric_samples(rows, y_col) if y_col else []
    if lat_col and lon_col:
        coordinate_system = "wgs84"
    elif (x_col and y_col) or (x_samples and y_samples and any(abs(v) > 180 for v in x_samples + y_samples)):
        coordinate_system = "local_meters"

    # Timezone inference priority: explicit non-UTC -> filename -> WGS84 coords -> UTC.
    inferred_tz = "UTC"
    if current_timezone and current_timezone.strip() and current_timezone.strip().upper() != "UTC":
        inferred_tz = current_timezone.strip()
    elif filename and recording_start_from_filename(filename) is not None:
        inferred_tz = "Europe/Athens"
    elif filename and re.fullmatch(r"tumdot_muc_part_[1-9][0-9]*\.csv", filename, re.IGNORECASE):
        inferred_tz = "Europe/Berlin"
    elif lat_samples and lon_samples:
        median_lat = sorted(lat_samples)[len(lat_samples) // 2]
        median_lon = sorted(lon_samples)[len(lon_samples) // 2]
        guessed = infer_timezone_from_coordinates(median_lat, median_lon)
        if guessed:
            inferred_tz = guessed

    speed_unit = _detect_speed_unit(speed_col, vx_col, vy_col, rows)
    time_unit = _detect_time_unit(time_col, rows)

    suggested_config = {
        "timezone": inferred_tz,
        "coordinate_system": coordinate_system,
        "source_speed_unit": speed_unit,
        "source_time_unit": time_unit,
        "frame_rate_fps": 25.0 if time_unit == "frame" else None,
        "velocity_x_column": vx_col if not speed_col else None,
        "velocity_y_column": vy_col if not speed_col else None,
        "default_recording_start": None,
        "preserve_extra_columns": True,
    }

    return {
        "detected_layout": layout,
        "suggestions": suggestions,
        "suggested_config": suggested_config,
    }


def evaluate_canonical_readiness(
    source_columns: list[str],
    mappings: dict[str, str],
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check whether mapped columns satisfy Canonical Parquet v2 & Traffic Flow contracts."""
    cfg = config or {}
    crs = str(cfg.get("coordinate_system") or "wgs84").lower()
    final_by_lower: dict[str, str] = {}
    for col in source_columns:
        target = mappings.get(col, col)
        final_by_lower[target.strip().lower()] = col

    def find_role(*aliases: str) -> str | None:
        for alias in aliases:
            if alias in final_by_lower:
                return alias
        return None

    resolved_track = find_role("track_id", "vehicle_id", "veh_id", "object_id", "agent_id")
    resolved_time = find_role("time", "timestamp", "timestamp_ms", "datetime", "frame")
    resolved_lat = find_role("lat", "latitude")
    resolved_lon = find_role("lon", "lng", "longitude")
    resolved_x = find_role("x", "translation_x", "xcenter", "pos_x")
    resolved_y = find_role("y", "translation_y", "ycenter", "pos_y")
    resolved_speed = find_role("speed", "velocity", "avg_speed")
    resolved_type = find_role("vehicle_type", "type", "class", "category")

    missing_required: list[str] = []
    warnings: list[str] = []
    if resolved_track is None:
        missing_required.append("track_id")
    if resolved_time is None:
        missing_required.append("time")

    has_wgs84 = bool(resolved_lat and resolved_lon)
    has_local = bool(resolved_x and resolved_y)
    if crs == "local_meters":
        if not has_local:
            missing_required.append("x/y")
    else:
        if not has_wgs84:
            if has_local:
                warnings.append(
                    "Found local x/y coordinates; switch coordinate_system to 'local_meters'."
                )
            else:
                missing_required.append("lat/lon")

    if resolved_speed is None and not (cfg.get("velocity_x_column") and cfg.get("velocity_y_column")):
        warnings.append("No speed column mapped; speed metrics will be empty unless vx/vy are configured.")
    if resolved_type is None:
        warnings.append("No vehicle_type column mapped; class breakdowns will be unavailable.")

    ready_for_normalization = resolved_track is not None and resolved_time is not None
    ready_for_flow = (
        ready_for_normalization
        and ((crs == "local_meters" and has_local) or (crs != "local_meters" and has_wgs84))
    )
    return {
        "ready_for_normalization": ready_for_normalization,
        "ready_for_flow": ready_for_flow,
        "missing_required": missing_required,
        "warnings": warnings,
        "resolved_roles": {
            "track_id": resolved_track,
            "time": resolved_time,
            "lat": resolved_lat,
            "lon": resolved_lon,
            "x": resolved_x,
            "y": resolved_y,
            "speed": resolved_speed,
            "vehicle_type": resolved_type,
        },
    }
