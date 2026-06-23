import os
from datetime import datetime
from typing import Any

import requests
from fastapi import APIRouter, HTTPException
from app import db

router = APIRouter(prefix="/google_flood", tags=["google_flood"])

API_ROOT = "https://floodforecasting.googleapis.com/v1"
REQUEST_TIMEOUT = int(os.getenv("GOOGLE_FLOOD_TIMEOUT_SECONDS", "45"))


def _api_key() -> str:
    key = os.getenv("FLOOD_GOOGLE_API")
    if not key:
        raise HTTPException(status_code=503, detail="Google Flood API key is not configured")
    return key


def _parse_time(value: str | None) -> datetime:
    if not value:
        return datetime.min
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min


def _unit_label(unit: str | None) -> str:
    if unit == "CUBIC_METERS_PER_SECOND":
        return "m3/s"
    return unit or "unknown"


def _get_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Google Flood API request failed: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Google Flood gauge data not found")
    if not response.ok:
        raise HTTPException(
            status_code=502,
            detail=f"Google Flood API returned {response.status_code}: {response.text[:300]}",
        )
    return response.json()


@router.get("/gauges/{gauge_id}/forecast")
def get_gauge_forecast(gauge_id: str):
    key = _api_key()
    forecasts_body = _get_json(
        f"{API_ROOT}/gauges:queryGaugeForecasts",
        {"key": key, "gaugeIds": gauge_id},
    )

    gauge_forecasts = (
        forecasts_body.get("forecasts", {})
        .get(gauge_id, {})
        .get("forecasts", [])
    )
    latest_forecast = max(
        gauge_forecasts,
        key=lambda item: _parse_time(item.get("issuedTime")),
        default=None,
    )

    forecast_ranges = []
    if latest_forecast:
        for item in latest_forecast.get("forecastRanges", []):
            value = item.get("value")
            if value is None:
                continue
            forecast_ranges.append(
                {
                    "value": float(value),
                    "start_time": item.get("forecastStartTime"),
                    "end_time": item.get("forecastEndTime"),
                }
            )

    model_body: dict[str, Any] = {}
    try:
        model_body = _get_json(f"{API_ROOT}/gaugeModels/{gauge_id}", {"key": key})
    except HTTPException as exc:
        if exc.status_code != 404:
            raise

    thresholds = model_body.get("thresholds", {}) if model_body else {}
    unit = model_body.get("gaugeValueUnit") if model_body else None

    return {
        "gauge_id": gauge_id,
        "issued_time": latest_forecast.get("issuedTime") if latest_forecast else None,
        "unit": unit,
        "unit_label": _unit_label(unit),
        "quality_verified": model_body.get("qualityVerified") if model_body else None,
        "gauge_model_id": model_body.get("gaugeModelId") if model_body else None,
        "thresholds": {
            "warning": thresholds.get("warningLevel"),
            "danger": thresholds.get("dangerLevel"),
            "extreme": thresholds.get("extremeDangerLevel"),
        },
        "forecast_ranges": forecast_ranges,
    }


@router.get("/points")
def get_flood_points_geojson():
    rows = db.fetch_all(
        """
        SELECT
            gauge_id,
            issued_time,
            forecast_start,
            forecast_end,
            forecast_trend,
            severity,
            source,
            quality_verified,
            region_code,
            ST_X(geom) AS lon,
            ST_Y(geom) AS lat
        FROM public.google_flood_status_points
        """
    )
    features = []
    for row in rows:
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
                "properties": {
                    "gauge_id": row["gauge_id"],
                    "issued_time": row["issued_time"].isoformat() if row["issued_time"] else None,
                    "forecast_start": row["forecast_start"].isoformat() if row["forecast_start"] else None,
                    "forecast_end": row["forecast_end"].isoformat() if row["forecast_end"] else None,
                    "forecast_trend": row["forecast_trend"],
                    "severity": row["severity"],
                    "source": row["source"],
                    "quality_verified": row["quality_verified"],
                    "region_code": row["region_code"],
                },
            }
        )

    return {"type": "FeatureCollection", "features": features}
