"""Count durable CSV recordings once without blocking page previews."""

import csv
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from app.services.dataset_preview_service import _csv_dialect
from app.services.storage_service import open_dataset_csv

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview-row-count")
_lock = Lock()
_in_progress: set[Path] = set()
_failed: set[Path] = set()


def _count_path(stored_path: str, size: int, upload_root: Path) -> Path:
    key = hashlib.sha256(f"csv-v1:{size}:{stored_path}".encode()).hexdigest()
    return upload_root / ".preview-row-counts" / key


def count_csv_rows(stored_path: str, size: int, *, upload_root: Path) -> int:
    """Count nonblank data records, excluding the header, and cache on disk."""
    cache_path = _count_path(stored_path, size, upload_root)
    with open_dataset_csv(stored_path, upload_root=upload_root) as source:
        first_line = source.readline(64 * 1024)
        dialect = _csv_dialect(first_line)
        source.seek(0)
        reader = csv.reader(source, dialect, strict=True)
        next(reader, None)
        count = sum(1 for values in reader if any(value.strip() for value in values))

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=cache_path.parent,
                            delete=False) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(str(count))
    try:
        temporary_path.replace(cache_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return count


def get_csv_row_count(
    stored_path: str, size: int, *, upload_root: Path,
) -> tuple[int | None, bool]:
    """Return exact count and whether the client should poll for it."""
    cache_path = _count_path(stored_path, size, upload_root)
    with _lock:
        try:
            count = int(cache_path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            count = -1
        if count >= 0:
            return count, False
        if cache_path in _failed:
            return None, False
        if cache_path not in _in_progress and len(_in_progress) < 2:
            _in_progress.add(cache_path)
            _executor.submit(_build_count, stored_path, size, upload_root, cache_path)
    return None, True


def _build_count(stored_path: str, size: int, upload_root: Path, cache_path: Path) -> None:
    try:
        count_csv_rows(stored_path, size, upload_root=upload_root)
    except Exception:
        logger.exception("Could not count preview CSV records")
        with _lock:
            # Avoid repeatedly streaming a malformed or unavailable object.
            if len(_failed) >= 128:
                _failed.pop()
            _failed.add(cache_path)
    finally:
        with _lock:
            _in_progress.discard(cache_path)
