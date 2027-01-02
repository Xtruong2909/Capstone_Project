import os
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.schemas.eda_features import (
    FeatureColumns,
    FeatureFlowRequest,
    FeatureLine,
    FeatureTrajectoryRequest,
    SavedFeatureLine,
)
from app.services import eda_features_service as features
from app.services.eda_feature_statistics import (
    aggregate,
    column_mapping,
    crossings,
    source_rows,
    trajectory_point,
)
from app.services.eda_profile_service import CONTINUOUS_TIMELINES_FRAME_SECONDS, select_profile
from app.services.lag_pearson_service import analyze_train_lags
from app.services.storage_service import StorageUnavailableError

LINE = FeatureLine(name="road", a=(0, 0), b=(10, 0), coordinates="metres")


def test_yingtian_frenet_acceleration_is_projected_in_vehicle_direction() -> None:
    mapping = column_mapping("swiftraj_yingtian", {}, {})
    assert mapping["acceleration"] == "frenet_s_accel"
    assert mapping["acceleration_y"] == "frenet_d_accel"
    row = ["vehicle", "10", "20", "-3", "0", "2", "-4"]
    indexes = dict(zip(("track", "x", "y", "speed", "speed_y", "acceleration", "acceleration_y"),
                       range(len(row)), strict=True))
    request = FeatureFlowRequest(line=LINE, speed_unit="m/s", acceleration_unit="m/s²")
    assert trajectory_point(row, indexes, request) == ("vehicle", 10, 20, 3, -2, 4)


def test_flow_cache_preserves_saved_ids_when_unused_velocity_columns_are_added() -> None:
    request = FeatureFlowRequest(line=LINE)
    ids = [str(uuid4())]
    mapping = {"x": "x", "y": "y"}
    previous = request.model_dump(exclude={"session_ids", "cached_only", "columns", "capture_crossings"})
    previous["columns"] = request.columns.model_dump(exclude={"velocity_x", "velocity_y"})
    legacy = features.eda._digest([features.VERSION, "flow", "source-revision", ids, previous, mapping, None])
    keys = features._flow_cache_keys(request, "source-revision", ids, mapping, None)
    assert keys[0] == legacy
    assert len(keys) == 2
    changed = request.model_copy(update={"columns": FeatureColumns(velocity_x="vx")})
    changed_keys = features._flow_cache_keys(changed, "source-revision", ids, {**mapping, "velocity_x": "vx"}, None)
    assert not set(changed_keys).intersection(keys)
    assert not set(features._flow_cache_keys(request, "changed-revision", ids, mapping, None)).intersection(keys)


def test_restore_flow_never_queues_a_missing_or_interrupted_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dataset_id, file_id, session_id = uuid4(), uuid4(), uuid4()
    user = SimpleNamespace(id=uuid4())
    request = FeatureFlowRequest(
        line=LINE, columns=FeatureColumns(x="x", y="y"), session_ids=[session_id], cached_only=True,
    )
    monkeypatch.setattr(features, "folder_for", lambda *_: tmp_path)
    monkeypatch.setattr(features.eda, "_inputs", lambda *_, **__: (
        SimpleNamespace(source="generic", drone_id=None),
        [{"id": str(session_id), "path": "recording.csv"}], "identity", {},
    ))
    monkeypatch.setattr(features.eda, "_source_revision", lambda *_: pytest.fail("restore must not inspect the CSV"))
    monkeypatch.setattr(features, "_queue", lambda *_a, **_kw: pytest.fail("restore must not queue work"))

    with pytest.raises(HTTPException) as missing:
        features.start_flow(None, user, dataset_id, file_id, request)
    assert missing.value.status_code == 404

    version = features.eda._digest(["identity", ["revision"]])
    key = features._flow_cache_keys(request, version, [str(session_id)], {"x": "x", "y": "y"}, None)[0]
    job = EdaJob(id=key, dataset_id=dataset_id, file_id=file_id, version=version, source_identity="identity",
                 scope="sessions", session_ids=[session_id], total_sessions=1, status="RUNNING")
    features.eda._save(job, folder=tmp_path)
    with pytest.raises(HTTPException) as interrupted:
        features.start_flow(None, user, dataset_id, file_id, request)
    assert interrupted.value.status_code == 404

    job.status = "COMPLETED"
    job.result = {"kind": "flow"}
    features.eda._save(job, folder=tmp_path)
    features._archive_path(tmp_path, key).touch()
    assert features.start_flow(None, user, dataset_id, file_id, request).id == key
    assert features.status(None, user, dataset_id, file_id, key).id == key

    with pytest.raises(HTTPException) as mismatched:
        features.start_flow(None, user, dataset_id, file_id, request.model_copy(update={"frame_seconds": 0.1}))
    assert mismatched.value.status_code == 404

    job.source_identity = "old-identity"
    features.eda._save(job, folder=tmp_path)
    with pytest.raises(HTTPException) as stale:
        features.start_flow(None, user, dataset_id, file_id, request)
    assert stale.value.status_code == 404


@pytest.mark.parametrize(("day", "group", "frame_seconds"), [
    ("20220707", "A", 0.1),
    ("20220707", "B", 1 / 6),
    ("20220708", "B", 1 / 12),
    ("20220709", "B", 0.1),
])
def test_yingtian_preview_uses_ground_coordinates_and_recording_frame_interval(
    tmp_path: Path, day: str, group: str, frame_seconds: float,
) -> None:
    filename = f"Yingtian_{day}_Y1Y2_F1_{group}.csv"
    (tmp_path / filename).write_text(
        "vehicle_id,vehicle_class,frame_index,ground_x,ground_y,pixel_x,pixel_y\n"
        "1,Car,0,100,10,1000,100\n"
        "1,Car,1,101,11,1010,110\n",
        encoding="utf-8",
    )
    session_id = uuid4()
    profile = select_profile("SWIFTraj-Yingtian", "swiftraj-yingtian-y1y2")
    request = FeatureTrajectoryRequest(session_id=session_id, coordinates="metres")
    mapping = column_mapping(profile, {}, {})
    features._validate_coordinates(mapping, profile, request.coordinates)
    preview = features._cached_preview(
        tmp_path, filename, str(session_id), "test", profile, tuple(sorted(mapping.items())),
        request.model_dump_json(), filename=filename,
    )
    assert preview["tracks"][0]["points"] == [
        {"x": 100, "y": 10, "t": 0, "segment": 0},
        {"x": 101, "y": 11, "t": frame_seconds, "segment": 0},
    ]


def test_continuous_timelines_projects_utm_and_counts_crossings(tmp_path: Path) -> None:
    profile = select_profile("TUMDOT-ING", "continuous-timelines-1")
    assert profile == "continuous_timelines"
    mapping = column_mapping(profile, {}, {})
    recording = tmp_path / "trajectory.csv"
    dt = CONTINUOUS_TIMELINES_FRAME_SECONDS
    with recording.open("w", encoding="utf-8") as csv:
        csv.write("timestep,track_id,category,x_local,y_local,abs_velocity,x_glob_UTM32N,y_glob_UTM32N,"
                  "vel_x_glob,vel_y_glob\n")
        for frame in range(1799):
            y = 5405000 + (frame - 20) / 10
            vx, vy = (3 + dt, -2 * dt) if frame == 0 else (3, 0)
            csv.write(f"{frame * dt},vehicle-a,car,0,0,3,679410,{y},{vx},{vy}\n")
            csv.write(f"{frame * dt + 1e-11},vehicle-b,car,0,0,3,679440,{y},,\n")
    session_id = uuid4()
    entry = {"path": recording.name, "id": str(session_id), "start": None, "filename": recording.name}
    features._validate_coordinates(mapping, profile, "metres")
    with pytest.raises(HTTPException, match="UTM32N"):
        features._validate_coordinates(mapping, profile, "geographic")
    preview = features._read_preview(
        entry, profile, mapping, FeatureTrajectoryRequest(session_id=session_id, coordinates="metres"), tmp_path,
    )
    assert preview["tracks"][0]["points"][0]["x"] == 679410
    line = FeatureLine(name="UTM crossing", a=(679400, 5405000), b=(679420, 5405000), coordinates="metres")
    request = FeatureFlowRequest(line=line, speed_unit="m/s", frame_seconds=dt, confirm_coverage=True)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        read, absolute = source_rows(db, entry, tmp_path, profile, mapping, request, lambda _: None)
        assert not absolute and read == 3598
        assert db.execute("SELECT count(*) FROM frames").fetchone() == (1799,)
        samples = db.execute("SELECT acceleration,lateral_magnitude FROM points WHERE track='vehicle-a' "
                             "ORDER BY t LIMIT 2").fetchall()
        assert samples == [(None, None), pytest.approx((-1, 2), rel=2e-5)]
        assert db.execute("SELECT count(acceleration) FROM points WHERE track='vehicle-b'").fetchone() == (0,)
        rows = list(aggregate(db, request, str(session_id), "line", absolute))
        assert rows[0]["traffic_flow"] == 1
        assert rows[0]["avg_speed"] == 3
        assert rows[0]["avg_acceleration"] < 0
        assert rows[0]["avg_lateral_acceleration_magnitude"] > 0


def test_metadata_restores_last_confirmed_line_and_configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "trajectory.csv"
    source.write_text("track_id;type;traveled_d;avg_speed;lat;lon;speed;lon_acc;lat_acc;time\n"
                      "1;Car;15;12;37;23;10;0;0;0\n", encoding="utf-8")
    dataset_id, file_id, session_id = uuid4(), uuid4(), uuid4()
    user = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(features.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(features, "_lines_folder", lambda *_: tmp_path / "lines")
    monkeypatch.setattr(features.eda, "_inputs", lambda *_, **__: (
        SimpleNamespace(source="pneuma", drone_id=None), [{"id": str(session_id), "path": source.name}], "source", {},
    ))
    monkeypatch.setattr(features.crud_eda_features, "published_sources", lambda *_: [])
    features.persist_line(None, user, dataset_id, file_id, SavedFeatureLine(**LINE.model_dump()))
    original = features.metadata(None, user, dataset_id, file_id, session_id)["active_line"]
    assert original["name"] == "road" and "feature_request" not in original
    os.utime(next((tmp_path / "lines").glob("*.json")), (1_000_000, 1_000_000))

    line = LINE.model_copy(update={"name": "new road"})
    config = FeatureFlowRequest(line=line, session_ids=[session_id], frame_seconds=0.04, confirm_coverage=True)
    features.persist_line(None, user, dataset_id, file_id, SavedFeatureLine(**line.model_dump(), feature_request=config))
    restored = features.metadata(None, user, dataset_id, file_id, session_id)["active_line"]
    assert restored["name"] == line.name
    assert FeatureFlowRequest.model_validate(restored["feature_request"]) == config

    def unavailable(*_: object) -> None:
        raise StorageUnavailableError("CSV unavailable")

    monkeypatch.setattr(features, "_records", unavailable)
    fallback = features.metadata(None, user, dataset_id, file_id, session_id)
    assert fallback["active_line"] == restored
    assert fallback["suggestions"]["x"] == "lon"


def test_flow_lags_use_contiguous_minutes_without_crossing_sessions() -> None:
    def rows(session: str, start: int, values: list[int | None]) -> list[dict]:
        return [{"session_id": session, "minute": minute, "timestamp": f"{minute * 60} s", "traffic_flow": flow}
                for minute, flow in enumerate(values, start)]

    source = rows("a", 0, list(range(10))) + rows("a", 10, [None, 20, 21, 22, 23, 24])
    source += rows("a", 17, [25, 26, 27, 28, 29]) + rows("b", 22, list(range(30, 40)))
    assert list(features._flow_lag_samples(iter(source))) == [
        {"session_id": "a", "timestamp": "240 s", "lags": [4, 3, 2, 1, 0], "targets": [5, 7, 9]},
        {"session_id": "b", "timestamp": "1560 s", "lags": [34, 33, 32, 31, 30], "targets": [35, 37, 39]},
    ]


def test_pneuma_split_assigns_whole_recordings_and_keeps_unmapped_dates_out() -> None:
    dates = ("20181024", "20181029", "20181030", "20181101", "20181102")
    sessions = [{"session_id": date, "filename": f"{date}_d1_0830_0900.csv"} for date in dates]
    split = features._dated_split(sessions, iter([{"session_id": dates[0]}, {"session_id": dates[2]}]))
    assert [(row["partition"], row["sample_count"]) for row in split["recordings"]] == [
        ("train", 1), ("train", 0), ("validation", 1), ("test", 0), ("unassigned", 0),
    ]


def test_lag_pearson_uses_train_only_and_reports_null_and_pair_counts() -> None:
    samples = [
        {"session_id": "train", "lags": [1, 7, None], "targets": [8, 4]},
        {"session_id": "train", "lags": [2, 7, 3], "targets": [6, 4]},
        {"session_id": "train", "lags": [3, 7, 2], "targets": [4, 4]},
        {"session_id": "validation", "lags": [100, 0, 2], "targets": [100, 9]},
        {"session_id": "test", "lags": [200, 3, 4], "targets": [200, 1]},
    ]
    result = analyze_train_lags(samples, {"train"}, 3, (1, 5))
    assert result["sample_count"] == 3
    assert result["matrix"][0][0] == {"pearson": pytest.approx(-1), "n": 3}
    assert result["matrix"][1][0] == {"pearson": None, "n": 3}
    assert result["matrix"][2][0] == {"pearson": pytest.approx(1), "n": 2}
    ranked = result["rankings"][0]["lags"]
    assert {row["lag"] for row in ranked} == {1, 3}
    assert [row["rank"] for row in ranked] == [1, 2]
    assert ranked[0]["absolute"] >= ranked[1]["absolute"]
    assert result["rankings"][1]["lags"] == []
    assert analyze_train_lags(samples, set(), 3, (1, 5))["sample_count"] == 0


def test_spearman_handles_average_ties_and_preserves_train_pair_counts() -> None:
    samples = [
        {"session_id": "train", "lags": [x, reverse, 5, missing], "targets": [y]}
        for x, reverse, missing, y in zip([1, 1, 3, 9], [8, 3, 3, 1], [None, 1, 2, 4], [1, 2, 2, 9], strict=True)
    ]
    samples += [{"session_id": group, "lags": [100, 100, 100, 100], "targets": [100]}
                for group in ("validation", "test")]
    pearson = analyze_train_lags(samples, {"train"}, 4, (3,))
    spearman = analyze_train_lags(samples, {"train"}, 4, (3,), "spearman")
    assert spearman["sample_count"] == pearson["sample_count"] == 4
    assert [row[0]["n"] for row in spearman["matrix"]] == [row[0]["n"] for row in pearson["matrix"]] == [4, 4, 4, 3]
    assert [row[0]["spearman"] for row in spearman["matrix"]] == [
        pytest.approx(5 / 6), pytest.approx(-1), None, pytest.approx(0.8660254),
    ]
    assert [row["lag"] for row in spearman["rankings"][0]["lags"]] == [2, 4, 1]


def test_mutual_information_detects_nonlinear_dependence_and_is_reproducible() -> None:
    for seed in (7, 19, 31):
        rng = np.random.default_rng(seed)
        x = rng.uniform(-1, 1, 480)
        noise = rng.normal(0, 0.02, len(x))
        independent = rng.normal(size=len(x))
        samples = [
            {"session_id": "train", "lags": [float(a), float(b), 1, 2],
             "targets": [float(a + e), float(a * a + e), 4]}
            for a, b, e in zip(x, independent, noise, strict=True)
        ]
        mi = analyze_train_lags(samples, {"train"}, 4, (1, 3, 5), "mi")
        assert mi == analyze_train_lags(samples, {"train"}, 4, (1, 3, 5), "mi")
        assert [item["n_neighbors"] for item in mi["sensitivity"]] == [3, 5, 7]
        for estimate in mi["sensitivity"]:
            assert estimate["matrix"][0][0]["mi"] > 1
            assert estimate["matrix"][0][1]["mi"] > 1
            assert estimate["matrix"][1][0]["mi"] < 0.2
            assert estimate["matrix"][1][1]["mi"] < 0.2
            assert [ranks["lags"][0]["lag"] for ranks in estimate["rankings"][:2]] == [1, 1]
            assert [row["lag"] for row in estimate["rankings"][2]["lags"]] == [1, 2, 3, 4]
            assert estimate["matrix"][2][0]["mi"] == estimate["matrix"][0][2]["mi"] == 0


def test_mutual_information_respects_train_missing_data_and_neighbor_limits() -> None:
    samples = [{"session_id": "train", "lags": [i, None if i < 3 else float("inf")], "targets": [i * i]}
               for i in range(5)]
    samples += [{"session_id": other, "lags": [100, 100], "targets": [100]} for other in ("validation", "test")]
    results = [analyze_train_lags(samples, {"train"}, 2, (1,), method) for method in ("pearson", "spearman", "mi")]
    assert [result["sample_count"] for result in results] == [5, 5, 5]
    assert [[row[0]["n"] for row in result["matrix"]] for result in results] == [[5, 0]] * 3
    mi = results[-1]
    assert mi["matrix"][0][0]["mi"] is not None
    assert mi["matrix"][1][0]["mi"] is None
    assert [item["matrix"][0][0]["mi"] for item in mi["sensitivity"][1:]] == [None, None]
    assert [row["lag"] for row in mi["rankings"][0]["lags"]] == [1]


def test_saved_split_correlations_use_only_train_and_cache_separately(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dates = ("20181024", "20181030", "20181101")
    sessions = [{"session_id": date, "filename": f"{date}_d1_0830_0900.csv"} for date in dates]
    job = SimpleNamespace(id="flow", result={"sessions": sessions})
    monkeypatch.setattr(features, "_dated_split_context", lambda *_: (job, "pNEUMA", tmp_path, "selected-split"))
    rows = [{"session_id": date, "minute": minute, "timestamp": str(minute), "traffic_flow": float(minute)}
            for date in dates for minute in range(10)]
    monkeypatch.setattr(features, "_rows", lambda *_: iter(rows))
    dataset_id, file_id = uuid4(), uuid4()
    split = features.dated_split(None, None, dataset_id, file_id, job.id)
    assert [recording["sample_count"] for recording in split["recordings"]] == [1, 1, 1]
    with pytest.raises(HTTPException) as missing:
        features.dated_split_rq1(None, None, dataset_id, file_id, job.id, 1)
    assert missing.value.status_code == 409
    assert missing.value.detail == {"code": "incomplete_analysis", "missing": ["pearson", "spearman", "mi", "redundancy"]}
    result = features.dated_split_correlation(None, None, dataset_id, file_id, job.id)
    spearman = features.dated_split_correlation(None, None, dataset_id, file_id, job.id, "spearman")
    mi = features.dated_split_correlation(None, None, dataset_id, file_id, job.id, "mi")
    redundancy = features.dated_split_redundancy(None, None, dataset_id, file_id, job.id)
    assert (result["sample_count"], result["session_count"]) == (1, 1)
    assert result["matrix"][0][0] == {"pearson": None, "n": 1}
    assert spearman["matrix"][0][0] == {"spearman": None, "n": 1}
    assert spearman["split_id"] == result["split_id"]
    assert mi["split_id"] == result["split_id"]
    assert mi["matrix"][0][0] == {"mi": None, "n": 1}
    assert redundancy["sample_count"] == mi["sample_count"] == 1
    assert redundancy["split_id"] == mi["split_id"]
    assert redundancy["matrix"][0][1]["n"] == 1
    rows.clear()
    summary = features.dated_split_rq1(None, None, dataset_id, file_id, job.id, 1)
    assert summary["sample_count"] == summary["sessions_with_samples"] == 1
    assert summary["leaders"][0]["agreement"] is None
    assert features.dated_split_rq1(None, None, dataset_id, file_id, job.id, 1) == summary
    assert features.dated_split_correlation(None, None, dataset_id, file_id, job.id) == result
    assert features.dated_split_correlation(None, None, dataset_id, file_id, job.id, "spearman") == spearman
    assert features.dated_split_correlation(None, None, dataset_id, file_id, job.id, "mi") == mi
    assert features.dated_split_redundancy(None, None, dataset_id, file_id, job.id) == redundancy


def test_minute_pagination_keeps_each_missing_minute_without_inventing_flow() -> None:
    rows = iter([
        {"minute": 2, "timestamp": "120 s", "traffic_flow": 3},
        {"minute": 3, "timestamp": "180 s", "gap_end": "720 s", "minute_count": 10,
         "absolute": False, "traffic_flow": None},
        {"minute": 13, "timestamp": "780 s", "traffic_flow": 0},
    ])
    page = list(features._minute_rows(rows, offset=9, limit=3))
    assert [(row["minute"], row["timestamp"], row["traffic_flow"]) for row in page] == [
        (11, "660 s", None), (12, "720 s", None), (13, "780 s", 0),
    ]


def test_trajectory_preview_samples_full_lifetime_without_connecting_gaps() -> None:
    track = features.PreviewTrack()
    for index in range(1000):
        track.add(index / 10 + (20 if index >= 500 else 0), index, 0)
    points = track.serialized()
    assert len(points) <= features.PREVIEW_POINTS
    assert (points[0]["x"], points[-1]["x"]) == (0, 999)
    assert {point["segment"] for point in points} == {0, 1}


def test_preview_cache_only_reuses_matching_source_revision(tmp_path: Path) -> None:
    source = tmp_path / "trajectory.csv"
    header = "track_id;type;traveled_d;avg_speed;lat;lon;speed;lon_acc;lat_acc;time\n"
    source.write_text(header + "1;Car;15;12;37;23;10;0;0;0\n", encoding="utf-8")
    session_id = uuid4()
    request = FeatureTrajectoryRequest(session_id=session_id, coordinates="geographic").model_dump_json()
    mapping = (("track", "track_id"), ("timestamp", "time"), ("x", "lon"), ("y", "lat"))
    first = features._cached_preview(tmp_path, source.name, str(session_id), "r1", "pneuma", mapping, request)
    source.write_text(header + "1;Car;15;12;37;24;10;0;0;0\n", encoding="utf-8")
    assert features._cached_preview(tmp_path, source.name, str(session_id), "r1", "pneuma", mapping, request) == first
    fresh = features._cached_preview(tmp_path, source.name, str(session_id), "r2", "pneuma", mapping, request)
    assert first["tracks"][0]["points"][0]["x"] == 23
    assert fresh["tracks"][0]["points"][0]["x"] == 24


def test_crossing_speed_uses_interpolated_speed_at_line_not_vehicle_mean() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL)")
        db.executemany("INSERT INTO points VALUES ('track',?,?,?,?)", [
            (0, 5, -1, 8), (1, 5, 1, 12), (2, 5, 2, 20),
        ])
        result = crossings(db, LINE)[0]
    assert result["positive"] == result["crossing_speed_samples"] == 1
    assert result["crossing_speed_sum"] == 10


def test_crossings_ignore_jitter_and_count_independent_return_after_stop() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL)")
        points = [
            (58, 5, -2), (59, 5, -0.2), (60, 5, 0), (61, 5, 0),
            (62, 5, 0.2), (63, 5, 2), (64, 5, 0.1), (65, 5, -0.1), (66, 5, 1),
            (67, 5, -2),
        ]
        db.executemany("INSERT INTO points VALUES ('track',?,?,?,20)", points)
        db.executemany("INSERT INTO points VALUES ('outside',?,?,?,20)", [(0, 15, -2), (1, 15, 2)])
        events = crossings(db, LINE)
    assert 0 not in events
    assert (events[1]["positive"], events[1]["negative"]) == (1, 1)


def test_zero_is_only_emitted_with_complete_observation() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        db.executemany("INSERT INTO points VALUES ('near',?,0,-2,NULL,NULL,NULL)", ((i,) for i in range(60)))
        db.executemany("INSERT INTO points VALUES ('far',?,10,2,NULL,NULL,NULL)", ((i,) for i in range(60)))
        db.execute("INSERT INTO points VALUES ('near',120,0,-2,NULL,NULL,NULL)")
        request = FeatureFlowRequest(line=LINE, confirm_coverage=True, frame_seconds=1)
        rows = list(aggregate(db, request, "session", "line", False))
    assert [row["minute"] for row in rows] == [0, 2]
    assert rows[0]["traffic_flow"] == 0
    assert rows[0]["vehicle_count"] == 2
    assert rows[1]["traffic_flow"] is None


def test_auto_cadence_publishes_positive_flow_but_not_unverified_zero() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        db.executemany("INSERT INTO points VALUES ('near',?,0,-2,NULL,NULL,NULL)", ((i,) for i in range(120)))
        db.executemany("INSERT INTO points VALUES ('far',?,10,2,NULL,NULL,NULL)", ((i,) for i in range(120)))
        db.executemany("INSERT INTO points VALUES ('crosses',?,5,?,NULL,NULL,NULL)", [(15, -1), (16, 1)])
        first, second = aggregate(db, FeatureFlowRequest(line=LINE), "session", "line", False)
    assert first["frame_seconds"] == 1
    assert first["traffic_flow"] == 1
    assert second["traffic_flow"] is None


def test_existing_flow_rejects_duplicates_and_subminute_rows() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE supplied(t REAL,q REAL)")
        db.executemany("INSERT INTO supplied VALUES (?,?)", [(0, 2), (60, 0), (61, 5), (125, 5), (180, None)])
        rows = list(aggregate(db, FeatureFlowRequest(columns=FeatureColumns(flow="count")), "id", "loc", False))
    assert [row["traffic_flow"] for row in rows] == [2, None, None, None]


def test_signed_acceleration_and_metres_per_second() -> None:
    names = ["track", "x", "y", "speed", "speed_y", "acceleration", "acceleration_y"]
    request = FeatureFlowRequest(line=LINE, speed_unit="km/h", acceleration_unit="m/s²")
    indexes = {name: index for index, name in enumerate(names)}
    assert trajectory_point(["1", "0", "0", "36", "0", "-2", "1"], indexes, request) == ("1", 0, 0, 10, -2, 1)
    assert trajectory_point(["1", "0", "0", "0", "0", "-2", "1"], indexes, request)[-1] is None
    lateral_indexes = {"track": 0, "x": 1, "y": 2, "acceleration": 3, "lateral_acceleration": 4}
    assert trajectory_point(["1", "0", "0", "-2", "-4"], lateral_indexes, request)[-2:] == (-2, 4)
    assert trajectory_point(["1", "0", "0", "-2", ""], lateral_indexes, request)[-2:] == (-2, None)


def test_moments_use_vehicle_means() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        db.executemany("INSERT INTO points VALUES (?,?,?,?,?,?,?)", [
            ("A", 0, 0, -1, 0, -2, 2), ("A", 1, 5, 0, 4, -2, 4), ("B", 1, 10, 1, 8, 0, 5),
        ])
        request = FeatureFlowRequest(line=LINE, confirm_coverage=True, frame_seconds=1)
        row, = aggregate(db, request, "session", "location", False)
    assert row["avg_speed"] == 5
    assert row["speed_std"] == 3
    assert row["avg_acceleration"] == -1
    assert row["avg_lateral_acceleration_magnitude"] == 4
    assert row["traffic_density"] is None


def test_density_counts_empty_observed_frames() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        db.executemany("INSERT INTO points VALUES ('outside',?,10,2,NULL,NULL,NULL)", ((i,) for i in range(60)))
        db.execute("INSERT INTO points VALUES ('inside',0,0,-2,NULL,NULL,NULL)")
        request = FeatureFlowRequest(line=LINE, confirm_coverage=True, frame_seconds=1,
                                     road_region=(0, -2, 5, 1), road_length_m=100)
        row, = aggregate(db, request, "session", "location", False)
    assert row["vehicle_count"] == 1
    assert row["traffic_density"] == pytest.approx(1 / 60 / 0.1)


@pytest.mark.parametrize("following_start", [2, 4])
def test_file_boundary_requires_continuous_frames(tmp_path: Path, monkeypatch, following_start: int) -> None:
    monkeypatch.setattr(features.eda, "DATASET_UPLOAD_DIR", tmp_path)
    files = []
    for index, points in enumerate(([(0, -2), (1, -1)], [(following_start, 1), (following_start + 1, 2)])):
        path = tmp_path / f"part{index}.csv"
        path.write_text("track_id,timestamp,translation_x,translation_y\n"
                        + "".join(f"1,{stamp},5,{y}\n" for stamp, y in points), encoding="utf-8")
        files.append({"filename": path.name, "path": path.name, "start": None})
    request = FeatureFlowRequest(line=LINE, frame_seconds=1, confirm_coverage=True, join_continuous_parts=True)
    mapping = {"track": "track_id", "timestamp": "timestamp", "x": "translation_x", "y": "translation_y"}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE points(track TEXT,t REAL,x REAL,y REAL,speed REAL,acceleration REAL,lateral_magnitude REAL)")
        if following_start == 4:
            with pytest.raises(ValueError, match="time gap"):
                features._load_continuous_parts(db, files, "tumdot", mapping, request, lambda _: None)
        else:
            features._load_continuous_parts(db, files[::-1], "tumdot", mapping, request, lambda _: None)
            assert crossings(db, LINE)[0]["positive"] == 1


def test_flow_worker_persists_a_reproducible_snapshot(tmp_path: Path, monkeypatch) -> None:
    raw = tmp_path / "flow.csv"
    raw.write_text("time,q\n" + "".join(f"{t * 60},{t}\n" for t in range(15)), encoding="utf-8")
    monkeypatch.setattr(features.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(features.eda, "_source_revision", lambda _: "snapshot")
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    session = uuid4()
    flow = EdaJob(id="a" * 64, dataset_id=uuid4(), file_id=uuid4(), version="v", source_identity="i",
                  scope="dataset", session_ids=[session], status="QUEUED", total_sessions=1)
    request = FeatureFlowRequest(columns=FeatureColumns(flow="q", timestamp="time"))
    entry = {"id": str(session), "path": raw.name, "filename": raw.name, "revision": "snapshot", "start": None}
    features._run(jobs, flow, features._calculate_flow, [entry], request, "generic", {"timestamp": "time", "flow": "q"})
    assert flow.status == "COMPLETED"
    assert raw.read_text(encoding="utf-8").startswith("time,q\n0,0")
