import pytest

from app.services.traffic_model_evaluation import compare, measure

CONFIG = {"horizons": [60], "inputs": [{"resolution": 30}, {"resolution": 60}]}


def sample(origin, actual, predicted, session="s"):
    return {"origin": origin, "session_id": session, "actual": actual, "predicted": predicted,
            "prediction_time": str(origin), "target_start": str(origin), "target_end": str(origin + 60)}


def score(model, resolution, rows, horizon=60):
    return {"id": f"{model}-{resolution}-{horizon}", "model": model, "resolution": resolution,
            "horizon": horizon, **measure(rows)}


def test_rmse_is_pooled_over_samples_not_averaged_over_sessions():
    result = measure([sample(0, 0, 0), sample(30, 0, 0), sample(0, 5, 2, "t"), sample(60, 20, None)])
    assert result["samples"] == 3
    assert result["missing"] == 1
    assert result["mae"] == 1
    assert result["rmse"] == pytest.approx(3 ** 0.5)
    assert result["errors"][2]["error"] == 3
    assert result["errors"][3]["error"] is None


def test_identical_counts_do_not_allow_ranking_on_different_keys_or_missing_prediction():
    rows = [score("rf", 30, [sample(0, 5, 4)]), score("xgb", 30, [sample(30, 5, 4)])]
    assert compare(rows, CONFIG)["model_ranking"] == []
    rows = [score("rf", 30, [sample(0, 5, 4), sample(30, 5, None)]),
            score("rf", 60, [sample(0, 5, None), sample(30, 5, 4)])]
    assert not compare(rows, CONFIG)["fairness"][60]


def test_comparable_rank_and_improvement_and_zero_baseline():
    rows = [score("ha", None, [sample(0, 5, 1)]), score("per", None, [sample(0, 5, 5)]),
            score("rf", 30, [sample(0, 5, 3)]), score("rf", 60, [sample(0, 5, 4)])]
    result = compare(rows, CONFIG)
    assert result["fairness"][60]
    assert result["improvements"][0]["rmse_ha"] == 50
    assert result["improvements"][0]["mae_per"] is None
    assert result["resolution_ranking"][0]["ranks"][0]["id"] == "rf-60-60"
