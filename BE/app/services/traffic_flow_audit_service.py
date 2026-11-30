"""Replay raw observations and compare with a separate scalar crossing implementation.

Agreement tests the counting software against the supplied file trajectories.
Human annotations must be supplied independently; they are not generated here.
"""

import hashlib
import math
from datetime import datetime

import pandas as pd
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud.crud_traffic_flow_preview import SessionSource
from app.schemas.traffic_flow_preview import (
    AuditTrajectory,
    CountingLine,
    CrossingExample,
    FlowAuditRequest,
    FlowAuditResult,
    GeoPoint,
    TimedGeoPoint,
)
from app.services.dataset_preview_service import resolve_stored_file_path
from app.services.recording_time_service import recording_start_from_filename
from app.services.traffic_flow_preview_service import (
    FLOW_ALGORITHM_VERSION,
    _data,
    _public,
    _source,
    calculate_preview,
    crossing_events,
)


def reference_crossings(data: pd.DataFrame, line: CountingLine) -> list[tuple[str, float, str]]:
    """Scalar segment geometry, independently implemented without production event flags."""
    x_scale = 111_320 * math.cos(math.radians(line.a.lat))
    bx = (line.b.lng-line.a.lng)*x_scale
    by = (line.b.lat-line.a.lat)*111_320
    length = math.hypot(bx, by)
    if not 2 <= length <= 1000:
        raise HTTPException(422, "Đường đếm phải dài từ 2 đến 1.000 m")
    found: list[tuple[str, float, str]] = []
    # Sort within each track; adjacent confirmed positions on opposite sides
    # define one potential passage. Small movements inside the dead band stay neutral.
    for track, points in data.groupby("track_id", sort=False):
        previous: tuple[float, float, float, float] | None = None
        for stamp, lat, lng in points.sort_values("time")[["time", "lat", "lon"]].itertuples(index=False, name=None):
            x, y = (lng-line.a.lng)*x_scale, (lat-line.a.lat)*111_320
            side = (bx*y-by*x)/length
            if abs(side) <= .5:
                continue
            if previous is not None:
                old_t, old_x, old_y, old_side = previous
                dt = stamp-old_t
                if old_side*side < 0 and 0 < dt <= 2 and math.hypot(x-old_x, y-old_y) <= 80*dt:
                    # Interpolate signed distance to the infinite line, then
                    # verify that the intersection is inside the finite A–B segment.
                    fraction = old_side/(old_side-side)
                    hit_x, hit_y = old_x+fraction*(x-old_x), old_y+fraction*(y-old_y)
                    along = (hit_x*bx+hit_y*by)/(length*length)
                    if 0 <= along <= 1:
                        direction = "negative_to_positive" if side > 0 else "positive_to_negative"
                        found.append((str(track), float(old_t+fraction*dt), direction))
            previous = (stamp, x, y, side)
    return sorted(found, key=lambda item: (item[1], item[0]))


def get_flow_audit(
    db: Session, payload: FlowAuditRequest, *, source: SessionSource | None = None,
) -> FlowAuditResult:
    if source is None:
        _, source = _source(db, payload.session_id)
    data, _ = _data(source)
    preview = calculate_preview(db, payload.session_id, payload.line, source=source)
    minute_epoch = payload.minute.timestamp()
    minute = next((item for item in preview.minutes
        if abs(datetime.fromisoformat(item.timestamp).timestamp()-minute_epoch) < .001), None)
    if minute is None:
        raise HTTPException(404, "Phút được chọn không có dữ liệu trong phiên")
    start = recording_start_from_filename(source.filename)
    if start is None:
        raise HTTPException(422, "Không xác định được thời gian bắt đầu session")
    base = start.timestamp() if data.time.max() < 86400 else 0
    lower, upper = minute_epoch-base, minute_epoch-base+60
    # Two-second context covers every segment accepted by the continuity guard.
    window = data.loc[data.time.between(lower-2, upper+2)].copy()
    events, _ = crossing_events(window, payload.line)
    events = events.loc[events.time.ge(lower) & events.time.lt(upper)]
    reference = [item for item in reference_crossings(window, payload.line) if lower <= item[1] < upper]
    actual = sorted([(str(row.track_id), float(row.time), row.direction) for row in events.itertuples()],
        key=lambda item: (item[1], item[0]))
    matches = len(reference) == len(actual) and all(
        left[0] == right[0] and abs(left[1]-right[1]) < 1e-6 and left[2] == right[2]
        for left, right in zip(reference, actual, strict=False))
    positive = sum(item[2] == "negative_to_positive" for item in reference)
    negative = len(reference)-positive
    matches = matches and positive == minute.a_to_b and negative == minute.b_to_a

    # A rectangular review window includes tracks that do NOT trigger the counter,
    # allowing a reviewer to look for missed passages rather than only true positives.
    padding_lat = 20/111_320
    padding_lng = 20/(111_320*math.cos(math.radians(payload.line.a.lat)))
    bounds = CountingLine(
        a=GeoPoint(lat=min(payload.line.a.lat, payload.line.b.lat)-padding_lat,
                   lng=min(payload.line.a.lng, payload.line.b.lng)-padding_lng),
        b=GeoPoint(lat=max(payload.line.a.lat, payload.line.b.lat)+padding_lat,
                   lng=max(payload.line.a.lng, payload.line.b.lng)+padding_lng))
    previous = window.groupby("track_id", sort=False)[["lat", "lon"]].shift()
    candidate = (
        pd.concat([window.lat, previous.lat], axis=1).max(axis=1).ge(bounds.a.lat)
        & pd.concat([window.lat, previous.lat], axis=1).min(axis=1).le(bounds.b.lat)
        & pd.concat([window.lon, previous.lon], axis=1).max(axis=1).ge(bounds.a.lng)
        & pd.concat([window.lon, previous.lon], axis=1).min(axis=1).le(bounds.b.lng))
    # Include both ends of every candidate segment; never sample audit observations.
    candidate |= candidate.groupby(window.track_id, sort=False).shift(-1, fill_value=False)
    near = window.loc[candidate]
    if len(near) > 200_000:
        raise HTTPException(422, "Vùng kiểm chứng quá nhiều điểm; hãy thu ngắn đường đếm")
    trajectories = [AuditTrajectory(track_id=str(track), points=[
        TimedGeoPoint(lat=float(row.lat), lng=float(row.lon), seconds=float(row.time-lower))
        for row in points.itertuples()]) for track, points in near.groupby("track_id", sort=False)]
    examples = [CrossingExample(track_id=str(row.track_id),
        timestamp=start.fromtimestamp(float(row.time)+base, tz=start.tzinfo).isoformat(),
        direction=row.direction, position=GeoPoint(lat=row.lat, lng=row.lng),
        speed_kmh=float(row.speed_kmh) if math.isfinite(row.speed_kmh) else None)
        for row in events.itertuples()]
    path = resolve_stored_file_path(source.stored_path)
    stat = path.stat()
    # This is a metadata revision token, not a cryptographic content checksum.
    token = hashlib.sha256(f"{source.session_id}:{stat.st_size}:{stat.st_mtime_ns}:"
        f"{source.offset}:{source.count}".encode()).hexdigest()
    return FlowAuditResult(session=_public(source), line=payload.line,
        algorithm_version=FLOW_ALGORITHM_VERSION, source_revision=token, minute=minute,
        bounds=bounds, trajectories=trajectories, events=examples,
        reference_a_to_b=positive, reference_b_to_a=negative, reference_matches=matches)
