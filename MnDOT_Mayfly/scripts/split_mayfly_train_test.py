"""Chronological Mayfly holdout from existing supervised datasets, without model fitting."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from aggregate_mayfly_time import DETECTORS, digest
from build_mayfly_features import CONFIGURATIONS, feature_names
from build_mayfly_targets import (
    AGGREGATION,
    FEATURES,
    HORIZON,
    PREPROCESSED,
)
from build_mayfly_targets import (
    OUTPUT as TARGETS,
)

OUTPUT = TARGETS.parent / "mayfly-train-test"
INDEX_FIELDS = ["target_detector", "target_start", "target_end", "target_volume"]


def chronological_masks(
    source: pd.DataFrame, start: pd.Timestamp, boundary: pd.Timestamp, end: pd.Timestamp
) -> tuple[pd.Series, pd.Series, pd.Series]:
    starts = source.target_start
    ends = source.target_end
    if not (
        starts.eq(source.index).all()
        and ends.sub(starts).eq(HORIZON).all()
        and starts.ge(start).all()
        and ends.le(end).all()
    ):
        raise ValueError(
            "Source target intervals do not match their origins or dataset bounds."
        )
    train = starts.lt(boundary) & ends.le(boundary)
    test = starts.ge(boundary)
    crossing = starts.lt(boundary) & ends.gt(boundary)
    if not (train.astype(int) + test.astype(int) + crossing.astype(int)).eq(1).all():
        raise ValueError(
            "Every row must belong to exactly one split or cross-boundary exclusion."
        )
    return train, test, crossing


def check_feature_history(
    frame: pd.DataFrame, aggregated: pd.DataFrame, detectors: list[str], config: dict
) -> None:
    """Verify the existing feature values against past aggregate keys; do not generate new X."""
    width = pd.Timedelta(seconds=config["resolution_seconds"])
    if len(frame) != config["valid_samples"] or not frame.index.is_unique:
        raise ValueError("Feature manifest count or keys do not match.")
    # Each referenced aggregate must end no later than t and have positive length.
    for detector in detectors:
        source = aggregated.loc[aggregated.detector_id.eq(detector)].set_index(
            "window_end"
        )
        if not source.index.is_unique:
            raise ValueError("Aggregate window_end must be unique per detector.")
        for lag in range(1, config["input_steps"] + 1):
            ends = frame.index - (lag - 1) * width
            rows = source.reindex(ends)
            if (
                (rows.index > frame.index).any()
                or not rows.is_valid.eq(True).all()
                or not (rows.index - rows.window_start).eq(width).all()
            ):
                raise ValueError(f"Invalid feature history at {detector}, lag {lag}.")
            for variable in ("volume", "occupancy"):
                np.testing.assert_array_equal(
                    frame[f"D{detector}_{variable}_lag{lag:02d}"].to_numpy(),
                    rows[variable].to_numpy(),
                )


def export_split(
    frame: pd.DataFrame,
    columns: list[str],
    base: Path,
    output: Path,
    split: str,
    start: pd.Timestamp,
) -> dict:
    filename_x = base / f"X_{split}.parquet"
    filename_y = base / f"y_{split}.parquet"
    preview = base / f"preview_{split}.json"
    (output / base).mkdir(parents=True, exist_ok=True)
    # Parquet X is exactly 200 columns. The pandas y index is sample identity only.
    frame[columns].to_parquet(output / filename_x, index=False, compression="zstd")
    frame[["target_volume"]].to_parquet(
        output / filename_y, index=True, compression="zstd"
    )
    config = {
        "origins_seconds": ((frame.index - start).total_seconds()).astype(int).tolist(),
        "target_volume": frame.target_volume.tolist(),
    }
    (output / preview).write_text(
        json.dumps(config, separators=(",", ":")), encoding="utf-8"
    )
    return {
        "samples": len(frame),
        "x": filename_x.as_posix(),
        "y": filename_y.as_posix(),
        "preview": preview.as_posix(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", type=Path, default=TARGETS)
    parser.add_argument("--features", type=Path, default=FEATURES)
    parser.add_argument("--aggregation", type=Path, default=AGGREGATION)
    parser.add_argument("--preprocessed", type=Path, default=PREPROCESSED)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.output.resolve() in {
        path.resolve()
        for path in (args.targets, args.features, args.aggregation, args.preprocessed)
    }:
        parser.error("Use a separate output directory.")
    target_manifest = args.targets / "summary.json"
    feature_manifest = args.features / "summary.json"
    aggregation_manifest = args.aggregation / "aggregation_config.json"
    periods_path = args.preprocessed / "split_config.json"
    target_info = json.loads(target_manifest.read_text(encoding="utf-8"))
    config = target_info["config"]
    feature_info = json.loads(feature_manifest.read_text(encoding="utf-8"))
    aggregation_info = json.loads(aggregation_manifest.read_text(encoding="utf-8"))
    periods = json.loads(periods_path.read_text(encoding="utf-8"))
    start = pd.Timestamp(periods["train"]["start"])
    boundary = pd.Timestamp(periods["test"]["start"])
    end = pd.Timestamp(periods["test"]["end_exclusive"])
    if (
        start != pd.Timestamp("2016-04-01")
        or boundary != pd.Timestamp("2016-04-21")
        or end != pd.Timestamp("2016-05-01")
        or pd.Timestamp(periods["train"]["end_exclusive"]) != boundary
        or pd.Timestamp(config["end_exclusive"]) != end
        or config["output_minutes"] != 5
        or config["stride_seconds"] != 30
        or config["features_manifest_sha256"] != digest(feature_manifest)
        or feature_info["aggregation_config_sha256"] != digest(aggregation_manifest)
        or aggregation_info["input"]["config_sha256"] != digest(periods_path)
    ):
        raise ValueError(
            "Split and upstream source manifests must match the fitted April Mayfly interval."
        )

    detectors = config["input_detectors"]
    default = config["default_target_detector"]
    if len(detectors) != 5 or set(detectors) != DETECTORS or default not in detectors:
        raise ValueError("Unexpected Mayfly detector selection.")
    columns = feature_names(detectors)
    labels = pd.read_parquet(args.targets / "target_data.parquet").set_index(
        ["target_detector", "forecast_origin"]
    )
    if not labels.index.is_unique:
        raise ValueError("Duplicate keys in canonical Target.")
    outputs = []
    report = []
    common: dict[str, pd.DatetimeIndex] = {}
    args.output.mkdir(parents=True, exist_ok=True)
    for feature_config in feature_info["configurations"]:
        name = feature_config["configuration"]
        resolution = feature_config["resolution"]
        if CONFIGURATIONS[name] != resolution:
            raise ValueError("Unexpected configuration resolution.")
        feature_path = args.features / feature_config["output"]
        aggregate_path = args.aggregation / feature_config["source"]
        if (
            digest(feature_path) != feature_config["output_sha256"]
            or digest(aggregate_path) != feature_config["source_sha256"]
        ):
            raise ValueError(
                "Existing feature or aggregate differs from the signed-off manifest."
            )
        features = pd.read_parquet(feature_path).set_index("forecast_origin")
        if (
            features.columns.tolist() != columns
            or not features.index.is_monotonic_increasing
        ):
            raise ValueError("Feature order or chronological order changed.")
        check_feature_history(
            features,
            pd.read_parquet(aggregate_path),
            detectors,
            feature_config,
        )
        for detector in detectors:
            candidates = [
                item
                for item in target_info["results"]
                if item["configuration"] == name and item["target_detector"] == detector
            ]
            if len(candidates) != 1:
                raise ValueError(
                    f"Expected one supervised dataset for {detector}/{name}."
                )
            artifact = candidates[0]
            source_path = args.targets / artifact["output"]
            source = pd.read_parquet(source_path).set_index("forecast_origin")
            if (
                source.columns.tolist() != [*columns, *INDEX_FIELDS]
                or not source.index.is_unique
                or not source.index.is_monotonic_increasing
                or not source.target_detector.eq(detector).all()
                or source[INDEX_FIELDS].isna().any().any()
                or not np.isfinite(source[columns].to_numpy()).all()
                or not np.isfinite(source.target_volume).all()
                or len(source) != artifact["valid_samples"]
            ):
                raise ValueError(f"Invalid supervised dataset for {detector}/{name}.")
            canonical = labels.xs(detector, level="target_detector")
            pd.testing.assert_index_equal(
                source.index, features.index[features.index.isin(canonical.index)]
            )
            pd.testing.assert_frame_equal(
                source[columns], features.loc[source.index], check_exact=True
            )
            pd.testing.assert_frame_equal(
                source[INDEX_FIELDS[1:]],
                canonical.loc[source.index, INDEX_FIELDS[1:]],
                check_exact=True,
            )
            train_mask, test_mask, crossing = chronological_masks(
                source, start, boundary, end
            )
            train = source.loc[train_mask]
            test = source.loc[test_mask]
            if not train.index.intersection(test.index).empty:
                raise ValueError("Overlapping forecast origins between Train and Test.")
            base = (
                Path(name)
                if detector == default
                else Path("detectors") / detector / name
            )
            split_files = {
                "train": export_split(
                    train, columns, base, args.output, "train", start
                ),
                "test": export_split(test, columns, base, args.output, "test", start),
            }
            common[detector] = (
                common[detector].intersection(test.index)
                if detector in common
                else test.index
            )
            row = {
                "target_detector": detector,
                "configuration": name,
                "resolution": resolution,
                "resolution_seconds": feature_config["resolution_seconds"],
                "input_steps": feature_config["input_steps"],
                "input_features": len(columns),
                "supervised_samples": len(source),
                "training_samples": len(train),
                "testing_samples": len(test),
                "cross_boundary_excluded": int(crossing.sum()),
                "source": artifact["output"],
                "source_sha256": digest(source_path),
            }
            report.append(row)
            outputs.append({**row, "files": split_files})
    common_counts = {}
    for detector, origins in common.items():
        directory = (
            args.output if detector == default else args.output / "detectors" / detector
        )
        data = pd.DataFrame({"forecast_origin": origins, "target_detector": detector})
        data.to_parquet(directory / "common_test_origins.parquet", index=False)
        common_counts[detector] = len(origins)
    for row in report:
        row["common_test_samples"] = common_counts[row["target_detector"]]
    pd.DataFrame(report).to_csv(args.output / "split_report.csv", index=False)
    saved = {
        "dataset": config["dataset"],
        "paper": config["paper"],
        "section": "3.2",
        "method": "Chronological Holdout Split",
        "train": periods["train"],
        "test": periods["test"],
        "calendar_timezone": periods["timezone"],
        "split_boundary": boundary.isoformat(),
        "train_days": (boundary - start).days,
        "test_days": (end - boundary).days,
        "target_interval": "[target_start, target_end)",
        "target_minutes": config["output_minutes"],
        "stride_seconds": config["stride_seconds"],
        "default_target_detector": default,
        "input_detectors": detectors,
        "feature_columns": columns,
        "target_manifest_sha256": digest(target_manifest),
        "feature_manifest_sha256": digest(feature_manifest),
        "aggregation_manifest_sha256": digest(aggregation_manifest),
        "common_test_samples": common_counts,
    }
    (args.output / "split_config.json").write_text(
        json.dumps(saved, indent=2), encoding="utf-8"
    )
    (args.output / "summary.json").write_text(
        json.dumps({"config": saved, "results": outputs}, indent=2), encoding="utf-8"
    )
    table = pd.DataFrame(report)
    print(
        table.loc[
            table.target_detector.eq(default),
            [
                "configuration",
                "training_samples",
                "testing_samples",
                "cross_boundary_excluded",
                "common_test_samples",
            ],
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()
