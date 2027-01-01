from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)

Resolution = Literal["A1", "A2", "A3"]
Fraction = Annotated[float, Field(strict=True, gt=0, le=1)]
Positive = Annotated[int, Field(strict=True, ge=1)]


class ForestParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    n_estimators: Positive
    max_depth: Positive | None
    min_samples_split: Annotated[int, Field(ge=2)] | Fraction
    min_samples_leaf: Positive | Annotated[float, Field(gt=0, le=0.5)]
    max_features: Positive | Fraction | Literal["sqrt", "log2"] | None
    bootstrap: bool
    criterion: Literal["squared_error", "absolute_error", "friedman_mse", "poisson"]
    max_samples: Positive | Fraction | None
    random_state: Annotated[int, Field(ge=0, le=4294967295)]
    n_jobs: Annotated[int, Field(ge=-1)]

    @field_validator(
        "min_samples_split", "min_samples_leaf", "max_features", "max_samples", mode="before"
    )
    @classmethod
    def read_decimal(cls, value: object) -> object:
        # JSON clients cannot distinguish 1 from 1.0 after decoding to a JS number.
        if isinstance(value, str) and "." in value and not value.startswith("."):
            return float(value)
        return value

    @field_serializer(
        "min_samples_split", "min_samples_leaf", "max_features", "max_samples", when_used="json"
    )
    def preserve_decimal(self, value: float | str | None) -> int | str | None:
        return str(value) if isinstance(value, float) else value

    @model_validator(mode="after")
    def check_combinations(self) -> "ForestParameters":
        if self.n_jobs == 0:
            raise ValueError("n_jobs phải là -1 hoặc số nguyên dương.")
        if not self.bootstrap and self.max_samples is not None:
            raise ValueError("max_samples phải để trống khi không Bootstrap.")
        return self


class ForestConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    normalization_id: UUID
    models: dict[Resolution, ForestParameters] = Field(min_length=1, max_length=3)


class ForestStart(ForestConfig):
    confirmed: Literal[True]
