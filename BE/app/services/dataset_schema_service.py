"""Bounded schema & sample readers for CSV, TSV, and Parquet recording sessions."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pyarrow.parquet as pq

from app.core.config import DATASET_UPLOAD_DIR
from app.services.dataset_preview_service import (
    DatasetPreviewReadError,
    _arrow_type,
    _csv_dialect,
    _read_csv,
    resolve_stored_file_path,
)
from app.services.storage_service import read_dataset_prefix

SCHEMA_SAMPLE_BYTES = 1024**2
DEFAULT_SAMPLE_ROWS = 20


def read_parquet_schema_and_sample(
    path: Path,
    *,
    sample_limit: int = DEFAULT_SAMPLE_ROWS,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """Read Arrow column types and bounded sample rows from a Parquet file."""
    with pq.ParquetFile(path) as parquet_file:
        columns = [
            {"name": field.name, "type": _arrow_type(field.type)}
            for field in parquet_file.schema_arrow
        ]
        sample_rows: list[dict[str, Any]] = []
        if sample_limit > 0:
            for batch in parquet_file.iter_batches(batch_size=sample_limit):
                sample_rows.extend(batch.to_pylist())
                if len(sample_rows) >= sample_limit:
                    break
        return columns, sample_rows[:sample_limit]


def read_remote_recording_columns(
    stored_path: str,
    *,
    sample_limit: int = 0,
) -> list[dict[str, str]]:
    columns, _samples = read_remote_schema_and_sample(
        stored_path, sample_limit=max(sample_limit, 1),
    )
    return columns


def read_remote_schema_and_sample(
    stored_path: str,
    *,
    sample_limit: int = DEFAULT_SAMPLE_ROWS,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """Read schema and bounded sample rows from a remote S3 CSV, TSV, or Parquet session."""
    if stored_path.lower().endswith(".parquet"):
        local_path = resolve_stored_file_path(stored_path)
        return read_parquet_schema_and_sample(local_path, sample_limit=sample_limit)

    data, complete = read_dataset_prefix(
        stored_path, upload_root=DATASET_UPLOAD_DIR, limit=SCHEMA_SAMPLE_BYTES,
    )
    if not complete:
        # Discard the unfinished physical line and any incomplete quoted CSV record.
        end = max(data.rfind(b"\n"), data.rfind(b"\r"))
        if end < 0:
            raise DatasetPreviewReadError("Header CSV vượt quá giới hạn đọc cấu trúc cột.")
        data = data[: end + 1]
    text = data.decode("utf-8-sig")
    dialect = _csv_dialect(text.splitlines()[0] if text else "")
    reader = csv.reader(io.StringIO(text, newline=""), dialect, strict=True)
    rows: list[list[str]] = []
    max_rows = max(6, sample_limit + 1)
    try:
        for _ in range(max_rows):
            row = next(reader, None)
            if row is None:
                break
            rows.append(row)
    except csv.Error:
        if complete or not rows:
            raise DatasetPreviewReadError("Cấu trúc CSV không hợp lệ.") from None
    if not rows:
        raise DatasetPreviewReadError("CSV không có hàng tiêu đề.")
    with TemporaryDirectory(prefix="dataset-schema-") as temporary:
        path = Path(temporary) / "sample.csv"
        with path.open("w", encoding="utf-8", newline="") as target:
            csv.writer(target, dialect).writerows(rows)
        preview = _read_csv(
            path, offset=0, page_size=max(1, sample_limit),
            representation="raw", build_index=False,
        )
    columns = [{"name": column.name, "type": column.type} for column in preview.columns]
    return columns, list(preview.rows[:sample_limit])


def read_local_schema_and_sample(
    stored_path: str | Path,
    *,
    sample_limit: int = DEFAULT_SAMPLE_ROWS,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """Read schema and bounded sample rows from a local CSV, TSV, or Parquet session."""
    path = stored_path if isinstance(stored_path, Path) else resolve_stored_file_path(stored_path)
    if path.suffix.lower() == ".parquet":
        return read_parquet_schema_and_sample(path, sample_limit=sample_limit)
    preview = _read_csv(
        path, offset=0, page_size=max(1, sample_limit),
        representation="raw", build_index=False,
    )
    columns = [{"name": column.name, "type": column.type} for column in preview.columns]
    return columns, list(preview.rows[:sample_limit])
