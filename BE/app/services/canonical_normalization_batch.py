"""Bounded, strictly-typed Canonical Parquet v2 writer for arbitrary trajectory datasets.

Supports CSV, TSV, and Parquet inputs in tidy/long format:
- Deterministic Arrow schema (zero cross-batch schema drift)
- Normalizes speed to canonical km/h (including derived hypot(vx, vy))
- Normalizes time to float64 seconds (s, ms, us, ns, frame/fps, ISO-8601)
- Deduplicates exact (track_id, time) pairs within each session
- Tracks exact per-session output row counts and embeds provenance metadata in Parquet
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq

from app.services.recording_time_service import (
    extract_date_from_filename,
    parse_flexible_timestamp,
    resolve_zone,
)
from app.services.trajectory_schema_service import (
    CANONICAL_SCHEMA_VERSION,
    CANONICAL_SPEED_UNIT,
    speed_to_kmh_factor,
)

BATCH_SIZE = 65_536
NULL_TOKENS = frozenset({"", "null", "none", "nan"})
FLOAT_CANONICAL_COLUMNS = frozenset({
    "lat", "lon", "x", "y", "z", "speed", "avg_speed",
    "traveled_d", "lon_acc", "lat_acc", "heading", "length", "width",
})
STRING_CANONICAL_COLUMNS = frozenset({"vehicle_type", "type"})


@dataclass
class CanonicalNormalizationStats:
    records_before: int = 0
    records_after: int = 0
    dropped_invalid_rows: int = 0
    dropped_duplicate_rows: int = 0
    source_session_row_counts: dict[str, int] = field(default_factory=dict)
    normalized_columns: list[str] = field(default_factory=list)
    time_representation: str = "relative_seconds"
    speed_unit: str = CANONICAL_SPEED_UNIT
    source_speed_unit: str = "km/h"
    coordinate_system: str = "wgs84"
    timezone: str = "UTC"
    has_speed: bool = False


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and value.strip().lower() in NULL_TOKENS


def _to_float(value: Any) -> float | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    if isinstance(value, str) and "_" in value:
        return None
    try:
        num = float(value)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    if isinstance(value, str) and "_" in value:
        return None
    try:
        num = float(value)
        if not math.isfinite(num) or not num.is_integer():
            return None
        return int(num)
    except (TypeError, ValueError):
        return None


def _iter_source_dicts(source_path: Path, delimiter: str) -> Iterator[dict[str, Any]]:
    if source_path.suffix.lower() == ".parquet":
        with pq.ParquetFile(source_path) as parquet_file:
            for batch in parquet_file.iter_batches(batch_size=BATCH_SIZE):
                yield from batch.to_pylist()
        return

    with source_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as infile:
        first_line = infile.readline()
        if not first_line:
            return
        raw_headers = [
            str(value).strip()
            for value in next(csv.reader([first_line], delimiter=delimiter))
        ]
        reader = csv.reader(infile, delimiter=delimiter)
        header_lower = [h.lower() for h in raw_headers]
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                continue
            # Skip repeated header rows inside concatenated files.
            if len(row) == len(raw_headers) and [c.strip().lower() for c in row] == header_lower:
                continue
            yield {
                raw_headers[i]: (row[i] if i < len(row) else None)
                for i in range(len(raw_headers))
                if raw_headers[i]
            }


def _infer_track_id_is_int(sample_rows: list[dict[str, Any]], source_col: str | None) -> bool:
    if not source_col:
        return False
    values = [row.get(source_col) for row in sample_rows if not _is_missing(row.get(source_col))]
    if not values:
        return False
    return all(_to_int(v) is not None for v in values)


def _infer_extra_type(sample_rows: list[dict[str, Any]], target_name: str, src_name: str) -> pa.DataType:
    if target_name in FLOAT_CANONICAL_COLUMNS:
        return pa.float64()
    if target_name in STRING_CANONICAL_COLUMNS:
        return pa.string()
    values = [row.get(src_name) for row in sample_rows if not _is_missing(row.get(src_name))]
    if not values:
        return pa.string()
    if all(_to_int(v) is not None for v in values):
        return pa.int64()
    if all(_to_float(v) is not None for v in values):
        return pa.float64()
    return pa.string()


def write_canonical_parquet(
    prepared_sources: list[tuple[UUID | None, str, Path, str]],
    destination: Path,
    *,
    source_columns: list[str],
    rename_map: dict[str, str],
    config: dict[str, Any] | None = None,
    dataset_profile: str = "generic",
    batch_size: int = BATCH_SIZE,
) -> CanonicalNormalizationStats:
    """Normalize tidy CSV/TSV/Parquet trajectory sessions into Canonical Parquet v2."""
    cfg = config or {}
    tz_name = str(cfg.get("timezone") or "UTC")
    zone = resolve_zone(tz_name, fallback="UTC")
    crs = str(cfg.get("coordinate_system") or "wgs84").lower()
    source_speed_unit = str(cfg.get("source_speed_unit") or "km/h")
    speed_factor = speed_to_kmh_factor(source_speed_unit)
    source_time_unit = str(cfg.get("source_time_unit") or "auto")
    fps = cfg.get("frame_rate_fps")
    preserve_extra = bool(cfg.get("preserve_extra_columns", True))
    vx_col = cfg.get("velocity_x_column")
    vy_col = cfg.get("velocity_y_column")
    if vx_col and vx_col not in source_columns:
        vx_col = None
    if vy_col and vy_col not in source_columns:
        vy_col = None

    # Build source -> canonical target map (last mapping wins on collision).
    col_target_pairs: list[tuple[str, str]] = []
    seen_targets: dict[str, str] = {}
    for src in source_columns:
        target = rename_map.get(src.lower(), src)
        seen_targets[target] = src
    col_target_pairs = [(src, target) for target, src in seen_targets.items()]
    target_to_source = {target.lower(): src for src, target in col_target_pairs}

    track_src = next(
        (target_to_source[k] for k in ("track_id", "vehicle_id", "veh_id", "object_id", "agent_id") if k in target_to_source),
        None,
    )
    time_src = next(
        (target_to_source[k] for k in ("time", "timestamp", "timestamp_ms", "datetime", "frame") if k in target_to_source),
        None,
    )
    speed_src = next(
        (target_to_source[k] for k in ("speed", "velocity") if k in target_to_source),
        None,
    )
    derive_speed_from_vectors = bool(speed_src is None and vx_col and vy_col)

    # Sample up to 64 rows from the first session to fix Arrow column types deterministically.
    sample_rows: list[dict[str, Any]] = []
    if prepared_sources:
        _, _, first_path, first_delim = prepared_sources[0]
        for row in _iter_source_dicts(first_path, first_delim):
            sample_rows.append(row)
            if len(sample_rows) >= 64:
                break

    track_is_int = _infer_track_id_is_int(sample_rows, track_src)

    # Construct ordered canonical schema fields.
    schema_fields: list[tuple[str, pa.DataType, str | None]] = []  # (out_name, arrow_type, src_name)
    added_names: set[str] = set()

    def add_field(out_name: str, dtype: pa.DataType, src_name: str | None) -> None:
        if out_name in added_names:
            return
        added_names.add(out_name)
        schema_fields.append((out_name, dtype, src_name))

    for src, target in col_target_pairs:
        lower = target.lower()
        if src == track_src:
            add_field(target, pa.int64() if track_is_int else pa.string(), src)
        elif src in {time_src, speed_src} or lower in FLOAT_CANONICAL_COLUMNS:
            add_field(target, pa.float64(), src)
        elif lower in STRING_CANONICAL_COLUMNS:
            add_field(target, pa.string(), src)
        elif preserve_extra:
            add_field(target, _infer_extra_type(sample_rows, lower, src), src)

    if derive_speed_from_vectors and "speed" not in added_names:
        add_field("speed", pa.float64(), None)

    stats = CanonicalNormalizationStats(
        normalized_columns=[name for name, _, _ in schema_fields],
        source_speed_unit=source_speed_unit,
        coordinate_system=crs,
        timezone=tz_name,
        has_speed=bool(speed_src or derive_speed_from_vectors),
    )

    default_ref_date: date | None = None
    raw_default_start = cfg.get("default_recording_start")
    if raw_default_start:
        try:
            default_ref_date = datetime.fromisoformat(str(raw_default_start).strip()).date()
        except ValueError:
            default_ref_date = None

    time_kinds: set[str] = set()
    # Probe sample timestamps to embed accurate time_representation in Parquet metadata.
    if time_src and prepared_sources:
        first_ref_date = default_ref_date or extract_date_from_filename(prepared_sources[0][1])
        for row in sample_rows:
            _sec, kind = parse_flexible_timestamp(
                row.get(time_src), time_unit=source_time_unit, frame_rate_fps=fps,
                tz=zone, reference_date=first_ref_date,
            )
            if _sec is not None:
                time_kinds.add(kind)
    if "epoch_seconds" in time_kinds:
        stats.time_representation = "epoch_seconds"

    metadata = {
        b"canonical_schema_version": CANONICAL_SCHEMA_VERSION.encode("utf-8"),
        b"coordinate_system": crs.encode("utf-8"),
        b"speed_unit": CANONICAL_SPEED_UNIT.encode("utf-8"),
        b"source_speed_unit": source_speed_unit.encode("utf-8"),
        b"time_representation": stats.time_representation.encode("utf-8"),
        b"timezone": tz_name.encode("utf-8"),
        b"dataset_profile": dataset_profile.encode("utf-8"),
    }
    schema = pa.schema([(name, dtype) for name, dtype, _ in schema_fields], metadata=metadata)
    buffers: dict[str, list[Any]] = {name: [] for name, _, _ in schema_fields}
    buffered = 0

    def flush(writer: pq.ParquetWriter) -> None:
        nonlocal buffered
        if not buffered:
            return
        arrays = [
            pa.array(buffers[name], type=dtype, from_pandas=False)
            for name, dtype, _ in schema_fields
        ]
        writer.write_table(pa.Table.from_arrays(arrays, schema=schema))
        for buf in buffers.values():
            buf.clear()
        buffered = 0

    has_required_pair = bool(track_src and time_src)

    with pq.ParquetWriter(destination, schema, compression="snappy") as writer:
        for session_id, filename, source_path, delimiter in prepared_sources:
            session_rows = 0
            session_ref_date = default_ref_date or extract_date_from_filename(filename)
            seen_keys: set[tuple[Any, float]] = set()
            for row in _iter_source_dicts(source_path, delimiter):
                stats.records_before += 1
                parsed_track: Any = None
                parsed_time: float | None = None
                if track_src is not None:
                    raw_track = row.get(track_src)
                    if track_is_int:
                        parsed_track = _to_int(raw_track)
                    elif not _is_missing(raw_track):
                        parsed_track = str(raw_track).strip()
                    if parsed_track is None:
                        stats.dropped_invalid_rows += 1
                        continue
                if time_src is not None:
                    parsed_time, kind = parse_flexible_timestamp(
                        row.get(time_src), time_unit=source_time_unit, frame_rate_fps=fps,
                        tz=zone, reference_date=session_ref_date,
                    )
                    if parsed_time is None:
                        stats.dropped_invalid_rows += 1
                        continue
                    if kind == "epoch_seconds":
                        stats.time_representation = "epoch_seconds"
                if has_required_pair:
                    dedup_key = (parsed_track, round(parsed_time, 6))
                    if dedup_key in seen_keys:
                        stats.dropped_duplicate_rows += 1
                        continue
                    seen_keys.add(dedup_key)

                for out_name, dtype, src_name in schema_fields:
                    if src_name == track_src and track_src is not None:
                        buffers[out_name].append(parsed_track)
                    elif src_name == time_src and time_src is not None:
                        buffers[out_name].append(parsed_time)
                    elif src_name == speed_src and speed_src is not None:
                        raw_spd = _to_float(row.get(speed_src))
                        buffers[out_name].append(
                            raw_spd * speed_factor if raw_spd is not None and raw_spd >= 0 else None
                        )
                    elif src_name is None and out_name == "speed" and derive_speed_from_vectors:
                        vx = _to_float(row.get(vx_col))
                        vy = _to_float(row.get(vy_col))
                        buffers[out_name].append(
                            math.hypot(vx, vy) * speed_factor if (vx is not None and vy is not None) else None
                        )
                    elif pa.types.is_floating(dtype):
                        buffers[out_name].append(_to_float(row.get(src_name)) if src_name else None)
                    elif pa.types.is_integer(dtype):
                        buffers[out_name].append(_to_int(row.get(src_name)) if src_name else None)
                    else:
                        raw_val = row.get(src_name) if src_name else None
                        buffers[out_name].append(None if _is_missing(raw_val) else str(raw_val).strip())

                buffered += 1
                session_rows += 1
                stats.records_after += 1
                if buffered >= batch_size:
                    flush(writer)
            if session_id is not None:
                stats.source_session_row_counts[str(session_id)] = session_rows
        flush(writer)

    if stats.records_after == 0:
        destination.unlink(missing_ok=True)
        raise ValueError("Không có bản ghi hợp lệ sau khi chuẩn hóa Canonical Parquet")
    return stats
