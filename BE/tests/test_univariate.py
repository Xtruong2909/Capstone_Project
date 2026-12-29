import sqlite3
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.univariate import UnivariateJob, UnivariateRequest
from app.services import univariate_service as service
from app.services.eda_profile_service import PNEUMA
from app.services.univariate_statistics import histogram, numeric_stats, summarize_time


def test_exact_statistics_and_common_histogram() -> None:
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE distribution(series INTEGER, value REAL, track TEXT)")
        db.executemany("INSERT INTO distribution VALUES (?, ?, NULL)",
                       [(0, x) for x in [1, 2, 3, 4]] + [(1, x) for x in [4, 7, 7]])
        a, b = [numeric_stats(db, item) for item in (0, 1)]
        assert (a["mean"], a["median"], a["q1"], a["q3"], a["iqr"]) == (2.5, 2.5, 1.75, 3.25, 1.5)
        assert a["std"] == pytest.approx(1.25**.5)
        assert a["skewness"] == pytest.approx(0)
        assert b["skewness"] < 0
        common = histogram(db, [a, b, {"count": 0}])
        assert sum(common["counts"][0]) == 4
        assert sum(common["counts"][1]) == 3
        assert sum(common["counts"][2]) == 0
        assert common["bins"][-1]["to"] == 7


def test_time_windows_and_geometry_do_not_fill_unobserved_intervals() -> None:
    rows = [(10, 0, "1", 1, -1, 0), (20, 0, "1", 2, 1, 0),
            (30, 0, "2", 3, 0, 0), (40, 2, "1", 62, -1, 0)]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE records(value, bucket, track, stamp, x, y)")
        db.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?)", rows)
        mean = summarize_time(db, "numeric", "mean", 30)
        assert [(p["x"], p["y"]) for p in mean["points"]] == [(0, 20), (60, 40)]
        assert mean["points"][0]["block"] != mean["points"][1]["block"]
        db.execute("DROP TABLE bins")
        flow = summarize_time(db, "numeric", "flow", 30, line=(0, -1, 0, 1))
        assert [(p["x"], p["y"]) for p in flow["points"]] == [(0, 120), (60, 0)]
        db.execute("DROP TABLE bins")
        density = summarize_time(db, "numeric", "density", 30, region=(-2, -1, 2, 1), segment_km=.5)
        assert [point["y"] for point in density["points"]] == [2, 2]


def configuration(column: str = "speed", **kwargs) -> UnivariateRequest:
    return UnivariateRequest(scopes=[{"dataset_id": uuid4(), "file_id": uuid4(),
                                      "profile_id": "a" * 64, "column": column}], **kwargs)


def test_whole_scope_is_pooled_and_categories_do_not_sum_track_ids(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(service.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(service.eda, "_source_revision", lambda _: "rev")
    entries = []
    header = "timestamp,category,track_id,velocity_x,velocity_y\n"
    for i, csv in enumerate(("0,1,1,10,1\n", "0,1,1,0,1\n1,1,2,0,1\n2,2,3,0,1\n")):
        path = tmp_path / f"part_{i}.csv"
        path.write_text(header + csv, encoding="utf-8")
        entries.append({"filename": path.name, "path": path.name, "id": str(i), "revision": "rev"})
    target = tmp_path / "job.json"
    item = {"entries": entries, "profile": "tumdot", "aliases": {}, "dataset": "Dataset"}
    for name, kind in (("velocity_x", "numeric"), ("category", "category")):
        item["column"] = {"name": name, "kind": kind, "unit": "m/s", "type": "float"}
        job = UnivariateJob(id="test", status="RUNNING", total_files=2)
        result = service._calculate(target, job, configuration(name), [item])
        row = result["series"][0]
        assert row["count"] == 4
        if kind == "numeric":
            assert (row["mean"], row["median"]) == (2.5, 0)
            assert "time_series" not in result
        else:
            assert row["groups"][0] == {"value": "1", "count": 3, "percent": 75, "tracks": None}
            assert "mean" not in row


@dataclass
class Owner:
    id: object


def test_cache_only_and_source_revision_isolation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(service.eda, "DATASET_UPLOAD_DIR", tmp_path)
    owner = Owner(uuid4())
    config = configuration(cached_only=True)
    prepared = [{"scope": config.scopes[0], "identity": "a", "signature": ("numeric",),
                 "entries": [{"id": "file1", "revision": "first"}]}]
    monkeypatch.setattr(service, "_prepare", lambda *_: prepared)
    with pytest.raises(HTTPException) as empty:
        service.start(None, owner, config)
    assert empty.value.status_code == 404
    job_id = service._identity(prepared, config)
    assert service._identity(prepared, UnivariateRequest.model_validate_json(config.model_dump_json())) == job_id
    path = service._path(owner.id, job_id)
    path.parent.mkdir(parents=True)
    service._save(path, UnivariateJob(
        id=job_id, status="COMPLETED", total_files=1, result={"time_series": [{"legacy": True}]},
    ), config)
    restored = service.start(None, owner, config)
    assert restored.id == job_id
    assert restored.result == {}
    for changed_owner, revision in ((Owner(uuid4()), "first"), (owner, "changed")):
        prepared[0]["entries"][0]["revision"] = revision
        with pytest.raises(HTTPException) as miss:
            service.start(None, changed_owner, config)
        assert miss.value.status_code == 404


def test_class_codes_and_ids_are_not_quantitative() -> None:
    columns = [
        {"name": "category", "group": "Vehicle Category", "type": "integer"},
        {"name": "track_id", "group": "Identifier", "type": "integer"},
        {"name": "time", "group": "Time", "type": "float"},
        {"name": "flag", "group": "Data Quality", "type": "integer"},
    ]
    assert [c["kind"] for c in service.columns_for(columns, "generic")] == [
        "category", "identifier", "time", "quality",
    ]


def test_pneuma_step_two_switches_between_vehicle_and_observation_statistics(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(service.eda, "DATASET_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(service.eda, "_source_revision", lambda _: "rev")
    columns = [{"name": name, "group": spec.group, "type": spec.type} for name, spec in PNEUMA.items()]
    options = service.univariate_columns(columns, "pneuma")
    assert [column["name"] for column in options] == ["avg_speed", "speed", "lon_acc", "lat_acc", "traveled_d", "type"]
    assert len(service.columns_for(columns, "pneuma")) == 10  # Other EDA steps still see the native schema.

    files = [
        "1;Car;60;30;37;23;20;-2;-1;0;37;23;40;2;1;0.04\n"
        "2;;10;;37;23;;NaN;;0\n",
        "1;Bus;120;60;37;23;60;-3;0;0\n"
        "1;Bus;120;60;37;23;60;-4;0;0.04\n",
    ]
    entries = []
    for index, records in enumerate(files):
        name = f"session-{index}.csv"
        (tmp_path / name).write_text(";".join(PNEUMA) + "\n" + records, encoding="utf-8")
        entries.append({"filename": name, "path": name, "id": str(index), "revision": "rev"})
    item = {"entries": entries, "profile": "pneuma", "aliases": {}, "dataset": "Batch"}
    expected = {"avg_speed": (2, 45), "speed": (4, 45), "lon_acc": (4, -1.75),
                "lat_acc": (4, 0), "traveled_d": (3, 190 / 3)}
    for column in options:
        name = column["name"]
        job = UnivariateJob(id="test", status="RUNNING", total_files=2)
        result = service._calculate(tmp_path / "job.json", job, configuration(name), [{**item, "column": column}])
        row = result["series"][0]
        if name == "type":
            assert (row["count"], row["category_count"]) == (3, 2)
            assert [(g["value"], g["count"], g["percent"]) for g in row["groups"]] == [
                ("Bus", 1, 50), ("Car", 1, 50),
            ]
            assert "mean" not in row and result["histogram"] is None
        else:
            assert (row["count"], row["mean"]) == pytest.approx(expected[name])
            assert sum(result["histogram"]["counts"][0]) == row["count"]


@pytest.mark.parametrize("mode", ["mean", "vehicles", "flow", "density"])
def test_step_two_rejects_time_aggregation(mode: str) -> None:
    with pytest.raises(HTTPException) as failure:
        service._prepare(None, None, configuration(mode=mode))
    assert failure.value.status_code == 422
