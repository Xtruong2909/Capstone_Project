"""Tests for canonical schema suggestion, readiness checks, and Canonical Parquet v2 normalization."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.services.canonical_normalization_batch import write_canonical_parquet
from app.services.trajectory_schema_service import (
    detect_trajectory_layout,
    evaluate_canonical_readiness,
    suggest_canonical_mapping,
)


def test_detect_trajectory_layout_variants() -> None:
    pneuma_cols = ["track_id", "type", "traveled_d", "avg_speed", "lat", "lon", "speed", "lon_acc", "lat_acc", "time"]
    assert detect_trajectory_layout(pneuma_cols) == "pneuma_trajectory"
    assert detect_trajectory_layout(["vehicle_id", "lat", "lng", "timestamp_ms", "speed_ms"]) == "tidy_trajectory"
    assert detect_trajectory_layout(["object_id", "translation_x", "translation_y", "frame", "vx", "vy"]) == "tidy_trajectory"
    assert detect_trajectory_layout(["country", "population", "gdp"]) == "generic_tabular"


def test_suggest_canonical_mapping_wgs84_and_local_meters() -> None:
    wgs84_res = suggest_canonical_mapping(
        [
            {"name": "vehicle_id"},
            {"name": "class"},
            {"name": "latitude"},
            {"name": "lng"},
            {"name": "timestamp_ms"},
            {"name": "speed_ms"},
        ],
        [
            {"vehicle_id": 1, "class": "Car", "latitude": 10.7769, "lng": 106.7009, "timestamp_ms": 1700000000000, "speed_ms": 10.0},
        ],
        filename="hcmc_demo.csv",
    )
    suggestions = wgs84_res["suggestions"]
    assert suggestions["vehicle_id"]["suggested_column"] == "track_id"
    assert suggestions["class"]["suggested_column"] == "vehicle_type"
    assert suggestions["latitude"]["suggested_column"] == "lat"
    assert suggestions["lng"]["suggested_column"] == "lon"
    assert suggestions["timestamp_ms"]["suggested_column"] == "time"
    assert suggestions["speed_ms"]["suggested_column"] == "speed"
    cfg = wgs84_res["suggested_config"]
    assert cfg["coordinate_system"] == "wgs84"
    assert cfg["timezone"] == "Asia/Ho_Chi_Minh"
    assert cfg["source_speed_unit"] == "m/s"
    assert cfg["source_time_unit"] == "milliseconds"

    local_res = suggest_canonical_mapping(
        [
            {"name": "object_id"},
            {"name": "translation_x"},
            {"name": "translation_y"},
            {"name": "frame_id"},
            {"name": "vx"},
            {"name": "vy"},
        ],
        [
            {"object_id": "car-1", "translation_x": 120.5, "translation_y": -45.2, "frame_id": 25, "vx": 3.0, "vy": 4.0},
        ],
        filename="local_site.csv",
    )
    lcfg = local_res["suggested_config"]
    assert lcfg["coordinate_system"] == "local_meters"
    assert lcfg["source_time_unit"] == "frame"
    assert lcfg["source_speed_unit"] == "derived_ms"
    assert lcfg["velocity_x_column"] == "vx"
    assert lcfg["velocity_y_column"] == "vy"


def test_evaluate_canonical_readiness() -> None:
    ready_wgs = evaluate_canonical_readiness(
        ["track_id", "lat", "lon", "time", "speed"],
        {},
    )
    assert ready_wgs["ready_for_normalization"] is True
    assert ready_wgs["ready_for_flow"] is True

    ready_local = evaluate_canonical_readiness(
        ["veh", "pos_x", "pos_y", "ts"],
        {"veh": "track_id", "pos_x": "x", "pos_y": "y", "ts": "time"},
        config={"coordinate_system": "local_meters"},
    )
    assert ready_local["ready_for_normalization"] is True
    assert ready_local["ready_for_flow"] is True

    not_ready = evaluate_canonical_readiness(["track_id", "speed"], {})
    assert not_ready["ready_for_normalization"] is False
    assert not_ready["ready_for_flow"] is False
    assert "time" in not_ready["missing_required"]


def test_write_canonical_parquet_units_dedup_and_provenance(tmp_path: Path) -> None:
    # 1) m/s + milliseconds + duplicate (track_id, time) across 2 CSV sessions
    s1 = tmp_path / "s1.csv"
    s1.write_text(
        "vehicle_id,class,lat,lon,ts_ms,speed_ms\n"
        "10,Car,10.77,106.70,1000,10.0\n"
        "10,Car,10.77,106.70,1000,10.0\n"
        "10,Car,10.78,106.71,2000,12.0\n",
        encoding="utf-8",
    )
    s2 = tmp_path / "s2.csv"
    s2.write_text(
        "vehicle_id,class,lat,lon,ts_ms,speed_ms\n"
        "20,Bus,10.79,106.72,3000,5.0\n",
        encoding="utf-8",
    )
    sid1, sid2 = uuid4(), uuid4()
    dest = tmp_path / "canonical_ms.parquet"
    stats = write_canonical_parquet(
        [(sid1, "s1.csv", s1, ","), (sid2, "s2.csv", s2, ",")],
        dest,
        source_columns=["vehicle_id", "class", "lat", "lon", "ts_ms", "speed_ms"],
        rename_map={
            "vehicle_id": "track_id",
            "class": "vehicle_type",
            "ts_ms": "time",
            "speed_ms": "speed",
        },
        config={
            "timezone": "Asia/Ho_Chi_Minh",
            "coordinate_system": "wgs84",
            "source_speed_unit": "m/s",
            "source_time_unit": "milliseconds",
        },
    )
    assert stats.records_before == 4
    assert stats.dropped_duplicate_rows == 1
    assert stats.records_after == 3
    assert stats.source_session_row_counts == {str(sid1): 2, str(sid2): 1}

    table = pq.read_table(dest)
    assert table.schema.field("track_id").type == pa.int64()
    assert table.to_pydict()["speed"] == pytest.approx([36.0, 43.2, 18.0])
    assert table.to_pydict()["time"] == pytest.approx([1.0, 2.0, 3.0])
    meta = {k.decode(): v.decode() for k, v in (table.schema.metadata or {}).items()}
    assert meta["canonical_schema_version"] == "2.0"
    assert meta["speed_unit"] == "km/h"
    assert meta["coordinate_system"] == "wgs84"
    assert meta["timezone"] == "Asia/Ho_Chi_Minh"

    # 2) mph + frame/fps + string track_id
    mph_path = tmp_path / "mph.tsv"
    mph_path.write_text(
        "agent_id\tx\ty\tframe\tspeed_mph\n"
        "veh-A\t10.0\t20.0\t0\t10.0\n"
        "veh-A\t15.0\t20.0\t25\t20.0\n",
        encoding="utf-8",
    )
    mph_dest = tmp_path / "canonical_mph.parquet"
    write_canonical_parquet(
        [(uuid4(), "mph.tsv", mph_path, "\t")],
        mph_dest,
        source_columns=["agent_id", "x", "y", "frame", "speed_mph"],
        rename_map={"agent_id": "track_id", "frame": "time", "speed_mph": "speed"},
        config={
            "timezone": "Europe/Berlin",
            "coordinate_system": "local_meters",
            "source_speed_unit": "mph",
            "source_time_unit": "frame",
            "frame_rate_fps": 25.0,
        },
    )
    mph_table = pq.read_table(mph_dest)
    assert mph_table.schema.field("track_id").type == pa.string()
    assert mph_table.to_pydict()["time"] == pytest.approx([0.0, 1.0])
    assert mph_table.to_pydict()["speed"] == pytest.approx([16.09344, 32.18688])

    # 3) derived speed from (vx, vy) in m/s + ISO-8601 timestamps
    iso_path = tmp_path / "iso.csv"
    iso_path.write_text(
        "track_id,x,y,datetime,vx,vy\n"
        "t1,0,0,2026-05-01T08:00:00+07:00,3.0,4.0\n",
        encoding="utf-8",
    )
    iso_dest = tmp_path / "canonical_iso.parquet"
    iso_stats = write_canonical_parquet(
        [(uuid4(), "iso.csv", iso_path, ",")],
        iso_dest,
        source_columns=["track_id", "x", "y", "datetime", "vx", "vy"],
        rename_map={"datetime": "time"},
        config={
            "timezone": "Asia/Ho_Chi_Minh",
            "coordinate_system": "local_meters",
            "source_speed_unit": "derived_ms",
            "source_time_unit": "iso",
            "velocity_x_column": "vx",
            "velocity_y_column": "vy",
        },
    )
    assert iso_stats.time_representation == "epoch_seconds"
    iso_table = pq.read_table(iso_dest)
    assert iso_table.to_pydict()["speed"] == pytest.approx([18.0])
    iso_meta = {k.decode(): v.decode() for k, v in (iso_table.schema.metadata or {}).items()}
    assert iso_meta["time_representation"] == "epoch_seconds"


def test_songdo_headers_and_time_of_day_normalization(tmp_path: Path) -> None:
    cols = [
        "Vehicle_ID", "Local_Time", "Drone_ID", "Ortho_X", "Ortho_Y",
        "Local_X", "Local_Y", "Latitude", "Longitude",
        "Vehicle_Length", "Vehicle_Width", "Vehicle_Class",
        "Vehicle_Speed", "Vehicle_Acceleration", "Road_Section", "Lane_Number", "Visibility",
    ]
    sample = {
        "Vehicle_ID": "1",
        "Local_Time": "07:00:49.469",
        "Drone_ID": "4",
        "Ortho_X": "2841.3",
        "Ortho_Y": "2847.0",
        "Local_X": "168251.94",
        "Local_Y": "532185.41",
        "Latitude": "37.3884631",
        "Longitude": "126.6414956",
        "Vehicle_Length": "5.25",
        "Vehicle_Width": "2.18",
        "Vehicle_Class": "0",
        "Vehicle_Speed": "78.5",
        "Vehicle_Acceleration": "0.01",
        "Road_Section": "4_1",
        "Lane_Number": "3",
        "Visibility": "1",
    }
    res = suggest_canonical_mapping(
        [{"name": c} for c in cols], [sample], filename="2022-10-04_J_AM1.csv"
    )
    assert res["detected_layout"] == "tidy_trajectory"
    sug = res["suggestions"]
    assert sug["Vehicle_ID"]["suggested_column"] == "track_id"
    assert sug["Local_Time"]["suggested_column"] == "time"
    assert sug["Latitude"]["suggested_column"] == "lat"
    assert sug["Longitude"]["suggested_column"] == "lon"
    assert sug["Vehicle_Class"]["suggested_column"] == "vehicle_type"
    assert sug["Vehicle_Speed"]["suggested_column"] == "speed"
    assert sug["Vehicle_Length"]["suggested_column"] == "length"
    assert sug["Vehicle_Width"]["suggested_column"] == "width"
    assert res["suggested_config"]["timezone"] == "Asia/Seoul"
    assert res["suggested_config"]["coordinate_system"] == "wgs84"

    songdo_csv = tmp_path / "2022-10-04_J_AM1.csv"
    songdo_csv.write_text(
        ",".join(cols) + "\n" + ",".join(sample[c] for c in cols) + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "songdo.parquet"
    rename = {k.lower(): v["suggested_column"] for k, v in sug.items()}
    stats = write_canonical_parquet(
        [(uuid4(), "2022-10-04_J_AM1.csv", songdo_csv, ",")],
        dest,
        source_columns=cols,
        rename_map=rename,
        config={"timezone": "Asia/Seoul", "coordinate_system": "wgs84", "source_speed_unit": "km/h", "source_time_unit": "auto"},
    )
    assert stats.records_after == 1
    assert stats.time_representation == "epoch_seconds"
    tbl = pq.read_table(dest)
    assert tbl.to_pydict()["speed"] == pytest.approx([78.5])
    assert tbl.to_pydict()["time"][0] == pytest.approx(1664834449.469, abs=1e-3)
    assert tbl.to_pydict()["Road_Section"] == ["4_1"]
