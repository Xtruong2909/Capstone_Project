from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.traffic import TrafficAggregationJob, TrafficTimeSeries


def published_sources(db: Session, file_id: UUID) -> list[tuple]:
    return list(db.execute(
        select(TrafficAggregationJob.id, TrafficTimeSeries.roi_identifier)
        .join(TrafficTimeSeries, TrafficTimeSeries.aggregation_id == TrafficAggregationJob.id)
        .where(TrafficAggregationJob.dataset_file_id == file_id,
               TrafficAggregationJob.status == "completed",
               TrafficTimeSeries.dataset_file_id == file_id,
               TrafficTimeSeries.aggregation_interval == 60,
               TrafficTimeSeries.traffic_flow.is_not(None),
               TrafficTimeSeries.eligible_for_training.is_(True))
        .distinct()
    ))


def published_minutes(db: Session, file_id: UUID, aggregation_id: UUID, location: str,
                      sessions: list[str]) -> list[TrafficTimeSeries]:
    return list(db.scalars(select(TrafficTimeSeries)
        .join(TrafficAggregationJob, TrafficTimeSeries.aggregation_id == TrafficAggregationJob.id)
        .where(
        TrafficAggregationJob.dataset_file_id == file_id,
        TrafficAggregationJob.status == "completed",
        TrafficTimeSeries.dataset_file_id == file_id,
        TrafficTimeSeries.aggregation_id == aggregation_id,
        TrafficTimeSeries.roi_identifier == location,
        TrafficTimeSeries.aggregation_interval == 60,
        TrafficTimeSeries.recording_session_id.in_(sessions),
    ).order_by(TrafficTimeSeries.recording_session_id, TrafficTimeSeries.time_bucket)))
