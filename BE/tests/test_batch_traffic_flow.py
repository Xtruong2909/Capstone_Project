from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.v1.endpoints import batch_traffic_flow as api
from app.core.deps import get_current_user
from app.crud.crud_traffic_flow_preview import SessionSource
from app.database.database import get_db
from app.schemas.traffic_flow_preview import CountingLine, FlowMinute, FlowPreviewResult, GeoPoint
from app.services import batch_traffic_flow_service as flow
from app.services import ds_temporal_aggregation_service as temporal
from app.services import traffic_flow_preview_service as preview
from app.services.lag_window_service import VehicleObservation, build_training_windows

LINE = CountingLine(a=GeoPoint(lat=38, lng=23.7), b=GeoPoint(lat=38, lng=23.7002))
START = datetime(2018, 10, 24, 8, tzinfo=UTC)


def result(session_id, *, overlap=True, partial_minute=None):
    return FlowPreviewResult(session_id=session_id, line=LINE, algorithm_version='test',
        line_intersects_observed_extent=overlap, total_crossings=55, rejected_segments=0,
        examples=[], computation_ms=1, minutes=[FlowMinute(
            timestamp=(START+timedelta(minutes=i)).isoformat(), vehicle_count=1000+i,
            a_to_b=i, b_to_a=1, crossings=i+1, traffic_flow=float(i+1) if i != partial_minute else None,
            complete=i != partial_minute, mean_speed_kmh=30,
        ) for i in range(10)])


def test_saved_flow_builds_targets_from_passages_instead_of_area_counts():
    session_id, dataset_id, job_id = uuid4(), uuid4(), uuid4()
    rows = flow.flow_training_rows(result(session_id), job_id=job_id, file_id=uuid4())
    job = SimpleNamespace(job_metadata={'measurement': flow.FLOW_MEASUREMENT})
    observations = [VehicleObservation(dataset_id, session_id, row.time_bucket,
        flow.training_measurement(row, job)) for row in rows]
    windows = build_training_windows(observations)
    assert len(windows) == 1
    assert windows[0].lags == (5, 4, 3, 2, 1)
    assert windows[0].targets == (6, 8, 10)
    assert rows[0].vehicle_count == 1000
    assert rows[0].mean_speed == 30  # source km/h must not be multiplied by 3.6


def test_partial_minute_stays_a_gap_and_cannot_form_a_training_window():
    session_id, dataset_id = uuid4(), uuid4()
    rows = flow.flow_training_rows(result(session_id, partial_minute=4), job_id=uuid4(), file_id=uuid4())
    assert len(rows) == 9
    observations = [VehicleObservation(dataset_id, session_id, row.time_bucket, int(row.traffic_flow)) for row in rows]
    assert not build_training_windows(observations)


def test_outside_extent_is_rejected_rather_than_saved_as_zero():
    with pytest.raises(ValueError, match='A–B'):
        flow.flow_training_rows(result(uuid4(), overlap=False), job_id=uuid4(), file_id=uuid4())


def test_cross_batch_session_and_wrong_role_are_rejected():
    with pytest.raises(HTTPException) as caught:
        flow.select_batch_source([], uuid4())
    assert caught.value.status_code == 404
    with pytest.raises(HTTPException) as caught:
        flow.accessible_batch_sources(None, SimpleNamespace(role_id='business_user'), uuid4())
    assert caught.value.status_code == 403


def test_legacy_measurements_remain_legacy_and_invalid_flow_is_not_reused():
    row = SimpleNamespace(vehicle_count=123, traffic_flow=None, eligible_for_training=True)
    assert flow.training_measurement(row, SimpleNamespace(job_metadata={})) == 123
    with pytest.raises(ValueError):
        flow.training_measurement(row, SimpleNamespace(job_metadata={'measurement': flow.FLOW_MEASUREMENT}))


def test_flow_worker_keeps_session_boundaries_and_line_when_persisting(monkeypatch, tmp_path):
    path = tmp_path/'sessions.parquet'
    pq.write_table(pa.table({'track_id': [1, 1, 1, 1]}), path)
    sessions = [SimpleNamespace(id=uuid4(), original_filename='20181024_d1_0800_0830.csv') for _ in range(2)]
    job = SimpleNamespace(id=uuid4(), dataset_file_id=uuid4(),
        job_metadata={'counting_line': LINE.model_dump()}, completed_sessions=0,
        failed_sessions=0, records_created=0, total_sessions=2)
    statuses = {session.id: SimpleNamespace(status='QUEUED') for session in sessions}
    captured, saved = [], []
    monkeypatch.setattr(temporal, '_normalized_path', lambda _: path)
    monkeypatch.setattr(temporal, '_session_row_counts', lambda *args: [2, 2])
    def calculate(db, session_id, line, *, source):
        captured.append((source.session_id, source.offset, source.count, line))
        return result(session_id)
    monkeypatch.setattr(preview, 'calculate_preview', calculate)
    monkeypatch.setattr(temporal.repo, 'save_temporal_session_result', lambda db, status, rows: saved.extend(rows))
    temporal._run_flow_sessions(MagicMock(), job, sessions, statuses, None, None)
    assert [(item[0], item[1], item[2]) for item in captured] == [(sessions[0].id, 0, 2), (sessions[1].id, 2, 2)]
    assert all(item[3] == LINE for item in captured)
    assert job.status == 'COMPLETED'
    assert job.completed_sessions == 2 and job.records_created == 20
    assert {row.recording_session_id for row in saved} == {str(s.id) for s in sessions}


def test_latest_flow_run_never_falls_back_to_old_area_counts_or_old_line(monkeypatch):
    group_id, dataset_id = uuid4(), uuid4()
    old = SimpleNamespace(id=uuid4(), status='COMPLETED', job_metadata={})
    new = SimpleNamespace(id=uuid4(), status='PROCESSING', job_metadata={'measurement': flow.FLOW_MEASUREMENT})
    monkeypatch.setattr(temporal.crud_dataset, 'get_dataset_group_by_id', lambda *args: object())
    monkeypatch.setattr(temporal.crud_dataset, 'list_group_datasets', lambda *args: [SimpleNamespace(id=dataset_id)])
    monkeypatch.setattr(temporal.repo, 'list_group_temporal_roots', lambda *args: [old, new])
    monkeypatch.setattr(temporal, 'temporal_job_visible', lambda *args: True)
    monkeypatch.setattr(temporal, '_accessible_group_jobs', lambda db, user, root: [root])
    monkeypatch.setattr(temporal, '_group_session_results', lambda *args: [])
    monkeypatch.setattr(temporal, 'serialize_group_aggregation_run', lambda jobs, results: jobs[0])
    selected = temporal.get_latest_group_temporal_aggregation(None, SimpleNamespace(id=uuid4(), role_id='admin'), group_id,
        measurement=flow.FLOW_MEASUREMENT)
    assert selected is new


def test_authenticated_api_uses_requested_batch_and_rejects_foreign_session(monkeypatch):
    group_id, session_id, other_id = uuid4(), uuid4(), uuid4()
    source = SessionSource(session_id, 'batch dataset', 'session.csv', 'unused', 0, 10)
    selected_groups = []
    def sources(db, user, selected_group):
        selected_groups.append(selected_group)
        return 'Batch 06', [source]
    monkeypatch.setattr(api, 'accessible_batch_sources', sources)
    monkeypatch.setattr(api, 'calculate_preview', lambda db, sid, line, *, source: result(sid))
    app = FastAPI()
    app.include_router(api.router, prefix='/flow')
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role_id='data_scientist')
    client = TestClient(app)
    success = client.post(f'/flow/groups/{group_id}/calculate',
        json={'session_id': str(session_id), 'line': LINE.model_dump()})
    foreign = client.post(f'/flow/groups/{group_id}/calculate',
        json={'session_id': str(other_id), 'line': LINE.model_dump()})
    assert success.status_code == 200 and success.json()['session_id'] == str(session_id)
    assert foreign.status_code == 404
    assert selected_groups == [group_id, group_id]


def test_batch_api_always_requires_authentication():
    app = FastAPI()
    app.include_router(api.router, prefix='/flow')
    app.dependency_overrides[get_db] = lambda: None
    def unauthenticated():
        raise HTTPException(401, 'Sign in required')
    app.dependency_overrides[get_current_user] = unauthenticated
    assert TestClient(app).get(f'/flow/groups/{uuid4()}').status_code == 401
