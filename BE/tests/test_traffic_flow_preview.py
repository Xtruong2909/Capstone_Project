"""Crossing geometry and preview isolation; no database writes or real files."""

from uuid import uuid4

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import HTTPException

from app.api.v1.endpoints.traffic_flow_preview import require_local_preview
from app.core import config
from app.schemas.traffic_flow_preview import CountingLine, GeoPoint
from app.services import traffic_flow_preview_service as service
from app.services.traffic_flow_preview_service import crossing_events

LAT = 38.0
LNG = 23.7
LINE = CountingLine(a=GeoPoint(lat=LAT, lng=LNG-.0001), b=GeoPoint(lat=LAT, lng=LNG+.0001))


def trajectory(points: list[tuple[int, float, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(points, columns=["track_id", "time", "lat", "lon"])


def test_crossing_interpolates_time_and_direction() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG)])
    events, rejected = crossing_events(data, LINE)
    assert len(events) == 1
    assert events.iloc[0].time == pytest.approx(.5)
    assert events.iloc[0].lat == pytest.approx(LAT)
    assert events.iloc[0].direction == "negative_to_positive"
    assert rejected == 0


def test_infinite_line_extension_and_parallel_motion_do_not_count() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG+.001), (1, 1, LAT+.00001, LNG+.001),
                       (2, 0, LAT+.00001, LNG-.0001), (2, 1, LAT+.00001, LNG+.0001)])
    assert crossing_events(data, LINE)[0].empty


def test_tracks_are_never_joined_and_large_gaps_are_rejected() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (2, 1, LAT+.00001, LNG),
                       (3, 0, LAT-.00001, LNG), (3, 5, LAT+.00001, LNG)])
    events, rejected = crossing_events(data, LINE)
    assert events.empty
    assert rejected == 1


def test_dead_band_ignores_jitter_and_exact_line_touch_is_bridged() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, .5, LAT, LNG), (1, 1, LAT+.00001, LNG),
                       (2, 0, LAT-.000001, LNG), (2, 1, LAT+.000001, LNG)])
    events, _ = crossing_events(data, LINE)
    assert list(events.track_id) == [1]


def test_returning_vehicle_counts_every_confirmed_passage() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG),
                       (1, 2, LAT-.00001, LNG), (1, 3, LAT+.00001, LNG)])
    events, _ = crossing_events(data, LINE)
    assert len(events) == 3
    assert list(events.time) == pytest.approx([.5, 1.5, 2.5])
    assert set(events.direction) == {"negative_to_positive", "positive_to_negative"}


def test_reversing_endpoint_order_reverses_directions() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG)])
    reverse = CountingLine(a=LINE.b, b=LINE.a)
    assert crossing_events(data, reverse)[0].iloc[0].direction == "positive_to_negative"


def test_local_endpoint_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "LOCAL_FLOW_PREVIEW_ENABLED", False)
    with pytest.raises(HTTPException) as exc:
        require_local_preview()
    assert exc.value.status_code == 404


def test_incomplete_observation_minute_has_no_flow_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 2)
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG)])
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    assert result.total_crossings == 1
    assert result.minutes[0].vehicle_count == 1
    assert result.minutes[0].traffic_flow is None
    assert not result.minutes[0].complete


def test_full_observation_with_no_crossing_is_zero_not_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 60)
    data = trajectory([(track, second, LAT+offset, LNG)
        for track, offset in [(1, -.00001), (2, .00001)] for second in range(60)])
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    assert result.minutes[0].complete
    assert result.minutes[0].traffic_flow == 0


def test_complete_minute_outside_line_extent_is_missing_not_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 60)
    data = trajectory([(1, second, LAT+.001, LNG) for second in range(60)])
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    assert not result.line_intersects_observed_extent
    assert result.minutes[0].complete
    assert result.minutes[0].traffic_flow is None


def test_finite_line_extent_clipping_rejects_false_bounding_box_overlap() -> None:
    data = trajectory([(1, 0, 38., 23.), (2, 0, 39., 24.)])
    outside = CountingLine(a=GeoPoint(lat=38.5, lng=24.8), b=GeoPoint(lat=39.8, lng=23.5))
    inside = CountingLine(a=GeoPoint(lat=38.5, lng=22.), b=GeoPoint(lat=38.5, lng=25.))
    assert not service.line_intersects_extent(data, outside)
    assert service.line_intersects_extent(data, inside)
    assert service.line_intersects_extent(data, CountingLine(a=inside.b, b=inside.a))


def test_interpolated_crossing_on_minute_boundary_enters_later_bin(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 2)
    data = trajectory([(1, 59.5, LAT-.00001, LNG), (1, 60.5, LAT+.00001, LNG)])
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    assert [row.crossings for row in result.minutes] == [0, 1]
    assert result.examples[0].timestamp.startswith("2018-10-24T08:31:00")


def test_parquet_slice_never_mixes_sessions_with_reused_track_ids(tmp_path) -> None:
    path = tmp_path / "normalized.parquet"
    pq.write_table(pa.table({"track_id": [1, 1, 1, 1], "time": [0., 1., 0., 1.],
        "lat": [LAT-.00001, LAT-.00001, LAT+.00001, LAT+.00001],
        "lon": [LNG]*4}), path, row_group_size=3)
    data, invalid = service._read_session(str(path), path.stat().st_mtime_ns, 2, 2)
    assert list(data.lat) == [LAT+.00001, LAT+.00001]
    assert invalid == 0
    assert crossing_events(data, LINE)[0].empty


def test_speed_at_crossing_is_interpolated_in_source_kmh() -> None:
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00003, LNG)])
    data["speed"] = [10., 50.]
    events, _ = crossing_events(data, LINE)
    assert events.iloc[0].time == pytest.approx(.25)
    assert events.iloc[0].speed_kmh == pytest.approx(20.)  # already km/h, no x3.6


def test_minute_speed_uses_one_sample_per_passage_and_separate_directions(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 4)
    data = trajectory([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG),
        (2, 0, LAT+.00001, LNG), (2, 1, LAT-.00001, LNG)])
    data["speed"] = [10., 30., 20., 60.]
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    minute = result.minutes[0]
    assert minute.crossings == 2
    assert minute.speed_sample_count == 2
    assert minute.mean_speed_kmh == pytest.approx(30.)
    assert minute.a_to_b_mean_speed_kmh == pytest.approx(20.)
    assert minute.b_to_a_mean_speed_kmh == pytest.approx(40.)
    assert minute.a_to_b_speed_sample_count == minute.b_to_a_speed_sample_count == 1
    assert [item.speed_kmh for item in result.examples] == pytest.approx([20., 40.])


def test_missing_invalid_speed_does_not_remove_crossings_or_imply_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = service.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 8)
    data = trajectory([(track, stamp, LAT+side, LNG) for track in range(4)
        for stamp, side in [(0, -.00001), (1, .00001)]])
    data["speed"] = [float("nan"), 20., -1., 20., float("inf"), 20., 0., 10.]
    monkeypatch.setattr(service, "_source", lambda db, sid: ([source], source))
    monkeypatch.setattr(service, "_data", lambda src: (data, 0))
    result = service.calculate_preview(None, session_id, LINE)
    assert result.total_crossings == 4
    assert result.minutes[0].speed_sample_count == 1
    assert result.minutes[0].mean_speed_kmh == pytest.approx(5.)
    assert [item.speed_kmh for item in result.examples] == [None, None, None, 5.]


def test_parquet_read_keeps_pneuma_speed_unit_and_missing_speed_optional(tmp_path) -> None:
    path = tmp_path / "with-speed.parquet"
    pq.write_table(pa.table({"track_id": [1, 1], "time": [0., 1.],
        "lat": [LAT-.00001, LAT+.00001], "lon": [LNG, LNG], "speed": [20., 40.]}), path)
    data, invalid = service._read_session(str(path), path.stat().st_mtime_ns, 0, 2)
    assert list(data.speed) == [20., 40.]
    assert invalid == 0
