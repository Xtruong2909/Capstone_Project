"""Validation workflow request and response contracts."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from app.schemas.model_training import STUDY_HYPERPARAMETERS, StudyHyperparameters, StudyModel


class DateSplitRatios(BaseModel):
    model_config = ConfigDict(extra="forbid")
    train_ratio: float = Field(default=0.5, gt=0, lt=1, allow_inf_nan=False)
    validation_ratio: float = Field(default=0.25, gt=0, lt=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_ratios(self) -> Self:
        if self.train_ratio + self.validation_ratio >= 1:
            raise ValueError("Train + validation ratios must leave a non-empty Test partition")
        return self


class ValidationStudyCreate(DateSplitRatios):
    feature_generation_id: UUID
    split_strategy: Literal["DAY_BASED", "SESSION_BASED"] = "DAY_BASED"
    model: StudyModel = "RANDOM_FOREST"
    candidates: list[StudyHyperparameters] = Field(min_length=2, max_length=20)
    test_previously_used: bool = True

    @field_validator("candidates", mode="before")
    @classmethod
    def parse_candidates(cls, value: object, info: ValidationInfo) -> object:
        if not isinstance(value, list):
            return value
        schema = STUDY_HYPERPARAMETERS[info.data.get("model", "RANDOM_FOREST")]
        return [schema.model_validate(item) for item in value]

    @model_validator(mode="after")
    def validate_candidates(self) -> Self:
        configs = [item.model_dump_json() for item in self.candidates]
        if len(set(configs)) != len(configs):
            raise ValueError("Candidate configurations must be distinct")
        return self


class EdaTrainingSplit(BaseModel):
    feature_generation_id: UUID
    group_id: UUID | None = None
    partitions: dict


class ValidationStudyResponse(BaseModel):
    id: UUID
    feature_generation_id: UUID
    status: str
    protocol: dict
    candidates: list[dict]
    result: dict | None
    created_at: datetime
