"""Admin-only statistics across completed manual Train/Test flow experiments."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.database.database import get_db
from app.models.user import User
from app.schemas.experiment_statistics import (
    ExperimentStatisticsResponse,
    ForecastHorizonQuery,
    ForecastModel,
    StatisticsExperiment,
)
from app.schemas.forecast_origin_analysis import ForecastOriginAnalysisResponse
from app.services.experiment_statistics_service import (
    get_admin_forecast_origins,
    get_experiment_statistics,
    list_origin_experiments,
)

router = APIRouter(dependencies=[Depends(require_admin)])


@router.get("/experiments", response_model=list[StatisticsExperiment])
def origin_experiments(db: Annotated[Session, Depends(get_db)]) -> list[StatisticsExperiment]:
    return list_origin_experiments(db)


@router.get("/forecast-origins", response_model=ForecastOriginAnalysisResponse)
def forecast_origins(
    db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(require_admin)],
    experiment_id: UUID, group_id: UUID | None = None,
    session_id: UUID | None = None, origin_time: datetime | None = None,
) -> ForecastOriginAnalysisResponse:
    return get_admin_forecast_origins(
        db, user, experiment_id, group_id=group_id,
        session_id=session_id, origin_time=origin_time,
    )


@router.get("", response_model=ExperimentStatisticsResponse)
def statistics(
    db: Annotated[Session, Depends(get_db)], group_id: UUID | None = None,
    experiment_id: UUID | None = None, session_id: UUID | None = None,
    model_type: ForecastModel | None = None, horizon: ForecastHorizonQuery | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
) -> ExperimentStatisticsResponse:
    return get_experiment_statistics(
        db, group_id=group_id, experiment_id=experiment_id, session_id=session_id,
        model_type=model_type, horizon=horizon, page=page, page_size=page_size,
    )
