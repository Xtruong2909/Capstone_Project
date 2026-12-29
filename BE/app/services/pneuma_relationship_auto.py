"""Automatic pNEUMA relationships from one pass over each recording."""

import math
import sqlite3
from collections.abc import Callable
from itertools import combinations_with_replacement
from pathlib import Path

from app.services.eda_profile_service import CHUNK, INTEGER, PNEUMA, _finite, _records
from app.services.eda_relationship_statistics import analyze_pair, sample_points
from app.services.storage_service import resolve_dataset_file
from app.services.univariate_statistics import _observation, numeric_stats

OBSERVATION = ("speed", "lon_acc", "lat_acc", "lon", "lat")
VEHICLE = ("traveled_d", "avg_speed")
GROUPS = ("motion", "trajectory", "space", "vehicle_type", "time", "matrix")
INTERVAL = 60


def _scan(
    db: sqlite3.Connection, entry: dict, root: Path, report: Callable[[int], None],
) -> tuple[set[str], int, int, list[dict]]:
    path = entry["path"]
    if path.startswith("s3://"):
        path = str(resolve_dataset_file(path, upload_root=root))
    tracks: dict[str, list[set]] = {}
    times: dict[int, tuple[int, float]] = {}
    points = []
    count = unidentified = 0
    with _records(path, root, "pneuma") as (names, records, wide):
        indexes = {name.strip().lower(): i for i, name in enumerate(names)}
        for record in records:
            if not any(record):
                continue
            track = _observation(record, indexes.get("track_id"))
            category = _observation(record, indexes.get("type"))
            vehicle_values = [_finite(_observation(record, indexes.get(name)) or "") for name in VEHICLE]
            if track is not None and INTEGER.fullmatch(track):
                digits = track.lstrip("+-").lstrip("0")
                key = (("-" if track.startswith("-") else "") + digits) if digits else "0"
                fields = tracks.setdefault(key, [set(), set(), set()])
                for field, value in zip(fields, [*vehicle_values, category], strict=True):
                    if value is not None and len(field) < 2:
                        field.add(value)
            else:
                unidentified += 1
            if wide:
                while len(record) > 10 and (len(record) - 4) % 6 and not record[-1].strip():
                    record.pop()
                rows = (record[:4] + record[i:i + 6] for i in range(4, len(record), 6))
            else:
                rows = (record,)
            for row in rows:
                speed, longitudinal, lateral, lon, lat, stamp = [
                    _finite(_observation(row, indexes.get(name)) or "") for name in (*OBSERVATION, "time")
                ]
                lon = lon if lon is not None and -180 <= lon <= 180 else None
                lat = lat if lat is not None and -90 <= lat <= 90 else None
                points.append((speed, longitudinal, lateral, lon, lat, category))
                count += 1
                if stamp is not None and 0 <= stamp < 1e15 and speed is not None:
                    bucket = math.floor(stamp / INTERVAL)
                    n, mean = times.get(bucket, (0, 0.0))
                    # Weighted mean keeps finite observations finite even for extreme inputs.
                    times[bucket] = (n + 1, mean * (n / (n + 1)) + speed / (n + 1))
                if len(points) == CHUNK:
                    db.executemany("INSERT INTO point_data VALUES (?,?,?,?,?,?)", points)
                    points.clear()
                    report(count)
        db.executemany("INSERT INTO point_data VALUES (?,?,?,?,?,?)", points)
        db.executemany("INSERT INTO vehicle_data VALUES (?,?,?)", (
            tuple(next(iter(field)) if len(field) == 1 else None for field in fields)
            for fields in tracks.values()
        ))
    series = [{"second": bucket * INTERVAL, "count": n, "mean": mean}
              for bucket, (n, mean) in sorted(times.items())]
    return set(indexes), count, unidentified, series


def _columns(names: tuple[str, ...], unit: str, present: set[str]) -> list[dict]:
    return [{"name": name, "unit": PNEUMA[name].unit, "observation_unit": unit}
            for name in names if name in present]


def _box_groups(db: sqlite3.Connection, table: str, index: int) -> list[dict]:
    db.execute("CREATE TEMP TABLE classes AS SELECT DISTINCT category FROM " + table + " WHERE category IS NOT NULL")
    db.execute(f"""CREATE TEMP TABLE distribution AS SELECT classes.rowid AS series, data.c{index} AS value
        FROM {table} data JOIN classes ON classes.category = data.category WHERE data.c{index} IS NOT NULL""")
    db.execute("CREATE INDEX temp.box_values ON distribution(series, value)")
    groups = [{"category": category, **numeric_stats(db, series)}
              for series, category in db.execute("SELECT rowid, category FROM classes ORDER BY category")]
    db.execute("DROP TABLE distribution")
    db.execute("DROP TABLE classes")
    return [group for group in groups if group["count"]]


def calculate(
    db: sqlite3.Connection, entries: list[dict], root: Path,
    report_rows: Callable[[int], None], finish_file: Callable[[dict, int], None],
    stage: Callable[[str, str], None],
) -> dict:
    db.executescript("""PRAGMA temp_store=FILE;
        CREATE TABLE point_data(c0 REAL, c1 REAL, c2 REAL, c3 REAL, c4 REAL, category TEXT);
        CREATE TABLE vehicle_data(c0 REAL, c1 REAL, category TEXT);""")
    present: set[str] = set()
    series, file_schemas = [], []
    observations = unidentified = 0
    for entry in entries:
        fields, count, missing_ids, bins = _scan(db, entry, root, report_rows)
        present.update(fields)
        file_schemas.append({"filename": entry["filename"], "columns": sorted(fields)})
        observations += count
        unidentified += missing_ids
        if bins:
            series.append({"filename": entry["filename"], "session_id": entry["id"], "bins": bins})
        db.commit()
        finish_file(entry, count)

    vehicles = db.execute("SELECT count(*) FROM vehicle_data").fetchone()[0]
    results: list[dict] = []
    matrices: list[dict] = []
    correlations: dict[tuple[str, str], dict] = {}

    def add(group: str, x: str, y: str, payload: dict, reason: str | None = None,
            required: tuple[str, ...] = ()) -> None:
        missing = [name for name in (x, y, *required) if name not in present]
        results.append({"group": group, "x": x, "y": y, "reason": "missing_columns" if missing else reason,
                        "missing": missing, **payload})

    for group, table, names, unit, total in [
        ("motion", "point_data", OBSERVATION[:3], "observation", observations),
        ("trajectory", "vehicle_data", VEHICLE, "vehicle", vehicles),
    ]:
        stage(group, "running")
        db.execute(f"CREATE TEMP VIEW observations AS SELECT rowid, * FROM {table}")
        for i, j in combinations_with_replacement(range(len(names)), 2):
            x, y = names[i], names[j]
            if x in present and y in present:
                pair = analyze_pair(db, i, j, total, scatter=i != j)
                correlations[(x, y)] = {"x": x, "y": y, **pair}
            else:
                pair = {}
            if i != j:
                add(group, x, y, {"pair": correlations.get((x, y)), "columns": _columns((x, y), unit, present)},
                    pair.get("reason"), ("track_id",) if unit == "vehicle" else ())
        db.execute("DROP VIEW observations")
        stage(group, "complete")

    stage("space", "running")
    db.execute("CREATE TEMP VIEW observations AS SELECT rowid, * FROM point_data")
    count, west, east, south, north = db.execute("""SELECT count(*),min(c3),max(c3),min(c4),max(c4)
        FROM point_data WHERE c3 IS NOT NULL AND c4 IS NOT NULL""").fetchone()
    add("space", "lon", "lat", {"valid": count, "points": sample_points(db, 3, 4, count),
                                "bounds": [west, east, south, north]},
        "insufficient" if not count else None)
    db.execute("DROP VIEW observations")
    stage("space", "complete")

    stage("vehicle_type", "running")
    for name in ("speed", "avg_speed", "traveled_d", "lon_acc"):
        per_vehicle = name in VEHICLE
        required = ("track_id",) if per_vehicle else ()
        groups = []
        if {"type", name, *required} <= present:
            groups = _box_groups(db, "vehicle_data" if per_vehicle else "point_data",
                                 (VEHICLE if per_vehicle else OBSERVATION).index(name))
        add("vehicle_type", "type", name, {"groups": groups, "unit": PNEUMA[name].unit,
                                          "observation_unit": "vehicle" if per_vehicle else "observation"},
            "insufficient" if not groups else None, required)
    stage("vehicle_type", "complete")

    stage("time", "running")
    add("time", "time", "speed", {"recordings": series, "interval": INTERVAL},
        "insufficient" if not series else None)
    stage("time", "complete")

    stage("matrix", "running")
    for names, unit in [(VEHICLE, "vehicle"), (OBSERVATION[:3], "observation")]:
        columns = _columns(names, unit, present)
        if not columns or (unit == "vehicle" and "track_id" not in present):
            continue
        pairs = [{**pair, "points": []} for (x, y), pair in correlations.items() if x in names and y in names]
        matrices.append({"columns": columns, "pairs": pairs})
    stage("matrix", "complete")
    return {"mode": "auto", "analyses": results, "matrices": matrices, "observations": observations,
            "vehicles": vehicles, "unidentified_rows": unidentified, "recording_columns": file_schemas}
