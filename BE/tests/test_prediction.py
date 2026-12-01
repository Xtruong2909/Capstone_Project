"""Manual prediction: lag invariants, request validation and opt-in real-DB flow."""

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import JSON, Column, MetaData, Table, create_engine, delete, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database.database import SessionLocal, get_db
from app.main import app
from app.models.lag_feature import LagFeatureSplit
from app.models.model_training import ModelTrainingExperiment
from app.models.prediction import PredictionRun
from app.models.traffic import TrafficTimeSeries
from app.models.user import User
from app.schemas.prediction import ForecastRequest
from app.services import prediction_service as service
from app.services.lag_window_service import VehicleObservation, latest_lags


def test_prediction_lists_only_completed_manual_train_test_experiments() -> None:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    for model in [LagFeatureSplit, ModelTrainingExperiment]:
        Table(model.__tablename__, metadata, *[
            Column(column.name, JSON() if isinstance(column.type, JSONB) else column.type,
                   primary_key=column.primary_key)
            for column in model.__table__.columns
        ])
    metadata.create_all(engine)
    split_ids = {purpose: uuid4() for purpose in ["STANDARD", "VALIDATION", "FINAL_TEST"]}
    expected_id = uuid4()
    with Session(engine) as db:
        db.execute(metadata.tables['lag_feature_splits'].insert(), [
            {"id": split_id, "purpose": purpose} for purpose, split_id in split_ids.items()
        ])
        # Separate workflows can share Ex-01; only the manual experiment may appear.
        db.execute(metadata.tables['model_training_experiments'].insert(), [
            {"id": expected_id if purpose == 'STANDARD' else uuid4(), "name": "Ex-01",
             "status": "COMPLETED", "lag_feature_split_id": split_id}
            for purpose, split_id in split_ids.items()
        ] + [{"id": uuid4(), "name": "Ex-02", "status": "RUNNING",
              "lag_feature_split_id": split_ids['STANDARD']}])
        db.commit()
        assert [row.id for row in service.repo.completed_experiments(db)] == [expected_id]


@pytest.mark.parametrize("purpose", ["VALIDATION", "FINAL_TEST"])
def test_prediction_rejects_direct_requests_using_validation_workflow_models(
    monkeypatch: pytest.MonkeyPatch, purpose: str,
) -> None:
    user = SimpleNamespace(id=uuid4(), role_id="data_scientist")
    experiment = SimpleNamespace(
        id=uuid4(), created_by=user.id, status="COMPLETED",
        lag_feature_split_id=uuid4(), evaluation={"evaluation_subset": "TEST"},
    )
    monkeypatch.setattr(service.repo, "experiment", lambda *_: experiment)
    monkeypatch.setattr(service, "get_accessible_split", lambda *_: (
        SimpleNamespace(purpose=purpose), None,
    ))
    with pytest.raises(HTTPException) as caught:
        service.create_forecast(SimpleNamespace(), user, ForecastRequest(
            experiment_id=experiment.id, session_ids=[uuid4()],
        ))
    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "TRAIN_TEST_MODEL_REQUIRED"


@pytest.mark.parametrize("measurement", [None, "area_vehicle_count", "line_crossings_per_minute"])
def test_prediction_model_scope_requires_line_flow(
    monkeypatch: pytest.MonkeyPatch, measurement: str | None,
) -> None:
    user = SimpleNamespace(id=uuid4(), role_id="data_scientist")
    generation_id = uuid4()
    experiment = SimpleNamespace(
        id=uuid4(), created_by=user.id, status="COMPLETED", evaluation={},
        lag_feature_split_id=uuid4(), configuration={"forecast_horizons": [1, 3, 5]},
    )
    split = SimpleNamespace(feature_generation_id=generation_id, forecast_horizons=[1, 3, 5], purpose="STANDARD")
    generation = SimpleNamespace(id=generation_id, aggregation_id=uuid4(), configuration={
        "lag_count": 5, "method": "sliding_window", "forecast_horizons": [1, 3, 5],
    })
    job = SimpleNamespace(status="COMPLETED", aggregation_interval=60,
                          job_metadata={"measurement": measurement})
    monkeypatch.setattr(service.repo, "experiment", lambda *_: experiment)
    monkeypatch.setattr(service, "get_accessible_split", lambda *_: (split, generation))
    monkeypatch.setattr(service, "get_accessible_temporal_jobs", lambda *_: [job])
    if measurement == service.FLOW_MEASUREMENT:
        assert service._experiment_scope(SimpleNamespace(), user, experiment.id) == (experiment, [job])
    else:
        with pytest.raises(HTTPException) as caught:
            service.create_forecast(SimpleNamespace(), user, ForecastRequest(
                experiment_id=experiment.id, session_ids=[uuid4()],
            ))
        assert caught.value.status_code == 409
        assert caught.value.detail["code"] == "TRAFFIC_FLOW_MODEL_REQUIRED"


def test_newer_area_count_cannot_hide_a_valid_flow_session(monkeypatch: pytest.MonkeyPatch) -> None:
    session, dataset_file = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
    dataset_id = uuid4()
    flow = SimpleNamespace(id=uuid4(), dataset_id=dataset_id, job_metadata={
        "workflow": "ds_temporal_v1", "measurement": service.FLOW_MEASUREMENT,
    })
    area = SimpleNamespace(id=uuid4(), dataset_id=dataset_id,
                           job_metadata={"workflow": "ds_temporal_v1"})
    monkeypatch.setattr(service.repo, "session_candidates", lambda *_: [
        (None, area, session, dataset_file), (None, flow, session, dataset_file),
    ])
    monkeypatch.setattr(service, "temporal_job_visible", lambda *_: True)
    monkeypatch.setattr(service, "check_dataset_access", lambda *_: None)
    assert service._visible_candidates(SimpleNamespace(), SimpleNamespace(role_id="data_scientist"), None) == [
        (None, flow, session, dataset_file),
    ]


def test_forecast_uses_line_crossings_and_saves_flow_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset_id, session_id, file_id = uuid4(), uuid4(), uuid4()
    start = datetime(2018, 10, 24, 6, 10, tzinfo=UTC)
    line = {"a": {"lat": 38.0, "lng": 23.7}, "b": {"lat": 38.0, "lng": 23.7002}}
    job = SimpleNamespace(id=uuid4(), dataset_id=dataset_id, dataset_file_id=file_id,
                          job_metadata={"measurement": service.FLOW_MEASUREMENT, "counting_line": line})
    session = SimpleNamespace(id=session_id, original_filename="recording.csv")
    dataset_file = SimpleNamespace(id=file_id)
    bins = [SimpleNamespace(time_bucket=start+timedelta(minutes=i), vehicle_count=1000+i,
                            traffic_flow=float(10+i), eligible_for_training=True) for i in range(5)]
    experiment = SimpleNamespace(id=uuid4(), name="Ex-01")
    models = {h: SimpleNamespace(model_id=uuid4()) for h in service.HORIZONS}
    forest = SimpleNamespace(id=uuid4(), artifact_sha256="a"*64)

    class Estimator:
        def predict(self, values: object) -> list[float]:
            assert values.tolist() == [[14, 13, 12, 11, 10]]
            return [15.5]

    saved: list = []

    class Database:
        def add(self, item: object) -> None:
            saved.append(item)

        def flush(self) -> None:
            pass

        def add_all(self, items: list) -> None:
            saved.extend(items)

        def commit(self) -> None:
            pass

        def refresh(self, run: PredictionRun) -> None:
            run.created_at = datetime.now(UTC)

    monkeypatch.setattr(service, "_experiment_scope", lambda *_: (experiment, [job]))
    monkeypatch.setattr(service, "_validated_models", lambda *_: (
        models, forest, {str(h): Estimator() for h in service.HORIZONS},
    ))
    monkeypatch.setattr(service, "_visible_candidates", lambda *_: [(None, job, session, dataset_file)])
    monkeypatch.setattr(service.repo, "session_bins", lambda *_: bins)
    monkeypatch.setattr(service.repo, "existing_run", lambda *_: None)
    monkeypatch.setattr(service.repo, "run_results", lambda *_: saved[1:])
    response = service.create_forecast(Database(), SimpleNamespace(id=uuid4()), ForecastRequest(
        experiment_id=experiment.id, session_ids=[session_id],
    ))
    assert response.measurement == service.FLOW_MEASUREMENT
    assert response.unit == "vehicles/minute"
    assert response.results_by_session[0].lag_features["lag_1"] == 14
    assert [p.model_dump()["predicted_traffic_flow"] for p in response.results_by_session[0].predictions] == [15.5]*3
    snapshot = saved[0].session_snapshots[0]
    assert snapshot["aggregation_id"] == str(job.id)
    assert snapshot["counting_line"] == line
    assert snapshot["measurement"] == service.FLOW_MEASUREMENT
    assert snapshot["historical"][-1]["traffic_flow"] == 14


def test_prediction_ignores_incomplete_minutes_without_filling_the_gap() -> None:
    engine = create_engine("sqlite://")
    metadata = MetaData()
    Table("traffic_time_series", metadata, *[
        Column(column.name, column.type, primary_key=column.primary_key)
        for column in TrafficTimeSeries.__table__.columns
    ])
    metadata.create_all(engine)
    aggregation_id, session_id, dataset_id, file_id = (uuid4() for _ in range(4))
    start = datetime(2018, 10, 24, 6, 10, tzinfo=UTC)
    with Session(engine) as db:
        db.add_all([TrafficTimeSeries(
            id=i+1, aggregation_id=aggregation_id, recording_session_id=str(session_id),
            dataset_file_id=file_id, time_bucket=start+timedelta(minutes=i),
            vehicle_count=1000, traffic_flow=float(i), eligible_for_training=i != 3,
        ) for i in range(6)])
        db.commit()
        job = SimpleNamespace(id=aggregation_id, dataset_id=dataset_id,
                              job_metadata={"measurement": service.FLOW_MEASUREMENT})
        bins, observations = service._observations(db, job, SimpleNamespace(id=session_id))
        assert len(bins) == 5
        with pytest.raises(ValueError):
            latest_lags(observations)


def test_prediction_timestamps_use_athens_offset_for_recording_date() -> None:
    winter_origin = datetime(2018, 11, 1, 6, 14, tzinfo=UTC)
    winter_display = service._display_time(winter_origin)
    assert winter_display.isoformat() == "2018-11-01T08:14:00+02:00"
    assert service._display_iso("2018-11-01T06:14:00+00:00") == winter_display.isoformat()
    assert (winter_display + timedelta(minutes=1)).isoformat() == "2018-11-01T08:15:00+02:00"
    assert winter_display.astimezone(UTC) == winter_origin

    summer_origin = datetime(2018, 7, 1, 6, 14, tzinfo=UTC)
    summer_display = service._display_time(summer_origin)
    assert summer_display.isoformat() == "2018-07-01T09:14:00+03:00"
    assert summer_display.tzinfo == ZoneInfo("Europe/Athens")


def test_only_vietnamese_prediction_routes_are_documented() -> None:
    paths = app.openapi()["paths"]
    assert "/api/model-training/predict" not in paths
    assert "/api/predictions" not in paths
    expected = {
        "/api/prediction/experiments": "Danh sách thí nghiệm đã hoàn thành để dự báo",
        "/api/prediction/sessions": "Danh sách phiên ghi hình đã tổng hợp và khả năng dự báo",
        "/api/prediction/forecasts": "Dự báo từ 5 phút gần nhất bằng thí nghiệm đã chọn",
        "/api/prediction/forecasts/{forecast_id}": "Chi tiết dự báo và dữ liệu đầu vào đã lưu",
        "/api/prediction/forecasts/{forecast_id}/results": "Kết quả dự báo theo phiên và mốc thời gian, có phân trang",
        "/api/prediction/forecasts/{forecast_id}/chart": "Biểu đồ 5 phút quan sát và 3 mốc dự báo của một phiên",
    }
    for path, summary in expected.items():
        operation = paths[path]["post" if path == "/api/prediction/forecasts" else "get"]
        assert operation["tags"] == ["Dự báo lưu lượng giao thông"]
        assert operation["summary"] == summary
    assert paths["/api/prediction/forecasts"]["get"]["summary"] == "Lịch sử dự báo có phân trang"


def test_latest_lags_use_only_five_observed_minutes_from_one_session() -> None:
    dataset_id, session_id = uuid4(), uuid4()
    start = datetime(2018, 10, 24, 6, 10, tzinfo=UTC)
    observations = [VehicleObservation(dataset_id, session_id, start + timedelta(minutes=i), 120 + i)
                    for i in range(5)]
    origin, lags = latest_lags(observations)
    assert origin == start + timedelta(minutes=4)
    assert lags == (124, 123, 122, 121, 120)
    assert [origin + timedelta(minutes=h) for h in (1, 3, 5)] == [
        start + timedelta(minutes=i) for i in (5, 7, 9)
    ]
    with pytest.raises(ValueError):
        latest_lags(observations[:-1] + [VehicleObservation(dataset_id, uuid4(), observations[-1].timestamp, 124)])
    with pytest.raises(ValueError):
        latest_lags(observations[:-1] + [VehicleObservation(dataset_id, session_id, start + timedelta(minutes=7), 124)])


def test_prediction_session_preview_uses_the_same_five_lags_as_forecast(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset_id, file_id, session_id, aggregation_id = (uuid4() for _ in range(4))
    start = datetime(2018, 10, 24, 6, 10, tzinfo=UTC)
    observations = [VehicleObservation(dataset_id, session_id, start + timedelta(minutes=i), 120 + i)
                    for i in range(5)]
    bins = [SimpleNamespace(time_bucket=observation.timestamp) for observation in observations]
    job = SimpleNamespace(id=aggregation_id, dataset_id=dataset_id,
                          dataset_file_id=file_id, aggregation_interval=60)
    session = SimpleNamespace(id=session_id)
    dataset_file = SimpleNamespace(id=file_id)
    monkeypatch.setattr(service, "_visible_candidates", lambda *_args: [(None, job, session, dataset_file)])
    monkeypatch.setattr(service, "_observations", lambda *_args: (bins, observations))

    response = service.list_sessions(
        SimpleNamespace(), SimpleNamespace(role_id="data_scientist"),
        dataset_id=None, dataset_file_id=None, experiment_id=None,
        eligible_only=True, page=1, page_size=20,
    )

    preview = response.sessions[0]
    assert preview.forecast_origin_time == service._display_time(start + timedelta(minutes=4))
    assert preview.lag_features == {f"lag_{index}": 125 - index for index in range(1, 6)}

    interrupted = observations[:-1] + [VehicleObservation(
        dataset_id, session_id, start + timedelta(minutes=6), 124,
    )]
    interrupted_bins = [SimpleNamespace(time_bucket=observation.timestamp) for observation in interrupted]
    monkeypatch.setattr(service, "_observations", lambda *_args: (interrupted_bins, interrupted))
    invalid = service.list_sessions(
        SimpleNamespace(), SimpleNamespace(role_id="data_scientist"),
        dataset_id=None, dataset_file_id=None, experiment_id=None,
        eligible_only=False, page=1, page_size=20,
    ).sessions[0]
    assert not invalid.prediction_eligible
    assert invalid.lag_features is None


def test_forecast_request_rejects_invalid_horizon_and_duplicate_sessions() -> None:
    experiment_id, session_id = uuid4(), uuid4()
    with pytest.raises(ValidationError):
        ForecastRequest(experiment_id=experiment_id, session_ids=[session_id, session_id])
    user = SimpleNamespace(id=uuid4(), role_id="data_scientist")
    with pytest.raises(HTTPException) as invalid_horizon:
        service.create_forecast(SimpleNamespace(), user, ForecastRequest(
            experiment_id=experiment_id, session_ids=[session_id], forecast_horizons=[2],
        ))
    assert invalid_horizon.value.detail["code"] == "INVALID_HORIZON"
    with pytest.raises(HTTPException) as invalid_origin:
        service.create_forecast(SimpleNamespace(), user, ForecastRequest(
            experiment_id=experiment_id, session_ids=[session_id], forecast_origin="ARBITRARY",
        ))
    assert invalid_origin.value.detail["code"] == "INVALID_FORECAST_ORIGIN"


def test_prediction_rejects_other_roles_and_missing_experiment() -> None:
    with pytest.raises(HTTPException) as denied:
        service.list_experiments(SimpleNamespace(), SimpleNamespace(role_id="business_user"))
    assert denied.value.status_code == 403
    db = SimpleNamespace()
    user = SimpleNamespace(id=uuid4(), role_id="data_scientist")
    original = service.repo.experiment
    try:
        service.repo.experiment = lambda *_: None
        with pytest.raises(HTTPException) as missing:
            service._experiment_scope(db, user, uuid4())
        assert missing.value.detail["code"] == "EXPERIMENT_NOT_FOUND"
    finally:
        service.repo.experiment = original


def test_forecast_history_includes_selected_session_filename(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    run = SimpleNamespace(
        id=uuid4(), experiment_id=uuid4(),
        session_snapshots=[{"session_id": str(session_id)}],
        session_count=1, requested_horizons=[1, 3, 5], status="COMPLETED",
        prediction_time_ms=12.5, created_at=datetime(2026, 11, 17, tzinfo=UTC),
    )
    monkeypatch.setattr(service.repo, "list_runs", lambda *_args, **_kwargs: (1, [(run, "Ex-05")]))
    monkeypatch.setattr(service, "_experiment_scope", lambda *_args: (None, []))
    monkeypatch.setattr(
        service.repo, "sessions_by_ids",
        lambda _db, ids: [SimpleNamespace(id=session_id, original_filename="recording-05.csv")]
        if session_id in ids else [],
    )

    response = service.forecast_history(
        SimpleNamespace(), SimpleNamespace(id=uuid4(), role_id="data_scientist"),
        experiment_id=None, session_id=None, status=None, created_from=None, created_to=None,
        page=1, page_size=20,
    )

    assert response.forecasts[0].sessions[0].session_id == session_id
    assert response.forecasts[0].sessions[0].original_filename == "recording-05.csv"


@pytest.mark.skipif(os.getenv("RUN_PREDICTION_POSTGRES_TESTS") != "1", reason="real PostgreSQL/artifacts opt-in")
def test_seven_prediction_apis_with_saved_artifacts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise all operations against the configured local PostgreSQL and saved model volume."""
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role_id == "data_scientist"))
        if user is None:
            pytest.skip("No Data Scientist account")
        user_id = user.id
        existing_run_ids = set(db.scalars(select(PredictionRun.id)))

    def db_override():
        with SessionLocal() as db:
            yield db

    def user_override():
        with SessionLocal() as db:
            return db.get(User, user_id)

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = user_override
    try:
        with TestClient(app) as client:
            listed = client.get("/api/prediction/experiments")
            assert listed.status_code == 200, listed.text
            assert listed.json()["experiments"]
            experiment = listed.json()["experiments"][0]
            assert set(experiment["model_ids"]) == {"1", "3", "5"}
            experiment_id = experiment["experiment_id"]
            sessions = client.get("/api/prediction/sessions", params={
                "experiment_id": experiment_id, "eligible_only": True,
            })
            assert sessions.status_code == 200, sessions.text
            assert sessions.json()["timestamp_timezone"] == "Europe/Athens"
            assert sessions.json()["total_records"] > 0
            session_id = sessions.json()["sessions"][0]["session_id"]
            payload = {"experiment_id": experiment_id, "session_ids": [session_id],
                       "forecast_horizons": [1, 3, 5], "forecast_origin": "LATEST_AVAILABLE"}
            forecast = client.post("/api/prediction/forecasts", json=payload)
            assert forecast.status_code == 201, forecast.text
            result = forecast.json()
            assert result["status"] == "COMPLETED"
            assert result["timestamp_timezone"] == "Europe/Athens"
            assert result["experiment_id"] == experiment_id
            assert result["results_by_session"][0]["lag_features"].keys() == {
                f"lag_{i}" for i in range(1, 6)
            }
            assert client.post("/api/prediction/forecasts", json=payload).json()["forecast_id"] == result["forecast_id"]
            forecast_id = result["forecast_id"]
            history = client.get("/api/prediction/forecasts", params={"experiment_id": experiment_id})
            assert history.status_code == 200
            assert any(item["forecast_id"] == forecast_id for item in history.json()["forecasts"])
            detail = client.get(f"/api/prediction/forecasts/{forecast_id}")
            assert detail.status_code == 200
            assert detail.json()["session_ids"] == [session_id]
            assert detail.json()["session_snapshots"][0]["forecast_origin_time"] == result["results_by_session"][0]["forecast_origin_time"]
            table = client.get(f"/api/prediction/forecasts/{forecast_id}/results", params={
                "session_id": session_id, "page_size": 2,
            })
            assert table.status_code == 200
            assert table.json()["total_records"] == 3
            assert len(table.json()["results"]) == 2
            assert table.json()["timestamp_timezone"] == "Europe/Athens"
            assert all(row["actual_vehicle_count"] is None for row in table.json()["results"])
            origin = datetime.fromisoformat(result["results_by_session"][0]["forecast_origin_time"])
            assert origin.utcoffset() == origin.astimezone(ZoneInfo("Europe/Athens")).utcoffset()
            for point in result["results_by_session"][0]["predictions"]:
                assert datetime.fromisoformat(point["forecast_timestamp"]) == origin + timedelta(minutes=point["horizon"])
                assert point["model_id"] == experiment["model_ids"][str(point["horizon"])]
            chart = client.get(f"/api/prediction/forecasts/{forecast_id}/chart", params={"session_id": session_id})
            assert chart.status_code == 200
            assert len(chart.json()["historical"]) == 5
            assert len(chart.json()["forecast"]) == 3
            assert chart.json()["timestamp_timezone"] == "Europe/Athens"
            assert chart.json()["historical"][-1]["timestamp"] == origin.isoformat()
            absent = client.post("/api/prediction/forecasts", json={
                **payload, "session_ids": [str(uuid4())],
            })
            assert absent.status_code == 404
            assert absent.json()["detail"]["code"] == "SESSION_NOT_FOUND"
            partial = client.post("/api/prediction/forecasts", json={
                **payload, "session_ids": [session_id, str(uuid4())],
            })
            assert partial.status_code == 201
            assert partial.json()["status"] == "PARTIAL"
            assert partial.json()["session_errors"][0]["code"] == "SESSION_NOT_FOUND"
            with monkeypatch.context() as patch:
                def missing_artifact(_forest):
                    raise HTTPException(409, "Saved artifact is missing")

                patch.setattr(service, "_load_forest", missing_artifact)
                missing_model = client.post("/api/prediction/forecasts", json=payload)
                assert missing_model.status_code == 409
                assert missing_model.json()["detail"]["code"] == "MODEL_ARTIFACT_MISSING"
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db:
            new_run_ids = set(db.scalars(select(PredictionRun.id))) - existing_run_ids
            if new_run_ids:
                db.execute(delete(PredictionRun).where(PredictionRun.id.in_(new_run_ids)))
                db.commit()
