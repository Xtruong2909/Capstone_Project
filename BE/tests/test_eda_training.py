from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.schemas.validation_study import DateSplitRatios
from app.services import eda_training_service as service


def test_saved_training_flow_checks_catalog_without_probing_raw_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset_id, file_id = uuid4(), uuid4()
    dataset = SimpleNamespace(source="pneuma", drone_id="d1")
    job = SimpleNamespace(dataset_id=dataset_id, file_id=file_id, source_identity="current",
                          status="COMPLETED", result={"kind": "flow"})
    entries = [{"id": str(uuid4()), "path": "s3://bucket/recording.csv"}]
    monkeypatch.setattr(service.features.eda, "_inputs", lambda *_: (dataset, entries, "current", {}))
    monkeypatch.setattr(service.features, "folder_for", lambda *_: Path("."))
    monkeypatch.setattr(service.features, "_load_job", lambda *_: job)
    probe = MagicMock(side_effect=RuntimeError("S3 unavailable"))
    monkeypatch.setattr(service.features.eda, "_source_revision", probe)

    assert service.features.saved_pneuma_training_flow(None, None, dataset_id, file_id, "job")[0] is job
    probe.assert_not_called()
    job.source_identity = "old"
    from fastapi import HTTPException
    with pytest.raises(HTTPException, match="Dataset version changed"):
        service.features.saved_pneuma_training_flow(None, None, dataset_id, file_id, "job")


def test_eda_snapshot_keeps_the_saved_lags_and_uses_the_validation_partitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = SimpleNamespace(id=uuid4())
    dataset_id, file_id = uuid4(), uuid4()
    job = SimpleNamespace(id="a" * 64, version="version", session_ids=[uuid4() for _ in range(4)])
    dates = [datetime(2018, 10, 24, 8, tzinfo=UTC) + timedelta(days=index) for index in range(4)]
    entries = [{"id": str(session), "dataset_id": str(dataset_id), "file_id": str(file_id)}
               for session in job.session_ids]
    minute_rows = [
        {"session_id": str(session), "minute": minute,
         "timestamp": (date + timedelta(minutes=minute)).isoformat(), "traffic_flow": minute + 1}
        for session, date in zip(job.session_ids, dates, strict=True) for minute in range(10)
    ]
    dataset = SimpleNamespace(group_id=uuid4())
    monkeypatch.setattr(service.features, "saved_pneuma_training_flow",
                        lambda *_: (job, Path("."), dataset, entries))
    monkeypatch.setattr(service.features, "_archive_path", lambda *_: Path(__file__))
    monkeypatch.setattr(service.features, "_rows", lambda *_: iter(minute_rows))
    stored = []
    generation = MagicMock()
    generation.id = uuid4()
    lock = MagicMock(side_effect=[None, generation])
    monkeypatch.setattr(service.snapshots, "lock_training_snapshot", lock)

    def save(_db, _aggregation, _generation, samples):
        for index, sample in enumerate(samples, 1):
            sample.id = index
            stored.append((sample, sample.timestamp.date()))

    monkeypatch.setattr(service.snapshots, "add_training_snapshot", save)
    monkeypatch.setattr(service.splits, "list_generation_samples", lambda *_: stored)
    db = MagicMock()
    first = service.prepare_training_split(db, user, dataset_id, file_id, job.id, DateSplitRatios())
    second = service.prepare_training_split(db, user, dataset_id, file_id, job.id, DateSplitRatios())

    assert first == second
    assert [first.partitions[key]["sample_count"] for key in ("train", "validation", "test")] == [2, 1, 1]
    assert len(stored) == 4
    row, _ = stored[0]
    assert [row.lag_1, row.lag_2, row.lag_3, row.lag_4, row.lag_5] == [5, 4, 3, 2, 1]
    assert [row.target_h1, row.target_h3, row.target_h5] == [6, 8, 10]
