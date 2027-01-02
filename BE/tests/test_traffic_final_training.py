import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from types import SimpleNamespace

import joblib
import pytest

from app.services import eda_features_service as flows
from app.services import traffic_final_baselines, traffic_final_training


def _context(tmp_path, model):
    config = {"input_steps": 1}
    metadata = [{"date": "2018-10-24", "session_id": "train", "origin": 30 + index * 30} for index in range(8)]
    train = {"x": [[index] for index in range(8)], "y": list(range(8)), "metadata": metadata, "count": 8}
    entries = [{"resolution": 30, "horizon": 60, "stages": [
        {"name": "Final", "parts": {"train": train, "test": {"x": "must not be used"}}},
    ]}]
    ctx = {"data": {"features": ["Lag 1"], "config": config, "method": "none", "after": entries},
           "split": {"results": entries}, "dates": ["2018-10-24"], "refs": {"split_id": "x"},
           "root": tmp_path / "results", "dataset_root": tmp_path}
    group = {"id": f"{model}-30-60", "model": model, "resolution": 30, "horizon": 60,
             "best": {"id": "C1", "parameters": {"n_estimators": 2, "n_jobs": 1, "random_state": 42}}}
    job = SimpleNamespace(result={"sessions": [{"session_id": "train", "filename": "20181024_d1_0830_0900.csv"}]})
    return ctx, group, job


@pytest.mark.parametrize("model", ["rf", "xgb", "lgbm"])
def test_fits_and_persists_only_final_train(tmp_path, model):
    ctx, group, job = _context(tmp_path, model)
    result = traffic_final_training._fit(ctx, group, job)
    saved = tmp_path / result["path"]
    assert result["samples"] == 8
    assert result["random_state"] == 42
    assert result["status"] == "complete"
    assert len(joblib.load(saved).predict([[1]])) == 1


def test_rejects_non_final_train_date(tmp_path):
    ctx, group, job = _context(tmp_path, "rf")
    ctx["dates"] = ["2018-10-29"]
    with pytest.raises(ValueError, match="ngoài ngày Final Train"):
        traffic_final_training.training_data(ctx, group, job)


def test_historical_average_uses_all_observed_windows_and_only_train_days(tmp_path):
    job = SimpleNamespace(id="count", result={"crossing_archive": True, "sessions": [
        {"session_id": "train", "filename": "20181024_d1_0830_0900.csv"},
        {"session_id": "test", "filename": "20181101_d1_0830_0900.csv"},
    ]})
    archive = flows._archive_path(tmp_path, job.id)
    train = int(datetime(2018, 10, 24, 5, 30, tzinfo=UTC).timestamp())
    test = int(datetime(2018, 11, 1, 6, 30, tzinfo=UTC).timestamp())
    with closing(sqlite3.connect(archive)) as db, db:
        db.executescript("""
            CREATE TABLE observed_bins(session,start,absolute);
            CREATE TABLE crossing_events(session,crossing,confirmed,direction);
        """)
        db.executemany("INSERT INTO observed_bins VALUES(?,?,1)", [
            (sid, start + delta) for sid, start in (("train", train), ("test", test)) for delta in (0, 30, 60, 120)
        ])
        db.executemany("INSERT INTO crossing_events VALUES(?,?,?,'forward')", [
            ("train", train + 1, train + 2), ("test", test + 1, test + 2), ("test", test + 2, test + 3),
        ])
    config = {"window": 60, "stride": 30, "horizons": [60, 180], "direction": "forward", "line": {"a": [1, 2], "b": [3, 4]}}
    result = traffic_final_baselines.historical_average(job, tmp_path, config, ["2018-10-24"], {})
    assert [row["mean"] for row in result["rows"]] == [1, 0]
    assert result["fallback"]["mean"] == 0.5
    assert result["fallback"]["count"] == 2
    assert traffic_final_baselines.persistence(job, tmp_path, {"window_seconds": 60, "source": "counting_archive"})["status"] == "ready"
