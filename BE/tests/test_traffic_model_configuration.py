import pytest
from fastapi import HTTPException

from app.schemas.eda_features import TrafficModelConfigurationRequest
from app.services.traffic_model_configuration import PARAMETERS, search_plan


def test_lightgbm_filters_leaf_depth_and_draws_reproducibly():
    options = {name: field["values"] for name, field in PARAMETERS["lgbm"].items()}
    request = TrafficModelConfigurationRequest(models=["lgbm"], parameters={"lgbm": options})
    valid, selected, excluded = search_plan("lgbm", options, 6, request)
    assert excluded > 0
    assert all(row["num_leaves"] <= 2 ** row["max_depth"] for row in valid)
    assert len(selected) == len({tuple(row.values()) for row in selected}) == 30
    assert search_plan("lgbm", options, 6, request)[1] == selected


def test_grid_preserves_rf_feature_count_vs_fraction_and_rejects_duplicates():
    options = {name: field["values"][:1] for name, field in PARAMETERS["rf"].items()}
    options["max_features"] = ["1", "1.0"]
    request = TrafficModelConfigurationRequest(models=["rf"], parameters={"rf": options}, search_method="grid")
    _, selected, _ = search_plan("rf", options, 6, request)
    assert len(selected) == 2
    assert type(selected[0]["max_features"]) is int
    assert type(selected[1]["max_features"]) is float
    options["max_features"] = ["1.00", "1.0"]
    with pytest.raises(HTTPException, match="trùng lặp"):
        search_plan("rf", options, 6, request)
