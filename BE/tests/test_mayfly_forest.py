"""Check explicit training, held-out isolation, artifact persistence, and cancellation."""

from pathlib import Path
from uuid import UUID

import joblib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints import mayfly_forest as api
from app.schemas.mayfly_forest import ForestParameters
from app.schemas.mayfly_normalization import NormalizationSettings
from app.services import mayfly_forest as forest
from app.services import mayfly_normalization as normalization

pytestmark = pytest.mark.skipif(
    not (normalization.SOURCE / "summary.json").exists(), reason="Mayfly split unavailable"
)


def test_manual_forest_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved = normalization.run(tmp_path, NormalizationSettings(detector="940"))
    normalization.save(tmp_path, UUID(saved["run_id"]))
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.access] = lambda: tmp_path
    client = TestClient(app)
    url = "/ds/mayfly/00000000-0000-0000-0000-000000000001/forest"
    config = {
        "name": "Mayfly integration test",
        "normalization_id": saved["run_id"],
        "models": {
            "A1": {
                "n_estimators": 2,
                "max_depth": 4,
                "min_samples_split": 2,
                "min_samples_leaf": 1,
                "max_features": "1.0",
                "bootstrap": True,
                "criterion": "squared_error",
                "max_samples": "0.1",
                "random_state": 42,
                "n_jobs": 1,
            },
        },
    }
    original = forest.pd.read_parquet
    config["models"]["A2"] = {**config["models"]["A1"], "n_estimators": 1}
    config["models"]["A3"] = {**config["models"]["A1"], "n_estimators": 1}

    def only_train(path: Path, *args: object, **kwargs: object):
        assert "test" not in path.name
        return original(path, *args, **kwargs)

    monkeypatch.setattr(forest.pd, "read_parquet", only_train)
    assert len(client.get(url + "/datasets").json()[0]["models"]) == 3
    assert client.post(url + "/validate", json=config).status_code == 200
    assert client.post(url + "/config", json=config).status_code == 200
    assert client.get(url + "/config/" + saved["run_id"]).json() == config
    assert client.post(url + "/experiments", json=config).status_code == 422
    assert client.get(url + "/experiments").json() == []
    response = client.post(url + "/experiments", json={**config, "confirmed": True})
    assert response.status_code == 202, response.text
    experiment_id = response.json()["id"]
    endpoint = url + "/experiments/" + experiment_id
    report = client.get(endpoint).json()
    assert report["status"] == "completed", report
    model = report["models"]["A1"]
    assert model["trees"] == 2 and model["train"] == [56618, 200]
    assert report["models"]["A2"]["train"] == [51586, 200]
    assert report["models"]["A3"]["train"] == [42179, 200]
    assert report["models"]["A2"]["trees"] == report["models"]["A3"]["trees"] == 1
    assert not model["saved"] and model["param_types"]["max_features"] == "float"
    assert client.post(endpoint + "/confirm").status_code == 409
    assert client.post(endpoint + "/A1/save").json()["models"]["A1"]["saved"]
    assert client.post(endpoint + "/A2/save").status_code == 200
    assert client.post(endpoint + "/A3/save").status_code == 200
    assert client.post(endpoint + "/confirm").json()["confirmed"]
    folder = forest.experiment_dir(tmp_path, UUID(experiment_id))
    trained = joblib.load(folder / "A1.joblib")
    assert trained.n_features_in_ == 200 and len(trained.estimators_) == 2
    assert trained.max_features == 1.0 and isinstance(trained.max_features, float)

    settings = forest.ForestConfig.model_validate(config)
    pending, source, queued, event = forest.prepare(tmp_path, settings)
    assert pending != folder
    forest.stop(pending)
    forest.train(pending, source, queued, event)
    stopped = forest.get_experiment(pending)
    assert stopped["status"] == "stopped"
    assert stopped["models"]["A1"]["trees"] == 0
    assert not (pending / "A1.joblib").exists()
    assert forest.get_experiment(folder)["confirmed"]


def test_fraction_preserves_float_type() -> None:
    config = ForestParameters(
        n_estimators=100,
        max_depth=None,
        min_samples_split=2,
        min_samples_leaf=1,
        max_features=1.0,
        bootstrap=True,
        criterion="squared_error",
        max_samples=None,
        random_state=42,
        n_jobs=-1,
    )
    assert config.model_dump(mode="json")["max_features"] == "1.0"
