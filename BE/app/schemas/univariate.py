from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, FiniteFloat


class UnivariateScope(BaseModel):
    dataset_id: UUID
    file_id: UUID
    profile_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=500)
    column: str = Field(min_length=1, max_length=512)


class UnivariateRequest(BaseModel):
    scopes: list[UnivariateScope] = Field(min_length=1, max_length=22)
    interval: Literal[30, 60, 180, 300] = 60
    mode: Literal["records", "mean", "vehicles", "flow", "density"] = "records"
    region: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    line: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    segment_km: FiniteFloat | None = Field(default=None, gt=0)
    max_gap_seconds: FiniteFloat = Field(default=1.0, gt=0, le=60)
    cached_only: bool = False


class UnivariateJob(BaseModel):
    id: str
    status: Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED"] = "QUEUED"
    completed_files: int = 0
    total_files: int
    rows_read: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
