import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.services.recording_time_service import validate_timezone

COLUMN_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class CanonicalMappingConfig(BaseModel):
    timezone: str = "UTC"
    coordinate_system: Literal["wgs84", "local_meters"] = "wgs84"
    source_speed_unit: Literal[
        "km/h", "m/s", "mph", "ft/s", "derived_ms", "derived_kmh"
    ] = "km/h"
    source_time_unit: Literal[
        "auto", "seconds", "milliseconds", "microseconds", "nanoseconds", "frame", "iso"
    ] = "auto"
    frame_rate_fps: float | None = Field(default=None, gt=0)
    velocity_x_column: str | None = Field(default=None, max_length=256)
    velocity_y_column: str | None = Field(default=None, max_length=256)
    default_recording_start: str | None = Field(default=None, max_length=64)
    preserve_extra_columns: bool = True

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        return validate_timezone(value, default="UTC")


class CanonicalFieldSpec(BaseModel):
    name: str
    data_type: str
    unit: str | None = None
    required: bool = False
    group: str
    description: str


class CanonicalReadinessSummary(BaseModel):
    ready_for_normalization: bool = False
    ready_for_flow: bool = False
    missing_required: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    resolved_roles: dict[str, str | None] = Field(default_factory=dict)


class DatasetColumnInfo(BaseModel):
    source_column: str
    data_type: str
    mapped_column: str | None
    is_mapped: bool
    suggested_column: str | None = None
    suggestion_confidence: float | None = None
    suggestion_reason: str | None = None
    sample_values: list[str] = Field(default_factory=list)


class DatasetColumnsResponse(BaseModel):
    dataset_id: UUID
    dataset_file_id: UUID
    session_count: int = Field(ge=0, description="Số recording session dùng chung cấu trúc cột này")
    mapping_scope: str = "all_sessions_with_matching_columns"
    mapping_reused: bool = False
    detected_layout: str | None = None
    columns: list[DatasetColumnInfo]
    config: CanonicalMappingConfig | None = None
    suggested_config: CanonicalMappingConfig | None = None
    canonical_fields: list[CanonicalFieldSpec] = Field(default_factory=list)
    readiness: CanonicalReadinessSummary | None = None


class DatasetColumnMappingInput(BaseModel):
    source_column: str = Field(min_length=1, max_length=512)
    target_column: str | None = Field(default=None, max_length=128)

    @field_validator("source_column")
    @classmethod
    def normalize_source_column(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Tên cột nguồn không được để trống")
        return value

    @field_validator("target_column")
    @classmethod
    def validate_target_column(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Tên cột đích không được để trống; dùng null để bỏ ánh xạ")
        if not COLUMN_NAME_PATTERN.fullmatch(value):
            raise ValueError(
                "Tên cột đích chỉ được chứa chữ cái, số và dấu gạch dưới, "
                "đồng thời phải bắt đầu bằng chữ cái"
            )
        return value


class DatasetColumnMappingsPatch(BaseModel):
    mappings: list[DatasetColumnMappingInput] = Field(max_length=512)
    config: CanonicalMappingConfig | None = None


class DatasetColumnMappingItem(BaseModel):
    source_column: str
    target_column: str


class DatasetColumnMappingsResponse(BaseModel):
    dataset_id: UUID
    dataset_file_id: UUID
    session_count: int = Field(default=0, ge=0)
    mapping_scope: str = "all_sessions_with_matching_columns"
    mapping_reused: bool = False
    mappings: list[DatasetColumnMappingItem] = Field(default_factory=list)
    config: CanonicalMappingConfig | None = None
    readiness: CanonicalReadinessSummary | None = None


class GroupMappingDataset(BaseModel):
    dataset_id: UUID
    dataset_file_id: UUID
    session_count: int = Field(ge=0)


class GroupDatasetColumnsResponse(BaseModel):
    group_id: UUID
    dataset_count: int = Field(ge=0)
    session_count: int = Field(ge=0)
    detected_layout: str | None = None
    datasets: list[GroupMappingDataset]
    columns: list[DatasetColumnInfo]
    config: CanonicalMappingConfig | None = None
    suggested_config: CanonicalMappingConfig | None = None
    canonical_fields: list[CanonicalFieldSpec] = Field(default_factory=list)
    readiness: CanonicalReadinessSummary | None = None


class GroupDatasetMappingsResponse(BaseModel):
    group_id: UUID
    dataset_count: int = Field(ge=0)
    session_count: int = Field(ge=0)
    datasets: list[GroupMappingDataset]
    mappings: list[DatasetColumnMappingItem]
    config: CanonicalMappingConfig | None = None
    readiness: CanonicalReadinessSummary | None = None
