import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

import pytest

from app.schemas.eda import EdaJob
from app.services import eda_relationship_service as relationships
from app.services.eda_relationship_statistics import POINT_LIMIT, analyze_pair, ingest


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
