"""Exact disk-backed outlier summaries and bounded chart payloads."""

import sqlite3

from app.services.univariate_statistics import BIN_COUNT, numeric_stats

EXAMPLE_LIMIT = 80


def bounds(stats: dict, method: str, threshold: float) -> tuple[float | None, float | None]:
    if not stats.get("count") or (method == "zscore" and stats["std"] == 0):
        return None, None
    if method == "iqr":
        return stats["q1"] - threshold * stats["iqr"], stats["q3"] + threshold * stats["iqr"]
    return stats["mean"] - threshold * stats["std"], stats["mean"] + threshold * stats["std"]


def summarize(
    db: sqlite3.Connection, files: list[dict], method: str, threshold: float,
    cached_stats: dict | None = None,
) -> dict:
    count = db.execute("SELECT count(*) FROM distribution").fetchone()[0]
    reused = bool(cached_stats and cached_stats.get("count") == count)
    stats = cached_stats if reused else numeric_stats(db, 0)
    if count and stats["min"] == stats["max"]:
        # A floating-point mean may round slightly away from the constant value.
        stats = {**stats, "mean": stats["min"], "std": 0.0}
    lower, upper = bounds(stats, method, threshold)
    pattern = """CASE WHEN value < :lower THEN 'below' WHEN value > :upper THEN 'above' END"""
    params = {"lower": lower, "upper": upper}
    db.execute("""CREATE TABLE details.outliers(
        file_id TEXT, track TEXT, stamp REAL, value REAL NOT NULL, side TEXT NOT NULL, severity REAL NOT NULL
    )""")
    if lower is not None:
        db.execute(f"""INSERT INTO details.outliers
            SELECT file_id, track, stamp, value, {pattern},
                CASE WHEN value < :lower THEN :lower-value ELSE value-:upper END
            FROM distribution WHERE value < :lower OR value > :upper""", params)
    db.executescript("""CREATE INDEX details.outlier_order ON outliers(severity DESC);
        CREATE INDEX details.outlier_file ON outliers(file_id, severity DESC);
        CREATE INDEX details.outlier_side ON outliers(side, severity DESC);
        CREATE INDEX details.outlier_file_side ON outliers(file_id, side, severity DESC);
    """)
    counts = {(file_id, side): amount for file_id, side, amount in db.execute(
        "SELECT file_id, side, count(*) FROM details.outliers GROUP BY file_id, side",
    )}
    for file in files:
        file["below"] = counts.get((file["id"], "below"), 0)
        file["above"] = counts.get((file["id"], "above"), 0)
    chart = []
    if count:
        minimum, maximum = stats["min"], stats["max"]
        bins = BIN_COUNT if minimum != maximum else 1
        width = (maximum - minimum) / bins
        chart = [{"from": minimum + i * width, "to": maximum if i == bins - 1 else minimum + (i + 1) * width,
                  "inside": 0, "below": 0, "above": 0} for i in range(bins)]
        for index, side, amount in db.execute(f"""SELECT CASE WHEN :width=0 THEN 0 ELSE
            min(:last,max(0,CAST((value-:minimum)/:width AS INTEGER))) END AS bin,
            coalesce({pattern},'inside') AS group_name,count(*)
            FROM distribution GROUP BY bin,group_name""",
            {**params, "minimum": minimum, "last": bins - 1, "width": width},
        ):
            chart[index][side] = amount
    points = [{"value": value, "side": side} for value, side in db.execute(
        "SELECT value,side FROM details.outliers ORDER BY severity DESC,rowid LIMIT ?", (EXAMPLE_LIMIT,),
    )]
    return {"method": method, "threshold": threshold, "lower": lower, "upper": upper,
            "stats": stats, "stats_from_step_two": reused, "files": files,
            "valid": count, "observations": sum(file["observations"] for file in files),
            "missing": sum(file.get("missing", 0) for file in files),
            "invalid": sum(file.get("invalid", 0) for file in files),
            "below": sum(file["below"] for file in files), "above": sum(file["above"] for file in files),
            "histogram": chart, "points": points}
