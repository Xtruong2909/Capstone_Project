from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services import dataset_group_file_service as service


@pytest.mark.parametrize(("name", "sensor", "day", "allowed"), [
    ("2022-10-04_A_PM4.csv", "songdo-a", date(2022, 10, 4), True),
    ("Intersection1_6.csv", "cityartery-1", None, True),
    ("Intersection2_6.csv", "cityartery-1", None, False),
    ("tumdot_muc_part_1.csv", "muc", None, True),
    ("20181024_d1_0830_0900.csv", "d1", date(2018, 10, 24), False),
])
def test_raw_review_accepts_only_matching_recordings(name, sensor, day, allowed) -> None:
    session = SimpleNamespace(original_filename=name, file_path="raw.csv", file_size=1, upload_status="UPLOADED")
    file = SimpleNamespace(file_format="CSV", recording_sessions=[session])
    dataset = SimpleNamespace(drone_id=sensor, recording_date=day, dataset_files=[file])
    assert service.raw_review_files([dataset]) == ([file] if allowed else [])


def test_group_export_requires_every_dataset_and_matching_file(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id, dataset_a, dataset_b, file_id = (uuid4() for _ in range(4))
    db = MagicMock()
    datasets = [SimpleNamespace(id=dataset_a), SimpleNamespace(id=dataset_b)]
    job = SimpleNamespace(results=[{
        "dataset_id": str(dataset_a), "file_id": str(file_id), "status": "COMPLETED",
    }])
    monkeypatch.setattr(service, "_group_datasets", lambda *_: datasets)
    monkeypatch.setattr(service.crud_dataset, "get_latest_completed_group_export_job", lambda *_: job)

    with pytest.raises(HTTPException) as exc:
        service.get_exported_group_files(db, group_id)

    assert exc.value.status_code == 409
    db.commit.assert_not_called()


def test_submit_group_is_atomic_when_one_file_was_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id = uuid4()
    dataset_files = [
        SimpleNamespace(id=uuid4(), approval_status="PENDING"),
        SimpleNamespace(id=uuid4(), approval_status="REJECTED"),
    ]
    db = MagicMock()
    monkeypatch.setattr(service, "get_review_group_files", lambda *_, **__: (object(), dataset_files))

    with pytest.raises(HTTPException) as exc:
        service.submit_group_files(db, group_id, SimpleNamespace(id=uuid4()))

    assert exc.value.status_code == 409
    assert dataset_files[0].approval_status == "PENDING"
    db.commit.assert_not_called()


def test_submit_group_updates_all_pending_files_once(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id = uuid4()
    dataset_files = [
        SimpleNamespace(id=uuid4(), approval_status="PENDING"),
        SimpleNamespace(id=uuid4(), approval_status="PENDING"),
    ]
    db = MagicMock()
    user = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(service, "get_review_group_files", lambda *_, **__: (object(), dataset_files))
    monkeypatch.setattr(service.crud_dataset, "get_cleaning_history_by_file", lambda *_: object())
    monkeypatch.setattr(service, "record_audit_event", lambda **_: None)
    monkeypatch.setattr(service, "_group_status", lambda *_args, **_kwargs: "submitted")

    result = service.submit_group_files(db, group_id, user, note="Xin duyệt nhóm Dataset")

    assert result == "submitted"
    assert all(dataset_file.approval_status == "SUBMITTED" for dataset_file in dataset_files)
    assert all(dataset_file.submitted_by == user.id for dataset_file in dataset_files)
    assert all(dataset_file.approval_note == "Xin duyệt nhóm Dataset" for dataset_file in dataset_files)
    db.commit.assert_called_once_with()


def test_submit_group_without_note_uses_default(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id = uuid4()
    dataset_file = SimpleNamespace(id=uuid4(), approval_status="PENDING")
    db = MagicMock()
    monkeypatch.setattr(service, "get_review_group_files", lambda *_, **__: (object(), [dataset_file]))
    monkeypatch.setattr(service.crud_dataset, "get_cleaning_history_by_file", lambda *_: object())
    monkeypatch.setattr(service, "record_audit_event", lambda **_: None)
    monkeypatch.setattr(service, "_group_status", lambda *_args, **_kwargs: "submitted")

    service.submit_group_files(db, group_id, SimpleNamespace(id=uuid4()))

    assert dataset_file.approval_note == "Đã gửi nhóm Dataset cho Admin phê duyệt"


def test_resubmit_group_changes_only_rejected_files(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id = uuid4()
    rejected = SimpleNamespace(id=uuid4(), approval_status="REJECTED")
    approved = SimpleNamespace(id=uuid4(), approval_status="APPROVED")
    db = MagicMock()
    monkeypatch.setattr(service, "get_review_group_files", lambda *_, **__: (object(), [rejected, approved]))
    monkeypatch.setattr(service, "record_audit_event", lambda **_: None)
    monkeypatch.setattr(service, "_group_status", lambda *_args, **_kwargs: "resubmitted")

    result = service.resubmit_group_files(db, group_id, SimpleNamespace(id=uuid4()))

    assert result == "resubmitted"
    assert rejected.approval_status == "SUBMITTED"
    assert approved.approval_status == "APPROVED"
    db.commit.assert_called_once_with()
