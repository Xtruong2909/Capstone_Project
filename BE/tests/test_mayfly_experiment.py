"""End-to-end test on the real Mayfly artifacts, isolated from saved user runs."""

from pathlib import Path
from uuid import UUID

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints import mayfly_experiment as api
from app.schemas.mayfly_experiment import ArimaSettings
from app.schemas.mayfly_forest import ForestConfig
from app.schemas.mayfly_normalization import NormalizationSettings
from app.services import mayfly_baselines as baselines
from app.services import mayfly_experiment as workflow
from app.services import mayfly_forest as forest
from app.services import mayfly_normalization as normalization

pytestmark = pytest.mark.skipif(
    not (normalization.SOURCE / "summary.json").exists() or not baselines.VOLUME.is_file(),
    reason="Mayfly data unavailable",
)


def test_real_mayfly_evaluation_workflow(tmp_path: Path) -> None:
    normalized = normalization.run(tmp_path, NormalizationSettings(detector="940"))
    normalization.save(tmp_path, UUID(normalized["run_id"]))
    params = {
        "n_estimators": 2,
        "max_depth": 3,
        "min_samples_split": 2,
        "min_samples_leaf": 1,
        "max_features": "1.0",
        "bootstrap": True,
        "criterion": "squared_error",
        "max_samples": None,
        "random_state": 42,
        "n_jobs": 1,
    }
    config = ForestConfig.model_validate(
        {
            "name": "Isolated integration test",
            "normalization_id": normalized["run_id"],
            "models": dict.fromkeys(("A1", "A2", "A3"), params),
        }
    )
    run_dir, source, record, event = forest.prepare(tmp_path, config)
    forest.train(run_dir, source, record, event)
    anchor = record["id"]
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.access] = lambda: tmp_path
    client = TestClient(app)
    base = "/ds/mayfly/00000000-0000-0000-0000-000000000001/evaluation-workflow"
    assert client.get(f"{base}/inputs/{anchor}").status_code == 409
    for key in config.models:
        forest.save_model(run_dir, key)
    forest.confirm(run_dir)
    inputs = client.get(f"{base}/inputs/{anchor}")
    assert inputs.status_code == 200, inputs.text
    context = inputs.json()["context"]
    train, test = context["split"]["train"], context["split"]["test"]

    def run_stage(stage: str, settings: dict) -> dict:
        validate = client.post(f"{base}/validate/{stage}", json=settings)
        assert validate.status_code == 200, validate.text
        assert client.post(f"{base}/configs/{stage}", json=settings).status_code == 200
        response = client.post(f"{base}/runs/{stage}", json={"config": settings, "confirmed": True})
        assert response.status_code == 202, response.text
        identifier = response.json()["id"]
        url = f"{base}/runs/{identifier}"
        result = client.get(url).json()
        assert result["status"] == "completed", result.get("error")
        if stage == "evaluation":
            catalog = client.get(f"{base}/completed-evaluations").json()
            assert len(catalog) == 1 and catalog[0]["id"] == identifier
            assert catalog[0]["saved"] is False
        assert client.post(url + "/confirm").status_code == 409
        assert client.post(url + "/save").status_code == 200
        if stage == "evaluation":
            catalog = client.get(f"{base}/completed-evaluations").json()
            assert len(catalog) == 1 and catalog[0]["id"] == identifier
            assert catalog[0]["saved"] is True
            assert catalog[0]["anchor"] == anchor and catalog[0]["detector"] == "940"
        confirmed = client.post(url + "/confirm")
        assert confirmed.status_code == 200, confirmed.text
        return confirmed.json()

    ha_settings = {
        "anchor": anchor,
        "start": train["start"],
        "end": train["end_exclusive"],
        "slot_minutes": 5,
        "grouping": "all",
        "missing": "exclude",
    }
    assert (
        client.post(f"{base}/runs/ha", json={"config": ha_settings, "confirmed": False}).status_code
        == 422
    )
    assert (
        client.post(
            f"{base}/validate/ha", json={**ha_settings, "end": test["end_exclusive"]}
        ).status_code
        == 409
    )
    ha = run_stage("ha", ha_settings)
    assert ha["output"]["days"] == context["split"]["train_days"]
    arima_settings = {
        "anchor": anchor,
        "ha_id": ha["id"],
        "p": 4,
        "d": 1,
        "q": 0,
        "resolution": 30,
        "history_hours": 24,
        "trend": "n",
        "transform": "sqrt",
        "strategy": "recursive_sum",
        "update": "filter_only",
        "enforce_stationarity": True,
        "enforce_invertibility": True,
        "maxiter": 60,
    }
    arima = run_stage("arima", arima_settings)
    forecast = run_stage(
        "forecast",
        {
            "anchor": anchor,
            "ha_id": ha["id"],
            "arima_id": arima["id"],
            "include_ha": True,
            "include_arima": True,
            "forests": dict.fromkeys(config.models, anchor),
            "start": test["start"],
            "end": test["end_exclusive"],
        },
    )
    path = workflow.directory(tmp_path, UUID(forecast["id"]))
    frame = pd.read_parquet(path / "predictions.parquet")
    assert list(frame.columns) == ["Actual", "HA", "ARIMA", "RF_30s", "RF_5min", "RF_15min"]
    assert frame.index.is_unique and len(frame) == forecast["output"]["rows"]
    assert forecast["output"]["rows"] <= min(
        forecast["output"]["counts"][name]["eligible"] for name in frame.columns[1:]
    )
    # Independent scalar forecast: no Test observations at or after the forecast origin.
    settings = ArimaSettings.model_validate(arima_settings)
    model_dir = workflow.directory(tmp_path, UUID(arima["id"]))
    start = baselines.arima_history_start(settings, context)
    for origin in frame.index[[0, 100, -1]]:
        past = baselines.volume_series(context["detector"], start, origin, 30, 30)
        model = baselines.arima_model(past, settings)
        result = model.filter(np.load(model_dir / "params.npy", allow_pickle=False))
        expected = np.square(result.forecast(10)).sum()
        np.testing.assert_allclose(frame.at[origin, "ARIMA"], expected, atol=1e-8)
    five_minute = ArimaSettings.model_validate(
        {
            **arima_settings,
            "p": 2,
            "q": 2,
            "resolution": 300,
            "strategy": "direct_5min",
        }
    )
    five_dir = tmp_path / "arima-5min"
    five_dir.mkdir()
    baselines.fit_arima(five_minute, context, five_dir, lambda: None, lambda *_: None)
    aligned = frame.index[frame.index.minute % 5 == 0]
    aligned = aligned[aligned.second == 0][[0, 5, -1]]
    estimates = baselines.arima_predict(
        five_dir,
        {"configuration": five_minute.model_dump(mode="json")},
        context,
        aligned,
        lambda: None,
    )
    for origin, estimate in zip(aligned, estimates, strict=True):
        past = baselines.volume_series(context["detector"], start, origin, 30, 300)
        fitted = baselines.arima_model(past, five_minute).filter(
            np.load(five_dir / "params.npy", allow_pickle=False)
        )
        np.testing.assert_allclose(estimate, np.square(fitted.forecast(1).iloc[0]), atol=1e-8)
    evaluation = run_stage(
        "evaluation",
        {
            "anchor": anchor,
            "forecast_id": forecast["id"],
            "metrics": [
                "mae",
                "mse",
                "rmse",
                "mape",
                "r2",
                "wape",
                "train_seconds",
                "predict_seconds",
            ],
        },
    )
    score = evaluation["output"]["scores"]["RF_30s"]
    error = frame.RF_30s - frame.Actual
    assert score["mae"] == pytest.approx(abs(error).mean())
    assert score["rmse"] == pytest.approx(np.sqrt(np.square(error).mean()))
    assert evaluation["output"]["zero_actual"] == int(frame.Actual.eq(0).sum())
    preview = client.get(
        f"{base}/runs/{evaluation['id']}/preview", params={"chart_model": "HA", "limit": 5}
    ).json()
    assert len(preview["rows"]) == 5 and preview["total"] == len(frame)
    assert sum(bin["count"] for bin in preview["histogram"]) == len(frame)
    csv = client.get(f"{base}/runs/{forecast['id']}/csv")
    assert csv.status_code == 200 and csv.text.startswith("Timestamp,Actual,HA,ARIMA")
    assert forest.get_experiment(run_dir)["confirmed"]
