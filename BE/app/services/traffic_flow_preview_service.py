"""Read complete local sessions; compare area counts with finite-line crossings.

Supports both WGS84 (lat/lon) and local Cartesian metric (x/y meters) datasets,
dynamic IANA timezones, absolute epoch timestamps, and undated sessions without
pNEUMA-only filename hardcodes.
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud.crud_traffic_flow_preview import SessionSource, list_batch_one_sources
from app.schemas.traffic_flow_preview import (
    CountingLine,
    CrossingExample,
    FlowMinute,
    FlowPreviewResult,
    FlowPreviewSource,
    GeoPoint,
    PreviewSession,
    TrajectoryPreview,
)
from app.services.dataset_preview_service import resolve_stored_file_path
from app.services.recording_time_service import (
    EPOCH_MIN_SECONDS,
    resolve_dataset_timezone,
    resolve_session_start,
    resolve_zone,
)

MAX_SESSION_ROWS = 12_000_000
FLOW_ALGORITHM_VERSION = "finite-crossings-v2"


def _source(db: Session, session_id: UUID | None) -> tuple[list[SessionSource], SessionSource]:
    sources = list_batch_one_sources(db)
    if not sources:
        raise HTTPException(409, "Batch 01 local chưa có Parquet và ranh giới session hợp lệ")
    selected = next((source for source in sources if source.session_id == session_id), None)
    if session_id is not None and selected is None:
        raise HTTPException(404, "Session không thuộc dữ liệu Batch 01 local đã duyệt")
    return sources, selected or sources[0]


def _pick_column(names: list[str], *candidates: str) -> str | None:
    lower_map = {n.lower(): n for n in names}
    for cand in candidates:
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return None


@lru_cache(maxsize=2)
def _read_session_with_meta(
    path: str, modified: int, offset: int, count: int, preferred_crs: str | None = None,
) -> tuple[pd.DataFrame, int, dict[str, str]]:
    del modified  # cache invalidates when the local source changes
    if count <= 0 or count > MAX_SESSION_ROWS:
        raise HTTPException(422, "Hỗ trợ session từ 1 đến 12 triệu điểm quỹ đạo")
    parts: list[pa.RecordBatch] = []
    position = 0
    meta: dict[str, str] = {}
    with pq.ParquetFile(path) as file:
        if offset + count > file.metadata.num_rows:
            raise HTTPException(409, "Ranh giới session không khớp Parquet")
        if file.schema_arrow.metadata:
            for k, v in file.schema_arrow.metadata.items():
                meta[k.decode("utf-8", errors="ignore")] = v.decode("utf-8", errors="ignore")
        names = list(file.schema_arrow.names)
        track_col = _pick_column(names, "track_id", "vehicle_id", "veh_id", "object_id", "agent_id")
        time_col = _pick_column(names, "time", "timestamp", "datetime")
        lat_col = _pick_column(names, "lat", "latitude")
        lon_col = _pick_column(names, "lon", "lng", "longitude")
        x_col = _pick_column(names, "x", "translation_x", "xcenter", "pos_x")
        y_col = _pick_column(names, "y", "translation_y", "ycenter", "pos_y")
        speed_col = _pick_column(names, "speed", "velocity")

        crs = (preferred_crs or meta.get("coordinate_system") or "").lower()
        has_wgs84 = bool(lat_col and lon_col)
        has_local = bool(x_col and y_col)
        if crs == "local_meters" and has_local:
            use_local = True
        elif has_wgs84:
            use_local = False
        elif has_local:
            use_local = True
        else:
            raise HTTPException(
                422,
                "Cần track_id, time và (lat, lon) hoặc (x, y) để đếm qua đường",
            )
        if not track_col or not time_col:
            raise HTTPException(
                422,
                "Cần track_id, lat/lon (hoặc x/y) và time để đếm qua đường",
            )

        coord_a_col, coord_b_col = (y_col, x_col) if use_local else (lat_col, lon_col)
        meta["coordinate_system"] = "local_meters" if use_local else "wgs84"

        selected_cols = list({track_col, coord_a_col, coord_b_col, time_col, *([speed_col] if speed_col else [])})
        for batch in file.iter_batches(batch_size=131_072, columns=selected_cols):
            end = position + batch.num_rows
            lo, hi = max(offset, position), min(offset + count, end)
            if hi > lo:
                parts.append(batch.slice(lo - position, hi - lo))
            position = end
            if position >= offset + count:
                break

    raw_df = pa.Table.from_batches(parts).to_pandas()
    data = pd.DataFrame({
        "track_id": raw_df[track_col],
        "lat": pd.to_numeric(raw_df[coord_a_col], errors="coerce"),
        "lon": pd.to_numeric(raw_df[coord_b_col], errors="coerce"),
        "time": pd.to_numeric(raw_df[time_col], errors="coerce"),
        "speed": pd.to_numeric(raw_df[speed_col], errors="coerce") if speed_col else np.nan,
    })

    valid = data.track_id.notna() & np.isfinite(data[["lat", "lon", "time"]]).all(axis=1)
    if meta["coordinate_system"] != "local_meters":
        valid &= data.lat.between(-90, 90) & data.lon.between(-180, 180)
    invalid = int((~valid).sum())
    data = data.loc[valid].sort_values(["track_id", "time"]).reset_index(drop=True)
    # Canonical Parquet v2 stores speed in km/h; convert only if explicitly tagged m/s.
    if str(meta.get("speed_unit", "")).strip().lower() in {"m/s", "ms"}:
        data["speed"] = data["speed"] * 3.6
    data.loc[~np.isfinite(data.speed) | data.speed.lt(0), "speed"] = np.nan
    if data.empty:
        raise HTTPException(422, "Session không có tọa độ hợp lệ")
    if data.duplicated(["track_id", "time"]).any():
        raise HTTPException(422, "Trùng thời điểm trong cùng quỹ đạo; cần làm sạch trước khi đếm")
    return data, invalid, meta


def _read_session(path: str, modified: int, offset: int, count: int) -> tuple[pd.DataFrame, int]:
    data, invalid, _meta = _read_session_with_meta(path, modified, offset, count)
    return data, invalid


def _data(source: SessionSource) -> tuple[pd.DataFrame, int]:
    path: Path = resolve_stored_file_path(source.stored_path)
    preferred_crs = getattr(source, "coordinate_system", None)
    data, invalid, meta = _read_session_with_meta(
        str(path), path.stat().st_mtime_ns, source.offset, source.count, preferred_crs,
    )
    if getattr(source, "timezone", None) and not meta.get("timezone"):
        meta = {**meta, "timezone": source.timezone}
    if getattr(source, "time_representation", None) and not meta.get("time_representation"):
        meta = {**meta, "time_representation": source.time_representation}
    data.attrs["flow_meta"] = meta
    return data, invalid


def _meta_from_data(source: SessionSource, data: pd.DataFrame) -> dict[str, str]:
    meta = dict(getattr(data, "attrs", {}).get("flow_meta") or {})
    if getattr(source, "coordinate_system", None) and not meta.get("coordinate_system"):
        meta["coordinate_system"] = source.coordinate_system
    if getattr(source, "timezone", None) and not meta.get("timezone"):
        meta["timezone"] = source.timezone
    if getattr(source, "time_representation", None) and not meta.get("time_representation"):
        meta["time_representation"] = source.time_representation
    return meta


def _coordinate_scales(lat_ref: float, coordinate_system: str) -> tuple[float, float]:
    if (coordinate_system or "wgs84").lower() == "local_meters":
        return 1.0, 1.0
    return 111_320 * math.cos(math.radians(lat_ref)), 111_320.0


def _public(source: SessionSource) -> PreviewSession:
    return PreviewSession(id=source.session_id, filename=source.filename, dataset_name=source.dataset_name)


def _resolve_flow_clock(
    source: SessionSource, data: pd.DataFrame, meta: dict[str, str],
) -> tuple[datetime, float, str]:
    tz_name = resolve_dataset_timezone(
        session=source,
        mapping_config={"timezone": meta.get("timezone") or getattr(source, "timezone", None)},
        filename=source.filename,
    )
    zone = resolve_zone(tz_name, fallback="UTC")
    start, zone = resolve_session_start(
        source,
        mapping_config={"timezone": tz_name},
        filename=source.filename,
        default_timezone=tz_name,
    )
    time_rep = str(meta.get("time_representation") or getattr(source, "time_representation", "") or "")
    is_epoch = time_rep == "epoch_seconds" or float(data.time.min()) >= EPOCH_MIN_SECONDS
    if is_epoch:
        anchor = datetime.fromtimestamp(float(data.time.min()), tz=zone)
        return anchor, 0.0, tz_name
    if start is None:
        # Undated relative-time dataset (e.g. TUMDOT-MUC): anchor at deterministic session epoch
        # in the dataset's resolved timezone instead of rejecting with HTTP 422.
        anchor = datetime(1970, 1, 1, tzinfo=zone)
        return anchor, 0.0, tz_name
    base = start.timestamp() if float(data.time.max()) < 86400 else 0.0
    return start, base, tz_name


def get_preview_source(
    db: Session, session_id: UUID | None, *,
    sources: list[SessionSource] | None = None, batch_name: str = "Batch 01",
) -> FlowPreviewSource:
    if sources is None:
        sources, source = _source(db, session_id)
    else:
        source = next((item for item in sources if item.session_id == session_id), None)
        if not sources or (session_id is not None and source is None):
            raise HTTPException(404, "Session không thuộc batch đã chọn")
        source = source or sources[0]
    data, invalid = _data(source)
    meta = _meta_from_data(source, data)
    crs = meta.get("coordinate_system", "wgs84")
    tz_name = resolve_dataset_timezone(
        session=source,
        mapping_config={"timezone": meta.get("timezone") or getattr(source, "timezone", None)},
        filename=source.filename,
    )
    low, high = data[["lat", "lon"]].min(), data[["lat", "lon"]].max()
    center = data[["lat", "lon"]].median()
    sample = data.iloc[::100]
    anchor = sample.loc[((sample.lat - center.lat) ** 2 + (sample.lon - center.lon) ** 2).idxmin()]
    scale_x, _scale_y = _coordinate_scales(float(anchor.lat), crs)
    lng_offset = 15.0 / scale_x if scale_x else 15.0
    line = CountingLine(
        a=GeoPoint(lat=float(anchor.lat), lng=float(anchor.lon) - lng_offset),
        b=GeoPoint(lat=float(anchor.lat), lng=float(anchor.lon) + lng_offset),
    )
    tracks = data.track_id.drop_duplicates().to_numpy()
    selected_ids = tracks[np.linspace(0, len(tracks) - 1, min(100, len(tracks)), dtype=int)]
    trajectories = []
    for track, points in data[data.track_id.isin(selected_ids)].groupby("track_id", sort=False):
        view = points.iloc[np.linspace(0, len(points) - 1, min(100, len(points)), dtype=int)]
        trajectories.append(TrajectoryPreview(track_id=str(track), points=[
            GeoPoint(lat=float(lat), lng=float(lng)) for lat, lng in zip(view.lat, view.lon, strict=True)
        ]))
    return FlowPreviewSource(
        batch_name=batch_name,
        coordinate_system=crs,
        timezone=tz_name,
        sessions=[_public(s) for s in sources],
        session=_public(source),
        observation_count=len(data),
        invalid_observations=invalid,
        track_count=len(tracks),
        suggested_line=line,
        bounds=CountingLine(
            a=GeoPoint(lat=float(low.lat), lng=float(low.lon)),
            b=GeoPoint(lat=float(high.lat), lng=float(high.lon)),
        ),
        trajectories=trajectories,
    )


def crossing_events(
    data: pd.DataFrame,
    line: CountingLine,
    *,
    coordinate_system: str = "wgs84",
    max_gap_seconds: float | None = None,
) -> tuple[pd.DataFrame, int]:
    """Finite-segment intersection with 0.5 m dead band and adaptive continuity guard."""
    scale_x, scale_y = _coordinate_scales(line.a.lat, coordinate_system)
    dx, dy = (line.b.lng - line.a.lng) * scale_x, (line.b.lat - line.a.lat) * scale_y
    length = math.hypot(dx, dy)
    if not 2 <= length <= 1000:
        raise HTTPException(422, "Đường đếm phải dài từ 2 đến 1.000 m")
    if max_gap_seconds is None:
        max_gap_seconds = 2.0
    work = data.copy()
    work["speed"] = pd.to_numeric(work.get("speed", np.nan), errors="coerce")
    work.loc[~np.isfinite(work.speed) | work.speed.lt(0), "speed"] = np.nan
    work["x"] = (work.lon - line.a.lng) * scale_x
    work["y"] = (work.lat - line.a.lat) * scale_y
    work["side"] = (dx * work.y - dy * work.x) / length
    work = work.loc[work.side.abs() > 0.5].copy()
    previous = work.groupby("track_id", sort=False)[["x", "y", "time", "side", "speed"]].shift()
    dt = work.time - previous.time
    rx, ry = work.x - previous.x, work.y - previous.y
    denominator = rx * dy - ry * dx
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (-previous.x * dy + previous.y * dx) / denominator
        u = (-previous.x * ry + previous.y * rx) / denominator
    changed = work.side * previous.side < 0
    plausible = dt.gt(0) & dt.le(max_gap_seconds) & ((rx * rx + ry * ry) ** 0.5).le(80 * dt)
    intersects = denominator.abs().gt(1e-9) & t.between(0, 1) & u.between(0, 1)
    events = work.loc[changed & plausible & intersects, ["track_id"]].copy()
    indices = events.index
    events["time"] = previous.time.loc[indices] + t.loc[indices] * dt.loc[indices]
    events["direction"] = np.where(
        work.side.loc[indices] > 0, "negative_to_positive", "positive_to_negative",
    )
    events["lat"] = line.a.lat + (previous.y.loc[indices] + t.loc[indices] * ry.loc[indices]) / scale_y
    events["lng"] = line.a.lng + (previous.x.loc[indices] + t.loc[indices] * rx.loc[indices]) / scale_x
    events["speed_kmh"] = (
        previous.speed.loc[indices]
        + t.loc[indices] * (work.speed.loc[indices] - previous.speed.loc[indices])
    )
    events = events.sort_values(["time", "track_id"]).reset_index(drop=True)
    return events, int((changed & ~plausible).sum())


def line_intersects_extent(data: pd.DataFrame, line: CountingLine) -> bool:
    """Reject a segment outside observed coordinate bounds; overlap is not proof of coverage."""
    lower, upper = 0.0, 1.0
    for start, end, values in [
        (line.a.lat, line.b.lat, data.lat),
        (line.a.lng, line.b.lng, data.lon),
    ]:
        delta = end - start
        minimum, maximum = float(values.min()), float(values.max())
        if abs(delta) < 1e-12:
            if not minimum <= start <= maximum:
                return False
            continue
        enter, leave = sorted(((minimum - start) / delta, (maximum - start) / delta))
        lower, upper = max(lower, enter), min(upper, leave)
        if lower > upper:
            return False
    return True


def calculate_preview(
    db: Session, session_id: UUID, line: CountingLine, *, source: SessionSource | None = None,
) -> FlowPreviewResult:
    started = time.perf_counter()
    if source is None:
        _, source = _source(db, session_id)
    data, _ = _data(source)
    meta = _meta_from_data(source, data)
    crs = meta.get("coordinate_system", "wgs84")
    spatial_overlap = line_intersects_extent(data, line)
    timestamps = np.sort(data.time.unique())
    positive_steps = np.diff(timestamps)
    step = float(np.median(positive_steps[positive_steps > 0])) if len(timestamps) > 1 else 0.0
    adaptive_gap = max(2.0, min(15.0, 4.0 * step)) if step > 0.5 else 2.0
    events, rejected = crossing_events(
        data, line, coordinate_system=crs, max_gap_seconds=adaptive_gap,
    )
    start, base, tz_name = _resolve_flow_clock(source, data, meta)
    zone = start.tzinfo
    bins = np.floor((data.time + base) / 60).astype("int64")
    counts = data.assign(bucket=bins).groupby("bucket").track_id.nunique()
    event_bins = np.floor((events.time + base) / 60).astype("int64")
    directions = events.assign(bucket=event_bins).groupby(["bucket", "direction"]).size()
    event_speeds = events.assign(bucket=event_bins).groupby(["bucket", "direction"]).speed_kmh.agg(["sum", "count"])
    stamps = data.assign(bucket=bins).groupby("bucket").time.agg(["min", "max", "nunique"])
    minutes = []
    for bucket, count in counts.items():
        coverage = min(60, stamps.loc[bucket, "nunique"] * step)
        complete = bool(coverage >= 59.9 and stamps.loc[bucket, "max"] - stamps.loc[bucket, "min"] + step >= 59.9)
        positive = int(directions.get((bucket, "negative_to_positive"), 0))
        negative = int(directions.get((bucket, "positive_to_negative"), 0))
        forward_key, reverse_key = (bucket, "negative_to_positive"), (bucket, "positive_to_negative")
        forward_samples = int(event_speeds.loc[forward_key, "count"]) if forward_key in event_speeds.index else 0
        reverse_samples = int(event_speeds.loc[reverse_key, "count"]) if reverse_key in event_speeds.index else 0
        forward_sum = float(event_speeds.loc[forward_key, "sum"]) if forward_samples else 0.0
        reverse_sum = float(event_speeds.loc[reverse_key, "sum"]) if reverse_samples else 0.0
        speed_samples = forward_samples + reverse_samples
        stamp = datetime.fromtimestamp(int(bucket) * 60, tz=zone).isoformat()
        minutes.append(FlowMinute(
            timestamp=stamp,
            vehicle_count=int(count),
            a_to_b=positive,
            b_to_a=negative,
            crossings=positive + negative,
            traffic_flow=float(positive + negative) if complete and spatial_overlap else None,
            complete=complete,
            mean_speed_kmh=(forward_sum + reverse_sum) / speed_samples if speed_samples else None,
            a_to_b_mean_speed_kmh=forward_sum / forward_samples if forward_samples else None,
            b_to_a_mean_speed_kmh=reverse_sum / reverse_samples if reverse_samples else None,
            speed_sample_count=speed_samples,
            a_to_b_speed_sample_count=forward_samples,
            b_to_a_speed_sample_count=reverse_samples,
        ))
    examples = [
        CrossingExample(
            track_id=str(row.track_id),
            timestamp=datetime.fromtimestamp(float(row.time) + base, tz=zone).isoformat(),
            direction=row.direction,
            position=GeoPoint(lat=float(row.lat), lng=float(row.lng)),
            speed_kmh=float(row.speed_kmh) if math.isfinite(row.speed_kmh) else None,
        )
        for row in events.head(30).itertuples()
    ]
    return FlowPreviewResult(
        session_id=session_id,
        algorithm_version=FLOW_ALGORITHM_VERSION,
        coordinate_system=crs,
        timezone=tz_name,
        line=line,
        line_intersects_observed_extent=spatial_overlap,
        minutes=minutes,
        total_crossings=len(events),
        rejected_segments=rejected,
        examples=examples,
        computation_ms=round((time.perf_counter() - started) * 1000, 1),
    )
