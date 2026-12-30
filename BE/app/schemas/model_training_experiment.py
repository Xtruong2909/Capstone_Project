"""Contracts for split-scoped model-training experiments."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from app.schemas.model_training import (
    STUDY_HYPERPARAMETERS,
    Hyperparameters,
    ModelName,
    StudyHyperparameters,
    StudyModel,
    TrainingExperimentResponse,
)

ForecastHorizon = Literal[1, 3, 5]


class ExperimentListResponse(BaseModel):
    page: int
    page_size: int
    total_records: int
    total_pages: int
    data: list[TrainingExperimentResponse]


class TrainingExperimentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    split_id: UUID
    model: StudyModel = "RANDOM_FOREST"
    forecast_horizons: list[ForecastHorizon] = Field(
        default_factory=lambda: [1, 3, 5],
        min_length=1,
        max_length=3,
    )
    hyperparameters: StudyHyperparameters = Field(default_factory=Hyperparameters, validate_default=True)

    @field_validator("hyperparameters", mode="before")
    @classmethod
    def parse_hyperparameters(cls, value: object, info: ValidationInfo) -> StudyHyperparameters:
        return STUDY_HYPERPARAMETERS[info.data.get("model", "RANDOM_FOREST")].model_validate(value)

    @model_validator(mode="after")
    def unique_horizons(self) -> "TrainingExperimentCreateRequest":
        if tuple(sorted(set(self.forecast_horizons))) != (1, 3, 5):
            raise ValueError("forecast_horizons must contain 1, 3 and 5 exactly once")
        return self


class ExperimentPrediction(BaseModel):
    dataset_id: UUID
    session_id: UUID
    input_timestamp: datetime
    forecast_timestamp: datetime
    model_type: ModelName
    horizon: ForecastHorizon
    actual_vehicle_count: float
    predicted_vehicle_count: float
    absolute_error: float


class ExperimentPredictionListResponse(BaseModel):
    experiment_id: UUID
    horizon: ForecastHorizon | None
    session_id: UUID | None
    page: int
    page_size: int
    total_records: int
    total_pages: int
    data: list[ExperimentPrediction]


class TrainedModelSummary(BaseModel):
    model_id: UUID
    experiment_id: UUID
    horizon: ForecastHorizon
    model_type: str
    hyperparameters: StudyHyperparameters
    training_time_ms: float | None
    artifact_reference: str | None
    status: Literal["COMPLETED", "FAILED"]


class ExperimentModelsResponse(BaseModel):
    experiment_id: UUID
    data: list[TrainedModelSummary]
