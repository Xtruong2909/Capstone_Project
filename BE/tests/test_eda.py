from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.eda import EdaRequest
from app.services import eda_service
from app.services.eda_profile_service import TUMDOT, analyze_session


def test_pneuma_eda_source_uses_only_approved_batch_members(monkeypatch: pytest.MonkeyPatch) -> None:
    group_id = uuid4()
    members = []
    for day in (24, 29, 30):
        dataset = SimpleNamespace(id=uuid4(), source="pneuma", drone_id="d1", group_id=group_id,
                                  group=SimpleNamespace(name="Batch 01"), name=f"Day {day}")
        raw = SimpleNamespace(id=uuid4(), updated_at=None)
        session = SimpleNamespace(id=uuid4(), original_filename=f"201810{day}_d1_0830_0900.csv",
                                  file_size=1, file_path=f"{day}.csv", checksum=None, scheduled_start=None)
        members.append((dataset, raw, session))
    approved = [SimpleNamespace(dataset_id=dataset.id, file_id=raw.id) for dataset, raw, _ in members[:2]]
    monkeypatch.setattr(eda_service, "require_approved_file", lambda *args: None)
    monkeypatch.setattr(eda_service, "list_approved_group_datasets",
                        lambda db, user, requested: SimpleNamespace(datasets=approved if requested == group_id else []))
    monkeypatch.setattr(eda_service.crud_eda, "get_source", lambda db, dataset_id, file_id:
                        next((dataset, raw) for dataset, raw, _ in members
                             if (dataset.id, raw.id) == (dataset_id, file_id)))
    monkeypatch.setattr(eda_service, "get_file_recording_sessions", lambda db, raw:
                        [session for _, member_file, session in members if member_file.id == raw.id])
    monkeypatch.setattr(eda_service.crud_dataset, "get_dataset_column_mapping", lambda *args: None)
    monkeypatch.setattr(eda_service.crud_dataset, "get_latest_dataset_column_mapping", lambda *args: None)
    dataset, raw, _ = members[0]
    user = SimpleNamespace(role_id="data_scientist")
    source = eda_service.get_source(None, user, dataset.id, raw.id)
    assert source.batch_scope and source.dataset_name == "Batch 01"
    assert [entry.session_id for entry in source.sessions] == [member[2].id for member in members[:2]]
    approved.pop()
    updated = eda_service.get_source(None, user, dataset.id, raw.id)
    assert len(updated.sessions) == 1
    assert updated.version != source.version


def test_tumdot_csv_profiles_distinct_time_tracks_and_noncontinuous_parts(tmp_path: Path) -> None:
    (tmp_path / "session.csv").write_text(
        "timestamp,category,track_id,translation_x,translation_y,interpolated\n"
        "-0.08,1,1,5,10,0\n-0.08,1,2,6,11,1\n"
        "0,1,1,8,11,0\n0.08,2,3,9,broken,\n0.32,2,3,10,14,1\n",
        encoding="utf-8",
    )
    result = analyze_session(
        "session.csv", root=tmp_path, sqlite_path=tmp_path / "scratch.db",
        profile_key="tumdot", scheduled_start=None,
    )
    assert result["rows"] == 5
    assert result["track_count"] == 3
    assert result["categories"] == [
        {"category": "1", "records": 3, "tracks": 2},
        {"category": "2", "records": 2, "tracks": 1},
    ]
    assert result["time"]["distinct_timestamps"] == 4
    assert result["time"]["frequency_hz"] == pytest.approx(12.5)
    assert result["time"]["gaps"] == 1
    assert result["time"]["absolute_start"] is None
    assert result["crs"] is None and result["bounds"]["translation_x"] == [5, 10]
    assert result["interpolated"] == {"records": 2, "valid_flags": 4, "ratio": 0.5, "missing": 1}
    assert next(c for c in result["columns"] if c["name"] == "translation_y")["invalid"] == 1
    assert {c["name"]: c["unit"] for c in result["columns"]} == {
        "timestamp": "s", "category": "No unit", "track_id": "No unit",
        "translation_x": "m", "translation_y": "m", "interpolated": "No unit",
    }
    summary = eda_service._aggregate([
        {**result, "filename": "part_1.csv", "size": 10},
        {**result, "filename": "part_2.csv", "size": 20},
    ], "dataset", "tumdot")
    assert summary["file_count"] == 2 and summary["session_count"] is None
    assert summary["track_count"] is None
    assert summary["continuity"][0]["status"] == "Unknown"


def test_tumdot_axis_units_do_not_assume_rotation_units() -> None:
    assert {
        name: field.unit for name, field in TUMDOT.items()
        if name.rsplit("_", 1)[-1] in {"x", "y", "z"}
    } == {
        f"{name}_{axis}": unit
        for name, unit in (
            ("translation", "m"), ("dimension", "m"), ("rotation", None),
            ("velocity", "m/s"), ("acceleration", "m/s²"),
        )
        for axis in "xyz"
    }


def test_pneuma_preserves_source_rows_and_unrolls_observations(tmp_path: Path) -> None:
    (tmp_path / "pneuma.csv").write_text(
        "track_id;type;traveled_d;avg_speed;lat;lon;speed;lon_acc;lat_acc;time\n"
        "7;Car;100;15;37;23;12;0;0;0;37.01;23.01;13;0;0;0.04;\n"
        "8;Car;101;16;37.02;23.04;18;0;0;0.04;\n",
        encoding="utf-8",
    )
    result = analyze_session(
        "pneuma.csv", root=tmp_path, sqlite_path=tmp_path / "scratch.db",
        profile_key="pneuma", scheduled_start=datetime(2018, 10, 24, 5, tzinfo=UTC),
    )
    assert result["rows"] == 2 and result["observations"] == 3
    assert result["track_count"] == 2
    assert result["time"]["distinct_timestamps"] == 2
    assert result["time"]["absolute_start"] == "2018-10-24T05:00:00+00:00"
    assert result["axis_labels"] == ["lon", "lat"]
    assert result["bounds"]["lon"] == [23, 23.04]
    assert result["crs"] == "WGS 84 (EPSG:4326)"


def test_yingtian_understanding_counts_tracks_and_converts_frame_indices(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    source = tmp_path / "Yingtian_20220707_Y1Y2_F1_B.csv"
    source.write_text(
        "vehicle_id,vehicle_class,frame_index,ground_x,ground_y,frenet_s_speed,frenet_d_accel,is_imputed\n"
        "1,Car,0,10,20,8,0.5,False\n"
        "1,Car,1,11,20,8,0.5,True\n"
        "2,Truck,2,12,20,6,0.5,False\n",
        encoding="utf-8",
    )
    result = analyze_session(
        str(source), root=tmp_path, sqlite_path=tmp_path / "counts.db", profile_key="swiftraj_yingtian",
        scheduled_start=datetime(2022, 7, 6, 23, 12, 59, tzinfo=UTC),
    )
    assert result["track_count"] == 2
    assert result["category_count"] == 2
    assert result["time"]["frequency_hz"] == pytest.approx(6)
    assert result["time"]["duration_seconds"] == pytest.approx(1 / 3)
    assert result["time"]["absolute_start"] == "2022-07-06T23:12:59+00:00"
    assert result["axis_labels"] == ["ground_x", "ground_y"]
    assert result["columns"][2]["unit"] == "frame"
    assert result["interpolated"]["records"] == 1


def test_generic_csv_does_not_infer_semantics_from_names(tmp_path: Path) -> None:
    (tmp_path / "generic.csv").write_text("timestamp,track_id,x\n1,a,0\n2,b,1.5\n", encoding="utf-8")
    result = analyze_session(
        "generic.csv", root=tmp_path, sqlite_path=tmp_path / "scratch.db",
        profile_key="generic", scheduled_start=None,
    )
    assert result["rows"] == 2 and result["time"] is None and result["track_count"] is None
    assert result["columns"][0]["type"] == "integer"
    assert result["columns"][0]["unit"] is None and result["columns"][0]["meaning"] is None


def test_eda_requires_scientist_and_rechecks_grants(monkeypatch: pytest.MonkeyPatch) -> None:
    def deny(*_args):
        raise HTTPException(403, "missing grant")

    monkeypatch.setattr(eda_service, "require_approved_file", deny)
    for role in ("business_user", "data_scientist"):
        with pytest.raises(HTTPException) as error:
            eda_service.get_source(object(), SimpleNamespace(role_id=role), uuid4(), uuid4())
        assert error.value.status_code == 403


def test_eda_job_scope_owner_and_revision_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    revision = ["v1"]
    owner = SimpleNamespace(id=uuid4())
    first, second = uuid4(), uuid4()
    dataset_id, file_id = uuid4(), uuid4()
    (tmp_path / "test.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    entries = [{"id": str(s), "path": "test.csv", "size": 8, "filename": f"{s}.csv", "start": None}
               for s in (first, second)]
    dataset = SimpleNamespace(source="third-party", drone_id=None)
    monkeypatch.setattr(eda_service, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(eda_service, "dataset_csv_revision", lambda *a, **kw: revision[0])
    monkeypatch.setattr(eda_service, "_inputs", lambda *a: (dataset, [e.copy() for e in entries], "identity", {}))

    def inline(fn, *args):
        future = Future()
        fn(*args)
        future.set_result(None)
        return future

    from threading import RLock
    monkeypatch.setattr(eda_service, "_lock", RLock())
    monkeypatch.setattr(eda_service._executor, "submit", inline)
    cached = EdaRequest(session_ids=[second], cached_only=True)
    with pytest.raises(HTTPException) as no_saved_result:
        eda_service.start_analysis(None, owner, dataset_id, file_id, cached)
    assert no_saved_result.value.status_code == 404
    assert not list(eda_service._folder().glob("*.json"))
    job = eda_service.start_analysis(None, owner, dataset_id, file_id, EdaRequest(session_ids=[second]))
    assert eda_service.start_analysis(None, owner, dataset_id, file_id, cached).id == job.id
    done = eda_service.get_analysis(None, owner, dataset_id, file_id, job.id)
    assert done.status == "COMPLETED" and done.result["file_count"] == 1
    assert done.session_ids == [second]
    assert eda_service.start_analysis(None, owner, dataset_id, file_id, EdaRequest(session_ids=[second])).id == job.id
    whole = eda_service.start_analysis(None, owner, dataset_id, file_id, EdaRequest())
    multi = eda_service.start_analysis(
        None, owner, dataset_id, file_id, EdaRequest(session_ids=[second, first]),
    )
    assert whole.id != multi.id
    assert whole.scope == "dataset" and multi.scope == "sessions"
    for analysis in (whole, multi):
        finished = eda_service.get_analysis(None, owner, dataset_id, file_id, analysis.id)
        assert finished.result["file_count"] == finished.result["rows"] == 2
    assert eda_service.start_analysis(
        None, owner, dataset_id, file_id, EdaRequest(session_ids=[first, second]),
    ).id == multi.id
    with pytest.raises(HTTPException) as unauthorized:
        eda_service.get_analysis(None, SimpleNamespace(id=uuid4()), dataset_id, file_id, job.id)
    assert unauthorized.value.status_code == 404
    with pytest.raises(HTTPException) as invalid:
        eda_service.start_analysis(None, owner, dataset_id, file_id, EdaRequest(session_ids=[uuid4()]))
    assert invalid.value.status_code == 422
    revision[0] = "v2"
    with pytest.raises(HTTPException) as no_fresh_result:
        eda_service.start_analysis(None, owner, dataset_id, file_id, cached)
    assert no_fresh_result.value.status_code == 404
    with pytest.raises(HTTPException) as stale:
        eda_service.get_analysis(None, owner, dataset_id, file_id, job.id)
    assert stale.value.status_code == 409


def test_songdo_profiles_clock_tracks_units_and_road_codes(tmp_path: Path) -> None:
    path = tmp_path / "2022-10-04_A_PM4.csv"
    path.write_text(
        "Vehicle_ID,Local_Time,Longitude,Latitude,Vehicle_Speed,Vehicle_Acceleration,Road_Section,Vehicle_Class\n"
        "1,17:01:35.898,126.63,37.39,36,1.25,3_1,0\n"
        "1,17:01:35.938,126.64,37.39,37,1.25,3_1,0\n"
        "2,99:01:35.938,126.63,37.39,30,-1,3_2,1\n",
        encoding="utf-8",
    )
    result = analyze_session(str(path), root=tmp_path, sqlite_path=tmp_path / "songdo.db",
                             profile_key="songdo", scheduled_start=None)
    columns = {column["name"]: column for column in result["columns"]}
    assert columns["Road_Section"]["type"] == "string"
    assert columns["Local_Time"]["invalid"] == 1
    assert columns["Vehicle_Speed"]["unit"] == "km/h"
    assert result["track_count"] == result["category_count"] == 2
    assert result["time"]["absolute_start"] == "2022-10-04T08:01:35.898000+00:00"
    assert result["time"]["step_seconds"] == 0.04
