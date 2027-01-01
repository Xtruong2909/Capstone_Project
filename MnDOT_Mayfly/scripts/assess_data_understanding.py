"""Audit the archived Mayfly extract without changing source records or aggregating lanes."""

import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assessment"
FIGURES = OUT / "figures"
SESSIONS = ROOT / "processed/mayfly_201604_with_coordinates/sessions"
COLUMNS = ["timestamp", "detector_id", "traffic_volume", "occupancy", "latitude", "longitude"]
TICKS = pd.date_range("2016-04-01", "2016-05-01", freq="30s", inclusive="left")
BINS = 2880
KEY = ["detector_id", "timestamp"]
MEASURES = ["volume", "occupancy"]


def load_source() -> tuple[pd.DataFrame, list[dict]]:
    inventory = []
    frames = []
    for path in sorted(SESSIONS.glob("*.csv")):
        frame = pd.read_csv(path, dtype={"detector_id": "string"})
        if list(frame.columns) != COLUMNS:
            raise ValueError(f"Unexpected columns in {path.name}")
        frames.append(frame)
        inventory.append({
            "file": path.relative_to(ROOT).as_posix(),
            "rows": len(frame),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    if not frames:
        raise ValueError("No archived Mayfly CSV sessions available")
    source = pd.concat(frames, ignore_index=True).rename(columns={"traffic_volume": "volume"})
    source["timestamp_source"] = source["timestamp"]
    source["timestamp"] = pd.to_datetime(source["timestamp"], format="ISO8601", errors="coerce")
    return source, inventory


def audit_raw(frame: pd.DataFrame) -> list[dict]:
    indexed = frame.set_index(KEY).sort_index()
    inventory = []
    for detector in frame["detector_id"].dropna().unique():
        for day in TICKS.normalize().unique():
            grid = pd.date_range(day, periods=BINS, freq="30s")
            for metric, column in zip(("counts", "occupancy"), MEASURES, strict=True):
                path = ROOT / "raw" / f"{day:%Y%m%d}_{detector}_{metric}.json"
                payload = path.read_bytes()
                values = json.loads(payload)
                if len(values) != BINS:
                    raise ValueError(f"{path.name}: expected {BINS} bins")
                csv = indexed.loc[detector, column].reindex(grid)
                equal = np.array_equal(csv.to_numpy(float), np.asarray(values, float), equal_nan=True)
                if not equal:
                    raise ValueError(f"{path.name}: CSV does not match archive payload")
                inventory.append({
                    "file": path.relative_to(ROOT).as_posix(), "bins": len(values),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                })
    return inventory


def assess(data: pd.DataFrame, meta: pd.DataFrame) -> tuple[pd.DataFrame, ...]:
    volume = data["volume"]
    occupancy = data["occupancy"]
    data["volume_invalid"] = volume.notna() & (
        ~np.isfinite(volume) | volume.lt(0) | volume.mod(1).ne(0)
    )
    data["occupancy_invalid"] = occupancy.notna() & (
        ~np.isfinite(occupancy) | occupancy.lt(0) | occupancy.gt(100)
    )
    data["timestamp_invalid"] = ~data["timestamp"].isin(TICKS)
    data["missing"] = data[MEASURES].isna().any(axis=1)
    data["invalid"] = data[["volume_invalid", "occupancy_invalid", "timestamp_invalid"]].any(axis=1)
    exact_duplicates = data.duplicated()
    data["duplicate"] = data.duplicated(KEY, keep="first")
    data["exact_duplicate"] = exact_duplicates
    data["conflicting_duplicate"] = data.duplicate & ~exact_duplicates
    data["usable"] = ~(data.missing | data.invalid | data.duplicate)
    rows = []
    daily = []
    missing_runs = []
    measurement_stats = []
    for detector, block in data.groupby("detector_id", sort=False):
        station = meta.loc[detector]
        unique = block.loc[~block.duplicate & ~block.timestamp_invalid].set_index("timestamp")
        present = TICKS.isin(unique.index)
        full = unique.reindex(TICKS)
        valid = full["usable"].eq(True).to_numpy()
        missing = full[MEASURES].isna().any(axis=1).to_numpy()
        edges = np.diff(np.r_[False, missing, False].astype(int))
        for lo, hi in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1), strict=True):
            missing_runs.append((detector, station.station_id, TICKS[lo], TICKS[hi - 1], hi - lo))
        rows.append({
            "segment_id": pd.NA,
            "station_id": station.station_id,
            "detector_id": detector,
            "expected_records": len(TICKS),
            "actual_records": len(block),
            "missing_bins": int((~present).sum()),
            "missing_records": int(missing.sum()),
            "volume_missing": int(full.volume.isna().sum()),
            "occupancy_missing": int(full.occupancy.isna().sum()),
            "duplicate_records": int(block.duplicate.sum()),
            "exact_duplicates": int(block.exact_duplicate.sum()),
            "conflicting_duplicates": int(block.conflicting_duplicate.sum()),
            "invalid_records": int(block.invalid.sum()),
            "invalid_timestamp": int(block.timestamp_invalid.sum()),
            "volume_negative": int(block.volume.lt(0).sum()),
            "occupancy_out_of_range": int((block.occupancy.lt(0) | block.occupancy.gt(100)).sum()),
            "volume_invalid": int(block.volume_invalid.sum()),
            "occupancy_invalid": int(block.occupancy_invalid.sum()),
            "missing_pct": 100 * missing.mean(),
            "duplicate_pct": 100 * block.duplicate.mean(),
            "invalid_pct": 100 * block.invalid.mean(),
            "completeness_pct": 100 * valid.mean(),
            "usable_records": int(valid.sum()),
            "observed_lanes": 1,
            "configured_lanes_snapshot": station.station_lane_count,
            "station_complete_history_verified": False,
        })
        for i, day in enumerate(TICKS.normalize().unique()):
            span = slice(i * BINS, (i + 1) * BINS)
            daily.append((day, detector, station.station_id, BINS, present[span].sum(),
                          missing[span].sum(), valid[span].sum(), 100 * valid[span].mean()))
        for field in MEASURES:
            values = block.loc[~block[f"{field}_invalid"], field].dropna()
            measurement_stats.append((detector, field, len(values), values.min(), values.max(),
                                      values.mean(), values.median()))
    return (
        pd.DataFrame(rows),
        pd.DataFrame(daily, columns=["date", "detector_id", "station_id", "expected_records",
                                    "present_bins", "missing_records", "usable_records",
                                    "completeness_pct"]),
        pd.DataFrame(missing_runs, columns=["detector_id", "station_id", "start_timestamp",
                                           "last_timestamp", "bins"]),
        pd.DataFrame(measurement_stats, columns=["detector_id", "measure", "valid_count",
                                                "min", "max", "mean", "median"]),
    )


def draw(data: pd.DataFrame, meta: pd.DataFrame, quality: pd.DataFrame, daily: pd.DataFrame) -> None:
    def save(fig: plt.Figure, title: str, filename: str) -> None:
        fig.suptitle(title)
        fig.tight_layout()
        fig.savefig(FIGURES / f"{filename}.png", dpi=150)
        plt.close(fig)

    points = meta.sort_values("upstream_to_downstream_rank")
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(points.longitude, points.latitude, "o--")
    for item in points.itertuples():
        ax.annotate(f"{item.station_id} / {item.Index}", (item.longitude, item.latitude),
                    xytext=(4, 6), textcoords="offset points")
    ax.set(xlabel="Longitude (°)", ylabel="Latitude (°)")
    ax.margins(0.16)
    save(fig, "I-94 WB: upstream → downstream · IRIS snapshot, 5 observed sites", "station_map")

    fig, ax = plt.subplots()
    ax.bar(quality.station_id, quality.configured_lanes_snapshot, label="IRIS lanes (snapshot)")
    ax.bar(quality.station_id, quality.observed_lanes, label="Lane series in the extract")
    ax.set(ylabel="Lanes", xlabel="Station")
    ax.legend()
    save(fig, "Spatial coverage: observed lane series vs configured lanes", "station_coverage")

    fig, ax = plt.subplots()
    ax.bar(quality.detector_id.astype(str), quality.missing_pct)
    ax.set(xlabel="Detector", ylabel="Missing (%)")
    save(fig, "Bins with at least one missing measurement", "missing_by_detector")

    fig, ax = plt.subplots(figsize=(11, 4))
    grid = daily.pivot(index="detector_id", columns="date", values="missing_records")
    hm = ax.imshow(grid, aspect="auto", cmap="Blues")
    ax.set(yticks=range(len(grid)), yticklabels=grid.index, xlabel="April day", ylabel="Detector")
    ax.set_xticks(range(0, len(grid.columns), 2), grid.columns[::2].day)
    fig.colorbar(hm, ax=ax, label="Missing bins")
    save(fig, "Missingness by day and detector", "missing_heatmap")

    fig, ax = plt.subplots(figsize=(9, 4))
    timeline = daily.groupby("date")[["present_bins", "usable_records"]].sum()
    timeline.plot(ax=ax)
    ax.set(ylabel="Detector records", xlabel="Local day")
    save(fig, "Daily coverage: present timestamps and usable measurements", "records_by_day")

    for field, unit in [("volume", "vehicles / 30 s"), ("occupancy", "%")]:
        fig, ax = plt.subplots()
        mask = ~data[f"{field}_invalid"]
        ax.hist(data.loc[mask, field].dropna(), bins=30)
        ax.set(xlabel=f"{field.title()} ({unit})", ylabel="Records")
        save(fig, f"{field.title()} distribution · valid values only", f"{field}_distribution")

    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(10, 6))
    for detector in ("961", "940", "927"):
        block = data.loc[data.detector_id.eq(detector) & data.timestamp.dt.date.eq(TICKS[0].date())]
        for ax, field in zip(axes, MEASURES, strict=True):
            ax.plot(block.timestamp, block[field].where(~block[f"{field}_invalid"]),
                    label=detector, linewidth=0.7)
            ax.set_ylabel("Vehicles / 30 s" if field == "volume" else "Occupancy (%)")
    axes[0].legend(title="Detector")
    save(fig, "Observed time series · April 1, 2016 · no aggregation", "representative_time_series")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    FIGURES.mkdir(exist_ok=True)
    data, files = load_source()
    meta = pd.read_csv(ROOT / "metadata/detector_metadata.csv", dtype={"detector_id": "string"})
    selection = json.loads((ROOT / "metadata/mayfly_201604_selection.json").read_bytes())
    snapshot = pd.DataFrame(selection["detectors"])[["detector_id", "label", "abandoned"]]
    meta = meta.merge(snapshot, on="detector_id", validate="one_to_one").set_index("detector_id")
    if set(data.detector_id) != set(meta.index):
        raise ValueError("CSV detector IDs do not match observed snapshot scope")
    archive = audit_raw(data)
    quality, daily, gaps, stats = assess(data, meta)
    quality.to_csv(OUT / "data_quality_report.csv", index=False)
    daily.to_csv(OUT / "daily_completeness.csv", index=False)
    gaps.to_csv(OUT / "missing_intervals.csv", index=False)
    stats.to_csv(OUT / "variable_statistics.csv", index=False)
    meta.to_csv(OUT / "detector_metadata.csv")
    pd.DataFrame(columns=["segment_id", "station_id", "detector_id", "lane", "route",
                          "direction", "latitude", "longitude", "spatial_order"]).to_csv(
        OUT / "segment_mapping.csv", index=False
    )
    normalized = data.assign(
        station_id=data.detector_id.map(meta.station_id),
        segment_id=pd.Series(pd.NA, index=data.index, dtype="string"),
        lane=data.detector_id.map(meta.lane_number_from_right).astype("Int16"),
    )[["timestamp", "detector_id", "station_id", "segment_id", "lane", *MEASURES]]
    normalized.to_parquet(OUT / "normalized_data.parquet", index=False, engine="pyarrow")
    pd.DataFrame([{
        "route": "I-94", "direction": "WB", "stations_observed": meta.station_id.nunique(),
        "stations_required": 45, "route_length_km": pd.NA,
        "observed_endpoints_geodesic_km": meta.loc["961", "straight_line_to_927_m"] / 1000,
        "data_availability": "30 days for the five observed lane detectors only",
        "usable_pct_observed": 100 * quality.usable_records.sum() / len(data),
        "status": "FAIL_EXTRACT_NOT_FULL_ROUTE",
    }]).to_csv(OUT / "route_candidates.csv", index=False)
    offsets = sorted({str(t.utcoffset()) for t in TICKS.tz_localize(ZoneInfo("America/Chicago"))})
    config = {
        "scope": "observed extract only; not a selected 45-station corridor",
        "route": "I-94", "direction": "WB", "dataset_selected": False,
        "first_bin": TICKS[0].isoformat(), "last_bin": TICKS[-1].isoformat(),
        "interval_seconds": 30, "timestamp_timezone": None,
        "dst_reference_zone": "America/Chicago", "local_offsets_in_window": offsets,
        "required_stations": 45, "expected_45_segment_records_after_lane_aggregation": 45 * len(TICKS),
        "station_ids_observed": meta.station_id.tolist(), "target_segments_assigned": False,
        "raw_archive": archive, "csv_sessions": files,
    }
    (OUT / "dataset_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    draw(data, meta, quality, daily)
    print(quality.to_string(index=False))
    print(f"CSV={len(files)} JSON={len(archive)} records={len(data)} "
          f"usable={quality.usable_records.sum()} missing_runs={len(gaps)} DST={offsets}")


if __name__ == "__main__":
    main()
