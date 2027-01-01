"""Clean the five-lane April Mayfly extract and publish auditable results."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from assess_data_understanding import KEY, ROOT, TICKS, load_source

DETECTORS = ("961", "953", "940", "5001", "927")
TEST_START = pd.Timestamp("2016-04-21")
END = pd.Timestamp("2016-05-01")
QUANTILE = 0.9997
FIELDS = ("volume", "occupancy")
PAPER = "https://doi.org/10.1155/2020/7057519"


def validate_measurement(
    raw: pd.Series, upper: int | None
) -> tuple[pd.Series, pd.Series]:
    values = pd.to_numeric(raw, errors="coerce").astype("float64")
    finite = np.isfinite(values)
    invalid = ~finite | values.lt(0)
    invalid |= (
        values.gt(upper) if upper is not None else values.where(finite).mod(1).ne(0)
    )
    return values.mask(invalid), raw.notna() & invalid


def clean_and_cap(source: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    if set(source.detector_id) != set(DETECTORS):
        raise ValueError("Expected exactly the five configured I-94 WB detectors.")
    raw = source.drop_duplicates().copy()
    # Keep conflicting values for investigation. Exclude every row of the
    # conflicting key from fitting and downstream windows; never pick a winner.
    raw["conflicting_key"] = raw.duplicated(KEY, keep=False) & raw.timestamp.notna()
    raw["invalid_timestamp"] = ~raw.timestamp.isin(TICKS)
    raw["period"] = pd.Series(pd.NA, index=raw.index, dtype="string")
    raw.loc[raw.timestamp.isin(TICKS[TICKS < TEST_START]), "period"] = "Train"
    raw.loc[raw.timestamp.isin(TICKS[TICKS >= TEST_START]), "period"] = "Test"
    for field, upper in (("volume", None), ("occupancy", 100)):
        raw[f"{field}_raw"] = raw[field].astype("string")
        raw[f"{field}_missing_original"] = raw[field].isna()
        raw[field], raw[f"{field}_invalid"] = validate_measurement(raw[field], upper)
    raw["volume_before_winsorization"] = raw.volume
    raw["measurement_missing"] = raw[list(FIELDS)].isna().any(axis=1)
    raw["eligible"] = ~(
        raw.measurement_missing | raw.conflicting_key | raw.invalid_timestamp
    )
    valid_key = ~(raw.conflicting_key | raw.invalid_timestamp)
    caps = []
    for detector in DETECTORS:
        stable = raw.detector_id.eq(detector) & valid_key
        fit = stable & raw.period.eq("Train").fillna(False) & raw.volume.notna()
        if not fit.any():
            raise ValueError(f"No valid Train Volume for detector {detector}.")
        threshold = float(
            raw.loc[fit, "volume"].quantile(QUANTILE, interpolation="linear")
        )
        valid = stable & raw.volume.notna()
        changed = valid & raw.volume.gt(threshold)
        raw.loc[changed, "volume"] = threshold
        for period in ("Train", "Test"):
            mask = raw.period.eq(period).fillna(False)
            n = int((valid & mask).sum())
            counts = int((changed & mask).sum())
            caps.append(
                {
                    "detector_id": detector,
                    "period": period,
                    "quantile": QUANTILE,
                    "threshold": threshold,
                    "train_fit_count": int(fit.sum()),
                    "valid_volume_count": n,
                    "changed_count": counts,
                    "changed_pct": 100 * counts / n if n else None,
                }
            )
    raw["volume_changed"] = raw.volume.lt(raw.volume_before_winsorization)
    raw.sort_values(KEY, kind="stable", inplace=True, ignore_index=True)
    return raw, pd.DataFrame(caps)


def summarize(
    source: pd.DataFrame, cleaned: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    gaps = []
    for detector in DETECTORS:
        before = source.loc[source.detector_id.eq(detector)]
        after = cleaned.loc[cleaned.detector_id.eq(detector)]
        original_missing = after[[f"{k}_missing_original" for k in FIELDS]].any(axis=1)
        bad = after[[f"{k}_invalid" for k in FIELDS] + ["invalid_timestamp"]].any(
            axis=1
        )
        absent = TICKS.difference(after.timestamp)
        gaps.extend((detector, timestamp) for timestamp in absent)
        rows.append(
            {
                "detector_id": detector,
                "rows_before": len(before),
                "rows_after": len(after),
                "expected_timestamps": len(TICKS),
                "missing_timestamps": len(absent),
                "missing_timestamp_pct": 100 * len(absent) / len(TICKS),
                "duplicate_keys_extra_rows": int(before.duplicated(KEY).sum()),
                "exact_duplicates_removed": len(before) - len(after),
                "conflicting_rows_retained": int(after.conflicting_key.sum()),
                "missing_rows_before": int(
                    before[list(FIELDS)].isna().any(axis=1).sum()
                ),
                "missing_rows_before_pct": 100
                * before[list(FIELDS)].isna().any(axis=1).mean(),
                "missing_rows_after": int(after.measurement_missing.sum()),
                "missing_rows_after_pct": 100 * after.measurement_missing.mean(),
                "volume_missing_before": int(before.volume.isna().sum()),
                "occupancy_missing_before": int(before.occupancy.isna().sum()),
                "volume_missing_after": int(after.volume.isna().sum()),
                "occupancy_missing_after": int(after.occupancy.isna().sum()),
                "volume_invalid": int(after.volume_invalid.sum()),
                "volume_negative_codes": int(
                    pd.to_numeric(after.volume_raw, errors="coerce").lt(0).sum()
                ),
                "occupancy_invalid": int(after.occupancy_invalid.sum()),
                "invalid_timestamp_rows": int(after.invalid_timestamp.sum()),
                "invalid_rows": int(bad.sum()),
                "rows_valid_before": int(
                    (~(original_missing | bad | after.conflicting_key)).sum()
                ),
                "rows_eligible": int(after.eligible.sum()),
                "volume_changed": int(after.volume_changed.sum()),
            }
        )
    return pd.DataFrame(rows), pd.DataFrame(gaps, columns=["detector_id", "timestamp"])


def figures(data: pd.DataFrame, report: pd.DataFrame, output: Path) -> None:
    def save(fig: plt.Figure, name: str) -> None:
        fig.tight_layout()
        fig.savefig(output / f"{name}.png", dpi=145)
        plt.close(fig)

    # Visualize one complete local day with the largest observed clipping change.
    if data.volume_changed.any():
        peak = data.loc[(data.volume_before_winsorization - data.volume).idxmax()]
    else:
        peak = data.loc[data.volume_before_winsorization.idxmax()]
    sample = data.loc[
        data.detector_id.eq(peak.detector_id)
        & data.timestamp.dt.normalize().eq(peak.timestamp.normalize())
        & ~data.conflicting_key
    ]
    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(
        sample.timestamp,
        sample.volume_before_winsorization,
        label="Before",
        linewidth=0.8,
    )
    ax.plot(
        sample.timestamp, sample.volume, label="After", linewidth=0.8, linestyle="--"
    )
    ax.set(
        title=f"Detector {peak.detector_id} · {peak.timestamp.date()}",
        ylabel="Vehicles / 30 s",
        xlabel="Local time",
    )
    ax.legend()
    save(fig, "volume_before_after")

    values = data.loc[~data.conflicting_key & ~data.invalid_timestamp]
    fig, ax = plt.subplots(figsize=(8, 4))
    bins = np.histogram_bin_edges(
        values.volume_before_winsorization.dropna(), bins="auto"
    )
    for field, label in (
        ("volume_before_winsorization", "Before"),
        ("volume", "After"),
    ):
        ax.hist(
            values[field].dropna(), bins=bins, label=label, histtype="step", log=True
        )
    ax.set(
        xlabel="Vehicles / 30 s",
        ylabel="Records (log scale)",
        title="Volume distribution",
    )
    ax.legend()
    save(fig, "volume_distribution")

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(report.detector_id, report.invalid_rows, color="#ab4d25")
    ax.set(
        title="Invalid records detected before cleaning",
        xlabel="Detector",
        ylabel="Records",
    )
    save(fig, "invalid_records")

    fig, ax = plt.subplots(figsize=(8, 4))
    positions = np.arange(len(report))
    ax.bar(positions - 0.2, report.missing_rows_before, 0.4, label="Original missing")
    ax.bar(
        positions + 0.2, report.missing_rows_after, 0.4, label="Missing after cleaning"
    )
    ax.set(
        title="Missing measurements after masking invalid values",
        ylabel="Records",
        xlabel="Detector",
        xticks=positions,
        xticklabels=report.detector_id,
    )
    ax.legend()
    save(fig, "quality_before_after")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT.parent / "FE/public/mayfly-preprocessing"
    )
    output = parser.parse_args().output
    source, inventory = load_source()
    cleaned, thresholds = clean_and_cap(source)
    report, gaps = summarize(source, cleaned)
    config = {
        "dataset": "MnDOT Mayfly · I-94 Westbound",
        "scope": "reduced replication at lane detector level; no lane aggregation",
        "detectors": list(DETECTORS),
        "bin_seconds": 30,
        "timezone": "archive local clock; no offset assigned",
        "train": {
            "start": TICKS[0].isoformat(),
            "end_exclusive": TEST_START.isoformat(),
        },
        "test": {"start": TEST_START.isoformat(), "end_exclusive": END.isoformat()},
        "winsorization": {
            "variable": "volume",
            "quantile": QUANTILE,
            "fit": "Train per detector",
            "interpolation": "linear",
        },
        "paper": PAPER,
        "section": "3.2",
        "input_files": inventory,
    }
    output.mkdir(parents=True, exist_ok=True)
    cleaned.to_parquet(output / "cleaned_data.parquet", index=False)
    thresholds.to_csv(output / "winsorization_thresholds.csv", index=False)
    report.to_csv(output / "preprocessing_report.csv", index=False)
    gaps.to_csv(output / "missing_timestamps.csv", index=False)
    cleaned.loc[cleaned.conflicting_key].to_csv(
        output / "conflicting_keys.csv", index=False
    )
    (output / "split_config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )
    figures(cleaned, report, output)
    public_config = {
        key: value for key, value in config.items() if key != "input_files"
    }
    examples = (
        cleaned.loc[cleaned.volume_changed]
        .sort_values("timestamp")
        .groupby(["detector_id", "period"], sort=False)
        .head(2)[
            [
                "timestamp",
                "detector_id",
                "period",
                "volume_before_winsorization",
                "volume",
            ]
        ]
    )
    result = {
        "config": public_config,
        "quality": report.to_dict("records"),
        "thresholds": json.loads(thresholds.to_json(orient="records")),
        "examples": json.loads(examples.to_json(orient="records", date_format="iso")),
    }
    # Write the web summary after the downloadable files are ready.
    (output / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(report.to_string(index=False))
    print(thresholds.to_string(index=False))


if __name__ == "__main__":
    main()
