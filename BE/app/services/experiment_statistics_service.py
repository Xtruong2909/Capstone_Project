"""Compute session, batch and equal-weight batch summary metrics on saved Test results."""

import math
from collections import defaultdict
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud import crud_experiment_statistics as repository
from app.models.user import User
from app.schemas.experiment_statistics import (
    BatchStatistics,
    ExperimentStatisticsResponse,
    ForecastHorizon,
    ForecastModel,
    SessionStatistics,
    StatisticsExperiment,
    StatisticsSession,
    SummaryStatistics,
)
from app.schemas.forecast_origin_analysis import ForecastOriginAnalysisResponse
from app.services.forecast_origin_analysis_service import get_forecast_origin_analysis


def list_origin_experiments(db: Session) -> list[StatisticsExperiment]:
    return [StatisticsExperiment(**row) for row in repository.list_statistics_experiments(db)]


def get_admin_forecast_origins(
    db: Session, user: User, experiment_id: UUID, *, group_id: UUID | None = None,
    session_id: UUID | None = None, origin_time: datetime | None = None,
) -> ForecastOriginAnalysisResponse:
    eligible = repository.list_statistics_experiments(db)
    if not any(row["experiment_id"] == experiment_id
        and (group_id is None or row["group_id"] == group_id) for row in eligible):
        raise HTTPException(404, "Completed Train/Test Traffic Flow experiment not found")
    # Reuse the same saved Test-window, lag and target verification as scientist analysis.
    return get_forecast_origin_analysis(
        db, user, experiment_id, session_id=session_id, origin_time=origin_time,
    )


def _scores(rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = sum(row["sample_count"] for row in rows)
    return {
        "sample_count": count,
        "mae": math.fsum(row["absolute_error_sum"] for row in rows) / count,
        "rmse": math.sqrt(math.fsum(row["squared_error_sum"] for row in rows) / count),
    }


def _best_runs_per_batch(
    available: list[dict[str, Any]], source: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Select one whole run by mean RF RMSE, then MAE, before display filters."""
    candidates: dict[UUID, list[dict[str, Any]]] = defaultdict(list)
    rf_rows: dict[UUID, dict[int, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list),
    )
    for row in available:
        candidates[row["group_id"]].append(row)
    for row in source:
        if row["model_type"] == "RANDOM_FOREST" and row["sample_count"] > 0:
            rf_rows[row["experiment_id"]][row["horizon"]].append(row)
    selected: list[dict[str, Any]] = []
    for runs in candidates.values():
        ranked: list[tuple[float, float, int, dict[str, Any]]] = []
        for order, run in enumerate(runs):
            horizons = rf_rows.get(run["experiment_id"], {})
            if not all(horizon in horizons for horizon in (1, 3, 5)):
                continue
            scores = [_scores(horizons[horizon]) for horizon in (1, 3, 5)]
            rmse = math.fsum(score["rmse"] for score in scores) / 3
            mae = math.fsum(score["mae"] for score in scores) / 3
            if math.isfinite(rmse) and math.isfinite(mae):
                ranked.append((rmse, mae, order, run))
        if ranked:
            # Repository order makes the newest run win an exact score tie.
            selected.append(min(ranked, key=lambda item: item[:3])[3])
        elif len(runs) == 1:
            # Preserve inspection of a sole legacy run with partial horizon data.
            selected.append(runs[0])
    return selected


def get_experiment_statistics(
    db: Session, *, group_id: UUID | None = None, experiment_id: UUID | None = None,
    session_id: UUID | None = None, model_type: ForecastModel | None = None,
    horizon: ForecastHorizon | None = None, page: int = 1, page_size: int = 20,
) -> ExperimentStatisticsResponse:
    options = repository.list_statistics_experiments(db)
    available = [row for row in options if group_id is None or row["group_id"] == group_id]
    if experiment_id is not None:
        selected = [row for row in available if row["experiment_id"] == experiment_id]
        if not selected:
            raise HTTPException(404, "Completed Train/Test Traffic Flow experiment not found")
        source = repository.aggregate_session_errors(db, [experiment_id])
    else:
        source = repository.aggregate_session_errors(
            db, [row["experiment_id"] for row in available],
        )
        selected = _best_runs_per_batch(available, source)
    experiments = {row["experiment_id"]: row for row in selected}
    source = [row for row in source if row["experiment_id"] in experiments]
    sessions = {
        row["session_id"]: StatisticsSession(
            session_id=row["session_id"], session_name=row["session_name"],
            group_id=experiments[row["experiment_id"]]["group_id"],
        ) for row in source
    }
    rows = [row for row in source
        if (session_id is None or row["session_id"] == session_id)
        and (model_type is None or row["model_type"] == model_type)
        and (horizon is None or row["horizon"] == horizon)]
    items: list[SessionStatistics] = []
    grouped: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        experiment = experiments[row["experiment_id"]]
        common = {key: experiment[key] for key in (
            "experiment_id", "experiment_name", "group_id", "group_name",
        )}
        items.append(SessionStatistics(**common,
            session_id=row["session_id"], session_name=row["session_name"],
            model_type=row["model_type"], horizon=row["horizon"], **_scores([row])))
        grouped[(row["experiment_id"], row["model_type"], row["horizon"])].append(row)
    batches: list[BatchStatistics] = []
    for (eid, model, minutes), values in grouped.items():
        experiment = experiments[eid]
        batches.append(BatchStatistics(
            **{key: experiment[key] for key in (
                "experiment_id", "experiment_name", "group_id", "group_name",
            )}, model_type=model, horizon=minutes,
            session_count=len({row["session_id"] for row in values}), **_scores(values),
        ))
    by_model: dict[tuple, list[BatchStatistics]] = defaultdict(list)
    for batch in batches:
        by_model[(batch.model_type, batch.horizon)].append(batch)
    summary = [SummaryStatistics(
        model_type=model, horizon=minutes, batch_count=len(values),
        session_count=sum(row.session_count for row in values),
        sample_count=sum(row.sample_count for row in values),
        mae=math.fsum(row.mae for row in values) / len(values),
        rmse=math.fsum(row.rmse for row in values) / len(values),
    ) for (model, minutes), values in by_model.items()]
    items.sort(key=lambda row: (
        row.group_name, row.session_name, row.horizon, row.model_type,
    ))
    batches.sort(key=lambda row: (row.group_name, row.horizon, row.model_type))
    total = len(items)
    page = min(page, max(1, math.ceil(total / page_size)))
    return ExperimentStatisticsResponse(
        selection_policy="explicit" if experiment_id is not None else "best_rf_mean_rmse_then_mae",
        experiments=[StatisticsExperiment(**row) for row in options],
        selected_experiment_ids=list(experiments),
        sessions=sorted(sessions.values(), key=lambda row: row.session_name),
        summary=sorted(summary, key=lambda row: (row.horizon, row.model_type)),
        batches=batches, items=items[(page-1)*page_size:page*page_size],
        total=total, page=page, page_size=page_size,
        batch_count=len({item.group_id for item in items}),
        experiment_count=len({item.experiment_id for item in items}),
        session_count=len({item.session_id for item in items}),
    )
