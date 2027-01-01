from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Stage = Literal["ha", "arima", "forecast", "evaluation"]
Metric = Literal["mae", "mse", "rmse", "mape", "r2", "wape", "train_seconds", "predict_seconds"]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    anchor: UUID


class HistoricalSettings(Settings):
    start: datetime
    end: datetime
    slot_minutes: int = Field(ge=1, le=1440)
    grouping: Literal["all", "weekday_weekend", "day_of_week"]
    missing: Literal["exclude", "train_mean"]

    @model_validator(mode="after")
    def check_slot(self) -> "HistoricalSettings":
        if 1440 % self.slot_minutes:
            raise ValueError("Khung giờ phải chia hết một ngày (1.440 phút).")
        return self


class ArimaSettings(Settings):
    ha_id: UUID
    p: int = Field(ge=0)
    d: int = Field(ge=0)
    q: int = Field(ge=0)
    resolution: Literal[30, 300]
    history_hours: float = Field(gt=0)
    trend: Literal["n", "c", "t", "ct"]
    transform: Literal["sqrt", "none"]
    strategy: Literal["recursive_sum", "direct_5min"]
    update: Literal["filter_only"]
    enforce_stationarity: bool
    enforce_invertibility: bool
    maxiter: int = Field(ge=1)

    @model_validator(mode="after")
    def check_arima(self) -> "ArimaSettings":
        if (self.resolution == 30) != (self.strategy == "recursive_sum"):
            raise ValueError(
                "Chọn tổng dự báo đệ quy cho 30 giây hoặc dự báo trực tiếp cho 5 phút."
            )
        if self.d > 0 and (self.trend in ("c", "ct") or self.d > 1 and self.trend == "t"):
            raise ValueError("Bậc xu hướng phải ít nhất bằng bậc sai phân.")
        return self


class ForecastSettings(Settings):
    ha_id: UUID
    arima_id: UUID
    include_ha: bool
    include_arima: bool
    forests: dict[Literal["A1", "A2", "A3"], UUID]
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def check_models(self) -> "ForecastSettings":
        if not (self.include_ha or self.include_arima or self.forests):
            raise ValueError("Chọn ít nhất một mô hình.")
        return self


class EvaluationSettings(Settings):
    forecast_id: UUID
    metrics: list[Metric] = Field(min_length=1, max_length=8)


class RunCommand(BaseModel):
    config: dict
    confirmed: Literal[True]
