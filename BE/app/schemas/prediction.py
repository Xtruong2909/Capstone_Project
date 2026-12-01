"""Contracts for manual, saved traffic-flow forecasts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, computed_field, field_validator


class TrafficFlowContract(BaseModel):
    measurement: Literal["line_crossings_per_minute"] = "line_crossings_per_minute"
    unit: Literal["vehicles/minute"] = "vehicles/minute"


class TrafficFlowPrediction(BaseModel):
    # Keep existing API/storage names for compatibility; values are line crossings.
    predicted_vehicle_count: float
    actual_vehicle_count: float | None = None

    @computed_field
    @property
    def predicted_traffic_flow(self) -> float:
        return self.predicted_vehicle_count

    @computed_field
    @property
    def actual_traffic_flow(self) -> float | None:
        return self.actual_vehicle_count


class ForecastRequest(BaseModel):
    experiment_id: UUID
    session_ids: list[UUID] = Field(min_length=1)
    forecast_horizons: list[int] = Field(default_factory=lambda: [1, 3, 5])
    forecast_origin: str = "LATEST_AVAILABLE"

    @field_validator("session_ids", "forecast_horizons")
    @classmethod
    def unique_values(cls, values: list) -> list:
        if len(values) != len(set(values)):
            raise ValueError("Không được nhập giá trị trùng lặp")
        return values


class PredictionExperiment(TrafficFlowContract):
    experiment_id: UUID
    experiment_name: str
    dataset_file_ids: list[UUID]
    status: str
    hyperparameters: dict
    model_ids: dict[str, UUID]
    evaluation_metrics: dict
    prediction_eligible: bool


class PredictionExperimentsResponse(BaseModel):
    experiments: list[PredictionExperiment]


class PredictionSession(TrafficFlowContract):
    session_id: UUID
    aggregation_id: UUID
    dataset_id: UUID
    dataset_file_id: UUID
    start_time: datetime | None
    end_time: datetime | None
    aggregation_interval: int
    total_records: int
    available_consecutive_minutes: int
    prediction_eligible: bool
    ineligible_reason: str | None
    forecast_origin_time: datetime | None = None
    lag_features: dict[str, int] | None = None


class PredictionSessionsResponse(BaseModel):
    sessions: list[PredictionSession]
    total_records: int
    page: int
    page_size: int
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"


class ForecastPrediction(TrafficFlowPrediction):
    horizon: int
    model_id: UUID
    forecast_timestamp: datetime


class ForecastSessionResult(BaseModel):
    session_id: UUID
    original_filename: str | None = None
    dataset_id: UUID
    dataset_file_id: UUID
    forecast_origin_time: datetime
    lag_features: dict[str, int]
    predictions: list[ForecastPrediction]


class ForecastResponse(TrafficFlowContract):
    forecast_id: UUID
    experiment_id: UUID
    experiment_name: str
    status: str
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"
    display_timezone: Literal["Europe/Athens"] = "Europe/Athens"
    results_by_session: list[ForecastSessionResult]
    session_errors: list[dict] = Field(default_factory=list)
    prediction_time_ms: float
    created_at: datetime


class ForecastHistorySession(BaseModel):
    session_id: UUID
    original_filename: str | None


class ForecastHistoryItem(BaseModel):
    forecast_id: UUID
    experiment_id: UUID
    experiment_name: str
    session_count: int
    sessions: list[ForecastHistorySession] = Field(default_factory=list)
    forecast_horizons: list[int]
    status: str
    prediction_time_ms: float
    created_at: datetime

class ForecastHistoryResponse(BaseModel):
    forecasts: list[ForecastHistoryItem]
    total_records: int
    page: int
    page_size: int
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"


class ForecastDetail(TrafficFlowContract):
    forecast_id: UUID
    experiment_id: UUID
    experiment_name: str
    hyperparameters: dict
    selected_model_ids: dict[str, UUID]
    session_ids: list[UUID]
    session_snapshots: list[dict]
    prediction_time_ms: float
    status: str
    created_at: datetime
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"
    display_timezone: Literal["Europe/Athens"] = "Europe/Athens"


class ForecastResultRow(TrafficFlowPrediction):
    session_id: UUID
    experiment_id: UUID
    model_id: UUID
    horizon: int
    forecast_origin_time: datetime
    forecast_timestamp: datetime
    absolute_error: float | None


class ForecastResultsResponse(TrafficFlowContract):
    forecast_id: UUID
    results: list[ForecastResultRow]
    total_records: int
    page: int
    page_size: int
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"
    display_timezone: Literal["Europe/Athens"] = "Europe/Athens"


class ForecastChart(TrafficFlowContract):
    forecast_id: UUID
    session_id: UUID
    historical: list[dict]
    forecast: list[dict]
    timestamp_timezone: Literal["Europe/Athens"] = "Europe/Athens"
    display_timezone: Literal["Europe/Athens"] = "Europe/Athens"
