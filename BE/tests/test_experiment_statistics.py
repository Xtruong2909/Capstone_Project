import math
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.v1.endpoints import experiment_statistics as api
from app.core.deps import get_current_user
from app.crud import crud_experiment_statistics as repository
from app.database.database import get_db
from app.services import experiment_statistics_service as service


def experiment(group_id=None, name='Batch 01', days=0):
    return {'experiment_id': uuid4(), 'experiment_name': 'Ex-01',
        'group_id': group_id or uuid4(), 'group_name': name,
        'created_at': datetime(2026, 1, 1, tzinfo=UTC)+timedelta(days=days)}


def errors(run, session_id=None, count=1, absolute=2., squared=4., model='RANDOM_FOREST', horizon=1):
    return {'experiment_id': run['experiment_id'], 'session_id': session_id or uuid4(),
        'session_name': '20181024_d1_0800_0830.csv', 'sample_count': count,
        'absolute_error_sum': absolute, 'squared_error_sum': squared, 'model_type': model, 'horizon': horizon}


def setup_repository(monkeypatch, experiments, rows):
    monkeypatch.setattr(repository, 'list_statistics_experiments', lambda db: experiments)
    def aggregate(db, ids):
        return [row for row in rows if row['experiment_id'] in ids]
    monkeypatch.setattr(repository, 'aggregate_session_errors', aggregate)


def test_batch_metrics_use_prediction_counts_and_summary_weights_batches_equally(monkeypatch):
    first, second = experiment(), experiment(name='Batch 02')
    rows = [errors(first, count=1, absolute=10, squared=100),
            errors(first, count=9, absolute=0, squared=0),
            errors(second, count=2, absolute=8, squared=32)]
    setup_repository(monkeypatch, [first, second], rows)
    result = service.get_experiment_statistics(None)
    batch = next(item for item in result.batches if item.group_id == first['group_id'])
    assert batch.mae == 1
    assert batch.rmse == pytest.approx(math.sqrt(10))
    summary = result.summary[0]
    assert summary.mae == 2.5  # mean of batch MAEs 1 and 4, not pooled 18/12
    assert summary.rmse == pytest.approx((math.sqrt(10)+4)/2)
    assert summary.sample_count == 12
    assert summary.batch_count == 2
    assert result.session_count == 3


def test_lower_error_older_run_is_selected_and_explicit_selection_is_preserved(monkeypatch):
    newest = experiment(days=1)
    older = experiment(group_id=newest['group_id'])
    rows = [errors(run, horizon=horizon, absolute=score, squared=score**2)
        for run, score in [(newest, 9), (older, 2)] for horizon in [1, 3, 5]]
    setup_repository(monkeypatch, [newest, older], rows)
    result = service.get_experiment_statistics(None)
    assert result.selected_experiment_ids == [older['experiment_id']]
    assert result.summary[0].mae == 2
    assert result.selection_policy == 'best_rf_mean_rmse_then_mae'
    explicit = service.get_experiment_statistics(None, experiment_id=newest['experiment_id'])
    assert explicit.summary[0].mae == 9
    assert explicit.selection_policy == 'explicit'


def test_selection_uses_all_rf_horizons_before_display_filters(monkeypatch):
    newest = experiment(days=1)
    older = experiment(group_id=newest['group_id'])
    rows = [errors(run, horizon=horizon, absolute=score, squared=score**2)
        for run, scores in [(newest, [1, 10, 10]), (older, [4, 4, 4])]
        for horizon, score in zip([1, 3, 5], scores)]
    rows.extend(errors(run, model='PERSISTENCE', horizon=1, absolute=score, squared=score**2)
        for run, score in [(newest, 1), (older, 20)])
    setup_repository(monkeypatch, [newest, older], rows)
    result = service.get_experiment_statistics(None, model_type='PERSISTENCE', horizon=1)
    assert result.selected_experiment_ids == [older['experiment_id']]
    assert result.summary[0].mae == 20
    assert {row.experiment_id for row in result.batches} == {older['experiment_id']}


def test_selection_ties_use_mae_then_newest_and_ignore_incomplete_candidates(monkeypatch):
    newest = experiment(days=2)
    older = experiment(group_id=newest['group_id'], days=1)
    incomplete = experiment(group_id=newest['group_id'], days=3)
    rows = [errors(run, horizon=horizon, absolute=mae, squared=16)
        for run, mae in [(newest, 3), (older, 2)] for horizon in [1, 3, 5]]
    rows.append(errors(incomplete, absolute=0, squared=0))
    setup_repository(monkeypatch, [incomplete, newest, older], rows)
    assert service.get_experiment_statistics(None).selected_experiment_ids == [older['experiment_id']]
    for row in rows:
        if row['experiment_id'] == newest['experiment_id']:
            row['absolute_error_sum'] = 2
    assert service.get_experiment_statistics(None).selected_experiment_ids == [newest['experiment_id']]


def test_filters_pagination_and_summary_are_based_on_all_matching_rows(monkeypatch):
    run = experiment()
    session = uuid4()
    rows = [errors(run, session_id=session, model=model, horizon=horizon)
            for model in ['RANDOM_FOREST', 'PERSISTENCE', 'HISTORICAL_AVERAGE'] for horizon in [1, 3, 5]]
    rows.append(errors(run, horizon=3, absolute=5, squared=25))
    setup_repository(monkeypatch, [run], rows)
    result = service.get_experiment_statistics(None, session_id=session, horizon=3, page_size=1)
    assert result.total == 3
    assert len(result.items) == 1
    assert len(result.summary) == 3  # summary is not limited to the displayed page
    assert result.session_count == 1
    specific = service.get_experiment_statistics(None, model_type='PERSISTENCE', horizon=5, page=99)
    assert specific.total == 1 and specific.page == 1
    assert specific.items[0].horizon == 5


def test_empty_results_and_cross_batch_experiment_are_handled(monkeypatch):
    run = experiment()
    setup_repository(monkeypatch, [run], [])
    result = service.get_experiment_statistics(None)
    assert result.items == result.summary == result.batches == []
    assert result.session_count == result.batch_count == 0
    with pytest.raises(HTTPException) as caught:
        service.get_experiment_statistics(None, group_id=uuid4(), experiment_id=run['experiment_id'])
    assert caught.value.status_code == 404


def test_repository_excludes_validation_final_models_legacy_counts_and_unfinished_runs():
    db = MagicMock()
    db.execute.return_value.mappings.return_value = []
    repository.list_statistics_experiments(db)
    query = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}))
    assert "purpose = 'STANDARD'" in query
    assert "status = 'COMPLETED'" in query
    assert "'line_crossings_per_minute'" in query
    assert "'VALIDATION'" not in query  # only TEST is admitted, even if a row has a STANDARD split
    assert "'TEST'" in query
    assert 'NOT LIKE' in query and 'frozen validation selection;' in query
    assert 'prediction_rows' not in query


def test_sql_recomputes_errors_from_actual_and_predicted_values():
    db = MagicMock()
    db.execute.return_value.mappings.return_value = []
    repository.aggregate_session_errors(db, [uuid4()])
    query = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert 'predicted_vehicle_count - model_training_forecast_results.actual_vehicle_count' in query
    assert 'GROUP BY' in query and 'session_id' in query and 'horizon' in query


def test_endpoint_is_admin_only_and_validates_filters(monkeypatch):
    app = FastAPI()
    app.include_router(api.router, prefix='/statistics')
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role_id='data_scientist')
    setup_repository(monkeypatch, [], [])
    with TestClient(app) as client:
        assert client.get('/statistics').status_code == 403
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role_id='admin')
        response = client.get('/statistics?horizon=1&page_size=20')
        assert response.status_code == 200, response.text
        assert response.json()['evaluation_subset'] == 'TEST'
        assert client.get('/statistics?horizon=2').status_code == 422
        assert client.get('/statistics?page_size=1000').status_code == 422


def test_admin_origins_reject_ineligible_or_cross_batch_experiments(monkeypatch):
    run = experiment()
    setup_repository(monkeypatch, [run], [])
    delegated = MagicMock(return_value='verified')
    monkeypatch.setattr(service, 'get_forecast_origin_analysis', delegated)
    user = SimpleNamespace(role_id='admin')
    session_id = uuid4()
    origin = datetime(2018, 11, 1, 6, 5, tzinfo=UTC)
    result = service.get_admin_forecast_origins(None, user, run['experiment_id'],
        group_id=run['group_id'], session_id=session_id, origin_time=origin)
    assert result == 'verified'
    delegated.assert_called_once_with(None, user, run['experiment_id'],
        session_id=session_id, origin_time=origin)
    for eid, group_id in [(uuid4(), run['group_id']), (run['experiment_id'], uuid4())]:
        with pytest.raises(HTTPException) as caught:
            service.get_admin_forecast_origins(None, user, eid, group_id=group_id)
        assert caught.value.status_code == 404
    assert delegated.call_count == 1


def test_admin_origin_routes_validate_access_and_query(monkeypatch):
    app = FastAPI()
    app.include_router(api.router, prefix='/statistics')
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role_id='data_scientist')
    run = experiment()
    setup_repository(monkeypatch, [run], [])
    with TestClient(app) as client:
        for path in ['/statistics/experiments', '/statistics/forecast-origins']:
            assert client.get(path).status_code == 403
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role_id='admin')
        response = client.get('/statistics/experiments')
        assert response.status_code == 200
        assert response.json()[0]['experiment_id'] == str(run['experiment_id'])
        assert client.get('/statistics/forecast-origins').status_code == 422
        assert client.get('/statistics/forecast-origins?experiment_id=invalid').status_code == 422
        assert client.get(f"/statistics/forecast-origins?experiment_id={uuid4()}").status_code == 404
