from copy import deepcopy

import pytest

from app.services.traffic_preprocessing import audit, transform


def _part(values):
    return {"x": [[value] for value in values], "y": [5] * len(values), "metadata": [], "count": len(values)}


def test_scaler_fits_each_fold_only_on_its_train_and_never_scales_y():
    data = [{"stages": [
        {"parts": {"train": _part([0, 2]), "validation": _part([10])}},
        {"parts": {"train": _part([0, 10]), "validation": _part([20])}},
        {"parts": {"train": _part([0, 20]), "test": _part([40])}},
    ]}]
    original = deepcopy(data)
    stages = transform(data, "minmax")[0]["stages"]
    assert stages[0]["parts"]["validation"]["x"] == [[5]]
    assert stages[1]["parts"]["validation"]["x"] == [[2]]
    assert stages[2]["parts"]["test"]["x"] == [[2]]
    assert stages[2]["parts"]["test"]["y"] == [5]
    assert transform(data, "standard")[0]["stages"][0]["parts"]["validation"]["x"] == [[9]]
    assert transform(data, "none") == original == data


@pytest.mark.parametrize(("value", "check"), [(None, "Missing Values"), (float("inf"), "Infinite Values"),
                                              (-1, "Negative Values"), ("2", "Data Type")])
def test_audit_reports_scope_and_position_of_invalid_lag(value, check):
    config = {"input_steps": 1}
    session_days = {"s1": "2026-01-01", "s2": "2026-01-02"}
    train = {"session_id": "s1", "origin": 60, "date": session_days["s1"]}
    test = {"session_id": "s2", "origin": 60, "date": session_days["s2"]}
    aligned = {"config": config, "horizons": [{"horizon": 60, "configurations": [
        {"resolution": 30, "samples": [{**key, "lags": [2], "target": 5} for key in (train, test)]},
    ]}]}
    split = {"config": config, "settings": {"shuffle": False}, "folds": [
        {"name": "Final", "train": [train["date"]], "test": [test["date"]]},
    ], "results": [{"horizon": 60, "resolution": 30, "stages": [
        {"name": "Final", "parts": {"train": {**_part([value]), "metadata": [train]},
                                   "test": {**_part([2]), "metadata": [test]}}},
    ]}]}
    result = audit(split, aligned, session_days)
    assert not result["valid"]
    assert any(issue["check"] == check and issue["part"] == "train" and "Lag 1" in issue["detail"]
               for issue in result["issues"])
