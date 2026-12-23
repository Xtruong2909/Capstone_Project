"""Dynamic timezone resolution and flexible recording timestamp parsing.

Preserves exact pNEUMA filename semantics (Europe/Athens) while supporting
arbitrary trajectory datasets across any IANA timezone, relative seconds,
epoch timestamps (s/ms/us/ns), frame indices, and ISO-8601 strings.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
RELATIVE_TIME_LIMIT = timedelta(days=1)
EPOCH_MIN_SECONDS = 946_684_800.0  # 2000-01-01T00:00:00Z
RECORDING_NAME = re.compile(
    r"^(?P<date>\d{8})_d(?:\d+|[xX])_(?P<start>\d{4})_(?P<end>\d{4})(?=$|[_.])"
)
GENERIC_DATETIME_NAME = re.compile(
    r"(?P<date>\d{4}-?\d{2}-?\d{2})[_T\-](?P<time>\d{2}:?\d{2}(?::?\d{2})?)"
)
FILENAME_DATE_PATTERN = re.compile(
    r"(?<!\d)(?P<year>19\d{2}|20\d{2})-?(?P<month>0[1-9]|1[0-2])-?(?P<day>0[1-9]|[12]\d|3[01])(?!\d)"
)
TIME_OF_DAY_PATTERN = re.compile(
    r"^(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})(?:\.(?P<frac>\d+))?$"
)
PNEUMA_SOURCES = frozenset({"pneuma", "pneuam", "pneuma uav swarm"})
TUMDOT_SOURCES = frozenset({"tumdot-muc", "tumdot"})

# Offline bounding-box timezone heuristics for major urban traffic research hubs.
# (lat_min, lat_max, lon_min, lon_max, iana_timezone)
_REGIONAL_TIMEZONES: tuple[tuple[float, float, float, float, str], ...] = (
    (36.0, 42.0, 19.3, 28.5, "Europe/Athens"),
    (47.2, 55.1, 5.8, 15.1, "Europe/Berlin"),
    (49.5, 60.9, -8.7, 1.8, "Europe/London"),
    (8.1, 23.4, 102.1, 109.5, "Asia/Ho_Chi_Minh"),
    (5.5, 20.5, 97.3, 105.7, "Asia/Bangkok"),
    (1.1, 1.5, 103.6, 104.1, "Asia/Singapore"),
    (33.1, 38.6, 124.6, 130.9, "Asia/Seoul"),
    (24.0, 45.6, 122.9, 145.9, "Asia/Tokyo"),
    (18.1, 53.6, 73.5, 135.1, "Asia/Shanghai"),
    (24.5, 49.4, -125.0, -114.0, "America/Los_Angeles"),
    (25.8, 49.4, -114.0, -102.0, "America/Denver"),
    (25.8, 49.4, -102.0, -86.0, "America/Chicago"),
    (24.4, 47.5, -86.0, -66.9, "America/New_York"),
    (-44.0, -10.0, 140.0, 154.0, "Australia/Sydney"),
    (41.3, 51.1, -5.2, 9.6, "Europe/Paris"),
    (45.8, 47.9, 5.9, 10.5, "Europe/Zurich"),
    (36.6, 47.1, 6.6, 18.6, "Europe/Rome"),
    (35.9, 43.8, -9.3, 3.3, "Europe/Madrid"),
    (50.7, 53.6, 3.3, 7.2, "Europe/Amsterdam"),
)


def validate_timezone(tz_name: str | None, *, default: str = "UTC") -> str:
    """Validate an IANA timezone name using stdlib zoneinfo."""
    cleaned = (tz_name or "").strip()
    if not cleaned:
        return default
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Múi giờ IANA không hợp lệ: '{cleaned}'") from exc
    return cleaned


def resolve_zone(tz_name: str | None, *, fallback: str = "UTC") -> ZoneInfo:
    """Return a ZoneInfo instance, falling back cleanly when unavailable."""
    for candidate in (tz_name, fallback, "UTC"):
        cleaned = (candidate or "").strip()
        if not cleaned:
            continue
        try:
            return ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            continue
    return ZoneInfo("UTC")


def infer_timezone_from_coordinates(lat: float, lon: float) -> str | None:
    """Offline heuristic mapping WGS84 coordinates to a likely IANA timezone."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return None
    for lat_min, lat_max, lon_min, lon_max, zone in _REGIONAL_TIMEZONES:
        if lat_min <= lat <= lat_max and lon_min <= lon <= lon_max:
            return zone
    offset_hours = round(lon / 15.0)
    offset_hours = max(-12, min(14, offset_hours))
    if offset_hours == 0:
        return "UTC"
    # POSIX Etc/GMT sign convention is inverted relative to ISO offsets.
    sign = "-" if offset_hours > 0 else "+"
    return f"Etc/GMT{sign}{abs(offset_hours)}"


def _is_pneuma_source(source: str | None) -> bool:
    return (source or "").strip().lower() in PNEUMA_SOURCES


def _is_tumdot_source(source: str | None, drone_id: str | None = None) -> bool:
    return (
        (source or "").strip().lower() in TUMDOT_SOURCES
        or (drone_id or "").strip().lower() == "muc"
    )


def resolve_dataset_timezone(
    *,
    group: Any = None,
    dataset: Any = None,
    session: Any = None,
    mapping_config: dict[str, Any] | None = None,
    filename: str | None = None,
    default: str = "UTC",
) -> str:
    """Resolve effective IANA timezone across mapping config, session, dataset, and group."""
    candidates: list[str | None] = []
    if isinstance(mapping_config, dict):
        candidates.append(mapping_config.get("timezone"))
    if session is not None:
        candidates.append(getattr(session, "timezone", None))
    if dataset is not None:
        candidates.append(getattr(dataset, "timezone", None))
    if group is not None:
        group_tz = getattr(group, "timezone", None)
        if group_tz and str(group_tz).strip().upper() != "UTC":
            candidates.append(group_tz)
    for raw in candidates:
        if raw and str(raw).strip():
            try:
                return validate_timezone(str(raw), default=default)
            except ValueError:
                continue

    # Profile / filename defaults for legacy records without explicit timezone metadata.
    effective_name = filename or (
        getattr(session, "original_filename", None) if session is not None else None
    )
    source = (
        getattr(dataset, "source", None)
        or getattr(group, "source", None)
        if (dataset is not None or group is not None)
        else None
    )
    drone_id = (
        getattr(dataset, "drone_id", None)
        or getattr(group, "drone_id", None)
        or (getattr(session, "drone_id", None) if session is not None else None)
    )
    profile = getattr(group, "dataset_profile", None) if group is not None else None

    if profile == "pneuma" or _is_pneuma_source(source):
        return "Europe/Athens"
    if profile == "tumdot" or _is_tumdot_source(source, drone_id):
        return "Europe/Berlin"
    if effective_name:
        base_name = PurePosixPath(effective_name.replace("\\", "/")).name
        if RECORDING_NAME.match(base_name):
            return "Europe/Athens"
        if re.fullmatch(r"tumdot_muc_part_[1-9][0-9]*\.csv", base_name, re.IGNORECASE):
            return "Europe/Berlin"

    if group is not None:
        group_tz = getattr(group, "timezone", None)
        if group_tz and str(group_tz).strip():
            try:
                return validate_timezone(str(group_tz), default=default)
            except ValueError:
                pass
    return validate_timezone(default, default="UTC")


def recording_start_from_filename(
    filename: str | None,
    *,
    timezone_name: str | None = None,
) -> datetime | None:
    """Resolve session start from pNEUMA or generic timestamped filenames.

    The explicit pNEUMA naming convention implies Europe/Athens time unless
    overridden by ``timezone_name``. Generic datetime patterns are parsed only
    when ``timezone_name`` is explicitly provided (or default UTC) so callers
    relying on pNEUMA-only None returns stay unchanged.
    """
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    match = RECORDING_NAME.match(name)
    if match is not None:
        try:
            zone = resolve_zone(timezone_name or "Europe/Athens", fallback="Europe/Athens")
            start = datetime.strptime(match["date"] + match["start"], "%Y%m%d%H%M").replace(
                tzinfo=zone
            )
            datetime.strptime(match["date"] + match["end"], "%Y%m%d%H%M").replace(tzinfo=zone)
        except ValueError:
            return None
        return start
    if timezone_name is not None:
        generic = GENERIC_DATETIME_NAME.search(name)
        if generic is not None:
            digits_date = generic["date"].replace("-", "")
            digits_time = generic["time"].replace(":", "")
            fmt = "%Y%m%d%H%M%S" if len(digits_time) == 6 else "%Y%m%d%H%M"
            try:
                zone = resolve_zone(timezone_name, fallback="UTC")
                return datetime.strptime(digits_date + digits_time, fmt).replace(tzinfo=zone)
            except ValueError:
                return None
    return None


def resolve_session_start(
    session: Any = None,
    *,
    dataset: Any = None,
    group: Any = None,
    mapping_config: dict[str, Any] | None = None,
    filename: str | None = None,
    default_timezone: str = "UTC",
) -> tuple[datetime | None, ZoneInfo]:
    """Return ``(localized_start_or_None, zoneinfo)`` for any recording session."""
    effective_name = filename or (
        getattr(session, "original_filename", None) if session is not None else None
    )
    tz_name = resolve_dataset_timezone(
        group=group,
        dataset=dataset,
        session=session,
        mapping_config=mapping_config,
        filename=effective_name,
        default=default_timezone,
    )
    zone = resolve_zone(tz_name, fallback=default_timezone)

    scheduled = getattr(session, "scheduled_start", None) if session is not None else None
    if isinstance(scheduled, datetime):
        if scheduled.tzinfo is None:
            return scheduled.replace(tzinfo=zone), zone
        return scheduled.astimezone(zone), zone

    from_name = recording_start_from_filename(effective_name, timezone_name=tz_name)
    if from_name is None and effective_name:
        from_name = recording_start_from_filename(effective_name)
    if from_name is not None:
        return from_name.astimezone(zone), zone

    raw_default = (
        mapping_config.get("default_recording_start")
        if isinstance(mapping_config, dict)
        else None
    )
    if raw_default:
        try:
            parsed = datetime.fromisoformat(str(raw_default).strip())
            return (
                parsed.replace(tzinfo=zone) if parsed.tzinfo is None else parsed.astimezone(zone),
                zone,
            )
        except ValueError:
            pass
    return None, zone


def format_in_timezone(value: datetime, tz_name: str | None) -> datetime:
    """Convert an aware (or UTC-assumed naive) datetime to the target IANA zone."""
    zone = resolve_zone(tz_name, fallback="UTC")
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(zone)


def recording_timestamp(timestamp: datetime, start: datetime | None) -> datetime:
    """Rebase legacy epoch-relative values and display recording-local time.

    Real absolute timestamps are never shifted, only converted to the local zone.
    The sub-day range distinguishes recording offsets from modern Unix timestamps.
    """
    timestamp = timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp
    if start is None:
        return timestamp
    offset = timestamp.astimezone(UTC) - UNIX_EPOCH
    if timedelta(0) <= offset < RELATIVE_TIME_LIMIT:
        return (start.astimezone(UTC) + offset).astimezone(start.tzinfo)
    return timestamp.astimezone(start.tzinfo)


def numeric_timestamp(value: object, *, milliseconds: bool = False) -> datetime | None:
    """Accept CSV decimal seconds as well as numeric Parquet values."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        seconds = float(value)
        if milliseconds:
            seconds /= 1000
        if not math.isfinite(seconds):
            return None
        return datetime.fromtimestamp(seconds, tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def extract_date_from_filename(filename: str | None) -> date | None:
    """Extract an optional YYYY-MM-DD or YYYYMMDD recording date from a filename."""
    if not filename:
        return None
    base_name = PurePosixPath(filename.replace("\\", "/")).name
    match = FILENAME_DATE_PATTERN.search(base_name)
    if match is None:
        return None
    try:
        return date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None


def parse_flexible_timestamp(
    value: Any,
    *,
    time_unit: str = "auto",
    frame_rate_fps: float | None = None,
    tz: ZoneInfo = UTC,
    reference_date: date | None = None,
) -> tuple[float | None, str]:
    """Parse seconds, ms, us, ns, frame index, ISO-8601, or HH:MM:SS(.fff) into float seconds.

    Returns ``(seconds, representation)`` where representation is
    ``"epoch_seconds"`` or ``"relative_seconds"``.
    """
    if value is None or isinstance(value, bool):
        return None, "relative_seconds"
    unit = (time_unit or "auto").strip().lower()

    if isinstance(value, datetime):
        aware = value.replace(tzinfo=tz) if value.tzinfo is None else value
        return aware.astimezone(UTC).timestamp(), "epoch_seconds"

    # Try numeric parsing first unless explicitly declared ISO / time_of_day.
    if unit not in {"iso", "time_of_day"}:
        numeric_val: float | None = None
        if isinstance(value, (int, float)):
            numeric_val = float(value) if math.isfinite(float(value)) else None
        elif isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None, "relative_seconds"
            try:
                parsed_num = float(stripped)
                if math.isfinite(parsed_num):
                    numeric_val = parsed_num
            except ValueError:
                numeric_val = None
        if numeric_val is not None:
            if unit == "milliseconds":
                seconds = numeric_val / 1_000.0
            elif unit == "microseconds":
                seconds = numeric_val / 1_000_000.0
            elif unit == "nanoseconds":
                seconds = numeric_val / 1_000_000_000.0
            elif unit == "frame":
                fps = frame_rate_fps if (frame_rate_fps and frame_rate_fps > 0) else 25.0
                seconds = numeric_val / fps
            elif unit == "seconds":
                seconds = numeric_val
            else:
                # Auto-detect epoch unit magnitude.
                magnitude = abs(numeric_val)
                if magnitude >= 1e17:
                    seconds = numeric_val / 1_000_000_000.0
                elif magnitude >= 1e14:
                    seconds = numeric_val / 1_000_000.0
                elif magnitude >= 1e11:
                    seconds = numeric_val / 1_000.0
                else:
                    seconds = numeric_val
            kind = "epoch_seconds" if seconds >= EPOCH_MIN_SECONDS else "relative_seconds"
            return seconds, kind

    # String datetime fallback (ISO-8601 and common space-separated formats).
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "relative_seconds"
        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            dt = datetime.fromisoformat(normalized)
            aware = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt
            return aware.astimezone(UTC).timestamp(), "epoch_seconds"
        except ValueError:
            pass
        for fmt in (
            "%Y/%m/%d %H:%M:%S.%f",
            "%Y/%m/%d %H:%M:%S",
            "%d/%m/%Y %H:%M:%S",
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
        ):
            try:
                dt = datetime.strptime(text, fmt).replace(tzinfo=tz)
                return dt.astimezone(UTC).timestamp(), "epoch_seconds"
            except ValueError:
                continue
        tod = TIME_OF_DAY_PATTERN.match(text)
        if tod is not None and unit in {"auto", "iso", "time_of_day"}:
            hour, minute, second = int(tod["h"]), int(tod["m"]), int(tod["s"])
            if 0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60:
                frac = tod["frac"] or ""
                micro = int((frac + "000000")[:6])
                if reference_date is not None:
                    dt = datetime(
                        reference_date.year, reference_date.month, reference_date.day,
                        hour, minute, second, micro, tzinfo=tz,
                    )
                    return dt.astimezone(UTC).timestamp(), "epoch_seconds"
                return hour * 3600 + minute * 60 + second + micro / 1_000_000.0, "relative_seconds"
    return None, "relative_seconds"
