"""Tests for group-scoped streaming Data Quality auditing across CRS and formats."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from app.services.group_data_quality_service import audit_single_file


def test_audit_single_file_clean_wgs84_passes(tmp_path: Path) -> None:
    csv_path = tmp_path / "clean_wgs84.csv"
    csv_path.write_text(
        "track_id,vehicle_type,lat,lon,time,speed\n"
        "1,Car,10.7769,106.7009,0.0,32.5\n"
        "1,Car,10.7770,106.7010,1.0,34.0\n"
        "2,Bus,10.7772,106.7012,0.5,25.0\n",
        encoding="utf-8",
    )
    report = audit_single_file(
        csv_path,
        config={"coordinate_system": "wgs84", "source_speed_unit": "km/h", "timezone": "Asia/Ho_Chi_Minh"},
    )
    assert report["validation_status"] == "PASS"
    assert report["error_rows"] == 0
    assert report["total_rows"] == 3


def test_audit_single_file_detects_wgs84_bounds_duplicates_and_speed_outlier(tmp_path: Path) -> None:
    csv_path = tmp_path / "dirty_wgs84.csv"
    csv_path.write_text(
        "track_id,lat,lon,time,speed\n"
        "1,95.5,200.0,0.0,20.0\n"
        "2,10.77,106.70,1.0,80.0\n"
        "2,10.77,106.70,1.0,25.0\n",
        encoding="utf-8",
    )
    report = audit_single_file(
        csv_path,
        config={"coordinate_system": "wgs84", "source_speed_unit": "m/s"},
    )
    issue_types = {issue["issue_type"] for issue in report["issues"]}
    assert report["validation_status"] == "FAIL"
    assert "out_of_bounds_lat" in issue_types or "invalid_coordinates" in issue_types or any("lat" in t or "coord" in t for t in issue_types)
    assert any("dup" in t for t in issue_types)
    assert any("speed" in t for t in issue_types)


def test_audit_single_file_local_meters_parquet_no_false_bounds_errors(tmp_path: Path) -> None:
    parquet_path = tmp_path / "local_tracks.parquet"
    pq.write_table(
        pa.table({
            "track_id": ["a1", "a1", "a2"],
            "x": [450.2, 455.8, -120.5],
            "y": [-120.5, -118.0, 310.7],
            "time": [0.0, 0.5, 0.5],
            "speed": [10.0, 12.0, 8.0],
        }),
        parquet_path,
    )
    report = audit_single_file(
        parquet_path,
        config={"coordinate_system": "local_meters", "source_speed_unit": "m/s", "timezone": "Europe/Berlin"},
    )
    assert report["validation_status"] == "PASS"
    assert report["error_rows"] == 0
    assert report["total_rows"] == 3


def test_audit_single_file_tsv_passes_with_auto_delimiter(tmp_path: Path) -> None:
    tsv_path = tmp_path / "clean_tracks.tsv"
    tsv_path.write_text(
        "track_id\tlat\tlon\ttime\tspeed\n"
        "1\t10.7769\t106.7009\t0.0\t28.0\n"
        "1\t10.7771\t106.7011\t1.0\t30.0\n",
        encoding="utf-8",
    )
    report = audit_single_file(
        tsv_path,
        config={"coordinate_system": "wgs84", "source_speed_unit": "km/h", "timezone": "Asia/Ho_Chi_Minh"},
    )
    assert report["validation_status"] == "PASS"
    assert report["error_rows"] == 0
    assert report["total_rows"] == 2
