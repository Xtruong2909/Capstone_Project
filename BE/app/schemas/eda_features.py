import math
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from app.schemas.eda import EdaRequest


class TrafficTuningRequest(BaseModel):
    groups: list[str] = Field(min_length=1)


class TrafficModelConfigurationRequest(BaseModel):
    models: list[Literal["ha", "per", "rf", "xgb", "lgbm"]] = Field(min_length=1)
    parameters: dict[str, dict[str, list[bool | int | FiniteFloat | str | None]]]
    search_method: Literal["grid", "random"] = "random"
    trials: int = Field(default=30, strict=True, gt=0)
    seed: int = Field(default=42, strict=True, ge=0, le=2_147_483_647)
    early_stopping: bool = False


class TrafficPreprocessingRequest(BaseModel):
    method: Literal["none", "minmax", "standard"] = "none"


class TrafficExpandingSplitRequest(BaseModel):
    initial_train_days: int = Field(default=1, strict=True, gt=0)
    validation_days: int = Field(default=1, strict=True, gt=0)
    test_days: int = Field(default=1, strict=True, gt=0)
    expansion_step: int = Field(default=1, strict=True, gt=0)


class TrafficTargetRequest(BaseModel):
    input_steps: int = Field(strict=True, gt=0)
    window: int = Field(default=60, strict=True, gt=0, le=2_147_483_647)
    horizons: list[Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]] = Field(
        default_factory=lambda: [60, 180, 300], min_length=1,
    )

    @model_validator(mode="after")
    def check_horizons(self) -> "TrafficTargetRequest":
        if min(self.horizons) < self.window or len(set(self.horizons)) != len(self.horizons):
            raise ValueError("Các Horizon phải khác nhau và không nhỏ hơn Target Window.")
        return self


class FeatureColumns(BaseModel):
    timestamp: str | None = None
    track: str | None = None
    x: str | None = None
    y: str | None = None
    category: str | None = None
    speed: str | None = None
    speed_y: str | None = None
    velocity_x: str | None = None
    velocity_y: str | None = None
    acceleration: str | None = None
    acceleration_y: str | None = None
    lateral_acceleration: str | None = None
    interpolated: str | None = None
    flow: str | None = None


class FeatureLine(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    a: tuple[FiniteFloat, FiniteFloat]
    b: tuple[FiniteFloat, FiniteFloat]
    coordinates: Literal["geographic", "metres"]
    road_region: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    road_length_m: FiniteFloat | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_geometry(self) -> "FeatureLine":
        if self.a == self.b:
            raise ValueError("A and B must differ")
        if self.coordinates == "geographic" and any(
            abs(x) > 180 or abs(y) > 90 for x, y in (self.a, self.b)
        ):
            raise ValueError("Geographic points must use valid longitude and latitude")
        _, _, sx, sy = self.projection()
        length = math.hypot((self.b[0] - self.a[0]) * sx, (self.b[1] - self.a[1]) * sy)
        if not 2 <= length <= 1000:
            raise ValueError("Counting line must be 2–1000 metres long")
        validate_road(self, self.road_region, self.road_length_m)
        return self

    def projection(self) -> tuple[float, float, float, float]:
        ax, ay = self.a
        if self.coordinates == "geographic":
            return ax, ay, 111_320 * math.cos(math.radians(ay)), 111_320
        return ax, ay, 1.0, 1.0


def validate_road(line: FeatureLine | None, region: tuple[float, float, float, float] | None,
                  length: float | None) -> None:
    if region is None:
        if length is not None:
            raise ValueError("Road length requires a road region")
        return
    xmin, ymin, xmax, ymax = region
    if not line or not xmin < xmax or not ymin < ymax:
        raise ValueError("A road region needs increasing X/Y bounds and a coordinate system")
    if line.coordinates == "geographic" and (max(abs(xmin), abs(xmax)) > 180 or max(abs(ymin), abs(ymax)) > 90):
        raise ValueError("Road bounds must use valid longitude and latitude")


class FeatureFlowRequest(EdaRequest):
    columns: FeatureColumns = Field(default_factory=FeatureColumns)
    line: FeatureLine | None = None
    location: str = Field(default="Flow", min_length=1, max_length=100)
    aggregation_id: UUID | None = None
    direction: Literal["both", "positive", "negative"] = "both"
    vehicle_categories: list[str] = Field(default_factory=list, max_length=100)
    exclude_non_direct: bool = False
    join_continuous_parts: bool = False
    timestamp_unit: Literal["s", "ms"] = "s"
    timestamp_origin: Literal["relative", "unix"] = "relative"
    speed_unit: Literal["m/s", "km/h"] | None = None
    acceleration_unit: Literal["m/s²", "km/h/s"] | None = None
    road_region: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    road_length_m: FiniteFloat | None = Field(default=None, gt=0)
    frame_seconds: FiniteFloat | None = Field(default=None, gt=0, le=1)
    confirm_coverage: bool = False
    capture_crossings: bool = False

    @model_validator(mode="after")
    def validate_mode(self) -> "FeatureFlowRequest":
        if self.join_continuous_parts and (
            not self.line or not self.confirm_coverage or self.frame_seconds is None
        ):
            raise ValueError("Joining parts requires a shared site, coordinate system, Track ID namespace and frame interval")
        validate_road(self.line, self.road_region, self.road_length_m)
        if self.aggregation_id and self.columns.flow:
            raise ValueError("Choose an existing flow column or a saved aggregation, not both")
        if self.columns.flow or self.aggregation_id:
            if self.direction != "both" or self.line:
                raise ValueError("Existing flow cannot be filtered by direction or counting line")
        elif self.line is None:
            raise ValueError("Set a counting line or select an existing flow column")
        return self


class TemporalAggregationRequest(BaseModel):
    resolutions: set[Literal[30, 60, 120]] = Field(min_length=1, max_length=3)
    confirmed: bool = False


class FixedInputStepsRequest(BaseModel):
    input_steps: int = Field(gt=0, strict=True)


class FlowLagSample(BaseModel):
    session_id: UUID
    timestamp: str
    lags: tuple[float, float, float, float, float]
    targets: tuple[float, float, float]


class FlowLagPage(BaseModel):
    total: int
    rows: list[FlowLagSample]


class FlowSplitRecording(BaseModel):
    session_id: UUID
    filename: str
    date: str | None
    partition: Literal["train", "validation", "test", "unassigned"]
    sample_count: int


class FlowDateSplit(BaseModel):
    dates: dict[str, Literal["train", "validation", "test"]]
    recordings: list[FlowSplitRecording]


class FlowPearsonCell(BaseModel):
    pearson: float | None
    n: int


class FlowPearsonRank(FlowPearsonCell):
    lag: int
    rank: int
    absolute: float


class FlowPearsonRanking(BaseModel):
    horizon: int
    lags: list[FlowPearsonRank]


class FlowDateSplitCorrelation(BaseModel):
    split_id: str
    dataset_id: UUID
    dataset_name: str
    train_dates: list[str]
    sample_count: int
    session_count: int
    lags: list[int]
    horizons: list[int]


class FlowDateSplitPearson(FlowDateSplitCorrelation):
    matrix: list[list[FlowPearsonCell]]
    rankings: list[FlowPearsonRanking]


class FlowSpearmanCell(BaseModel):
    spearman: float | None
    n: int


class FlowSpearmanRank(FlowSpearmanCell):
    lag: int
    rank: int
    absolute: float


class FlowSpearmanRanking(BaseModel):
    horizon: int
    lags: list[FlowSpearmanRank]


class FlowDateSplitSpearman(FlowDateSplitCorrelation):
    matrix: list[list[FlowSpearmanCell]]
    rankings: list[FlowSpearmanRanking]


class FlowMICell(BaseModel):
    mi: float | None
    n: int


class FlowMIRank(FlowMICell):
    lag: int
    rank: int


class FlowMIRanking(BaseModel):
    horizon: int
    lags: list[FlowMIRank]


class FlowMIEstimate(BaseModel):
    n_neighbors: int
    matrix: list[list[FlowMICell]]
    rankings: list[FlowMIRanking]


class FlowMIConfiguration(BaseModel):
    discrete_features: bool
    n_neighbors: int
    random_state: int


class FlowDateSplitMI(FlowDateSplitCorrelation, FlowMIEstimate):
    configuration: FlowMIConfiguration
    estimator: str
    unit: Literal["nat"]
    sensitivity: list[FlowMIEstimate]


class LagRedundancyCell(BaseModel):
    pearson: float | None
    spearman: float | None
    mi: float | None
    n: int


class LagRedundancyPair(LagRedundancyCell):
    left: int
    right: int
    ranks: dict[str, int | None]


class LagRedundancySensitivityPair(FlowMICell):
    left: int
    right: int
    rank: int | None


class LagRedundancySensitivity(BaseModel):
    n_neighbors: int
    pairs: list[LagRedundancySensitivityPair]


class LagRedundancyGroup(BaseModel):
    horizon: int
    k: int
    lags: list[int]
    pair_count: int
    averages: dict[str, float | None]
    defined_pairs: dict[str, int]


class FlowDateSplitRedundancy(FlowDateSplitCorrelation):
    lag_version: str
    configuration: FlowMIConfiguration
    estimator: str
    symmetry: Literal["mean_of_both_directions"]
    unit: Literal["nat"]
    matrix: list[list[LagRedundancyCell]]
    pairs: list[LagRedundancyPair]
    sensitivity: list[LagRedundancySensitivity]
    top_k: list[LagRedundancyGroup]


class SavedFeatureLine(FeatureLine):
    feature_request: FeatureFlowRequest | None = None


class FeatureTrajectoryRequest(BaseModel):
    session_id: UUID
    columns: FeatureColumns = Field(default_factory=FeatureColumns)
    coordinates: Literal["geographic", "metres"]
    timestamp_unit: Literal["s", "ms"] = "s"
    timestamp_origin: Literal["relative", "unix"] = "relative"
    audit_minute: int | None = Field(default=None, ge=-16_666_666_666, le=16_666_666_666)
    audit_tracks: list[str] = Field(default_factory=list, max_length=16)
