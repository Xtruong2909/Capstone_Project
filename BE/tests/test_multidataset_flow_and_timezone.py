"""Tests for dynamic timezone, Canonical Parquet v2 flow & aggregation, and undated splits."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import HTTPException

from app.crud.crud_traffic_flow_preview import SessionSource
from app.schemas.prediction import ForecastResponse
from app.schemas.traffic_flow_preview import CountingLine, GeoPoint
from app.services.batch_traffic_flow_service import validate_counting_line
from app.services.recording_time_service import (
    extract_date_from_filename,
    format_in_timezone,
    infer_timezone_from_coordinates,
    parse_flexible_timestamp,
    resolve_zone,
    validate_timezone,
)
from app.services.temporal_aggregation_batch import aggregate_numeric_batches
from app.services.traffic_flow_preview_service import calculate_preview


def test_dynamic_timezone_validation_inference_and_formatting() -> None:
    assert validate_timezone("Asia/Ho_Chi_Minh") == "Asia/Ho_Chi_Minh"
    assert validate_timezone("Europe/Berlin") == "Europe/Berlin"
    with pytest.raises(ValueError):
        validate_timezone("Mars/Olympus_Mons")

    assert infer_timezone_from_coordinates(37.98, 23.73) == "Europe/Athens"
    assert infer_timezone_from_coordinates(48.14, 11.58) == "Europe/Berlin"
    assert infer_timezone_from_coordinates(10.77, 106.70) == "Asia/Ho_Chi_Minh"
    assert infer_timezone_from_coordinates(35.68, 139.69) == "Asia/Tokyo"
    assert infer_timezone_from_coordinates(40.71, -74.00) == "America/New_York"

    instant = datetime(2018, 10, 24, 6, 30, tzinfo=UTC)
    assert format_in_timezone(instant, "Europe/Athens").isoformat().endswith("+03:00")
    assert format_in_timezone(instant, "Asia/Ho_Chi_Minh").isoformat().endswith("+07:00")

    sec_ms, kind_ms = parse_flexible_timestamp(1_700_000_000_000, time_unit="milliseconds")
    assert sec_ms == pytest.approx(1_700_000_000.0)
    assert kind_ms == "epoch_seconds"

    sec_us, _ = parse_flexible_timestamp(1_700_000_000_000_000, time_unit="microseconds")
    assert sec_us == pytest.approx(1_700_000_000.0)

    sec_ns, _ = parse_flexible_timestamp(1_700_000_000_000_000_000, time_unit="nanoseconds")
    assert sec_ns == pytest.approx(1_700_000_000.0)

    sec_frame, kind_frame = parse_flexible_timestamp(50, time_unit="frame", frame_rate_fps=25.0)
    assert sec_frame == pytest.approx(2.0)
    assert kind_frame == "relative_seconds"

    sec_iso, kind_iso = parse_flexible_timestamp("2026-05-01T08:00:00+07:00", time_unit="iso")
    assert sec_iso == pytest.approx(datetime(2026, 5, 1, 1, 0, tzinfo=UTC).timestamp())
    assert kind_iso == "epoch_seconds"

    assert extract_date_from_filename("2022-10-04_J_AM1.csv") == date(2022, 10, 4)
    assert extract_date_from_filename("no_date_here.tsv") is None
    sec_tod_abs, kind_tod_abs = parse_flexible_timestamp(
        "07:00:49.469",
        time_unit="iso",
        tz=resolve_zone("Asia/Seoul"),
        reference_date=date(2022, 10, 4),
    )
    assert kind_tod_abs == "epoch_seconds"
    assert sec_tod_abs == pytest.approx(1664834449.469, abs=1e-3)
    sec_tod_rel, kind_tod_rel = parse_flexible_timestamp("07:00:49.469", time_unit="auto")
    assert kind_tod_rel == "relative_seconds"
    assert sec_tod_rel == pytest.approx(7 * 3600 + 49.469, abs=1e-6)


def test_aggregate_numeric_batches_no_36x_inflation_for_canonical_v2_and_string_ids() -> None:
    batch = pa.record_batch({
        "track_id": pa.array(["veh-1", "veh-1", "veh-2"], type=pa.string()),
        "time": pa.array([0.0, 10.0, 20.0], type=pa.float64()),
        "speed": pa.array([30.0, 40.0, 50.0], type=pa.float64()),
    })
    rows_v2, read_v2 = aggregate_numeric_batches(
        [batch],
        track_column="track_id",
        time_column="time",
        speed_column="speed",
        aggregation_interval=60,
        recording_start=datetime(2026, 5, 1, 1, 0, tzinfo=UTC),
        speed_factor=1.0,
    )
    assert read_v2 == 3
    assert rows_v2[0]["vehicle_count"] == 2
    assert rows_v2[0]["mean_speed"] == pytest.approx(40.0)

    rows_legacy, _ = aggregate_numeric_batches(
        [batch],
        track_column="track_id",
        time_column="time",
        speed_column="speed",
        aggregation_interval=60,
        recording_start=datetime(2026, 5, 1, 1, 0, tzinfo=UTC),
        speed_factor=3.6,
    )
    assert rows_legacy[0]["mean_speed"] == pytest.approx(144.0)


def test_validate_counting_line_wgs84_and_local_meters() -> None:
    validate_counting_line(
        CountingLine(a=GeoPoint(lat=0.0, lng=0.0), b=GeoPoint(lat=0.0, lng=20.0)),
        coordinate_system="local_meters",
    )
    with pytest.raises(HTTPException) as too_short:
        validate_counting_line(
            CountingLine(a=GeoPoint(lat=0.0, lng=0.0), b=GeoPoint(lat=0.0, lng=0.5)),
            coordinate_system="local_meters",
        )
    assert too_short.value.status_code == 422

    validate_counting_line(
        CountingLine(a=GeoPoint(lat=10.7769, lng=106.7009), b=GeoPoint(lat=10.7771, lng=106.7009)),
        coordinate_system="wgs84",
    )
    with pytest.raises(HTTPException) as bad_lat:
        validate_counting_line(
            CountingLine(a=GeoPoint(lat=95.0, lng=106.7009), b=GeoPoint(lat=95.001, lng=106.7009)),
            coordinate_system="wgs84",
        )
    assert bad_lat.value.status_code == 422


def test_traffic_flow_preview_local_meters_undated_and_v2_speed(tmp_path: Path) -> None:
    parquet_path = tmp_path / "berlin_local_v2.parquet"
    # Vehicle crosses horizontal line y=10 between x=0..20 going from (10, 5) to (10, 15).
    times = [0.0, 1.0, 59.0]
    table = pa.table(
        {
            "track_id": pa.array(["car-1", "car-1", "car-2"], type=pa.string()),
            "x": pa.array([10.0, 10.0, 10.0], type=pa.float64()),
            "y": pa.array([5.0, 15.0, 18.0], type=pa.float64()),
            "time": pa.array(times, type=pa.float64()),
            "speed": pa.array([36.0, 36.0, 30.0], type=pa.float64()),
        },
        schema=pa.schema(
            [
                pa.field("track_id", pa.string()),
                pa.field("x", pa.float64()),
                pa.field("y", pa.float64()),
                pa.field("time", pa.float64()),
                pa.field("speed", pa.float64()),
            ],
            metadata={
                b"canonical_schema_version": b"2.0",
                b"coordinate_system": b"local_meters",
                b"speed_unit": b"km/h",
                b"timezone": b"Europe/Berlin",
            },
        ),
    )
    pq.write_table(table, parquet_path)

    source = SessionSource(
        session_id=uuid4(),
        dataset_name="Berlin Site",
        filename="berlin_site_undated.parquet",
        stored_path=parquet_path.name,
        offset=0,
        count=3,
        timezone="Europe/Berlin",
        coordinate_system="local_meters",
        scheduled_start=None,
        speed_unit="km/h",
    )
    line = CountingLine(a=GeoPoint(lat=10.0, lng=0.0), b=GeoPoint(lat=10.0, lng=20.0))

    with patch("app.services.traffic_flow_preview_service.resolve_stored_file_path", return_value=parquet_path):
        result = calculate_preview(None, source.session_id, line, source=source)

    assert result.coordinate_system == "local_meters"
    assert result.timezone == "Europe/Berlin"
    assert result.line_intersects_observed_extent is True
    assert sum(m.a_to_b + m.b_to_a for m in result.minutes) == 1
    crossing_minute = next(m for m in result.minutes if m.a_to_b + m.b_to_a == 1)
    assert crossing_minute.mean_speed_kmh == pytest.approx(36.0)


def test_prediction_response_accepts_dynamic_timezones() -> None:
    resp = ForecastResponse(
        forecast_id=uuid4(),
        group_id=uuid4(),
        experiment_id=uuid4(),
        experiment_name="HCMC RF",
        status="COMPLETED",
        created_at=datetime(2026, 5, 1, 1, 0, tzinfo=UTC),
        forecast_origin_time=datetime(2026, 5, 1, 1, 0, tzinfo=UTC),
        display_timezone="Asia/Ho_Chi_Minh",
        horizons=[1, 3, 5],
        prediction_time_ms=12.5,
        results_by_session=[],
    )
    assert resp.display_timezone == "Asia/Ho_Chi_Minh"
