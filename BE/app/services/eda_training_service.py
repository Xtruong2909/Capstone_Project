"""Make saved pNEUMA EDA lag rows available to the existing validation workflow."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.crud import crud_eda_features as snapshots
from app.crud import crud_train_test_splits as splits
from app.models.lag_feature import LagFeatureGeneration, LagFeatureSample
from app.models.traffic import TrafficAggregationJob
from app.models.user import User
from app.schemas.validation_study import DateSplitRatios, EdaTrainingSplit
from app.services import eda_features_service as features
from app.services.validation_study_service import build_validation_plans, summarize_partitions


def prepare_training_split(
    db: Session, user: User, dataset_id: UUID, file_id: UUID, job_id: str, ratios: DateSplitRatios,
) -> EdaTrainingSplit:
    job, folder, dataset, entries = features.saved_pneuma_training_flow(db, user, dataset_id, file_id, job_id)
    sessions = {entry["id"]: entry for entry in entries}
    if set(map(str, job.session_ids)) != sessions.keys():
        raise HTTPException(422, "Complete EDA for all recordings in the batch before splitting")

    generation_id = uuid5(NAMESPACE_URL, f"eda-training-v1:{user.id}:{file_id}:{job.id}:{job.version}")
    generation = snapshots.lock_training_snapshot(db, generation_id)
    if generation is None:
        if not features._archive_path(folder, job.id).is_file():
            raise HTTPException(404, "Saved EDA lag data is missing; regenerate the feature results")
        samples = []
        for row in features._flow_lag_samples(features._rows(folder, job.id)):
            values = [*row["lags"], *row["targets"]]
            if any(value != int(value) for value in values):
                raise HTTPException(422, "Traffic flow must contain whole vehicle counts")
            session = sessions[row["session_id"]]
            try:
                timestamp = datetime.fromisoformat(row["timestamp"])
                if timestamp.utcoffset() is None:
                    raise ValueError("Missing timezone")
            except ValueError as exc:
                raise HTTPException(422, "Training requires absolute recording timestamps") from exc
            lags = {f"lag_{index}": int(value) for index, value in enumerate(row["lags"], 1)}
            targets = {f"target_h{horizon}": int(value) for horizon, value in zip(features.HORIZONS, row["targets"], strict=True)}
            samples.append(LagFeatureSample(
                generation_id=generation_id, aggregation_id=generation_id,
                dataset_id=UUID(session.get("dataset_id", str(dataset_id))),
                session_id=UUID(session["id"]), timestamp=timestamp, **lags, **targets,
            ))
        if not samples:
            raise HTTPException(422, "No valid EDA lag samples are available")
        now = datetime.now(UTC)
        source_files = sorted({(entry.get("dataset_id", str(dataset_id)), entry.get("file_id", str(file_id)))
                               for entry in entries})
        snapshots.add_training_snapshot(db, TrafficAggregationJob(
            id=generation_id, dataset_id=dataset_id, dataset_file_id=file_id,
            aggregation_interval=60, roi_identifier="EDA_LAG_SNAPSHOT", status="COMPLETED",
            progress_percent=100, completed_at=now,
            job_metadata={"workflow": "eda_lag_snapshot", "created_by": str(user.id)},
        ), LagFeatureGeneration(
            id=generation_id, aggregation_id=generation_id, configuration_hash=job.id,
            configuration={"source": "eda_lag_snapshot", "job_id": job.id,
                           "owner_id": str(user.id), "source_files": source_files},
            status="COMPLETED", completed_at=now, sample_count=len(samples),
            warning="Samples imported from the saved EDA flow result",
        ), samples)
    records = splits.list_generation_samples(db, generation_id)
    if any(day is None for _, day in records):
        raise HTTPException(422, "Training requires a recording date for every sampled session")
    inner, final = build_validation_plans(records, "DAY_BASED", ratios.train_ratio, ratios.validation_ratio)
    db.commit()
    return EdaTrainingSplit(feature_generation_id=generation_id, group_id=dataset.group_id,
                            partitions=summarize_partitions(inner, final))
