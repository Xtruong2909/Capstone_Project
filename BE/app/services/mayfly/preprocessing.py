from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["timestamp", "detector_id", "traffic_volume", "occupancy", "latitude", "longitude"]


def integrate(
    source: dict[str, Path], dates: pd.DatetimeIndex, detectors: list[str]
) -> pd.DataFrame:
    frames = []
    frequency = dates.freq
    for day, grid in pd.Series(dates, index=dates).groupby(dates.normalize()):
        path = source[str(day.date())]
        frame = pd.read_csv(path, dtype={"detector_id": str})
        if list(frame.columns) != COLUMNS:
            raise ValueError(f"Unexpected CSV schema: {path}")
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="raise", format="ISO8601")
        frame = frame.set_index(["timestamp", "detector_id"])
        expected = pd.MultiIndex.from_product([grid.values, detectors], names=frame.index.names)
        if not frame.index.is_unique or not frame.index.sort_values().equals(
            expected.sort_values()
        ):
            missing = len(expected.difference(frame.index))
            extra = len(frame.index.difference(expected))
            duplicates = int(frame.index.duplicated().sum())
            raise ValueError(
                f"{path.name}: missing={missing}, off-grid or unknown={extra}, duplicates={duplicates}; expected {frequency}"
            )
        frames.append(frame.reindex(expected))
    return pd.concat(frames).reset_index()


def clean(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    result = frame.copy()
    invalid_rows = pd.Series(False, index=frame.index)
    report = {}
    for column in ("traffic_volume", "occupancy"):
        values = pd.to_numeric(frame[column], errors="coerce")
        finite = np.isfinite(values)
        negative = finite & (values < 0)
        eligible = values.where(finite & ~negative)
        invalid_domain = (
            (eligible % 1 != 0) & eligible.notna() if column == "traffic_volume" else eligible > 100
        )
        invalid = ~finite | negative | invalid_domain
        result[column] = values.mask(invalid)
        invalid_rows |= invalid
        report[column] = {
            "missing_or_nonfinite": int((~finite).sum()),
            "negative": int(negative.sum()),
            "negative_codes": {str(k): int(v) for k, v in values[negative].value_counts().items()},
            "other_domain_violations": int(invalid_domain.sum()),
        }
    report["invalid_rows"] = int(invalid_rows.sum())
    return result, report


def to_wide(frame: pd.DataFrame, detectors: list[str]) -> pd.DataFrame:
    pairs = [
        (field, detector) for detector in detectors for field in ("traffic_volume", "occupancy")
    ]
    wide = frame.pivot(
        index="timestamp", columns="detector_id", values=["traffic_volume", "occupancy"]
    )
    wide = wide.reindex(columns=pd.MultiIndex.from_tuples(pairs))
    wide.columns = [
        f"{'volume' if field == 'traffic_volume' else field}_{detector}"
        for field, detector in pairs
    ]
    return wide


def aggregate(wide: pd.DataFrame, bins: int) -> pd.DataFrame:
    # Label at the exclusive window end (Forecast Origin), not the final bin start.
    volumes = wide.columns.str.startswith("volume_")
    rolling = wide.rolling(bins, min_periods=bins)
    values = rolling.sum()
    values.loc[:, ~volumes] /= bins
    return values.shift(1)


def features(aggregated: pd.DataFrame, bins: int, steps: int) -> np.ndarray:
    return np.stack(
        [aggregated.shift(lag * bins).to_numpy() for lag in range(steps - 1, -1, -1)],
        axis=1,
    )


def targets(volume: pd.Series, bins: int) -> pd.Series:
    return volume.rolling(bins, min_periods=bins).sum().shift(1 - bins)


def partitions(index: pd.DatetimeIndex, config: dict) -> dict[str, np.ndarray]:
    starts = [config[key] for key in ("start", "validation_start", "test_start", "end")]
    duration = pd.Timedelta(seconds=config["bin_seconds"] * config["target_bins"])
    return {
        name: (index >= pd.Timestamp(start)) & (index + duration <= pd.Timestamp(end))
        for name, start, end in zip(
            ("train", "validation", "test"), starts[:-1], starts[1:], strict=True
        )
    }


def clip_inputs(
    wide: pd.DataFrame, train_end: str, quantile: float
) -> tuple[pd.DataFrame, pd.Series]:
    volume_columns = wide.columns.str.startswith("volume_")
    thresholds = wide.loc[wide.index < train_end, volume_columns].quantile(quantile)
    clipped = wide.copy()
    clipped.loc[:, volume_columns] = wide.loc[:, volume_columns].clip(upper=thresholds, axis=1)
    return clipped, thresholds
