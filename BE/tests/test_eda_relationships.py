import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.eda import EdaJob, EdaRelationshipRequest
from app.services import eda_relationship_service as relationships
from app.services import pneuma_relationship_auto
from app.services.eda_profile_service import PNEUMA
from app.services.eda_relationship_statistics import POINT_LIMIT, analyze_pair, ingest


def test_automatic_analysis_reads_each_session_once_and_keeps_levels_separate(tmp_path: Path) -> None:
    wide = tmp_path / "wide.csv"
    wide.write_text(";".join(PNEUMA) + "\n"
                    "1;Car;40;20;37;23;10;-1;0;0;37;23;20;-2;0;180\n"
                    "2;Bus;20;10;37;200;30;;0;1\n", encoding="utf-8")
    flat = tmp_path / "flat.csv"
    flat.write_text("track_id,type,traveled_d,avg_speed,lat,lon,speed,lon_acc,time\n"
                    "1,Car,60,30,37,23,40,-4,0\n"
                    "1,Car,60,30,37,23,50,-5,0.04\n", encoding="utf-8")
    entries = [{"path": path.name, "filename": path.name, "id": str(i)} for i, path in enumerate((wide, flat))]
    finished = []
    with closing(sqlite3.connect(":memory:")) as db:
        result = pneuma_relationship_auto.calculate(
            db, entries, tmp_path, lambda _: None,
            lambda entry, count: finished.append((entry["id"], count)), lambda *_: None,
        )
    assert finished == [("0", 3), ("1", 2)]
    assert (result["observations"], result["vehicles"]) == (5, 3)
    assert len(result["analyses"]) == 10
    analyses = {(row["x"], row["y"]): row for row in result["analyses"]}
    assert analyses[("speed", "lon_acc")]["pair"]["spearman"] == pytest.approx(-1)
    assert analyses[("speed", "lon_acc")]["pair"]["excluded"] == 1
    assert analyses[("speed", "lat_acc")]["reason"] == "constant"
    assert analyses[("lon", "lat")]["valid"] == 4
    assert analyses[("type", "avg_speed")]["groups"][1]["mean"] == 25
    assert analyses[("type", "speed")]["groups"][1]["count"] == 4
    time = analyses[("time", "speed")]["recordings"]
    assert [[bin["second"] for bin in item["bins"]] for item in time] == [[0, 180], [0]]
    assert [len(matrix["pairs"]) for matrix in result["matrices"]] == [3, 6]


def test_automatic_analysis_marks_missing_columns_without_synthetic_results(tmp_path: Path) -> None:
    (tmp_path / "partial.csv").write_text("track_id,type,speed\n1,Car,20\n2,Car,30\n", encoding="utf-8")
    with closing(sqlite3.connect(":memory:")) as db:
        result = pneuma_relationship_auto.calculate(db, [{"path": "partial.csv", "id": "p", "filename": "partial.csv"}],
                                                   tmp_path, lambda _: None, lambda *_: None, lambda *_: None)
    assert [item["y"] for item in result["analyses"] if item["reason"] is None] == ["speed"]
    spatial = next(item for item in result["analyses"] if item["group"] == "space")
    assert spatial["missing"] == ["lon", "lat"] and spatial["points"] == []


def test_automatic_analysis_is_not_available_for_other_profiles(monkeypatch) -> None:
    monkeypatch.setattr(relationships.eda, "_inputs", lambda *args: (
        SimpleNamespace(source="TUMDOT-ING", drone_id=None), [{"id": str(uuid4())}], "identity", {},
    ))
    with pytest.raises(HTTPException, match="only available for pNEUMA"):
        relationships.start(None, None, uuid4(), uuid4(), EdaRelationshipRequest(mode="auto"))


def test_pneuma_correlations_respect_native_vehicle_and_observation_levels(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(relationships.eda, "DATASET_UPLOAD_DIR", tmp_path)
    recordings = [
        ("1;Car;50;30;37;23;10;-2;1;0;37;23;20;;2;0.04\n"
        "01;Car;50;30;37;23;30;-3;3;0.08\n"
        "2;Bus;100;40;37;23;40;-4;4;0\n"
        "2;Bus;150;40;37;23;50;-5;5;0.04\n"),
        ("1;Car;200;60;37;23;60;-6;6;0\n"
        "3;Car;100;40;37;23;70;-7;7;0\n"),
    ]
    entries = []
    for i, records in enumerate(recordings):
        name = f"session-{i}.csv"
        (tmp_path / name).write_text(";".join(PNEUMA) + "\n" + records, encoding="utf-8")
        entries.append({"path": name})
    metadata = relationships._columns(entries[0], "pneuma", {})
    assert {column["name"]: column["observation_unit"] for column in metadata} == {
        "avg_speed": "vehicle", "traveled_d": "vehicle", "speed": "observation",
        "lon_acc": "observation", "lat_acc": "observation",
    }
    for names, expected in [
        (("traveled_d", "avg_speed"), (4, 3, 1.0)),
        (("speed", "lon_acc"), (7, 6, -1.0)),
    ]:
        relationships._validate_pneuma_selection(list(names))
        columns = [next(column for column in metadata if column["name"] == name) for name in names]
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE observations(c0 REAL, c1 REAL)")
            count = sum(ingest(db, entry, tmp_path, "pneuma", {}, columns) for entry in entries)
            result = analyze_pair(db, 0, 1, count, scatter=True)
            reverse = analyze_pair(db, 1, 0, count)
            diagonal = analyze_pair(db, 0, 0, count)
        assert (count, result["valid"], result["spearman"]) == pytest.approx(expected)
        assert result["excluded"] == 1
        assert reverse["pearson"] == pytest.approx(result["pearson"])
        assert reverse["spearman"] == pytest.approx(result["spearman"])
        assert diagonal["pearson"] == diagonal["spearman"] == 1
        if names[0] == "traveled_d":
            assert result["pearson"] == pytest.approx(1)
        else:
            assert min(point["y"] for point in result["points"]) == -7
    for names in [["avg_speed", "speed"], ["speed", "speed"], ["speed", "type"], ["lat", "lon"]]:
        with pytest.raises(HTTPException) as error:
            relationships._validate_pneuma_selection(names)
        assert error.value.status_code == 422


def test_pairwise_ranks_use_average_ties_and_exclude_invalid_rows(tmp_path: Path) -> None:
    (tmp_path / "records.csv").write_text(
        "speed,distance\n1,4\n2,1\n2,2\n3,3\n,99\ninf,99\n8,NaN\n9,bad\n", encoding="utf-8",
    )
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE observations(c0 REAL,c1 REAL)")
        total = ingest(db, {"path": "records.csv"}, tmp_path, "generic", {},
                       [{"name": "speed"}, {"name": "distance"}])
        result = analyze_pair(db, 0, 1, total, scatter=True)
    assert (result["valid"], result["excluded"]) == (4, 4)
    assert result["pearson"] == pytest.approx(-1 / 10**0.5)
    assert result["spearman"] == pytest.approx(-1.5 / (4.5 * 5)**0.5)
    assert set(result["terms"]) == {"pearson", "spearman"}
    for method, (numerator, denominator) in result["terms"].items():
        assert numerator / denominator == pytest.approx(result[method])
    assert len(result["points"]) == 4
    assert len(result["trend"]) == 2


def test_scatter_sampling_does_not_change_correlations() -> None:
    total = 3000
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE observations(c0 REAL,c1 REAL,c2 REAL,c3 REAL)")
        db.executemany("INSERT INTO observations VALUES (?,?,1,NULL)",
                       ((value, -value) for value in range(total)))
        result = analyze_pair(db, 0, 1, total, scatter=True)
        assert result == analyze_pair(db, 0, 1, total, scatter=True)
        assert len(result["points"]) == POINT_LIMIT
        assert result["pearson"] == pytest.approx(-1)
        assert result["spearman"] == pytest.approx(-1)
        constant = analyze_pair(db, 0, 2, total)
        empty = analyze_pair(db, 0, 3, total)
        assert constant["reason"] == "constant"
        assert empty["reason"] == "insufficient"
        assert constant["pearson"] is empty["spearman"] is None


@pytest.mark.parametrize("name", ["VehicleID", "track_id", "timestamp_ms", "type_code", "interpolated"])
def test_metadata_free_codes_do_not_become_measurements(name: str) -> None:
    assert not relationships._eligible({"name": name, "kind": "numeric"})
    assert relationships._eligible({"name": "velocity_x", "kind": "numeric"})


def test_metadata_probe_only_samples_unknown_schema(monkeypatch) -> None:
    @contextmanager
    def records(*_: object):
        def rows():
            for value in range(128):
                yield [str(value), "3.5"]
            pytest.fail("Metadata must not scan the whole recording")

        yield ["vehicle_code", "length"], rows(), False

    monkeypatch.setattr(relationships, "_records", records)
    assert [column["name"] for column in relationships._columns({"path": "unused"}, "generic", {})] == ["length"]


def test_pneuma_batch_metadata_does_not_depend_on_first_header(monkeypatch: pytest.MonkeyPatch) -> None:
    entries = [{"id": "first"}, {"id": "second"}, {"id": "not needed"}]
    def columns(entry: dict, *_: object) -> list[dict]:
        if entry["id"] == "not needed":
            pytest.fail("Stop probing once both levels have all variables")
        names = ["speed"] if entry["id"] == "first" else ["avg_speed", "traveled_d", "lon_acc", "lat_acc"]
        return [{"name": name} for name in names]

    monkeypatch.setattr(relationships, "_columns", columns)
    found = relationships._scope_columns(entries, "pneuma", {})
    assert [column["name"] for column in found] == ["avg_speed", "speed", "lon_acc", "lat_acc", "traveled_d"]


def test_matrix_job_persists_pairwise_results_from_selected_recordings(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(relationships.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(relationships.eda, "_source_revision", lambda _: "test-version")
    entries = []
    for index, rows in enumerate(("1,4,2\n2,,2\n", "3,2,2\n4,1,2\n")):
        path = tmp_path / f"recording_{index}.csv"
        path.write_text("speed,gap,width\n" + rows, encoding="utf-8")
        entries.append({"id": str(uuid4()), "path": path.name, "revision": "test-version"})
    job = EdaJob(id="a" * 64, dataset_id=uuid4(), file_id=uuid4(), version="v",
                 source_identity="scope", scope="dataset", status="QUEUED",
                 session_ids=[entry["id"] for entry in entries], total_sessions=2)
    relationships._run(job, tmp_path, {"entries": entries, "profile": "generic", "aliases": {}},
                       [{"name": name} for name in ("speed", "gap", "width")], "matrix")
    saved = relationships.eda._load(job.id, folder=tmp_path)
    assert saved.status == "COMPLETED"
    assert (saved.processed_rows, saved.completed_sessions) == (4, 2)
    pairs = {(pair["x"], pair["y"]): pair for pair in saved.result["pairs"]}
    assert len(pairs) == 6
    assert pairs["speed", "gap"]["valid"] == 3
    assert pairs["speed", "gap"]["spearman"] == pytest.approx(-1)
    assert pairs["width", "width"]["pearson"] is None
    assert all(not pair["points"] for pair in pairs.values())
    # A matrix with reordered variables uses the same scoped pair cache.
    def unexpected_read(*_: object) -> None:
        pytest.fail("Cached matrix should not read any recording")

    monkeypatch.setattr(relationships, "_read_recordings", unexpected_read)
    reordered = job.model_copy(update={"id": "b" * 64, "status": "QUEUED", "result": None,
                                       "processed_rows": 0, "completed_sessions": 0})
    relationships._run(reordered, tmp_path, {"entries": entries, "profile": "generic", "aliases": {}},
                       [{"name": name} for name in ("gap", "speed")], "matrix")
    assert reordered.status == "COMPLETED"
    assert reordered.processed_rows == 4
    assert reordered.result["pairs"][1]["spearman"] == pytest.approx(-1)
    assert reordered.result["pairs"][1]["x_domain"] == [1, 4]
