from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ForecastFieldMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    source_provider: str
    source_product: str
    model_name: str
    model_run_time: datetime
    valid_time: datetime
    lead_time_hours: int = Field(ge=0)
    variable_name: str
    original_variable_name: str
    unit: str
    original_unit: str
    spatial_resolution: str
    native_crs: str
    processing_crs: str
    bounding_box: tuple[float, float, float, float]
    vertical_level: str | None = None
    ensemble_member: str | None = None
    processing_version: str
    source_url: str
    checksum: str
    retrieval_time: datetime
    licence: str
    quality_flags: list[str] = Field(default_factory=list)
    asset_uri: str
    asset_format: str

    @field_validator("model_run_time", "valid_time", "retrieval_time")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware")
        return value


class DiscoveryCandidate(BaseModel):
    service_type: str
    base_url: str
    layer_name: str | None = None
    supports_numeric_data: bool
    time_dimension: bool = False
    authentication_required: bool = False
    recommended_action: str
    suitability_reason: str
    secrets_redacted: bool = True
    response_content_type: str | None = None
    rank: int = Field(ge=1, le=5)
    metadata: dict[str, Any] = Field(default_factory=dict)


class QualityCheck(BaseModel):
    name: str
    status: Literal["green", "yellow", "red", "grey"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class PointValueResponse(BaseModel):
    value: float | None
    nearest_grid_distance_meters: float | None
    source_resolution: str
    interpolation_method: str
    forecast_initialization: datetime
    valid_time: datetime
    lead_time_hours: int
    unit: str
    quality_flags: list[str]
    source_provider: str
