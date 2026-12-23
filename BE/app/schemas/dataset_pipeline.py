from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.dataset import UploadedDatasetGroupSummary
from app.schemas.dataset_normalization import GroupProcessingJobResponse


class GroupQualitySummary(BaseModel):
    check_id: UUID | None = None
    validation_status: str | None = None
    total_rows: int = 0
    total_errors: int = 0
    total_warnings: int = 0
    clean_ratio: float | None = None
    completed_at: str | None = None


class GroupPipelineState(BaseModel):
    group_id: UUID
    source_key: str
    step: int = Field(ge=1, le=4)
    mapped: bool
    normalized: bool
    exported: bool
    completed: bool
    raw_review: bool = False
    quality_summary: GroupQualitySummary | None = None
    job: GroupProcessingJobResponse | None = None


class PipelineGroupSummary(UploadedDatasetGroupSummary):
    pipeline: GroupPipelineState


class PipelineGroupListResponse(BaseModel):
    groups: list[PipelineGroupSummary]
    total: int
    page: int
    page_size: int
