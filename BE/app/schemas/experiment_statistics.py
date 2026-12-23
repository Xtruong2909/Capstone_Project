"""Read-only Test statistics for manual Traffic Flow experiments."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field

ForecastModel = Literal["RANDOM_FOREST", "PERSISTENCE", "HISTORICAL_AVERAGE"]
ForecastHorizon = Literal[1, 3, 5]
ForecastHorizonQuery = Annotated[ForecastHorizon, BeforeValidator(int)]


class StatisticsExperiment(BaseModel):
    experiment_id: UUID
    experiment_name: str
    group_id: UUID
    group_name: str
    created_at: datetime


class StatisticsSession(BaseModel):
    session_id: UUID
    session_name: str
    group_id: UUID


class StatisticsMetric(BaseModel):
    model_type: ForecastModel
    horizon: ForecastHorizon
    sample_count: int = Field(ge=1)
    mae: float = Field(ge=0, allow_inf_nan=False)
    rmse: float = Field(ge=0, allow_inf_nan=False)


class SessionStatistics(StatisticsMetric):
    experiment_id: UUID
    experiment_name: str
    group_id: UUID
    group_name: str
    session_id: UUID
    session_name: str


class BatchStatistics(StatisticsMetric):
    group_id: UUID
    group_name: str
    experiment_id: UUID
    experiment_name: str
    session_count: int


class SummaryStatistics(StatisticsMetric):
    batch_count: int
    session_count: int


class ExperimentStatisticsResponse(BaseModel):
    selection_policy: Literal["best_rf_mean_rmse_then_mae", "explicit"]
    experiments: list[StatisticsExperiment]
    selected_experiment_ids: list[UUID]
    sessions: list[StatisticsSession]
    summary: list[SummaryStatistics]
    batches: list[BatchStatistics]
    items: list[SessionStatistics]
    total: int
    page: int
    page_size: int
    batch_count: int
    experiment_count: int
    session_count: int
    evaluation_subset: Literal["TEST"] = "TEST"
    unit: Literal["vehicles/minute"] = "vehicles/minute"
