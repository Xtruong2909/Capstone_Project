"""Read complete local sessions; compare area counts with finite-line crossings.

No aggregation, experiment, or source file is modified. Each confirmed crossing
is counted, including a vehicle returning across the same line.
"""

import math
import time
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
from app.services.recording_time_service import recording_start_from_filename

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


@lru_cache(maxsize=1)
def _read_session(path: str, modified: int, offset: int, count: int) -> tuple[pd.DataFrame, int]:
    del modified  # cache invalidates when the local source changes
    if count <= 0 or count > MAX_SESSION_ROWS:
        raise HTTPException(422, "Hỗ trợ session từ 1 đến 12 triệu điểm quỹ đạo")
    parts: list[pa.RecordBatch] = []
    position = 0
    with pq.ParquetFile(path) as file:
        if offset + count > file.metadata.num_rows:
            raise HTTPException(409, "Ranh giới session không khớp Parquet")
        required = {"track_id", "lat", "lon", "time"}
        if not required.issubset(file.schema_arrow.names):
            raise HTTPException(422, "Cần track_id, lat, lon và time để đếm qua đường")
        # pNEUMA speed is already km/h; normalization preserves this unit.
        # Do not substitute avg_speed (a whole-track average) for crossing speed.
        columns = sorted(required | ({"speed"} if "speed" in file.schema_arrow.names else set()))
        for batch in file.iter_batches(batch_size=131_072, columns=columns):
            end = position + batch.num_rows
            lo, hi = max(offset, position), min(offset + count, end)
            if hi > lo:
                parts.append(batch.slice(lo - position, hi - lo))
            position = end
            if position >= offset + count:
                break
    data = pa.Table.from_batches(parts).to_pandas()
    valid = data.track_id.notna() & np.isfinite(data[["lat", "lon", "time"]]).all(axis=1)
    valid &= data.lat.between(-90, 90) & data.lon.between(-180, 180)
    invalid = int((~valid).sum())
    data = data.loc[valid].sort_values(["track_id", "time"]).reset_index(drop=True)
    data["speed"] = pd.to_numeric(data.get("speed", np.nan), errors="coerce")
    data.loc[~np.isfinite(data.speed) | data.speed.lt(0), "speed"] = np.nan
    if data.empty:
        raise HTTPException(422, "Session không có tọa độ hợp lệ")
    if data.duplicated(["track_id", "time"]).any():
        raise HTTPException(422, "Trùng thời điểm trong cùng quỹ đạo; cần làm sạch trước khi đếm")
    return data, invalid


def _data(source: SessionSource) -> tuple[pd.DataFrame, int]:
    path: Path = resolve_stored_file_path(source.stored_path)
    return _read_session(str(path), path.stat().st_mtime_ns, source.offset, source.count)


def _public(source: SessionSource) -> PreviewSession:
    return PreviewSession(id=source.session_id, filename=source.filename, dataset_name=source.dataset_name)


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
    low, high = data[["lat", "lon"]].min(), data[["lat", "lon"]].max()
    center = data[["lat", "lon"]].median()
    # A visible trajectory point is the anchor; the proposed 30 m line is only
    # illustrative. The operator must confirm a road cross-section visually.
    sample = data.iloc[::100]
    anchor = sample.loc[((sample.lat-center.lat)**2 + (sample.lon-center.lon)**2).idxmin()]
    lng_offset = 15 / (111_320 * math.cos(math.radians(float(anchor.lat))))
    line = CountingLine(a=GeoPoint(lat=anchor.lat, lng=anchor.lon-lng_offset),
                        b=GeoPoint(lat=anchor.lat, lng=anchor.lon+lng_offset))
    tracks = data.track_id.drop_duplicates().to_numpy()
    selected_ids = tracks[np.linspace(0, len(tracks)-1, min(100, len(tracks)), dtype=int)]
    trajectories = []
    for track, points in data[data.track_id.isin(selected_ids)].groupby("track_id", sort=False):
        view = points.iloc[np.linspace(0, len(points)-1, min(100, len(points)), dtype=int)]
        trajectories.append(TrajectoryPreview(track_id=str(track), points=[
            GeoPoint(lat=lat, lng=lng) for lat, lng in zip(view.lat, view.lon, strict=True)
        ]))
    return FlowPreviewSource(batch_name=batch_name, sessions=[_public(s) for s in sources],
        session=_public(source), observation_count=len(data), invalid_observations=invalid,
        track_count=len(tracks), suggested_line=line,
        bounds=CountingLine(a=GeoPoint(lat=low.lat, lng=low.lon), b=GeoPoint(lat=high.lat, lng=high.lon)),
        trajectories=trajectories)


def crossing_events(data: pd.DataFrame, line: CountingLine) -> tuple[pd.DataFrame, int]:
    """Finite-segment intersection with 0.5 m dead band and 2 s continuity guard.

    Endpoint order defines positive/negative sides. A→B direction labels in the
    response mean negative→positive / positive→negative side, not travel along
    the counting line. Coordinates are explicitly lat/lng throughout.
    """
    scale_x = 111_320 * math.cos(math.radians(line.a.lat))
    dx, dy = (line.b.lng-line.a.lng)*scale_x, (line.b.lat-line.a.lat)*111_320
    length = math.hypot(dx, dy)
    if not 2 <= length <= 1000:
        raise HTTPException(422, "Đường đếm phải dài từ 2 đến 1.000 m")
    work = data.copy()
    work["speed"] = pd.to_numeric(work.get("speed", np.nan), errors="coerce")
    work.loc[~np.isfinite(work.speed) | work.speed.lt(0), "speed"] = np.nan
    work["x"] = (work.lon-line.a.lng)*scale_x
    work["y"] = (work.lat-line.a.lat)*111_320
    work["side"] = (dx*work.y-dy*work.x)/length
    # Ignore near-line noise; retain last confirmed side to bridge exact touches.
    work = work.loc[work.side.abs() > 0.5].copy()
    previous = work.groupby("track_id", sort=False)[["x", "y", "time", "side", "speed"]].shift()
    dt = work.time-previous.time
    rx, ry = work.x-previous.x, work.y-previous.y
    denominator = rx*dy-ry*dx
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (-previous.x*dy+previous.y*dx)/denominator
        u = (-previous.x*ry+previous.y*rx)/denominator
    changed = work.side*previous.side < 0
    plausible = dt.gt(0) & dt.le(2) & ((rx*rx+ry*ry)**0.5).le(80*dt)
    intersects = denominator.abs().gt(1e-9) & t.between(0, 1) & u.between(0, 1)
    events = work.loc[changed & plausible & intersects, ["track_id"]].copy()
    indices = events.index
    events["time"] = previous.time.loc[indices]+t.loc[indices]*dt.loc[indices]
    events["direction"] = np.where(work.side.loc[indices] > 0, "negative_to_positive", "positive_to_negative")
    events["lat"] = line.a.lat+(previous.y.loc[indices]+t.loc[indices]*ry.loc[indices])/111_320
    events["lng"] = line.a.lng+(previous.x.loc[indices]+t.loc[indices]*rx.loc[indices])/scale_x
    # Use one interpolated speed per passage, not every trajectory observation.
    # Both bracketing speeds must be valid; missing speed never removes a crossing.
    events["speed_kmh"] = (previous.speed.loc[indices]
        + t.loc[indices]*(work.speed.loc[indices]-previous.speed.loc[indices]))
    events = events.sort_values(["time", "track_id"]).reset_index(drop=True)
    return events, int((changed & ~plausible).sum())


def line_intersects_extent(data: pd.DataFrame, line: CountingLine) -> bool:
    """Reject a segment outside observed coordinate bounds; overlap is not proof of coverage."""
    lower, upper = 0.0, 1.0
    # Explicit lat/lng coordinates; clip the finite segment against the envelope.
    for start, end, values in [(line.a.lat, line.b.lat, data.lat),
                               (line.a.lng, line.b.lng, data.lon)]:
        delta = end - start
        minimum, maximum = float(values.min()), float(values.max())
        if abs(delta) < 1e-12:
            if not minimum <= start <= maximum:
                return False
            continue
        enter, leave = sorted(((minimum-start)/delta, (maximum-start)/delta))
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
    spatial_overlap = line_intersects_extent(data, line)
    events, rejected = crossing_events(data, line)
    start = recording_start_from_filename(source.filename)
    if start is None:
        raise HTTPException(422, "Không xác định được thời gian bắt đầu session")
    # pNEUMA time is seconds from this session's recording start, not another session.
    base = start.timestamp() if data.time.max() < 86400 else 0
    bins = np.floor((data.time+base)/60).astype("int64")
    counts = data.assign(bucket=bins).groupby("bucket").track_id.nunique()
    event_bins = np.floor((events.time+base)/60).astype("int64")
    directions = events.assign(bucket=event_bins).groupby(["bucket", "direction"]).size()
    event_speeds = events.assign(bucket=event_bins).groupby(["bucket", "direction"]).speed_kmh.agg(["sum", "count"])
    stamps = data.assign(bucket=bins).groupby("bucket").time.agg(["min", "max", "nunique"])
    timestamps = np.sort(data.time.unique())
    positive_steps = np.diff(timestamps)
    step = float(np.median(positive_steps[positive_steps > 0])) if len(timestamps) > 1 else 0
    minutes = []
    for bucket, count in counts.items():
        coverage = min(60, stamps.loc[bucket, "nunique"]*step)
        complete = bool(coverage >= 59.9 and stamps.loc[bucket, "max"]-stamps.loc[bucket, "min"]+step >= 59.9)
        positive = int(directions.get((bucket, "negative_to_positive"), 0))
        negative = int(directions.get((bucket, "positive_to_negative"), 0))
        forward_key, reverse_key = (bucket, "negative_to_positive"), (bucket, "positive_to_negative")
        forward_samples = int(event_speeds.loc[forward_key, "count"]) if forward_key in event_speeds.index else 0
        reverse_samples = int(event_speeds.loc[reverse_key, "count"]) if reverse_key in event_speeds.index else 0
        forward_sum = float(event_speeds.loc[forward_key, "sum"]) if forward_samples else 0.0
        reverse_sum = float(event_speeds.loc[reverse_key, "sum"]) if reverse_samples else 0.0
        speed_samples = forward_samples + reverse_samples
        stamp = start.fromtimestamp(int(bucket)*60, tz=start.tzinfo).isoformat()
        minutes.append(FlowMinute(timestamp=stamp, vehicle_count=int(count), a_to_b=positive,
            b_to_a=negative, crossings=positive+negative,
            traffic_flow=float(positive+negative) if complete and spatial_overlap else None, complete=complete,
            mean_speed_kmh=(forward_sum+reverse_sum)/speed_samples if speed_samples else None,
            a_to_b_mean_speed_kmh=forward_sum/forward_samples if forward_samples else None,
            b_to_a_mean_speed_kmh=reverse_sum/reverse_samples if reverse_samples else None,
            speed_sample_count=speed_samples, a_to_b_speed_sample_count=forward_samples,
            b_to_a_speed_sample_count=reverse_samples))
    examples = [CrossingExample(track_id=str(row.track_id),
        timestamp=(start.fromtimestamp(float(row.time)+base, tz=start.tzinfo)).isoformat(),
        direction=row.direction, position=GeoPoint(lat=row.lat, lng=row.lng),
        speed_kmh=float(row.speed_kmh) if math.isfinite(row.speed_kmh) else None)
        for row in events.head(30).itertuples()]
    return FlowPreviewResult(session_id=session_id, line=line, minutes=minutes,
        algorithm_version=FLOW_ALGORITHM_VERSION,
        line_intersects_observed_extent=spatial_overlap,
        total_crossings=len(events), rejected_segments=rejected, examples=examples,
        computation_ms=round((time.perf_counter()-started)*1000, 1))
