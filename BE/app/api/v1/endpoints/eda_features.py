from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database.database import get_db
from app.models.user import User
from app.schemas.eda import EdaJob
from app.schemas.eda_features import (
    FeatureFlowRequest,
    FeatureTrajectoryRequest,
    FixedInputStepsRequest,
    FlowDateSplit,
    FlowDateSplitMI,
    FlowDateSplitPearson,
    FlowDateSplitRedundancy,
    FlowDateSplitSpearman,
    FlowLagPage,
    SavedFeatureLine,
    TemporalAggregationRequest,
    TrafficExpandingSplitRequest,
    TrafficModelConfigurationRequest,
    TrafficPreprocessingRequest,
    TrafficTargetRequest,
    TrafficTuningRequest,
)
from app.schemas.validation_study import DateSplitRatios, EdaTrainingSplit
from app.services import (
    eda_features_service,
    eda_training_service,
    traffic_expanding_split,
    traffic_final_training,
    traffic_fixed_input_steps,
    traffic_model_configuration,
    traffic_model_evaluation,
    traffic_preprocessing,
    traffic_sample_alignment,
    traffic_target,
    traffic_temporal_aggregation,
    traffic_test_prediction,
    traffic_tuning,
)
from app.services.lag_rq1_summary_service import summary_csv

features_router = APIRouter(prefix="/{dataset_id}/files/{file_id}/features")


@features_router.get("/metadata")
def feature_metadata(dataset_id: UUID, file_id: UUID, session_id: UUID | None = None,
                     db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.metadata(db, user, dataset_id, file_id, session_id)


@features_router.post("/trajectories")
def feature_trajectories(dataset_id: UUID, file_id: UUID, request: FeatureTrajectoryRequest,
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.preview(db, user, dataset_id, file_id, request)


@features_router.put("/lines")
def feature_line(dataset_id: UUID, file_id: UUID, request: SavedFeatureLine,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.persist_line(db, user, dataset_id, file_id, request)


@features_router.post("/flow", response_model=EdaJob)
def feature_flow(dataset_id: UUID, file_id: UUID, request: FeatureFlowRequest,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> EdaJob:
    return eda_features_service.start_flow(db, user, dataset_id, file_id, request)


@features_router.delete("/lines")
def feature_delete_line(dataset_id: UUID, file_id: UUID, name: str = Query(min_length=1, max_length=100),
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    eda_features_service.delete_line(db, user, dataset_id, file_id, name)
    return {"deleted": True}


@features_router.get("/jobs/{job_id}", response_model=EdaJob)
def feature_status(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> EdaJob:
    return eda_features_service.status(db, user, dataset_id, file_id, job_id)


@features_router.get("/jobs/{job_id}/rows")
def feature_rows(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                 limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0),
                 session_id: UUID | None = None,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.page(db, user, dataset_id, file_id, job_id, limit, offset, session_id)


@features_router.get("/jobs/{job_id}/temporal")
def temporal_overview(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    return traffic_temporal_aggregation.overview(*traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id))


@features_router.post("/jobs/{job_id}/temporal/capture", response_model=EdaJob)
def temporal_capture(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaJob:
    return traffic_temporal_aggregation.capture(db, user, dataset_id, file_id, job_id)


@features_router.post("/jobs/{job_id}/temporal/{action}")
def temporal_action(
    dataset_id: UUID, file_id: UUID, action: Literal["validate", "run", "save"], request: TemporalAggregationRequest,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_temporal_aggregation.aggregate(job, folder, request, action)


@features_router.get("/jobs/{job_id}/fixed-input-steps")
def fixed_input_steps_source(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    return traffic_fixed_input_steps.available(*traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id))


@features_router.post("/jobs/{job_id}/fixed-input-steps/{action}")
def fixed_input_steps_action(
    dataset_id: UUID, file_id: UUID, action: Literal["validate", "run", "save", "saved"], request: FixedInputStepsRequest,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_fixed_input_steps.build(job, folder, request.input_steps, action)


@features_router.post("/jobs/{job_id}/traffic-target/{action}")
def traffic_target_action(
    dataset_id: UUID, file_id: UUID, action: Literal["validate", "build", "merge", "save"],
    request: TrafficTargetRequest, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_target.execute(job, folder, request, action)


@features_router.get("/jobs/{job_id}/traffic-alignment/{target_id}")
def sample_alignment_source(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_sample_alignment.execute(job, folder, target_id, "source")


@features_router.post("/jobs/{job_id}/traffic-alignment/{target_id}/{action}")
def sample_alignment_action(
    dataset_id: UUID, file_id: UUID, action: Literal["run", "save"], job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_sample_alignment.execute(job, folder, target_id, action)


@features_router.get("/jobs/{job_id}/traffic-expanding-split/{target_id}")
def expanding_split_source(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_expanding_split.execute(job, folder, target_id, "source")


@features_router.post("/jobs/{job_id}/traffic-expanding-split/{target_id}/{action}")
def expanding_split_action(
    dataset_id: UUID, file_id: UUID, action: Literal["validate", "run", "save"], request: TrafficExpandingSplitRequest,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_expanding_split.execute(job, folder, target_id, action, request)


@features_router.get("/jobs/{job_id}/traffic-preprocessing/{target_id}/{split_id}")
def traffic_preprocessing_source(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    target_id: str = Path(pattern=r"^[0-9a-f]{64}$"), split_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_preprocessing.execute(job, folder, target_id, split_id, "source")


@features_router.post("/jobs/{job_id}/traffic-preprocessing/{target_id}/{split_id}/{action}")
def traffic_preprocessing_action(
    dataset_id: UUID, file_id: UUID, action: Literal["validate", "run", "save"], request: TrafficPreprocessingRequest,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_preprocessing.execute(job, folder, target_id, split_id, action, request.method)


@features_router.get("/jobs/{job_id}/traffic-model-config/{target_id}/{split_id}/{method}")
def traffic_model_source(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_model_configuration.execute(job, folder, target_id, split_id, method, "source")


@features_router.post("/jobs/{job_id}/traffic-model-config/{target_id}/{split_id}/{method}/{action}")
def traffic_model_action(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"], action: Literal["validate", "save"],
    request: TrafficModelConfigurationRequest, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    target_id: str = Path(pattern=r"^[0-9a-f]{64}$"), split_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_model_configuration.execute(job, folder, target_id, split_id, method, action, request)


@features_router.get("/jobs/{job_id}/traffic-tuning/{target_id}/{split_id}/{method}/{config_id}")
def traffic_tuning_status(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$"), group: str | None = None,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    root, plan, _ = traffic_tuning.context(folder, job.id, target_id, split_id, method, config_id)
    if run_id is None:
        if group is not None:
            return {"details": traffic_tuning.candidates(plan, group)}
        return traffic_tuning.source(root, plan)
    return traffic_tuning.report(root, plan, run_id, group)


@features_router.post("/jobs/{job_id}/traffic-tuning/{target_id}/{split_id}/{method}/{config_id}/{operation}")
def traffic_tuning_action(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    operation: Literal["start", "stop", "resume", "save"], request: TrafficTuningRequest | None = None,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    root, plan, data = traffic_tuning.context(folder, job.id, target_id, split_id, method, config_id)
    if operation == "start" and request is not None:
        return {"id": traffic_tuning.start(root, plan, data, request.groups)}
    if operation != "start" and run_id is not None:
        return traffic_tuning.action(root, plan, data, run_id, operation)
    raise HTTPException(422, "Hãy chọn nhóm hoặc mã lượt hiệu chỉnh tương ứng.")


@features_router.get("/jobs/{job_id}/traffic-final/{target_id}/{split_id}/{method}/{config_id}/{run_id}")
def traffic_final_status(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    return traffic_final_training.status(traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id))


@features_router.post("/jobs/{job_id}/traffic-final/{target_id}/{split_id}/{method}/{config_id}/{run_id}/{operation}")
def traffic_final_action(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    operation: Literal["validate", "start", "stop", "resume", "ha", "per", "save"],
    request: TrafficTuningRequest | None = None,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    ctx = traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id)
    return traffic_final_training.action(ctx, job, folder, operation, request.groups if request else [])


@features_router.get("/jobs/{job_id}/traffic-test/{target_id}/{split_id}/{method}/{config_id}/{run_id}/{final_id}")
def traffic_test_prediction_source(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"), final_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    choice: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    ctx = traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id)
    return traffic_test_prediction.execute(job, folder, ctx, final_id, choice)


@features_router.post("/jobs/{job_id}/traffic-test/{target_id}/{split_id}/{method}/{config_id}/{run_id}/{final_id}")
def traffic_test_prediction_action(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"), final_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    choice: str = Query(max_length=64),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    ctx = traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id)
    return traffic_test_prediction.execute(job, folder, ctx, final_id, choice, run=True)


@features_router.get("/jobs/{job_id}/traffic-evaluation/{target_id}/{split_id}/{method}/{config_id}/{run_id}/{final_id}")
def traffic_evaluation_source(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"), final_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    ctx = traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id)
    return traffic_model_evaluation.execute(job, folder, ctx, final_id, "source")


@features_router.post("/jobs/{job_id}/traffic-evaluation/{target_id}/{split_id}/{method}/{config_id}/{run_id}/{final_id}/{action}")
def traffic_evaluation_action(
    dataset_id: UUID, file_id: UUID, method: Literal["none", "minmax", "standard"],
    action: Literal["validate", "run", "save"],
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), target_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    split_id: str = Path(pattern=r"^[0-9a-f]{64}$"), config_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    run_id: str = Path(pattern=r"^[0-9a-f]{32}$"), final_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    job, folder = traffic_temporal_aggregation.source(db, user, dataset_id, file_id, job_id)
    ctx = traffic_final_training.context(job, folder, target_id, split_id, method, config_id, run_id)
    return traffic_model_evaluation.execute(job, folder, ctx, final_id, action)


@features_router.get("/jobs/{job_id}/lags", response_model=FlowLagPage)
def feature_lags(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                 limit: int = Query(default=60, ge=1, le=200), offset: int = Query(default=0, ge=0),
                 session_id: UUID | None = None,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.lag_page(db, user, dataset_id, file_id, job_id, limit, offset, session_id)


@features_router.get("/jobs/{job_id}/date-split", response_model=FlowDateSplit)
def feature_date_split(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.dated_split(db, user, dataset_id, file_id, job_id)


@features_router.post("/jobs/{job_id}/training-split", response_model=EdaTrainingSplit)
def prepare_training_split(
    dataset_id: UUID, file_id: UUID, ratios: DateSplitRatios,
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaTrainingSplit:
    return eda_training_service.prepare_training_split(db, user, dataset_id, file_id, job_id, ratios)


@features_router.get("/jobs/{job_id}/date-split/pearson", response_model=FlowDateSplitPearson)
def feature_date_split_pearson(dataset_id: UUID, file_id: UUID,
                               job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                               db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.dated_split_correlation(db, user, dataset_id, file_id, job_id)


@features_router.get("/jobs/{job_id}/date-split/spearman", response_model=FlowDateSplitSpearman)
def feature_date_split_spearman(dataset_id: UUID, file_id: UUID,
                                job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                                db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.dated_split_correlation(db, user, dataset_id, file_id, job_id, "spearman")


@features_router.get("/jobs/{job_id}/date-split/mi", response_model=FlowDateSplitMI)
def feature_date_split_mi(dataset_id: UUID, file_id: UUID,
                          job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                          db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.dated_split_correlation(db, user, dataset_id, file_id, job_id, "mi")


@features_router.get("/jobs/{job_id}/date-split/redundancy", response_model=FlowDateSplitRedundancy)
def feature_date_split_redundancy(dataset_id: UUID, file_id: UUID,
                                  job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                                  db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    return eda_features_service.dated_split_redundancy(db, user, dataset_id, file_id, job_id)


@features_router.get("/jobs/{job_id}/date-split/rq1-summary", response_model=None)
def feature_rq1_summary(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                        k: int | None = Query(default=None, ge=1),
                        format: Literal["csv", "json"] | None = None,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict | JSONResponse | StreamingResponse:
    result = eda_features_service.dated_split_rq1(db, user, dataset_id, file_id, job_id, k)
    if format == "csv":
        return StreamingResponse(summary_csv(result), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="rq1-summary.csv"'})
    if format == "json":
        return JSONResponse(result, headers={"Content-Disposition": 'attachment; filename="rq1-summary.json"'})
    return result


@features_router.get("/jobs/{job_id}/csv")
def feature_csv(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                session_id: UUID | None = None,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> StreamingResponse:
    return StreamingResponse(eda_features_service.export(db, user, dataset_id, file_id, job_id, session_id),
                             media_type="text/csv", headers={"Content-Disposition": "attachment; filename=traffic-series.csv"})


@features_router.get("/jobs/{job_id}/parquet")
def feature_parquet(dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
                    session_id: UUID | None = None,
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> StreamingResponse:
    return StreamingResponse(eda_features_service.export_parquet(db, user, dataset_id, file_id, job_id, session_id),
                             media_type="application/vnd.apache.parquet",
                             headers={"Content-Disposition": "attachment; filename=traffic-series.parquet"})
