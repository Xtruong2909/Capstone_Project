"""Create complete sliding windows from archived pNEUMA crossings."""

import math
import sqlite3
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from itertools import groupby

from app.schemas.eda_features import FeatureFlowRequest
from app.services.eda_feature_statistics import estimate_frame_interval

STRIDE_SECONDS = 30


def observed_bins(db: sqlite3.Connection, request: FeatureFlowRequest) -> Iterator[int]:
    """Yield only bins with continuous recording and verified counting-line coverage."""
    has_frames = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'frames'").fetchone() is not None
    frame = request.frame_seconds or estimate_frame_interval(db, has_frames)
    if frame is None or request.line is None:
        return
    bounds = db.execute("SELECT min(x),max(x),min(y),max(y) FROM points").fetchone()
    if bounds[0] is None or not all(
        bounds[0] <= x <= bounds[1] and bounds[2] <= y <= bounds[3]
        for x, y in (request.line.a, request.line.b)
    ):
        return
    source = "SELECT t FROM frames ORDER BY t" if has_frames else "SELECT DISTINCT t FROM points ORDER BY t"
    tolerance = 1e-5
    for bucket, frames in groupby(db.execute(source), key=lambda row: math.floor(row[0] / STRIDE_SECONDS)):
        start = bucket * STRIDE_SECONDS
        first = last = next(frames)[0]
        continuous = True
        count = 1
        for (stamp,) in frames:  # noqa: B031 - continue after the first frame.
            continuous &= stamp - last <= frame * 1.5 + tolerance
            last = stamp
            count += 1
        if (continuous and count * frame >= STRIDE_SECONDS - tolerance
                and first - start < frame + tolerance
                and start + STRIDE_SECONDS - last <= frame + tolerance):
            yield start


def windows(starts: Sequence[int], events: Sequence[float], width: int) -> Iterator[dict]:
    """Events are sorted and unique; each valid bin belongs to this session only."""
    observed = set(starts)
    for start in starts:
        end = start + width
        if not all(t in observed for t in range(start, end, STRIDE_SECONDS)):
            continue
        volume = bisect_left(events, end) - bisect_left(events, start)
        yield {"start": start, "end": end, "volume": volume, "flow": volume * 60 / width}
