import sqlite3
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.schemas.eda import EdaJob
from app.services import eda_outlier_service as service
from app.services.eda_outlier_statistics import bounds
from app.services.univariate_statistics import ingest


@pytest.mark.parametrize(("flight", "step"), [("A", .1), ("B", 1 / 6)])
def test_swiftraj_outlier_timestamps_use_each_files_frame_interval(tmp_path: Path, flight: str, step: float) -> None:
    (tmp_path / "recording.csv").write_text(
        "vehicle_id,frame_index,frenet_s_speed\n8781,0,-70\n8781,12,-71\n8781,,-72\n8781,-1,-73\n",
        encoding="utf-8",
    )
    entry = {"path": "recording.csv", "filename": f"Yingtian_20220707_Y1Y2_F1_{flight}.csv"}
    column = {"name": "frenet_s_speed", "kind": "numeric"}
    with sqlite3.connect(":memory:") as db:
        ingest(db, entry, tmp_path, "swiftraj_yingtian", {"frame_index": "time"}, column, 60,
               lambda _: None, raw_only=True, keep_details=True)
        assert db.execute("SELECT track, stamp FROM records ORDER BY rowid").fetchall() == [
            ("8781", 0), ("8781", pytest.approx(12 * step)), ("8781", None), ("8781", None),
        ]


def test_zero_dispersion_and_strict_threshold_values() -> None:
    assert bounds({"count": 2, "mean": 7, "std": 0}, "zscore", 3) == (None, None)
    assert bounds({"count": 4, "q1": 4, "q3": 4, "iqr": 0}, "iqr", 1.5) == (4, 4)
    assert bounds({"count": 2, "mean": 0, "std": 1}, "zscore", 1) == (-1, 1)
    assert bounds({"count": 0}, "iqr", 1.5) == (None, None)


def calculate(tmp_path: Path, monkeypatch, samples: list[list[str]], method: str, threshold: float) -> tuple:
    monkeypatch.setattr(service.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(service.eda, "_source_revision", lambda _: "rev")
    entries = []
    for index, values in enumerate(samples):
        path = tmp_path / f"part_{index + 1}.csv"
        path.write_text("timestamp,track_id,velocity_x\n" + "".join(
            f"{row},8,{value}\n" for row, value in enumerate(values)
        ), encoding="utf-8")
        entries.append({"id": str(uuid4()), "filename": path.name, "path": path.name, "revision": "rev"})
    job = EdaJob(id="b" * 64, dataset_id=uuid4(), file_id=uuid4(), status="RUNNING", scope="dataset",
                 version="v", source_identity="source", session_ids=[entry["id"] for entry in entries],
                 total_sessions=len(entries))
    user = SimpleNamespace(id=uuid4())
    folder = service._folder(user)
    folder.mkdir(parents=True)
    item = {"entries": entries, "profile": "tumdot", "aliases": {}, "track_column": "track_id",
            "column": {"name": "velocity_x", "kind": "numeric", "type": "float", "unit": "m/s"}}
    job.result = service._calculate(job, folder, item, method, threshold, None)
    job.status = "COMPLETED"
    monkeypatch.setattr(service, "status", lambda *_: job)
    return service, user, job


def test_pooled_iqr_missing_invalid_and_paginated_details(tmp_path: Path, monkeypatch) -> None:
    api, user, job = calculate(tmp_path, monkeypatch,
        [["0", "0", "0", "0", "NULL", "invalid"], ["0", "0", "90", "-100", "inf"]], "iqr", 1.5)
    result = job.result
    assert (result["observations"], result["valid"], result["missing"], result["invalid"]) == (11, 8, 1, 2)
    assert (result["lower"], result["upper"]) == (0, 0)
    assert (result["below"], result["above"]) == (1, 1)
    assert sum(row["inside"] for row in result["histogram"]) == 6
    assert sum(row["above"] for row in result["histogram"]) == 1
    page = api.details(None, user, job.dataset_id, job.file_id, job.id, None, None, 1, 1)
    assert page["total"] == 2
    assert page["items"][0]["value"] == -100
    assert page["items"][0]["track"] == "8"
    assert page["items"][0]["timestamp"] == 3
    filtered = api.details(None, user, job.dataset_id, job.file_id, job.id, job.session_ids[1], "above", 1, 25)
    assert filtered["total"] == 1 and filtered["items"][0]["value"] == 90


@pytest.mark.parametrize(("values", "threshold"), [(["-1", "1"], 1), (["0.1"] * 13, 3)])
def test_zscore_never_marks_exact_bounds_or_constant(tmp_path: Path, monkeypatch, values: list[str], threshold: float) -> None:
    _, _, job = calculate(tmp_path, monkeypatch, [values], "zscore", threshold)
    result = job.result
    assert (result["below"], result["above"]) == (0, 0)
    assert result["stats"]["count"] == len(values)
    if len(set(values)) == 1:
        assert result["stats"]["std"] == 0
        assert (result["lower"], result["upper"]) == (None, None)
