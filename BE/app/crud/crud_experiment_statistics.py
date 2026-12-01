"""Bounded projections and SQL aggregation; never load prediction JSON blobs."""

from typing import Any
from uuid import UUID

from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.models.dataset import Dataset, DatasetGroup, RecordingSession
from app.models.lag_feature import LagFeatureGeneration, LagFeatureSplit
from app.models.model_training import ModelTrainingExperiment, ModelTrainingForecastResult
from app.models.traffic import TrafficAggregationJob


def list_statistics_experiments(db: Session) -> list[dict[str, Any]]:
    experiment = ModelTrainingExperiment
    group_id = func.coalesce(
        cast(TrafficAggregationJob.job_metadata["group_id"].as_string(), Dataset.group_id.type),
        Dataset.group_id,
    )
    statement = (
        select(
            experiment.id.label("experiment_id"), experiment.name.label("experiment_name"),
            experiment.created_at, DatasetGroup.id.label("group_id"),
            DatasetGroup.name.label("group_name"),
        )
        .join(LagFeatureSplit, LagFeatureSplit.id == experiment.lag_feature_split_id)
        .join(LagFeatureGeneration, LagFeatureGeneration.id == LagFeatureSplit.feature_generation_id)
        .join(TrafficAggregationJob, TrafficAggregationJob.id == LagFeatureGeneration.aggregation_id)
        .join(Dataset, Dataset.id == TrafficAggregationJob.dataset_id)
        .join(DatasetGroup, DatasetGroup.id == group_id)
        .where(
            experiment.status == "COMPLETED", LagFeatureSplit.purpose == "STANDARD",
            TrafficAggregationJob.job_metadata["measurement"].as_string()
            == "line_crossings_per_minute",
            func.coalesce(experiment.evaluation["evaluation_subset"].as_string(), "TEST") == "TEST",
            ~func.coalesce(experiment.evaluation["evaluation_policy"].as_string(), "").like(
                "frozen validation selection;%",
            ),
        )
        .order_by(
            DatasetGroup.name, experiment.created_at.desc(), experiment.id.desc(),
        )
    )
    return [dict(row) for row in db.execute(statement).mappings()]


def aggregate_session_errors(db: Session, experiment_ids: list[UUID]) -> list[dict[str, Any]]:
    if not experiment_ids:
        return []
    prediction = ModelTrainingForecastResult
    # Legacy database column names store the actual flow for line-based jobs.
    # Recalculate from actual/predicted values rather than rounded display scores.
    error = prediction.predicted_vehicle_count - prediction.actual_vehicle_count
    statement = (
        select(
            prediction.experiment_id, prediction.session_id,
            RecordingSession.original_filename.label("session_name"),
            prediction.model_type, prediction.horizon,
            func.count().label("sample_count"),
            func.sum(func.abs(error)).label("absolute_error_sum"),
            func.sum(error * error).label("squared_error_sum"),
        )
        .join(RecordingSession, RecordingSession.id == prediction.session_id)
        .where(prediction.experiment_id.in_(experiment_ids))
        .group_by(
            prediction.experiment_id, prediction.session_id, RecordingSession.original_filename,
            prediction.model_type, prediction.horizon,
        )
    )
    return [dict(row) for row in db.execute(statement).mappings()]
