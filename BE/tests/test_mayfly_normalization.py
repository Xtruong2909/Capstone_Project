"""Integration checks against the existing, unmodified Mayfly split."""

from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.v1.endpoints import mayfly_normalization as api
from app.schemas.mayfly_normalization import NormalizationSettings
from app.services import mayfly_normalization as service

pytestmark = pytest.mark.skipif(
    not (service.SOURCE / "summary.json").exists(), reason="Mayfly split unavailable"
)


@pytest.mark.parametrize("name,allowed", [
    ("MnDOT Mayfly - I-94 Westbound", True),
    ("MnDOT Mayfly - I-94 WB - April 2016", True),
    ("MnDOT Mayfly - I-94 WB - May 2016", False),
])
def test_mayfly_batch_names(monkeypatch: pytest.MonkeyPatch, name: str, allowed: bool) -> None:
    group_id = UUID(int=1)
    user = SimpleNamespace(id=UUID(int=2), role_id="data_scientist")
    monkeypatch.setattr(service.repo, "get_group", lambda *_: SimpleNamespace(name=name, source="MnDOT Mayfly"))
    monkeypatch.setattr(service.repo, "approved_group_dataset_ids_for_user", lambda *_: [UUID(int=3)])
    if allowed:
        assert service.workspace(None, user, group_id) == service.OUTPUT / str(user.id) / str(group_id)
    else:
        with pytest.raises(HTTPException) as exc:
            service.workspace(None, user, group_id)
        assert exc.value.status_code == 403


def test_normalization(tmp_path: Path) -> None:
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.access] = lambda: tmp_path
    client = TestClient(app)
    url = "/ds/mayfly/00000000-0000-0000-0000-000000000001/normalization"
    assert client.post(url, json={"detector": "940", "percentile": 101}).status_code == 422
    assert not list(tmp_path.iterdir())
    response = client.post(url, json={"detector": "940"})
    assert response.status_code == 200, response.text
    report = response.json()
    endpoint = url + "/" + report["run_id"]
    assert client.get(endpoint).status_code == 404
    assert client.post(endpoint + "/save").json() == report
    assert client.get(endpoint).json() == report
    root = service.locate(tmp_path, UUID(report["run_id"]))
    assert len(report["results"]) == 3
    for result in report["results"]:
        name = result["configuration"]
        source = service.SOURCE / name
        train = pd.read_parquet(source / "X_train.parquet")
        cols = train.filter(like="_volume_").columns
        thresholds = train[cols].quantile(0.9997)
        train[cols] = train[cols].clip(upper=thresholds, axis=1)
        low, high = train.min(), train.max()
        assert len(low) == 200
        assert result["fit_samples"] == len(train)
        for side in ("train", "test"):
            filename = f"X_{side}.parquet"
            x = pd.read_parquet(source / filename)
            out = pd.read_parquet(root / name / filename)
            assert x.columns.equals(out.columns) and x.shape == out.shape
            clipped = int((x[cols] > thresholds).sum().sum())
            assert clipped == result["partitions"][side]["clipped"]
            x[cols] = x[cols].clip(upper=thresholds, axis=1)
            np.testing.assert_allclose(out, (x - low) / (high - low).replace(0, 1), atol=1e-12)
            y = f"y_{side}.parquet"
            assert (source / y).read_bytes() == (root / name / y).read_bytes()
            data = client.get(
                endpoint + "/column", params={"config": name, "side": side, "index": 0}
            ).json()
            assert sum(data["before"]["counts"]) == sum(data["after"]["counts"]) == len(x)
            assert data["rows"][0][2] == out.iloc[0, 0]
            print(name, side, out.shape, clipped, result["partitions"][side]["outside"])


def test_nondefault_detector() -> None:
    folder = service.source_root("961") / "A2"
    x = pd.read_parquet(folder / "X_train.parquet")
    caps, scaler = service.fit_inputs(
        x.values,
        list(x),
        NormalizationSettings(detector="961", scope="both", percentile=99, scale="-1:1"),
    )
    np.testing.assert_allclose(caps, x.quantile(0.99))
    assert scaler.feature_range == (-1, 1)
