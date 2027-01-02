import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.eda import EdaJob
from app.schemas.eda_features import FeatureFlowRequest, FeatureLine, TemporalAggregationRequest
from app.services import traffic_temporal_aggregation as service
from app.services.traffic_temporal_windows import observed_bins, windows


def test_bins_distinguish_observed_zero_from_missing_frames() -> None:
    config = FeatureFlowRequest(
        line=FeatureLine(name="test", a=(0, 0), b=(10, 0), coordinates="metres"),
        frame_seconds=0.04, confirm_coverage=True,
    )
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("CREATE TABLE points(t REAL,x REAL,y REAL); CREATE TABLE frames(t REAL);")
        db.executemany("INSERT INTO points VALUES (?,?,?)", [(0, -1, -1), (0, 11, 1)])
        db.executemany("INSERT INTO frames VALUES (?)", [(i / 25,) for i in range(2250) if i != 800])
        bins = list(observed_bins(db, config))
    assert bins == [0, 60]
    assert [row["volume"] for row in windows(bins, [], 30)] == [0, 0]
    assert list(windows(bins, [], 60)) == []


def test_aggregation_uses_crossing_time_sessions_and_half_open_boundaries(tmp_path: Path) -> None:
    first, second = str(uuid4()), str(uuid4())
    job = EdaJob(id="a" * 64, dataset_id=uuid4(), file_id=uuid4(), version="v", source_identity="fixture", scope="sessions",
                 session_ids=[first, second], total_sessions=2, status="COMPLETED", result={
                     "config": {"direction": "both", "confirm_coverage": True}, "crossing_archive": True,
                     "sessions": [{"session_id": sid, "filename": sid} for sid in (first, second)],
                 })
    with closing(sqlite3.connect(tmp_path / f"{job.id}.sqlite")) as db:
        db.executescript("""
            CREATE TABLE observed_bins(session TEXT,start INTEGER,absolute INTEGER);
            CREATE TABLE crossing_events(session TEXT,crossing REAL,confirmed REAL,direction TEXT,
                 PRIMARY KEY(session,crossing,confirmed,direction));
        """)
        db.executemany("INSERT INTO observed_bins VALUES (?,?,0)", [
            (first, start) for start in (0, 30, 60, 90, 120)
        ] + [(second, 150)])
        db.executemany("INSERT OR IGNORE INTO crossing_events VALUES (?,?,?, 'positive')", [
            (first, 0, 0), (first, 29.9, 30.1), (first, 29.9, 30.1), (first, 30, 31), (first, 120, 121),
        ])
        db.commit()
    draft = TemporalAggregationRequest(resolutions={30, 60, 120})
    assert service.aggregate(job, tmp_path, draft, "validate")["stride"] == 30
    with pytest.raises(HTTPException) as denied:
        service.aggregate(job, tmp_path, draft, "run")
    assert denied.value.status_code == 422
    config = draft.model_copy(update={"confirmed": True})
    result = service.aggregate(job, tmp_path, config, "run")
    first_results, second_results = [item["windows"] for item in result["sessions"]]
    assert first_results["30"][0] == {"start": 0, "end": 30, "volume": 2, "flow": 4.0}
    assert [row["volume"] for row in first_results["120"]] == [3, 2]
    assert second_results["60"] == [] and second_results["30"][0]["flow"] == 0
    overview = service.overview(job, tmp_path)
    assert overview["saved"] is None
    assert overview["prepared"] == result
    assert (tmp_path / f"{job.id}.temporal-prepared.json").is_file()
    assert service.aggregate(job, tmp_path, config, "save") == result
    assert service.overview(job, tmp_path)["saved"] == result
