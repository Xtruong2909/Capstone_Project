"""Read-only quality checks on one physical source file."""

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from app.services.eda_profile_service import (
    CHUNK,
    PROFILES,
    YINGTIAN_UNDERSTANDING,
    FieldSpec,
    _finite,
    _records,
    _valid,
    binary_code,
    unknown_interpolation,
)
from app.services.raw_recording_service import yingtian_frame_interval

EXAMPLE_LIMIT = 5
MISSING = {"", "null", "nan"}


def _gaps(db: sqlite3.Connection, step: float, multiplier: float, stable: bool, tracks: bool) -> dict:
    group = "track" if tracks else "''"
    condition = "WHERE track IS NOT NULL" if tracks else ""
    db.execute(f"""CREATE TEMP TABLE deltas AS
        SELECT track, previous, stamp, round(stamp-previous, 9) AS delta FROM (
        SELECT {group} AS track, stamp, lag(stamp) OVER (PARTITION BY {group} ORDER BY stamp) AS previous
        FROM (SELECT DISTINCT {group} AS track, stamp FROM samples {condition}))
        WHERE previous IS NOT NULL AND stamp > previous""")
    threshold = round(step * multiplier, 9)
    count, longest, total, affected, estimate = db.execute("""SELECT count(*), max(delta),
        coalesce(sum(delta), 0), count(DISTINCT track), coalesce(sum(max(0,round(delta/?)-1)),0)
        FROM deltas WHERE delta > ?""", (step, threshold)).fetchone()
    examples = [{"track": track or None, "from": start, "to": end, "seconds": delta}
                for track, start, end, delta in db.execute("""SELECT track,previous,stamp,delta FROM deltas
                    WHERE delta > ? ORDER BY delta DESC, track, previous LIMIT ?""", (threshold, EXAMPLE_LIMIT))]
    db.execute("DROP TABLE deltas")
    return {"count": count, "largest_seconds": longest, "total_seconds": total,
            "affected_tracks": affected if tracks else None, "estimated_missing": int(estimate) if stable else None,
            "examples": examples}


def _time_quality(
    db: sqlite3.Connection, multiplier: float, track_known: bool, declared_step: float | None,
) -> dict | None:
    db.execute("""CREATE TEMP TABLE steps AS SELECT round(stamp - previous, 9) AS step FROM (
        SELECT stamp, lag(stamp) OVER (ORDER BY stamp) AS previous FROM (SELECT DISTINCT stamp FROM samples))
        WHERE previous IS NOT NULL AND stamp > previous""")
    count = db.execute("SELECT count(*) FROM steps WHERE step>0").fetchone()[0]
    if not count:
        return None
    middle = db.execute("SELECT step FROM steps WHERE step>0 ORDER BY step LIMIT ? OFFSET ?",
                        (2 - count % 2, (count - 1) // 2)).fetchall()
    step = declared_step or sum(row[0] for row in middle) / len(middle)
    # Only estimate missing observations with enough steps and a dominant cadence.
    near = db.execute("SELECT count(*) FROM steps WHERE abs(step-?) <= ?", (step, .05 * step)).fetchone()[0]
    stable = count >= 10 and near / count >= .9
    return {"step": step, "hz": 1 / step, "threshold": step * multiplier, "stable": stable,
            "method": "metadata" if declared_step else "median",
            "session": _gaps(db, step, multiplier, stable, False),
            "tracks": _gaps(db, step, multiplier, stable, True) if track_known else None}


def inspect_file(
    path: str, root: Path, scratch: Path, profile_key: str, columns: list[dict], aliases: dict,
    multiplier: float, progress: Callable[[int], None], *, filename: str | None = None,
) -> dict:
    yingtian = profile_key == "swiftraj_yingtian"
    profile = YINGTIAN_UNDERSTANDING if yingtian else PROFILES.get(profile_key)
    declared_step = profile.typical_step_seconds if profile else None
    if yingtian:
        try:
            declared_step = yingtian_frame_interval(filename or Path(path).name)
        except ValueError:
            declared_step = None  # Without a known cadence, frame indices cannot be converted to seconds.
    missing_tokens = MISSING | (profile.missing_tokens if profile else frozenset())
    metadata = {column["name"]: column for column in columns}
    issues: Counter = Counter()
    examples: dict[str, list] = defaultdict(list)
    seen = missing_rows = 0

    def report(reason: str, row: int, column: str | None = None, value: str | None = None) -> None:
        issues[reason] += 1
        if len(examples[reason]) < EXAMPLE_LIMIT:
            examples[reason].append({"row": row, "column": column, "value": value[:120] if value is not None else None})

    with closing(sqlite3.connect(scratch)) as db, _records(path, root, profile_key) as (names, records, wide):
        db.execute("PRAGMA temp_store=FILE")
        db.executescript("""CREATE TABLE observations(row INTEGER, value TEXT);
            CREATE TABLE samples(row INTEGER, track TEXT, stamp REAL);
            CREATE TABLE flags(track TEXT);
        """)
        checks = []
        counts = {name: Counter() for name in names}
        track_name = time_name = timestamp_column = flag_name = None
        for name in names:
            canonical = name.lower() if yingtian else aliases.get(name, name.lower())
            default = metadata.get(name, {})
            spec = profile.fields.get(canonical) if profile else None
            if not spec:
                spec = FieldSpec(default.get("type", "unknown"), "", default.get("group", "Other"))
            checks.append((name, canonical, spec))
            if (profile and canonical == profile.track) or (not yingtian and spec.group == "Identifier"):
                track_name = name
            if profile and canonical == profile.time and (spec.unit == "s" or (yingtian and declared_step)):
                time_name = name
            if spec.group == "Time":
                timestamp_column = name
            if profile and canonical == profile.interpolation:
                flag_name = name

        observed, samples, flags = [], [], []
        valid_flags = 0
        flag_index = names.index(flag_name) if flag_name is not None else None
        for raw_row, record in enumerate(records, 1):
            if not record or (len(record) == 1 and not record[0].strip() and len(names) != 1):
                continue
            if wide:
                while len(record) > 10 and (len(record) - 4) % 6 and not record[-1].strip():
                    record.pop()
                malformed = len(record) < 10 or (len(record) - 4) % 6
                parts = (record[:4] + record[i:i + 6] for i in range(4, max(5, len(record)), 6))
            else:
                malformed = len(record) != len(names)
                parts = (record,)
            if malformed:
                report("malformed", raw_row, value=json.dumps(record[:12], ensure_ascii=False))
            for values in parts:
                seen += 1
                selected = {}
                row_missing = False
                for index, (name, canonical, spec) in enumerate(checks):
                    raw = values[index] if index < len(values) else ""
                    value = raw.strip()
                    if value.lower() in missing_tokens:
                        counts[name]["missing"] += 1
                        row_missing = True
                        if name == track_name or name == timestamp_column:
                            report("missing_id" if name == track_name else "missing_time", seen, name, raw)
                        continue
                    if name == flag_name and unknown_interpolation(value, spec):
                        counts[name]["unknown"] += 1
                        continue
                    range_verified = canonical in {"lat", "lon"} and spec.unit == "°"
                    check_name = canonical if range_verified or (yingtian and canonical == profile.time) else ""
                    invalid = not _valid(value, spec, check_name)
                    numeric = spec.type in {"integer", "float"}
                    if numeric and value.lower().lstrip("+-") in {"inf", "infinity"}:
                        reason = "infinite"
                    elif name == flag_name and spec.codes is not None:
                        reason = "unsupported_interpolation_code"
                    elif name == timestamp_column:
                        reason = "invalid_time"
                    elif numeric and _finite(value) is not None and range_verified:
                        reason = "coordinate_range"
                    else:
                        reason = "invalid_value"
                    if profile and canonical == profile.category and profile.category_codes is not None and (
                        not invalid and value not in profile.category_codes
                    ):
                        invalid = True
                        reason = "unknown_category"
                    if invalid or (numeric and reason == "infinite"):
                        counts[name]["invalid"] += 1
                        report(reason, seen, name, raw)
                    else:
                        counts[name]["valid"] += 1
                        if name in (track_name, time_name, flag_name):
                            selected[name] = value
                missing_rows += int(row_missing)
                observed.append((seen, json.dumps(values, ensure_ascii=False, separators=(",", ":"))))
                track = selected.get(track_name)
                timestamp = selected.get(time_name)
                if timestamp is not None:
                    stamp = _finite(timestamp)
                    if stamp is not None:
                        samples.append((seen, track, stamp * declared_step if yingtian else stamp))
                flag = selected.get(flag_name)
                if flag is not None:
                    valid_flags += 1
                    if binary_code(flag) == "1" or flag.lower() == "true":
                        flags.append((track,))
                if len(observed) >= CHUNK:
                    db.executemany("INSERT INTO observations VALUES (?,?)", observed)
                    db.executemany("INSERT INTO samples VALUES (?,?,?)", samples)
                    db.executemany("INSERT INTO flags VALUES (?)", flags)
                    observed.clear()
                    samples.clear()
                    flags.clear()
                    progress(seen)
        db.executemany("INSERT INTO observations VALUES (?,?)", observed)
        db.executemany("INSERT INTO samples VALUES (?,?,?)", samples)
        db.executemany("INSERT INTO flags VALUES (?)", flags)
        progress(seen)
        duplicates = db.execute("""SELECT coalesce(sum(amount-1),0) FROM
            (SELECT count(*) AS amount FROM observations GROUP BY value HAVING count(*)>1)""").fetchone()[0]
        if duplicates:
            issues["duplicate_rows"] = duplicates
            examples["duplicate_rows"] = [
                {"row": row, "column": None, "value": value[:120]}
                for row, value in db.execute("""SELECT min(row), value FROM observations
                    GROUP BY value HAVING count(*)>1 ORDER BY min(row) LIMIT ?""", (EXAMPLE_LIMIT,))
            ]
        # Only profiles with a verified track/time contract enable this rule.
        if profile and profile.unique_track_timestamp and track_name and time_name:
            repeated = db.execute("""SELECT coalesce(sum(amount-1),0) FROM (SELECT count(*) AS amount
                FROM samples WHERE track IS NOT NULL GROUP BY track,stamp HAVING count(*)>1)""").fetchone()[0]
            if repeated:
                issues["duplicate_key"] = repeated
                examples["duplicate_key"] = [
                    {"row": row, "column": track_name, "value": f"{track} @ {stamp}"}
                    for row, track, stamp in db.execute("""SELECT min(row),track,stamp FROM samples
                        WHERE track IS NOT NULL GROUP BY track,stamp HAVING count(*)>1
                        ORDER BY min(row) LIMIT ?""", (EXAMPLE_LIMIT,))
                ]
        track_known = bool(track_name)
        if yingtian and time_name and track_known:
            track_known = db.execute("""SELECT 1 FROM samples WHERE track IS NOT NULL
                GROUP BY track HAVING min(stamp) < max(stamp) LIMIT 1""").fetchone() is not None
        gap = _time_quality(db, multiplier, track_known, declared_step) if time_name else None
        interpolated, tracks = db.execute("SELECT count(*),count(DISTINCT track) FROM flags").fetchone()
        values = [] if flag_index is None else [
            {"value": value, "count": count}
            for value, count in db.execute("""SELECT json_extract(value, ?) AS flag, count(*)
                FROM observations GROUP BY flag ORDER BY flag""", (f"$[{flag_index}]",))
        ]
    return {"rows": seen, "missing_rows": missing_rows, "columns": [{"name": name, **{
                key: count[key] for key in ("valid", "missing", "invalid", "unknown")}} for name, count in counts.items()],
            "duplicates": duplicates, "issues": dict(issues), "examples": dict(examples), "time": gap,
            "interpolation": {"count": interpolated, "valid": valid_flags, "unknown": counts[flag_name]["unknown"],
                              "missing": counts[flag_name]["missing"], "invalid": counts[flag_name]["invalid"],
                              "tracks": tracks if track_name else None, "values": values} if flag_name else None}
