"""Build one five-minute Volume target per detector and join the existing features."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from aggregate_mayfly_time import DETECTORS, ROOT, STRIDE, digest
from build_mayfly_features import CONFIGURATIONS, INPUT_STEPS, feature_names

PUBLIC = ROOT / "FE/public"
PREPROCESSED = PUBLIC / "mayfly-preprocessing"
FEATURES = PUBLIC / "mayfly-spatiotemporal-features"
AGGREGATION = PUBLIC / "mayfly-temporal-aggregation"
OUTPUT = PUBLIC / "mayfly-target-construction"
METADATA = ROOT / "MnDOT_Mayfly/assessment/detector_metadata.csv"
HORIZON = pd.Timedelta(minutes=5)
BINS = int(HORIZON / STRIDE)
KEY = ["forecast_origin", "target_detector"]


def spatial_order(path: Path, detectors: list[str]) -> tuple[list[dict], str]:
    meta = pd.read_csv(path, dtype={"detector_id": str})
    meta = meta.loc[meta.detector_id.isin(detectors)].sort_values(
        "upstream_to_downstream_rank"
    )
    ordered = meta.detector_id.tolist()
    upstream = pd.to_numeric(meta.upstream_detector_id).astype("Int64").astype("string")
    downstream = (
        pd.to_numeric(meta.downstream_detector_id).astype("Int64").astype("string")
    )
    if (
        ordered != detectors
        or meta.station_id.nunique() != len(detectors)
        or not meta.route.eq("I-94").all()
        or not meta.direction.eq("WB").all()
        or not meta.lane_type.eq("mainline").all()
        or meta.snapshot_timestamp_utc.nunique() != 1
        or not meta.longitude.diff().iloc[1:].lt(0).all()
        or upstream.iloc[1:].tolist() != ordered[:-1]
        or downstream.iloc[:-1].tolist() != ordered[1:]
        or not pd.isna(upstream.iloc[0])
        or not pd.isna(downstream.iloc[-1])
    ):
        raise ValueError(
            "Cannot confirm the I-94 WB station order from the saved IRIS snapshot."
        )
    return meta[["detector_id", "station_id", "cross_section"]].to_dict(
        "records"
    ), meta.snapshot_timestamp_utc.iloc[0]


def build_target(
    source: pd.DataFrame, detector: str, grid: pd.DatetimeIndex
) -> pd.DataFrame:
    series = source.loc[source.detector_id.eq(detector)].set_index("timestamp")
    present = series.loc[~series.index.duplicated(keep=False)].reindex(grid)
    volume = present.volume
    # Occupancy is not a target. Its quality does not invalidate a usable Volume.
    valid_volume = (
        np.isfinite(volume)
        & volume.ge(0)
        & present.volume_invalid.eq(False)
        & present.invalid_timestamp.eq(False)
        & present.conflicting_key.eq(False)
    )
    clean = volume.where(valid_volume)
    future = np.lib.stride_tricks.sliding_window_view(clean.to_numpy(), BINS)
    complete = np.isfinite(future).all(axis=1)
    starts = grid[: len(future)][complete]
    values = future[complete].sum(axis=1)
    target = pd.DataFrame(
        {
            "forecast_origin": starts,
            "target_detector": detector,
            "target_start": starts,
            "target_end": starts + HORIZON,
            "target_volume": values,
        }
    )
    # Independently reconstruct the label from timestamp-keyed bins.
    for offset in sorted({0, len(target) // 2, len(target) - 1}):
        row = target.iloc[offset]
        inputs = clean.reindex(
            pd.date_range(
                row.target_start, row.target_end, freq=STRIDE, inclusive="left"
            )
        )
        if (
            len(inputs) != BINS
            or inputs.isna().any()
            or not np.isclose(inputs.sum(), row.target_volume)
        ):
            raise ValueError(
                f"Target validation failed: {detector} {row.forecast_origin}."
            )
    return target


def validate_feature_artifact(
    features: pd.DataFrame,
    config: dict,
    metadata: dict,
    columns: list[str],
    first: pd.Timestamp,
    last: pd.Timestamp,
) -> None:
    origin = pd.DatetimeIndex(features.forecast_origin)
    cadence = (origin - first) % STRIDE
    minimum = first + pd.Timedelta(minutes=config["input_history_minutes"])
    if (
        features.columns.tolist() != ["forecast_origin", *columns]
        or len(features) != config["valid_samples"]
        or not origin.is_unique
        or not origin.is_monotonic_increasing
        or origin.min() < minimum
        or origin.max() > last
        or not (cadence == pd.Timedelta(0)).all()
        or not np.isfinite(features[columns].to_numpy()).all()
        or config["input_steps"] != INPUT_STEPS
        or metadata["output_timestamp"][config["resolution"]]
        not in {"original start of bin", "exclusive end"}
    ):
        raise ValueError(f"Invalid feature artifact for {config['configuration']}.")


def publish_preview(
    target: pd.DataFrame, masks: np.ndarray, detector: str, output: Path
) -> None:
    data = target.loc[masks > 0, ["forecast_origin", "target_volume"]].copy()
    data["mask"] = masks[masks > 0]
    # Forecast origins use their actual local calendar date (00:00 belongs to that day).
    folder = output / "series" / detector
    folder.mkdir(parents=True, exist_ok=True)
    days = data.forecast_origin.dt.normalize()
    for day, rows in data.groupby(days):
        preview = {
            "seconds": (
                (rows.forecast_origin - day).dt.total_seconds().astype(int)
            ).tolist(),
            "volume": rows.target_volume.tolist(),
            "configuration_mask": rows["mask"].tolist(),
        }
        (folder / f"{day.date()}.json").write_text(
            json.dumps(preview, separators=(",", ":")), encoding="utf-8"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preprocessed", type=Path, default=PREPROCESSED)
    parser.add_argument("--features", type=Path, default=FEATURES)
    parser.add_argument("--aggregation", type=Path, default=AGGREGATION)
    parser.add_argument("--metadata", type=Path, default=METADATA)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.output.resolve() in {
        path.resolve() for path in (args.preprocessed, args.features, args.aggregation)
    }:
        parser.error("Choose a separate output directory.")
    feature_summary = args.features / "summary.json"
    aggregated_config = args.aggregation / "aggregation_config.json"
    preprocessed_path = args.preprocessed / "cleaned_data.parquet"
    features_meta = json.loads(feature_summary.read_text(encoding="utf-8"))
    aggregated_meta = json.loads(aggregated_config.read_text(encoding="utf-8"))
    source_hash = digest(preprocessed_path)
    if (
        source_hash != aggregated_meta["input"]["sha256"]
        or digest(aggregated_config) != features_meta["aggregation_config_sha256"]
        or aggregated_meta["source_timestamp"]
        != "start of the 30-second observation interval"
        or aggregated_meta["window"] != "[window_start, window_end)"
        or features_meta["stride_seconds"] != 30
    ):
        raise ValueError(
            "Feature and target sources must share the verified preprocessed dataset."
        )
    detectors = features_meta["detectors"]
    if len(detectors) != 5 or set(detectors) != DETECTORS:
        raise ValueError("Expected the five Mayfly I-94 WB detectors.")
    positions, snapshot = spatial_order(args.metadata, detectors)
    default = detectors[len(detectors) // 2]
    first = pd.Timestamp(features_meta["first_day"])
    end = pd.Timestamp(features_meta["last_day"]) + pd.Timedelta(days=1)
    grid = pd.date_range(first, end, freq=STRIDE, inclusive="left")
    inputs = pd.read_parquet(
        preprocessed_path,
        columns=[
            "timestamp",
            "detector_id",
            "volume",
            "volume_invalid",
            "invalid_timestamp",
            "conflicting_key",
        ],
    )
    if set(inputs.detector_id) != DETECTORS:
        raise ValueError("Preprocessed detectors do not match the feature manifest.")
    canonical = {
        detector: build_target(inputs, detector, grid) for detector in detectors
    }
    targets = pd.concat(canonical.values(), ignore_index=True)
    if targets.duplicated(KEY).any() or targets.target_end.gt(end).any():
        raise ValueError("Duplicate target key or target beyond dataset end.")

    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    targets.to_parquet(output / "target_data.parquet", index=False, compression="zstd")
    feature_columns = feature_names(detectors)
    results = []
    masks = {
        detector: np.zeros(len(rows), dtype="uint8")
        for detector, rows in canonical.items()
    }
    configuration_items = features_meta["configurations"]
    if {
        item["configuration"]: item["resolution"] for item in configuration_items
    } != CONFIGURATIONS:
        raise ValueError("Unexpected configurations in the feature manifest.")
    for index, config in enumerate(configuration_items):
        resolution = config["resolution"]
        source = args.features / config["output"]
        if (
            digest(source) != config["output_sha256"]
            or digest(args.aggregation / config["source"]) != config["source_sha256"]
        ):
            raise ValueError("Feature or aggregate no longer matches its manifest.")
        features = pd.read_parquet(source)
        validate_feature_artifact(
            features, config, aggregated_meta, feature_columns, first, end
        )
        filename = f"supervised_{resolution}.parquet"
        for detector, labels in canonical.items():
            matched = features.merge(
                labels, on="forecast_origin", validate="one_to_one", sort=False
            )
            if not matched.target_start.eq(matched.forecast_origin).all():
                raise ValueError("Target start is misaligned with forecast origin.")
            reference = labels.set_index("forecast_origin").target_volume.reindex(
                matched.forecast_origin
            )
            np.testing.assert_array_equal(
                matched.target_volume.to_numpy(), reference.to_numpy()
            )
            within = int(features.forecast_origin.le(end - HORIZON).sum())
            location = (
                filename if detector == default else f"detectors/{detector}/{filename}"
            )
            destination = output / location
            destination.parent.mkdir(parents=True, exist_ok=True)
            matched.to_parquet(destination, index=False, compression="zstd")
            masks[detector][
                labels.forecast_origin.isin(matched.forecast_origin).to_numpy()
            ] |= 1 << index
            results.append(
                {
                    "configuration": config["configuration"],
                    "resolution": resolution,
                    "target_detector": detector,
                    "input_features": len(feature_columns),
                    "target": "Volume",
                    "valid_inputs": len(features),
                    "valid_samples": len(matched),
                    "excluded_outside_dataset": len(features) - within,
                    "excluded_incomplete_target": within - len(matched),
                    "configuration_mask": 1 << index,
                    "output": location,
                }
            )
    for detector, labels in canonical.items():
        publish_preview(labels, masks[detector], detector, output)
    pd.DataFrame(results).to_csv(output / "sample_validation_report.csv", index=False)
    config = {
        "dataset": features_meta["dataset"],
        "paper": aggregated_meta["paper"],
        "sections": ["3.1", "3.2"],
        "input_detectors": detectors,
        "spatial_order": positions,
        "spatial_snapshot": snapshot,
        "metadata_sha256": digest(args.metadata),
        "default_target_detector": default,
        "target_variable": "Volume",
        "target_window": "[forecast_origin, forecast_origin + 5 minutes)",
        "output_minutes": 5,
        "target_bins": BINS,
        "stride_seconds": 30,
        "input_features": len(feature_columns),
        "first_day": features_meta["first_day"],
        "last_day": features_meta["last_day"],
        "end_exclusive": end.isoformat(),
        "preprocessed_sha256": source_hash,
        "features_manifest_sha256": digest(feature_summary),
    }
    (output / "target_config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )
    (output / "summary.json").write_text(
        json.dumps({"config": config, "results": results}, indent=2),
        encoding="utf-8",
    )
    print(f"{len(targets)} valid labels across {len(detectors)} detectors")
    print(
        pd.DataFrame(results).pivot(
            index="target_detector", columns="configuration", values="valid_samples"
        )
    )


if __name__ == "__main__":
    main()
