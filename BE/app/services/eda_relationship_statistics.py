"""Exact, disk-backed pairwise correlations on original observations."""

import math
import sqlite3
from collections.abc import Callable
from pathlib import Path

from app.services.eda_profile_service import CHUNK, PROFILES, _finite, _records, _valid
from app.services.univariate_statistics import _observation

POINT_LIMIT = 600


def ingest(db: sqlite3.Connection, entry: dict, root: Path, profile: str,
           aliases: dict, columns: list[dict], progress: Callable[[int], None] | None = None) -> int:
    spec = PROFILES.get(profile)
    with _records(entry["path"], root, profile) as (names, records, wide):
        indexes = {name: index for index, name in enumerate(names)}
        validators = []
        for column in columns:
            name = aliases.get(column["name"], column["name"].lower())
            field = spec.fields.get(name) if spec else None
            if field and field.type == "float" and field.codes is None and name not in {"lat", "lon"}:
                field = None  # Finite float validation below is sufficient.
            validators.append((name, field))
        positions = [indexes.get(c["name"]) for c in columns]
        insert = "INSERT INTO observations VALUES (" + ",".join("?" for _ in columns) + ")"
        chunk = []
        count = 0
        for record in records:
            if not any(value.strip() for value in record):
                continue
            if wide:
                while len(record) > 10 and (len(record) - 4) % 6 and not record[-1].strip():
                    record.pop()
                observations = (record[:4] + record[i:i + 6] for i in range(4, len(record), 6))
            else:
                observations = (record,)
            for observation in observations:
                values = []
                for index, (name, field) in zip(positions, validators, strict=True):
                    raw = _observation(observation, index)
                    values.append(_finite(raw) if raw is not None and
                                  (field is None or _valid(raw, field, name)) else None)
                chunk.append(values)
                count += 1
                if len(chunk) == CHUNK:
                    db.executemany(insert, chunk)
                    chunk.clear()
                    if progress:
                        progress(count)
        db.executemany(insert, chunk)
        return count


def coefficient(xx: float, yy: float, xy: float) -> float | None:
    if not xx or not yy:
        return None
    return max(-1.0, min(1.0, xy / math.sqrt(xx) / math.sqrt(yy)))


def analyze_pair(db: sqlite3.Connection, x_index: int, y_index: int, total: int,
                 scatter: bool = False, cached: dict | None = None) -> dict:
    x, y = f"c{x_index}", f"c{y_index}"
    valid = f"FROM observations WHERE {x} IS NOT NULL AND {y} IS NOT NULL"
    if cached is not None:
        return {**cached, "points": sample_points(db, x_index, y_index, cached["valid"]) if scatter else []}
    n, xmin, xmax, ymin, ymax = db.execute(
        f"SELECT count(*), min({x}), max({x}), min({y}), max({y}) {valid}"
    ).fetchone()
    pearson = spearman = None
    trend, reverse_trend = [], []
    if n >= 2 and xmin != xmax and ymin != ymax:
        sx, sy = max(abs(xmin), abs(xmax)), max(abs(ymin), abs(ymax))
        mx, my = db.execute(f"SELECT avg({x}/?), avg({y}/?) {valid}", (sx, sy)).fetchone()
        xx, yy, xy = db.execute(f"""
            SELECT sum(dx*dx), sum(dy*dy), sum(dx*dy)
            FROM (SELECT {x}/?-? AS dx, {y}/?-? AS dy {valid})
        """, (sx, mx, sy, my)).fetchone()
        pearson = coefficient(xx, yy, xy)
        if x_index == y_index:
            spearman = pearson = 1.0
        else:
            # Ranks are calculated after filtering the pair; ties use their average rank.
            rxx, ryy, rxy = db.execute(f"""
                WITH ranked AS (
                    SELECT rank() OVER (ORDER BY {x}) +
                           (count(*) OVER (ORDER BY {x} RANGE BETWEEN CURRENT ROW AND CURRENT ROW)-1)/2.0-? AS rx,
                           rank() OVER (ORDER BY {y}) +
                           (count(*) OVER (ORDER BY {y} RANGE BETWEEN CURRENT ROW AND CURRENT ROW)-1)/2.0-? AS ry
                    {valid})
                SELECT sum(rx*rx), sum(ry*ry), sum(rx*ry) FROM ranked
            """, ((n + 1) / 2, (n + 1) / 2)).fetchone()
            spearman = coefficient(rxx, ryy, rxy)
        if pearson is not None:
            trend = [{"x": value, "y": (my + xy / xx * (value / sx - mx)) * sy} for value in (xmin, xmax)]
            if not all(math.isfinite(point["y"]) for point in trend):
                trend = []
            reverse_trend = [{"x": value, "y": (mx + xy / yy * (value / sy - my)) * sx} for value in (ymin, ymax)]
            if not all(math.isfinite(point["y"]) for point in reverse_trend):
                reverse_trend = []
    return {"pearson": pearson, "spearman": spearman, "valid": n, "excluded": total - n,
            "reason": "insufficient" if n < 2 else "constant" if xmin == xmax or ymin == ymax else None,
            "points": sample_points(db, x_index, y_index, n) if scatter else [],
            "trend": trend, "reverse_trend": reverse_trend,
            "x_domain": [xmin, xmax], "y_domain": [ymin, ymax]}


def sample_points(db: sqlite3.Connection, x_index: int, y_index: int, count: int) -> list[dict]:
    if not count:
        return []
    x, y = f"c{x_index}", f"c{y_index}"
    stride = (count + POINT_LIMIT - 1) // POINT_LIMIT
    return [{"x": a, "y": b} for a, b in db.execute(f"""
        SELECT a,b FROM (SELECT {x} AS a, {y} AS b, row_number() OVER (ORDER BY rowid) AS rn
            FROM observations WHERE {x} IS NOT NULL AND {y} IS NOT NULL)
        WHERE (rn-1) % ? = 0 ORDER BY rn
    """, (stride,))]
