"""Tests for multi-dataset upload (.csv, .tsv, .parquet), validation, preview, and row counting."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.services.dataset_multipart_service import StreamedUploadFile
from app.services.dataset_preview_service import _csv_dialect
from app.services.dataset_review_service import preview_recording_session
from app.services.dataset_row_count_service import count_csv_rows
from app.services.dataset_schema_service import read_parquet_schema_and_sample
from app.services.pneuma_upload_service import parse_recording_filename


def test_streamed_upload_accepts_tsv_and_parquet_and_rejects_corrupt_files(tmp_path: Path) -> None:
    tsv_file = StreamedUploadFile(tmp_path, csv_only=True, filename="tracks.tsv")
    tsv_file.write(b"track_id\tlat\tlon\ttime\n1\t10.77\t106.70\t0.0\n")
    path, size, checksum = tsv_file.claim()
    assert path.suffix == ".tsv"
    assert size > 0
    assert len(checksum) == 64

    parquet_src = tmp_path / "sample.parquet"
    pq.write_table(
        pa.table({"track_id": [1, 2], "lat": [10.77, 10.78], "lon": [106.70, 106.71], "time": [0.0, 0.5]}),
        parquet_src,
    )
    pq_upload = StreamedUploadFile(tmp_path, csv_only=True, filename="sample.parquet")
    pq_upload.write(parquet_src.read_bytes())
    pq_path, pq_size, _ = pq_upload.claim()
    assert pq_path.suffix == ".parquet"
    assert pq_size == parquet_src.stat().st_size

    bad_pq = StreamedUploadFile(tmp_path, csv_only=True, filename="fake.parquet")
    bad_pq.write(b"NOT_A_PARQUET_FILE")
    with pytest.raises(ValueError, match="PAR1"):
        bad_pq.claim()
    bad_pq.close()

    bad_csv = StreamedUploadFile(tmp_path, csv_only=True, filename="binary.csv")
    bad_csv.write(b"a,b\x00c,d")
    with pytest.raises(ValueError, match="CSV/TSV"):
        bad_csv.claim()
    bad_csv.close()


def test_parse_recording_filename_strict_vs_generic() -> None:
    with pytest.raises(ValueError):
        parse_recording_filename("hcmc_camera_a_20260501_part_1.csv")

    meta_dated = parse_recording_filename(
        "hcmc_camera_a_20260501_part_1.tsv",
        allow_generic=True,
        timezone_name="Asia/Ho_Chi_Minh",
        coordinate_system="wgs84",
        sensor_id="cam_a",
    )
    assert meta_dated.recording_date == date(2026, 5, 1)
    assert meta_dated.drone_id == "cam_a"
    assert meta_dated.file_format == "TSV"
    assert meta_dated.timezone == "Asia/Ho_Chi_Minh"
    assert meta_dated.coordinate_system == "wgs84"
    assert meta_dated.dataset_profile == "generic"

    meta_undated = parse_recording_filename(
        "munich_intersection.parquet",
        allow_generic=True,
        timezone_name="Europe/Berlin",
        coordinate_system="local_meters",
    )
    assert meta_undated.recording_date is None
    assert meta_undated.scheduled_start is None
    assert meta_undated.scheduled_end is None
    assert meta_undated.file_format == "PARQUET"
    assert meta_undated.timezone == "Europe/Berlin"
    assert meta_undated.coordinate_system == "local_meters"


def test_csv_dialect_and_row_count_for_tsv_and_pipe(tmp_path: Path) -> None:
    tsv_path = tmp_path / "trajectories.tsv"
    tsv_path.write_text("track_id\tlat\tlon\ttime\n1\t10.77\t106.70\t0.0\n2\t10.78\t106.71\t0.5\n\n", encoding="utf-8")
    assert _csv_dialect("track_id\tlat\tlon\ttime\n").delimiter == "\t"
    assert count_csv_rows(tsv_path.name, tsv_path.stat().st_size, upload_root=tmp_path) == 2

    pipe_path = tmp_path / "trajectories_pipe.csv"
    pipe_path.write_text("track_id|x|y|time\n1|10.0|20.0|0.0\n2|11.0|21.0|1.0\n3|12.0|22.0|2.0\n", encoding="utf-8")
    assert _csv_dialect("track_id|x|y|time\n").delimiter == "|"
    assert count_csv_rows(pipe_path.name, pipe_path.stat().st_size, upload_root=tmp_path) == 3


def test_read_parquet_schema_and_sample(tmp_path: Path) -> None:
    parquet_path = tmp_path / "city_tracks.parquet"
    pq.write_table(
        pa.table({
            "track_id": ["v-1", "v-2", "v-3"],
            "x": [12.5, 13.0, 14.5],
            "y": [4.0, 4.5, 5.0],
            "time": [0.0, 0.2, 0.4],
            "speed": [30.0, 32.5, 35.0],
        }),
        parquet_path,
    )
    columns, sample_rows = read_parquet_schema_and_sample(parquet_path, sample_limit=2)
    assert [c["name"] for c in columns] == ["track_id", "x", "y", "time", "speed"]
    assert len(sample_rows) == 2
    assert sample_rows[0]["track_id"] == "v-1"


def test_preview_session_data_non_pneuma_normalized_returns_typed_rows(tmp_path: Path) -> None:
    parquet_path = tmp_path / "generic_tracks.parquet"
    pq.write_table(
        pa.table({
            "vehicle_id": [101, 102],
            "lat": [10.7769, 10.7771],
            "lon": [106.7009, 106.7011],
            "time": [0.0, 1.0],
            "is_stopped": [False, True],
        }),
        parquet_path,
    )
    dataset_id = uuid4()
    file_id = uuid4()
    session_id = uuid4()
    dataset = SimpleNamespace(
        id=dataset_id,
        name="HCMC Demo",
        source="HCMC Traffic Lab",
        drone_id="cam1",
        dataset_group_id=None,
    )
    session = SimpleNamespace(
        id=session_id,
        dataset_file_id=file_id,
        original_filename=parquet_path.name,
        file_path=parquet_path.name,
        file_size=parquet_path.stat().st_size,
        file_format="PARQUET",
        upload_status="COMPLETED",
    )

    with (
        patch("app.services.dataset_review_service._get_recording_session_for_file", return_value=session),
        patch("app.services.dataset_review_service.crud_dataset.get_dataset_by_id", return_value=dataset),
        patch("app.services.dataset_review_service.resolve_stored_file_path", return_value=parquet_path),
        patch("app.services.dataset_mapping_service._mapping_for_file", return_value=None),
    ):
        preview = preview_recording_session(
            db=SimpleNamespace(),
            dataset_id=dataset_id,
            file_id=file_id,
            session_id=session_id,
            page=1,
            limit=10,
            representation="normalized",
        )

    assert preview.pagination.total_rows == 2
    assert len(preview.rows) == 2
    assert preview.representation == "normalized"
    col_names = [col.name for col in preview.columns]
    assert "vehicle_id" in col_names
    assert "is_stopped" in col_names
