from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import require_role
from app.routers.identify import SAFE_IDENTIFIER
from app.tasks import compute_point_timeseries, compute_raster_math, compute_zonal_stats

router = APIRouter(prefix="/analytics", tags=["analytics"])


class ZonalRequest(BaseModel):
    dataset_id: str
    variable_key: str
    zone_layer: str
    zone_ids: list[str]
    reducer: str
    time_range: dict | None = None


class PointTimeseriesRequest(BaseModel):
    dataset_id: str
    variable_key: str
    points: list[dict]
    reducer: str
    time_range: dict | None = None


class RasterMathRequest(BaseModel):
    expression: str
    inputs: list[dict]
    output_name: str


@router.post("/zonal")
def submit_zonal(payload: ZonalRequest, user=Depends(require_role(["analyst", "admin"]))):
    if not SAFE_IDENTIFIER.match(payload.zone_layer):
        raise HTTPException(status_code=400, detail="Invalid zone layer")
    job = compute_zonal_stats.delay(payload.model_dump())
    return {"job_id": job.id}


@router.post("/point_timeseries")
def submit_point_timeseries(
    payload: PointTimeseriesRequest, user=Depends(require_role(["analyst", "admin"]))
):
    job = compute_point_timeseries.delay(payload.model_dump())
    return {"job_id": job.id}


@router.post("/raster_math")
def submit_raster_math(payload: RasterMathRequest, user=Depends(require_role(["analyst", "admin"]))):
    job = compute_raster_math.delay(payload.model_dump())
    return {"job_id": job.id}
