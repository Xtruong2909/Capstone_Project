"""Mayfly historical lookup and fixed-parameter causal ARIMA."""

import os
import warnings
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.arima.model import ARIMA

from app.schemas.mayfly_experiment import ArimaSettings, HistoricalSettings
from app.services import mayfly_normalization as normalization

PUBLIC = normalization.ROOT.parent / "FE/public"
TARGETS = Path(os.environ.get("MAYFLY_TARGET_DIR", PUBLIC / "mayfly-target-construction"))
VOLUME = Path(
    os.environ.get("MAYFLY_VOLUME_FILE", PUBLIC / "mayfly-preprocessing/cleaned_data.parquet")
)


def local_time(value: object) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tz is not None:
        raise ValueError("Dùng thời gian địa phương của dataset, không kèm múi giờ.")
    return timestamp


def calendar_range(config: dict, side: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    period = config["split"][side]
    return local_time(period["start"]), local_time(period["end_exclusive"])


def target_series(detector: str) -> pd.Series:
    frame = pd.read_parquet(
        TARGETS / "target_data.parquet", filters=[("target_detector", "=", detector)]
    )
    series = frame.set_index("forecast_origin").target_volume.sort_index()
    if not series.index.is_unique or not np.isfinite(series).all():
        raise ValueError("Target Mayfly không hợp lệ hoặc trùng timestamp.")
    return series


def slot_keys(index: pd.DatetimeIndex, settings: HistoricalSettings) -> pd.MultiIndex:
    minute = index.hour * 60 + index.minute
    group = np.zeros(len(index), dtype=int)
    if settings.grouping == "weekday_weekend":
        group = (index.dayofweek >= 5).astype(int)
    elif settings.grouping == "day_of_week":
        group = index.dayofweek
    return pd.MultiIndex.from_arrays(
        [group, minute // settings.slot_minutes * settings.slot_minutes], names=["group", "minute"]
    )


def historical(
    settings: HistoricalSettings, context: dict, folder: Path, check: Callable[[], None]
) -> dict:
    series = target_series(context["detector"])
    window = pd.Timedelta(minutes=context["horizon"])
    dates = series.index
    selected = series.loc[
        (dates >= local_time(settings.start)) & (dates + window <= local_time(settings.end))
    ]
    if selected.empty:
        raise ValueError("Khoảng Train đã chọn không có Target hợp lệ.")
    check()
    keyed = selected.set_axis(slot_keys(selected.index, settings))
    slots = keyed.groupby(level=["group", "minute"]).agg(["mean", "count"])
    slots.reset_index().to_parquet(folder / "slots.parquet", index=False)
    return {
        "rows": len(selected),
        "days": selected.index.normalize().nunique(),
        "slots": len(slots),
        "overall_mean": float(selected.mean()),
        "artifact": "slots.parquet",
    }


def historical_predict(folder: Path, report: dict, index: pd.DatetimeIndex) -> np.ndarray:
    settings = HistoricalSettings.model_validate(report["configuration"])
    table = pd.read_parquet(folder / "slots.parquet").set_index(["group", "minute"])
    values = table["mean"].reindex(slot_keys(index, settings))
    if settings.missing == "train_mean":
        values = values.fillna(report["output"]["overall_mean"])
    return values.to_numpy()


def volume_series(
    detector: str, start: pd.Timestamp, end: pd.Timestamp, base_seconds: int, resolution: int
) -> pd.Series:
    raw = pd.read_parquet(
        VOLUME,
        columns=["detector_id", "timestamp", "volume", "volume_invalid", "invalid_timestamp"],
        filters=[
            ("detector_id", "=", detector),
            ("timestamp", ">=", start),
            ("timestamp", "<", end),
        ],
    )
    raw = raw.loc[~raw.invalid_timestamp]
    if raw.timestamp.duplicated().any():
        raise ValueError("Volume có timestamp trùng; cần kiểm tra nguồn đã tiền xử lý.")
    ticks = pd.date_range(start, end, freq=f"{base_seconds}s", inclusive="left")
    values = raw.set_index("timestamp").volume.where(~raw.set_index("timestamp").volume_invalid)
    values = values.where(np.isfinite(values) & values.ge(0)).reindex(ticks)
    if resolution != base_seconds:
        values = values.resample(f"{resolution}s", origin=start).sum(
            min_count=resolution // base_seconds
        )
    # Label series by exclusive bin end: at origin t, only bins ending <= t are observable.
    values.index += pd.Timedelta(seconds=resolution)
    return values


def arima_history_start(settings: ArimaSettings, context: dict) -> pd.Timestamp:
    _, train_end = calendar_range(context, "train")
    return (train_end - pd.Timedelta(hours=settings.history_hours)).ceil(f"{settings.resolution}s")


def arima_model(series: pd.Series, settings: ArimaSettings) -> ARIMA:
    values = np.sqrt(series) if settings.transform == "sqrt" else series
    return ARIMA(
        values,
        order=(settings.p, settings.d, settings.q),
        trend=settings.trend,
        enforce_stationarity=settings.enforce_stationarity,
        enforce_invertibility=settings.enforce_invertibility,
    )


def finite(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def fit_arima(
    settings: ArimaSettings,
    context: dict,
    folder: Path,
    check: Callable[[], None],
    progress: Callable[[str, int], None],
) -> dict:
    start, end = arima_history_start(settings, context), calendar_range(context, "train")[1]
    series = volume_series(context["detector"], start, end, context["stride"], settings.resolution)
    observations = int(series.notna().sum())
    if observations <= settings.p + settings.d + settings.q + 2:
        raise ValueError("Chuỗi Train không đủ quan sát cho bậc ARIMA đã chọn.")
    iterations = 0

    def iteration(_: np.ndarray) -> None:
        nonlocal iterations
        check()
        iterations += 1
        progress("Tối ưu likelihood", iterations)

    check()
    with warnings.catch_warnings(record=True) as messages:
        warnings.simplefilter("always")
        result = arima_model(series, settings).fit(
            method="statespace", method_kwargs={"maxiter": settings.maxiter, "callback": iteration}
        )
    check()
    if not np.isfinite(result.params).all():
        raise ValueError("ARIMA trả về hệ số không hữu hạn.")
    np.save(folder / "params.npy", result.params.to_numpy(), allow_pickle=False)
    return {
        "rows": observations,
        "grid_rows": len(series),
        "missing": int(series.isna().sum()),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "parameters": {name: float(value) for name, value in result.params.items()},
        "aic": finite(result.aic),
        "bic": finite(result.bic),
        "log_likelihood": finite(result.llf),
        "converged": bool(result.mle_retvals.get("converged")),
        "iterations": iterations,
        "warnings": list(dict.fromkeys(str(item.message) for item in messages)),
        "summary": result.summary().as_text(),
        "artifact": "params.npy",
    }


def arima_predict(
    folder: Path, report: dict, context: dict, origins: pd.DatetimeIndex, check: Callable[[], None]
) -> np.ndarray:
    settings = ArimaSettings.model_validate(report["configuration"])
    start = arima_history_start(settings, context)
    step = pd.Timedelta(seconds=settings.resolution)
    horizon = pd.Timedelta(minutes=context["horizon"])
    end = origins.max() + horizon
    values = volume_series(context["detector"], start, end, context["stride"], settings.resolution)
    check()
    model = arima_model(values, settings)
    params = np.load(folder / "params.npy", allow_pickle=False)
    filtered = model.filter(params).filter_results
    check()
    # predicted_state[:, i+1] is conditioned only on observations up to the bin END at i.
    positions = values.index.get_indexer(origins)
    valid = positions >= 0
    output = np.full(len(origins), np.nan)
    idx = positions[valid] + 1
    state = filtered.predicted_state[:, idx]
    design = filtered.design[:, :, 0]
    transition = filtered.transition[:, :, 0]
    offsets = filtered.state_intercept
    observation_offsets = filtered.obs_intercept
    forecast = np.zeros(idx.size)
    for lead in range(int(horizon / step)):
        check()
        obs = (
            observation_offsets[0, idx + lead]
            if observation_offsets.shape[1] > 1
            else observation_offsets[0, 0]
        )
        prediction = (design @ state).ravel() + obs
        forecast += np.square(prediction) if settings.transform == "sqrt" else prediction
        state_offset = offsets[:, idx + lead] if offsets.shape[1] > 1 else offsets[:, :1]
        state = transition @ state + state_offset
    output[valid] = forecast
    return output
