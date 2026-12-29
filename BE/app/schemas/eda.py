from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class EdaRequest(BaseModel):
    session_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=500)
    cached_only: bool = False


class EdaQualityRequest(EdaRequest):
    profile_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    multiplier: float = Field(default=1.5, gt=1, le=20)


class EdaRelationshipRequest(EdaRequest):
    columns: list[str] = Field(default_factory=list)
    mode: Literal["pair", "matrix", "auto"] = "pair"


class EdaOutlierRequest(BaseModel):
    session_id: UUID | None = None
    profile_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    column: str = Field(min_length=1, max_length=512)
    method: Literal["iqr", "zscore"] = "iqr"
    threshold: float | None = Field(default=None, gt=0, le=100)
    cached_only: bool = False


class EdaSessionSource(BaseModel):
    session_id: UUID
    filename: str
    size: int
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None


class EdaSource(BaseModel):
    dataset_id: UUID
    dataset_name: str
    source: str
    batch: str | None
    batch_scope: bool = False
    format: str
    profile: str
    version: str
    sessions: list[EdaSessionSource]


class EdaJob(BaseModel):
    id: str
    dataset_id: UUID
    file_id: UUID
    version: str
    source_identity: str
    scope: Literal["dataset", "sessions"]
    session_ids: list[UUID]
    status: Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED"]
    completed_sessions: int = 0
    total_sessions: int
    processed_rows: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
