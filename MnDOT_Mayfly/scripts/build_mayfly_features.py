"""Create feature-only matrices from the existing Mayfly temporal aggregates."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from aggregate_mayfly_time import DETECTORS, SIZES, STRIDE, digest
from aggregate_mayfly_time import OUTPUT as AGGREGATES

OUTPUT = AGGREGATES.parent / "mayfly-spatiotemporal-features"
INPUT_STEPS = 20
VARIABLES = ("volume", "occupancy")
CONFIGURATIONS = {"A1": "30s", "A2": "5min", "A3": "15min"}
SOURCE_COLUMNS = [
    "detector_id",
    "resolution",
    "window_start",
    "window_end",
    "volume",
    "occupancy",
    "expected_observations",
    "valid_observations",
    "is_valid",
]


def feature_names(detectors: list[str]) -> list[str]:
    return [
        f"D{detector}_{variable}_lag{lag:02d}"
        for detector in detectors
        for variable in VARIABLES
        for lag in range(1, INPUT_STEPS + 1)
    ]


def build_configuration(
    source: pd.DataFrame,
    detectors: list[str],
    ends: pd.DatetimeIndex,
    resolution: str,
    width: int,
) -> tuple[pd.DataFrame, int]:
    """Lag k uses the keyed aggregate ending at origin − (k−1) × resolution."""
    duration = width * STRIDE
    keys = ["window_end", "detector_id"]
    if (
        set(source.detector_id) != set(detectors)
        or not source.resolution.eq(resolution).all()
        or source.duplicated(keys).any()
        or not source.window_end.isin(ends[width - 1 :]).all()
        or not (source.window_end - source.window_start).eq(duration).all()
        or not source.expected_observations.eq(width).all()
        or not source.is_valid.eq(source.valid_observations.eq(width)).all()
    ):
        raise ValueError(
            f"Unexpected aggregate coordinates or validity flags for {resolution}."
        )

    index = pd.MultiIndex.from_product([ends, detectors], names=keys)
    aligned = source.set_index(keys).reindex(index)
    cube = (
        aligned[list(VARIABLES)]
        .to_numpy(dtype="float64")
        .reshape(len(ends), len(detectors), 2)
    )
    valid = aligned.is_valid.eq(True).to_numpy().reshape(len(ends), len(detectors))
    finite = np.isfinite(cube).all(axis=2)
    if (valid & ~finite).any():
        raise ValueError(
            f"Valid aggregate marked with missing measurements: {resolution}."
        )
    offsets = width * np.arange(INPUT_STEPS)
    candidates = np.arange(width * INPUT_STEPS - 1, len(ends))
    history = candidates[:, None] - offsets
    keep = (valid & finite).all(axis=1)[history].all(axis=1)
    values = (
        cube[history[keep]]
        .transpose(0, 2, 3, 1)
        .reshape(int(keep.sum()), len(detectors) * len(VARIABLES) * INPUT_STEPS)
    )
    features = pd.DataFrame(values, columns=feature_names(detectors))
    features.insert(0, "forecast_origin", ends[candidates[keep]])
    return features, len(candidates)


def verify_samples(
    source: pd.DataFrame, features: pd.DataFrame, detectors: list[str], width: int
) -> None:
    """Check every feature in representative rows by keyed timestamps, not row offsets."""
    if features.empty:
        raise ValueError("No complete feature vectors were produced.")
    by_key = source.set_index(["window_end", "detector_id"])
    duration = width * STRIDE
    for pos in sorted({0, len(features) // 2, len(features) - 1}):
        row = features.iloc[pos]
        origin = row.forecast_origin
        for lag in range(1, INPUT_STEPS + 1):
            end = origin - (lag - 1) * duration
            for detector in detectors:
                aggregate = by_key.loc[(end, detector)]
                if not aggregate.is_valid or aggregate.window_start != end - duration:
                    raise ValueError(f"Incomplete lag at {detector}, {end}.")
                for variable in VARIABLES:
                    if (
                        row[f"D{detector}_{variable}_lag{lag:02d}"]
                        != aggregate[variable]
                    ):
                        raise ValueError(
                            f"Feature mismatch for {detector}, {variable}, {end}."
                        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=AGGREGATES)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Use a separate directory for feature output.")
    config_path = args.input / "aggregation_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    detectors = config["detectors"]
    if (
        len(detectors) != 5
        or set(detectors) != DETECTORS
        or config["stride_seconds"] != 30
        or config["resolutions"] != SIZES
        or config["first_day"] != "2016-04-01"
        or config["last_day"] != "2016-04-30"
    ):
        raise ValueError("Expected the existing Mayfly I-94 WB April 2016 aggregation.")
    start = pd.Timestamp(config["first_day"])
    end = pd.Timestamp(config["last_day"]) + pd.Timedelta(days=1)
    ends = pd.date_range(start + STRIDE, end, freq=STRIDE)
    days = pd.date_range(start, end, freq="D", inclusive="left")
    valid_origins = {str(day.date()): {} for day in days}
    manifest = []
    args.output.mkdir(parents=True, exist_ok=True)
    for name, resolution in CONFIGURATIONS.items():
        width = SIZES[resolution]
        path = args.input / f"aggregated_{resolution}.parquet"
        source = pd.read_parquet(path, columns=SOURCE_COLUMNS)
        features, candidates = build_configuration(
            source, detectors, ends, resolution, width
        )
        verify_samples(source, features, detectors, width)
        destination = args.output / f"features_{resolution}.parquet"
        features.to_parquet(destination, index=False, compression="zstd")
        origins = features.forecast_origin
        # Match the aggregation preview convention: the last bin of a local
        # day is presented as 24:00 on that day, not 00:00 of the next day.
        owner_day = (origins - STRIDE).dt.normalize()
        seconds = (origins - owner_day).dt.total_seconds().astype(int)
        for day, series in seconds.groupby(owner_day):
            valid_origins[str(day.date())][name] = series.tolist()
        manifest.append(
            {
                "configuration": name,
                "resolution": resolution,
                "resolution_seconds": width * 30,
                "input_steps": INPUT_STEPS,
                "input_history_minutes": INPUT_STEPS * width / 2,
                "feature_count": len(features.columns) - 1,
                "stride_seconds": 30,
                "detectors": ",".join(detectors),
                "variables": ",".join(VARIABLES),
                "candidate_origins": candidates,
                "valid_samples": len(features),
                "excluded_incomplete": candidates - len(features),
                "first_forecast_origin": origins.iloc[0].isoformat(),
                "last_forecast_origin": origins.iloc[-1].isoformat(),
                "source": path.name,
                "source_sha256": digest(path),
                "output": destination.name,
                "output_sha256": digest(destination),
            }
        )

    by_day = args.output / "origins"
    by_day.mkdir(exist_ok=True)
    for day, origins in valid_origins.items():
        (by_day / f"{day}.json").write_text(
            json.dumps(origins, separators=(",", ":")), encoding="utf-8"
        )
    report = pd.DataFrame(manifest)
    report.to_csv(args.output / "feature_manifest.csv", index=False)
    summary = {
        "dataset": config["dataset"],
        "detectors": detectors,
        "stride_seconds": 30,
        "first_day": config["first_day"],
        "last_day": config["last_day"],
        "configurations": manifest,
        "aggregation_config_sha256": digest(config_path),
    }
    (args.output / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(
        report[
            [
                "configuration",
                "resolution",
                "candidate_origins",
                "valid_samples",
                "excluded_incomplete",
                "feature_count",
            ]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
