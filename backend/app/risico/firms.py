import csv
import io
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

import requests

from app.risico.errors import ErrorCategory, PipelineError


DEFAULT_FIRMS_SOURCES = (
    "VIIRS_SNPP_NRT",
    "VIIRS_NOAA20_NRT",
    "VIIRS_NOAA21_NRT",
    "MODIS_NRT",
)


@dataclass(frozen=True)
class FireDetection:
    latitude: float
    longitude: float
    acquired_at: datetime
    satellite: str
    confidence: str | None
    fire_radiative_power: float | None
    day_night: str | None
    source: str
    raw_properties: dict


def parse_firms_csv(content: str, source: str) -> list[FireDetection]:
    detections = []
    for row in csv.DictReader(io.StringIO(content)):
        date = row.get("acq_date")
        time_value = str(row.get("acq_time") or "").zfill(4)
        if not date or len(time_value) != 4:
            continue
        acquired = datetime.strptime(f"{date} {time_value}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
        detections.append(
            FireDetection(
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                acquired_at=acquired,
                satellite=str(row.get("satellite") or "unknown"),
                confidence=row.get("confidence"),
                fire_radiative_power=float(row["frp"]) if row.get("frp") else None,
                day_night=row.get("daynight"),
                source=source,
                raw_properties=dict(row),
            )
        )
    return detections


def _distance_km(a: FireDetection, b: FireDetection) -> float:
    radius = 6371.0088
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(b.longitude - a.longitude)
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def cluster_detections(
    detections: Iterable[FireDetection],
    *,
    distance_km: float,
    hours: int,
) -> list[list[FireDetection]]:
    clusters: list[list[FireDetection]] = []
    for detection in sorted(detections, key=lambda item: item.acquired_at):
        matched = None
        for cluster in clusters:
            latest = cluster[-1]
            if detection.acquired_at - latest.acquired_at <= timedelta(hours=hours) and _distance_km(detection, latest) <= distance_km:
                matched = cluster
                break
        if matched is None:
            clusters.append([detection])
        else:
            matched.append(detection)
    return clusters


class FirmsClient:
    def __init__(self, api_key: str | None, timeout_seconds: int = 60):
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def fetch_area(
        self,
        bbox: tuple[float, float, float, float],
        *,
        days: int = 1,
        source: str = "VIIRS_SNPP_NRT",
    ) -> list[FireDetection]:
        if not self.api_key:
            raise PipelineError(ErrorCategory.AUTHENTICATION_FAILED, "FIRMS_API_KEY is not configured")
        area = ",".join(str(value) for value in bbox)
        url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{self.api_key}/{source}/{area}/{days}"
        response = requests.get(url, timeout=self.timeout_seconds)
        if response.status_code == 401:
            raise PipelineError(ErrorCategory.AUTHENTICATION_FAILED, "FIRMS key was rejected")
        if response.status_code == 429:
            raise PipelineError(ErrorCategory.RATE_LIMITED, "FIRMS rate limit reached", retryable=True)
        response.raise_for_status()
        if "text" not in response.headers.get("content-type", "").lower() and "csv" not in response.headers.get("content-type", "").lower():
            raise PipelineError(ErrorCategory.INVALID_CONTENT_TYPE, "FIRMS did not return CSV")
        return parse_firms_csv(response.text, source)
