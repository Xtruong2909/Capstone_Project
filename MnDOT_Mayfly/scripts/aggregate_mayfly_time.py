"""Produce complete-window, detector-level Mayfly aggregates from preprocessed bins."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PREPROCESSED = ROOT / "FE/public/mayfly-preprocessing"
OUTPUT = ROOT / "FE/public/mayfly-temporal-aggregation"
SIZES = {"30s": 1, "5min": 10, "15min": 30}
DETECTORS = {"961", "953", "940", "5001", "927"}
STRIDE = pd.Timedelta(seconds=30)
MEASUREMENTS = ["volume", "occupancy"]


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def align_bins(
    source: pd.DataFrame, detector: str, grid: pd.DatetimeIndex
) -> pd.DataFrame:
    rows = source.loc[source.detector_id.astype(str).eq(detector)].set_index(
        "timestamp"
    )
    # No arbitrary choice among conflicting values. The key remains on the grid.
    unambiguous = rows.loc[~rows.index.duplicated(keep=False)]
    bins = unambiguous.reindex(grid)
    valid = bins.eligible.eq(True) & np.isfinite(bins[MEASUREMENTS]).all(axis=1)
    bins["is_valid"] = valid
    return bins


def aggregate(
    bins: pd.DataFrame, detector: str, resolution: str, size: int
) -> pd.DataFrame:
    starts = bins.index[: len(bins) - size + 1]
    ends = bins.index[size - 1 :] + STRIDE
    counts = (
        bins.is_valid.astype("int16")
        .rolling(size, min_periods=size)
        .sum()
        .iloc[size - 1 :]
    )
    values = bins[MEASUREMENTS]
    if size > 1:
        values = values.where(bins.is_valid, np.nan)
        values = pd.DataFrame(
            {
                "volume": values.volume.rolling(size, min_periods=size).sum(),
                "occupancy": values.occupancy.rolling(size, min_periods=size).mean(),
            }
        ).iloc[size - 1 :]
    valid = counts.eq(size)
    return pd.DataFrame(
        {
            "timestamp": starts if size == 1 else ends,
            "detector_id": detector,
            "resolution": resolution,
            "window_start": starts,
            "window_end": ends,
            "volume": values.volume.to_numpy(),
            "occupancy": values.occupancy.to_numpy(),
            "expected_observations": np.full(len(ends), size, dtype="int16"),
            "valid_observations": counts.to_numpy(dtype="int16"),
            "is_valid": valid.to_numpy(),
        }
    )


def validate_windows(
    result: pd.DataFrame,
    bins: pd.DataFrame,
    size: int,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> pd.DataFrame:
    # Independent interval check: reconstruct [start, end) from the source,
    # including windows at each boundary and around the first bad observation.
    positions = {0, 1, len(result) // 2, len(result) - 1, 16 * 2880 + 960}
    bad = result.index[~result.is_valid]
    if len(bad):
        positions.update((int(bad[0]), int(bad[-1])))
    evidence = []
    for pos in sorted(i for i in positions if 0 <= i < len(result)):
        row = result.iloc[pos]
        window = bins.loc[row.window_start : row.window_end - STRIDE]
        ok = len(window) == size
        ok &= window.index.equals(
            pd.date_range(row.window_start, periods=size, freq=STRIDE)
        )
        valid_count = int(window.is_valid.sum())
        ok &= row.valid_observations == valid_count and row.is_valid == (
            valid_count == size
        )
        ok &= start <= row.window_start and row.window_end <= end
        ok &= window.index[-1] + STRIDE == row.window_end
        ok &= row.timestamp == (row.window_start if size == 1 else row.window_end)
        if size == 1:
            expected = window[MEASUREMENTS].iloc[0].tolist()
        elif row.is_valid:
            expected = [float(window.volume.sum()), float(window.occupancy.mean())]
        else:
            expected = [np.nan, np.nan]
        ok &= np.allclose(expected, [row.volume, row.occupancy], equal_nan=True)
        if not ok:
            raise ValueError(
                f"Validation failed: {row.detector_id} {row.resolution} {row.window_end}."
            )
        evidence.append(
            {
                **row.to_dict(),
                "input_first_timestamp": window.index[0],
                "input_last_timestamp": window.index[-1],
                "independent_volume": expected[0],
                "independent_occupancy": expected[1],
                "status": "PASS",
            }
        )
    return pd.DataFrame(evidence)


def audit_result(table: pd.DataFrame, size: int, grid: pd.DatetimeIndex) -> None:
    if len(table) != len(grid) - size + 1:
        raise ValueError("Incorrect number of complete temporal windows.")
    if not table.timestamp.diff().iloc[1:].eq(STRIDE).all():
        raise ValueError("Output stride is not 30 seconds.")
    if not table.window_end.sub(table.window_start).eq(size * STRIDE).all():
        raise ValueError("Incorrect window duration.")
    if size > 1 and table.loc[~table.is_valid, MEASUREMENTS].notna().any().any():
        raise ValueError("An incomplete window contains a partial aggregate.")


def publish_series(
    tables: dict[str, pd.DataFrame], detector: str, output: Path
) -> None:
    # Compare all resolutions by information-availability time. Midnight at
    # a day's right edge is included as 24:00 of that day.
    combined = pd.concat(
        {
            name: table.set_index("window_end")[
                ["volume", "occupancy", "valid_observations"]
            ]
            for name, table in tables.items()
        },
        axis=1,
    )
    series = output / "series" / detector
    series.mkdir(parents=True, exist_ok=True)
    for day, records in combined.groupby((combined.index - STRIDE).normalize()):
        seconds = ((records.index - day).total_seconds()).astype(int)
        packed = {
            "seconds_from_midnight": seconds.tolist(),
            "resolutions": {
                name: json.loads(
                    records[name].to_json(orient="values", double_precision=15)
                )
                for name in tables
            },
        }
        (series / f"{day.date()}.json").write_text(
            json.dumps(packed, separators=(",", ":")),
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PREPROCESSED)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Output must be separate from the preprocessed input.")
    source_path = args.input / "cleaned_data.parquet"
    meta_path = args.input / "split_config.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    source = pd.read_parquet(source_path)
    detectors = meta["detectors"]
    start = pd.Timestamp(meta["train"]["start"])
    end = pd.Timestamp(meta["test"]["end_exclusive"])
    if (
        len(detectors) != 5
        or set(detectors) != DETECTORS
        or set(source.detector_id.astype(str)) != DETECTORS
        or meta["bin_seconds"] != 30
        or start != pd.Timestamp("2016-04-01")
        or end != pd.Timestamp("2016-05-01")
    ):
        raise ValueError(
            "Expected the April 2016 Mayfly I-94 WB five-detector extract."
        )
    grid = pd.date_range(start, end, freq=STRIDE, inclusive="left")
    invalid_time = ~source.timestamp.isin(grid)
    if not invalid_time.eq(source.invalid_timestamp).all():
        raise ValueError(
            "Source timestamp flags do not agree with the configured 30-second grid."
        )
    source_hash = digest(source_path)
    args.output.mkdir(parents=True, exist_ok=True)
    all_tables: dict[str, list[pd.DataFrame]] = {name: [] for name in SIZES}
    report = []
    validation = []
    for detector in detectors:
        bins = align_bins(source, detector, grid)
        tables = {}
        for name, size in SIZES.items():
            table = aggregate(bins, detector, name, size)
            audit_result(table, size, grid)
            validation.append(validate_windows(table, bins, size, start, end))
            valid_rows = int(table.is_valid.sum())
            report.append(
                {
                    "detector_id": detector,
                    "resolution": name,
                    "window_bins": size,
                    "stride_seconds": 30,
                    "windows": len(table),
                    "valid_windows": valid_rows,
                    "invalid_windows": len(table) - valid_rows,
                    "valid_pct": 100 * valid_rows / len(table),
                }
            )
            tables[name] = table
            all_tables[name].append(table)
        publish_series(tables, detector, args.output)

    invalid_measurement = source[["volume_invalid", "occupancy_invalid"]].any(axis=1)
    joined = pd.DataFrame(report)
    checks = pd.concat(validation, ignore_index=True)
    for name, blocks in all_tables.items():
        pd.concat(blocks, ignore_index=True).to_parquet(
            args.output / f"aggregated_{name}.parquet", index=False
        )
    joined.to_csv(args.output / "aggregation_report.csv", index=False)
    checks.to_csv(args.output / "aggregation_validation.csv", index=False)
    config = {
        "dataset": meta["dataset"],
        "paper": meta["paper"],
        "section": "3.2",
        "detectors": detectors,
        "first_day": str(start.date()),
        "last_day": str((end - STRIDE).date()),
        "stride_seconds": 30,
        "resolutions": SIZES,
        "clock": "Archive local clock, no offset assigned",
        "source_timestamp": "start of the 30-second observation interval",
        "output_timestamp": {
            "30s": "original start of bin",
            "5min": "exclusive end",
            "15min": "exclusive end",
        },
        "window": "[window_start, window_end)",
        "input": {
            "file": source_path.name,
            "sha256": source_hash,
            "config_sha256": digest(meta_path),
            "rows": len(source),
            "missing_timestamps": len(grid) * len(detectors)
            - len(
                source.loc[~invalid_time].drop_duplicates(["timestamp", "detector_id"])
            ),
            "ineligible_rows": int((~source.eligible).sum()),
            "invalid_measurement_rows": int(invalid_measurement.sum()),
            "winsorized_volume_count": int(source.volume_changed.sum()),
        },
        "series_fields": ["volume", "occupancy", "valid_observations"],
    }
    (args.output / "aggregation_config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )
    totals = joined.groupby("resolution")[
        ["windows", "valid_windows", "invalid_windows"]
    ].sum()
    result = {
        "config": config,
        "totals": totals.reset_index().to_dict("records"),
        "detectors": report,
        "checks": len(checks),
        "examples": json.loads(
            checks.to_json(orient="records", date_format="iso", double_precision=12)
        ),
    }
    (args.output / "summary.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print(totals.to_string())
    print(f"{len(checks)} independent windows matched; source SHA-256 {source_hash}")


if __name__ == "__main__":
    main()
