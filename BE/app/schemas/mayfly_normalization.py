from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NormalizationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    detector: Literal["961", "953", "940", "5001", "927"]
    percentile: float = Field(default=99.97, gt=0, le=100, allow_inf_nan=False)
    scope: Literal["volume", "both", "none"] = "volume"
    scale: Literal["0:1", "-1:1"] = "0:1"
