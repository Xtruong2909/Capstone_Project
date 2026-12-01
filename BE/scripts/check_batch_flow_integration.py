"""Exercise real local batch data inside a PostgreSQL transaction that is rolled back."""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.database import SessionLocal, engine
from app.models.dataset import DatasetGroup
from app.models.traffic import TrafficAggregationJob
from app.models.user import User
from app.schemas.lag_feature import LagGenerationRequest
from app.schemas.traffic_aggregation import GroupTemporalAggregationRequest
from app.services.batch_traffic_flow_service import (
    FLOW_MEASUREMENT,
    accessible_batch_sources,
    training_measurement,
)
from app.services.ds_temporal_aggregation_service import (
    create_group_temporal_aggregation,
    get_latest_group_temporal_aggregation,
    run_group_temporal_aggregation,
)
from app.services.lag_feature_service import generate_lag_features
from app.services.traffic_flow_preview_service import calculate_preview, get_preview_source


def main() -> None:
    created_ids = []
    report = {}
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            admin = db.scalars(select(User).where(User.role_id == "admin")).first()
            group = db.scalars(select(DatasetGroup).where(DatasetGroup.name == "Batch 01")).one()
            name, sources = accessible_batch_sources(db, admin, group.id)
            source = get_preview_source(db, None, sources=sources, batch_name=name)
            jobs, _ = create_group_temporal_aggregation(db, admin, GroupTemporalAggregationRequest(
                group_id=group.id, counting_line=source.suggested_line,
            ))
            created_ids = [job.id for job in jobs]
            print("Checking saved Traffic Flow for all Batch 01 sessions...", flush=True)
            run_group_temporal_aggregation(
                db_session_factory=lambda: Session(bind=connection, join_transaction_mode="create_savepoint"),
                aggregation_id=jobs[0].id,
            )
            db.expire_all()
            saved = get_latest_group_temporal_aggregation(db, admin, group.id, measurement=FLOW_MEASUREMENT)
            assert saved.aggregation_id == jobs[0].id and saved.status == "COMPLETED", saved
            assert saved.completed_sessions == len(sources)
            generation = generate_lag_features(db, admin, LagGenerationRequest(aggregation_id=jobs[0].id))
            assert generation.status == "COMPLETED" and generation.sample_count > 0, generation
            from app.crud.crud_lag_feature import list_aggregation_bins

            bins = list_aggregation_bins(db, jobs)
            assert all(training_measurement(row, job) == int(row.traffic_flow) for row, job in bins)
            assert any(row.vehicle_count != int(row.traffic_flow) for row, _ in bins)
            report.update(batch=name, sessions=saved.completed_sessions, saved_minutes=len(bins),
                lag_samples=generation.sample_count, measurement=generation.configuration["measurement"])
            # Verify the largest available local session, beyond the old 4M preview limit.
            group3 = db.scalars(select(DatasetGroup).where(DatasetGroup.name == "Batch 03")).first()
            if group3:
                name3, sources3 = accessible_batch_sources(db, admin, group3.id)
                largest = max(sources3, key=lambda item: item.count)
                print(f"Checking {name3}: {largest.count} trajectory points...", flush=True)
                map3 = get_preview_source(db, largest.session_id, sources=sources3, batch_name=name3)
                flow3 = calculate_preview(db, largest.session_id, map3.suggested_line, source=largest)
                assert map3.batch_name == name3 and flow3.session_id == largest.session_id
                report.update(second_batch=name3, large_session_points=largest.count,
                    large_session_minutes=len(flow3.minutes), large_session_crossings=flow3.total_crossings)
        finally:
            db.close()
            transaction.rollback()
    with SessionLocal() as check:
        assert not check.scalars(select(TrafficAggregationJob).where(TrafficAggregationJob.id.in_(created_ids))).all()
    report["test_writes_rolled_back"] = True
    print(json.dumps(report, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
