"""Train-only feature transforms; never recompute Mayfly targets or split samples."""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID, uuid4

import numpy as np
import pandas as pd
from fastapi import HTTPException
from sklearn.preprocessing import MinMaxScaler
from sqlalchemy.orm import Session

from app.crud import crud_dataset_access as repo
from app.models.user import User
from app.schemas.mayfly_normalization import NormalizationSettings

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.getenv("MAYFLY_SPLIT_DIR", ROOT.parent / "FE/public/mayfly-train-test"))
OUTPUT = ROOT / "artifacts/mayfly-normalization"
RESOLUTIONS = {"A1": "30s", "A2": "5min", "A3": "15min"}
LOCK = BoundedSemaphore(1)
BOUNDARY = pd.Timestamp("2016-04-21")
HORIZON = pd.Timedelta(minutes=5)


MAYFLY_GROUP_NAMES = frozenset({
    "mndot mayfly - i-94 westbound",
    "mndot mayfly - i-94 wb - april 2016",
})


def workspace(db: Session, user: User, group_id: UUID) -> Path:
    group = repo.get_group(db, group_id)
    if (
        user.role_id != "data_scientist"
        or not group
        or (group.source or "").strip().lower() != "mndot mayfly"
        or group.name.strip().lower() not in MAYFLY_GROUP_NAMES
        or not repo.approved_group_dataset_ids_for_user(db, group_id, user.id)
    ):
        raise HTTPException(403, "Không có quyền truy cập nhóm Mayfly này.")
    return OUTPUT / str(user.id) / str(group_id)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_partition(
    folder: Path, side: str, columns: list[str], count: int
) -> tuple[np.ndarray, pd.DataFrame]:
    frame = pd.read_parquet(folder / f"X_{side}.parquet")
    y = pd.read_parquet(folder / f"y_{side}.parquet")
    t = y.index
    if (
        frame.columns.tolist() != columns
        or list(y.columns) != ["target_volume"]
        or not isinstance(t, pd.DatetimeIndex)
        or t.hasnans
        or not t.is_unique
        or not t.is_monotonic_increasing
        or len(frame) != len(y)
        or len(y) != count
        or not count
        or not np.isfinite(frame.values).all()
        or not np.isfinite(y.values).all()
    ):
        raise ValueError(f"Sai cấu trúc, số mẫu hoặc dữ liệu thiếu ở {folder.name}/{side}.")
    start, end = (
        (pd.Timestamp("2016-04-01"), BOUNDARY)
        if side == "train"
        else (BOUNDARY, pd.Timestamp("2016-05-01"))
    )
    if t[0] < start or t[-1] + HORIZON > end:
        raise ValueError("Target vượt ranh giới thời gian.")
    preview = json.loads((folder / f"preview_{side}.json").read_text())
    origins = pd.Timestamp("2016-04-01") + pd.to_timedelta(preview["origins_seconds"], unit="s")
    if not t.equals(origins) or not np.array_equal(y.target_volume, preview["target_volume"]):
        raise ValueError("Forecast Origin hoặc Target không khớp với dữ liệu chia tập.")
    return frame.to_numpy(dtype=float, copy=True), y


def fit_inputs(
    train: np.ndarray, columns: list[str], settings: NormalizationSettings
) -> tuple[np.ndarray, MinMaxScaler]:
    mask = np.array(
        [
            settings.scope == "both" or (settings.scope == "volume" and "_volume_" in c)
            for c in columns
        ]
    )
    caps = np.full(len(columns), np.inf)
    if mask.any():
        caps[mask] = np.percentile(train[:, mask], settings.percentile, axis=0, method="linear")
    scaler = MinMaxScaler(feature_range=(0 if settings.scale == "0:1" else -1, 1), clip=False)
    scaler.fit(np.minimum(train, caps))
    return caps, scaler


def process(
    folder: Path, output: Path, settings: NormalizationSettings, columns: list[str], row: dict
) -> dict:
    output.mkdir()
    stats = []
    partitions = {}
    sources = {
        f"{kind}_{side}.parquet": digest(folder / f"{kind}_{side}.parquet")
        for kind in ("X", "y")
        for side in ("train", "test")
    }
    for side, key in (("train", "training_samples"), ("test", "testing_samples")):
        x, y = read_partition(folder, side, columns, row[key])
        if side == "train":
            caps, scaler = fit_inputs(x, columns, settings)
            for i, name in enumerate(columns):
                stats.append(
                    {
                        "name": name,
                        "threshold": float(caps[i]) if np.isfinite(caps[i]) else None,
                        "minimum": float(scaler.data_min_[i]),
                        "maximum": float(scaler.data_max_[i]),
                        "scale": float(scaler.scale_[i]),
                        "offset": float(scaler.min_[i]),
                    }
                )
        changed = (x > caps).sum(axis=0)
        for item, count in zip(stats, changed, strict=True):
            item[side] = int(count)
        np.minimum(x, caps, out=x)
        scaled = scaler.transform(x)
        if (
            scaled.shape != x.shape
            or not np.isfinite(scaled).all()
            or scaler.n_samples_seen_ != row["training_samples"]
        ):
            raise ValueError("Kiểm tra kích thước hoặc scaler Train thất bại.")
        pd.DataFrame(scaled, columns=columns).to_parquet(
            output / f"X_{side}.parquet", index=False, compression="zstd"
        )
        target = f"y_{side}.parquet"
        shutil.copyfile(folder / target, output / target)
        if digest(output / target) != sources[target]:
            raise ValueError("Target đã thay đổi.")
        partitions[side] = {
            "before": list(x.shape),
            "after": list(scaled.shape),
            "clipped": int(changed.sum()),
            "first": y.index[0].isoformat(),
            "last": y.index[-1].isoformat(),
            "outside": int(
                ((scaled < scaler.feature_range[0] - 1e-10) | (scaled > 1 + 1e-10)).sum()
            ),
        }
        del x, scaled
    if any(digest(folder / name) != value for name, value in sources.items()):
        raise ValueError("Nguồn chia tập đã thay đổi trong lúc chạy.")
    return {
        "configuration": folder.name,
        "resolution": row["resolution"],
        "features": stats,
        "partitions": partitions,
        "source_sha256": sources,
        "fit_samples": int(scaler.n_samples_seen_),
    }


def source_root(detector: str) -> Path:
    return SOURCE if detector == "940" else SOURCE / "detectors" / detector


def run(base: Path, settings: NormalizationSettings) -> dict:
    if not LOCK.acquire(blocking=False):
        raise HTTPException(409, "Đang chuẩn hóa Mayfly, vui lòng thử lại sau.")
    run_id = str(uuid4())
    draft = base / "draft" / run_id
    try:
        draft.mkdir(parents=True)
        for old in draft.parent.iterdir():
            if old.is_dir() and old.stat().st_mtime < time.time() - 86400:
                shutil.rmtree(old)
        summary = json.loads((SOURCE / "summary.json").read_text(encoding="utf-8"))
        config = summary["config"]
        columns = config["feature_columns"]
        expected = {
            f"D{d}_{v}_lag{i:02d}"
            for d in ("961", "953", "940", "5001", "927")
            for v in ("volume", "occupancy")
            for i in range(1, 21)
        }
        if (
            len(columns) != 200
            or set(columns) != expected
            or config["target_minutes"] != 5
            or pd.Timestamp(config["split_boundary"]) != BOUNDARY
            or config["default_target_detector"] != "940"
        ):
            raise ValueError("Cấu hình chia tập Mayfly không phù hợp.")
        rows = {
            r["configuration"]: r
            for r in summary["results"]
            if r["target_detector"] == settings.detector
        }
        results = []
        for name, resolution in RESOLUTIONS.items():
            if rows[name]["resolution"] != resolution:
                raise ValueError("Sai độ phân giải.")
            results.append(
                process(
                    source_root(settings.detector) / name,
                    draft / name,
                    settings,
                    columns,
                    rows[name],
                )
            )
        report = {
            "run_id": run_id,
            "settings": settings.model_dump(),
            "results": results,
            "fit": "train",
            "quantile_method": "linear",
            "split_boundary": config["split_boundary"],
            "upstream": "Volume P99.97 per detector on 30s Train",
            "split_sha256": digest(SOURCE / "summary.json"),
        }
        (draft / "manifest.json").write_text(json.dumps(report, allow_nan=False), encoding="utf-8")
        return report
    except Exception:
        shutil.rmtree(draft, ignore_errors=True)
        raise
    finally:
        LOCK.release()


def locate(base: Path, run_id: UUID) -> Path:
    for state in ("saved", "draft"):
        folder = base / state / str(run_id)
        if (folder / "manifest.json").is_file():
            return folder
    raise HTTPException(404, "Không tìm thấy kết quả. Hãy chạy lại.")


def report_for(folder: Path) -> dict:
    report = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if report["split_sha256"] != digest(SOURCE / "summary.json"):
        raise HTTPException(409, "Cấu hình chia tập đã thay đổi. Hãy chạy lại.")
    return report


def save(base: Path, run_id: UUID) -> dict:
    folder = locate(base, run_id)
    report = report_for(folder)
    for result in report["results"]:
        source = source_root(report["settings"]["detector"]) / result["configuration"]
        if any(
            digest(source / name) != checksum for name, checksum in result["source_sha256"].items()
        ):
            raise HTTPException(409, "Dữ liệu chia tập đã thay đổi. Hãy chạy lại.")
    if folder.parent.name != "saved":
        (base / "saved").mkdir(exist_ok=True)
        folder.rename(base / "saved" / str(run_id))
    return report


def histogram(values: np.ndarray) -> dict:
    counts, edges = np.histogram(values, bins=24)
    return {"counts": counts.tolist(), "edges": edges.tolist()}


def inspect_column(folder: Path, config: str, side: str, index: int, offset: int) -> dict:
    report = report_for(folder)
    result = next(r for r in report["results"] if r["configuration"] == config)
    feature = result["features"][index]
    name = feature["name"]
    filename = f"X_{side}.parquet"
    source = source_root(report["settings"]["detector"]) / config / filename
    if digest(source) != result["source_sha256"][filename]:
        raise HTTPException(409, "Dữ liệu chia tập đã thay đổi.")
    before = pd.read_parquet(source, columns=[name])[name].to_numpy()
    after = pd.read_parquet(folder / config / filename, columns=[name])[name].to_numpy()
    origins = pd.read_parquet(folder / config / f"y_{side}.parquet").index
    return {
        "before": histogram(before),
        "after": histogram(after),
        "rows": [
            [origins[i].isoformat(), float(before[i]), float(after[i])]
            for i in range(offset, min(offset + 15, len(after)))
        ],
    }
