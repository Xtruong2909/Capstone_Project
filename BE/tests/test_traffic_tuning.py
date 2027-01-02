import json
from threading import Event
from time import monotonic, sleep

from app.services import traffic_tuning


def _wait(root, plan, run_id, wanted):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        result = traffic_tuning.report(root, plan, run_id, "rf-30-60")
        if result["status"] == wanted:
            return result
        sleep(0.01)
    raise AssertionError(result)


def test_checkpoints_resume_and_only_complete_candidates_rank(tmp_path, monkeypatch):
    config = {"horizons": [60], "inputs": [{"resolution": 30, "input_history": 30}]}
    plan = {"config": config, "models": ["rf", "ha"], "preprocessing": "none",
            "search": {"folds": ["Fold 1", "Fold 2"]},
            "combinations": {"rf": {"valid": [{"n_estimators": 1}, {"n_estimators": 2}]}}}
    part = {"x": [[1]], "y": [1], "metadata": [{"session_id": "a", "origin": 30}]}
    source = tmp_path / "source.json"
    source.write_text(json.dumps({
        "ready_for_training": True, "config": config, "split_settings": {"method": "expanding_window"},
        "after": [{"resolution": 30, "horizon": 60, "stages": [
            {"name": "Fold 1", "parts": {"train": part, "validation": part}},
            {"name": "Fold 2", "parts": {"train": part, "validation": part}},
            {"name": "Final", "parts": {"test": {"x": "never fit or predict"}}},
        ]}],
    }), encoding="utf-8")
    entered, release = Event(), Event()
    calls = []

    def evaluate(model, parameters, train, validation):
        assert train == validation == part
        calls.append((model, parameters["n_estimators"]))
        if len(calls) == 1:
            entered.set()
            assert release.wait(4)
        if parameters["n_estimators"] == 2:
            raise ValueError("Candidate failed")
        return {"rmse": 1, "mae": 1, "training": 0.1, "prediction": 0.01}, [{"predicted": 1}]

    monkeypatch.setattr(traffic_tuning, "evaluate", evaluate)
    identifier = traffic_tuning.start(tmp_path, plan, source, ["rf-30-60"])
    assert entered.wait(4)
    traffic_tuning.action(tmp_path, plan, source, identifier, "stop")
    release.set()
    assert _wait(tmp_path, plan, identifier, "stopped")["completed"] == 1
    traffic_tuning.action(tmp_path, plan, source, identifier, "resume")
    report = _wait(tmp_path, plan, identifier, "complete")
    assert report["completed"] == 4
    assert report["overview"][0]["best"]["id"] == "C1"
    assert report["details"][1]["status"] == "failed"
    assert calls == [("rf", 1), ("rf", 1), ("rf", 2), ("rf", 2)]
    assert traffic_tuning.action(tmp_path, plan, source, identifier, "save")["saved"]
