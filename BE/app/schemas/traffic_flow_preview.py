"""Contracts for the opt-in, read-only local counting-line preview."""

from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class GeoPoint(BaseModel):
    # Explicit fields prevent GeoJSON [lng, lat] / map [lat, lng] confusion.
    # Accepts finite values so local Cartesian metric datasets (x/y meters) can reuse
    # the counting-line contract; WGS84 bounds are enforced at runtime when crs='wgs84'.
    lat: float = Field(allow_inf_nan=False)
    lng: float = Field(allow_inf_nan=False)


class CountingLine(BaseModel):
    a: GeoPoint
    b: GeoPoint

    @model_validator(mode="after")
    def distinct_endpoints(self) -> "CountingLine":
        if abs(self.a.lat - self.b.lat) + abs(self.a.lng - self.b.lng) < 1e-8:
            raise ValueError("Hai đầu đường đếm phải khác nhau")
        return self


class FlowPreviewRequest(BaseModel):
    session_id: UUID
    line: CountingLine


class PreviewSession(BaseModel):
    id: UUID
    dataset_name: str
    filename: str


class TrajectoryPreview(BaseModel):
    track_id: str
    points: list[GeoPoint]


class FlowPreviewSource(BaseModel):
    batch_name: str
    coordinate_system: str = "wgs84"
    timezone: str = "UTC"
    sessions: list[PreviewSession]
    session: PreviewSession
    observation_count: int
    invalid_observations: int
    track_count: int
    bounds: CountingLine
    suggested_line: CountingLine
    trajectories: list[TrajectoryPreview]


class FlowMinute(BaseModel):
    timestamp: str
    vehicle_count: int
    a_to_b: int
    b_to_a: int
    crossings: int
    traffic_flow: float | None
    complete: bool
    mean_speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    a_to_b_mean_speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    b_to_a_mean_speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    speed_sample_count: int = Field(default=0, ge=0)
    a_to_b_speed_sample_count: int = Field(default=0, ge=0)
    b_to_a_speed_sample_count: int = Field(default=0, ge=0)


class CrossingExample(BaseModel):
    track_id: str
    timestamp: str
    direction: str
    position: GeoPoint
    speed_kmh: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class FlowPreviewResult(BaseModel):
    session_id: UUID
    algorithm_version: str
    coordinate_system: str = "wgs84"
    timezone: str = "UTC"
    line: CountingLine
    line_intersects_observed_extent: bool
    minutes: list[FlowMinute]
    total_crossings: int
    rejected_segments: int
    examples: list[CrossingExample]
    computation_ms: float


class FlowAuditRequest(FlowPreviewRequest):
    minute: AwareDatetime

    @model_validator(mode="after")
    def minute_boundary(self) -> "FlowAuditRequest":
        if self.minute.second or self.minute.microsecond:
            raise ValueError("Chọn mốc đầu phút để đối chiếu")
        return self


class TimedGeoPoint(GeoPoint):
    seconds: float


class AuditTrajectory(BaseModel):
    track_id: str
    points: list[TimedGeoPoint]


class FlowCountingParameters(BaseModel):
    dead_band_metres: float = 0.5
    max_gap_seconds: float = 2.0
    max_speed_metres_per_second: float = 80.0
    repeat_crossings: str = "count_every_confirmed_crossing"
    speed_unit: str = "km/h"
    speed_method: str = "arithmetic_mean_of_valid_linearly_interpolated_crossing_speeds"


class FlowAuditResult(BaseModel):
    session: PreviewSession
    line: CountingLine
    algorithm_version: str
    counting_parameters: FlowCountingParameters = Field(default_factory=FlowCountingParameters)
    source_revision: str
    minute: FlowMinute
    bounds: CountingLine
    trajectories: list[AuditTrajectory]
    events: list[CrossingExample]
    reference_a_to_b: int
    reference_b_to_a: int
    reference_matches: bool
