from __future__ import annotations

import re
import warnings
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

import numpy as np
import rasterio
import requests
from psycopg.types.json import Json

from app import db
from app.raster_utils import to_cog
from app.risico.aggregation import daily_persistence
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.portrayal import fireline_intensity_style
from app.risico.storage import sha256_file


CIMA_WCS_DEFAULT_URL = "https://dds.cimafoundation.org/dds/wcs"
CIMA_IPPF_DATASET_NAME = "RISICO Lebanon Operational Fireline Intensity - PPF"
CIMA_IPPF_VARIABLE = "IPPF"
CIMA_IPPF_AGGR_DATASET_NAME = "RISICO LIBANO AGGR"
CIMA_IPPF_AGGR_VARIABLE = "IPPF_DAILY_PERSISTENT"
CIMA_IPPF_PATTERN = re.compile(
    rb"(dds__RISICOLIBANO_RISICOLIBANO_IPPF_-_(\d{13})_(\d{13}))"
)


@dataclass(frozen=True, order=True)
class CimaCoverage:
    run_time: datetime
    valid_time: datetime
    coverage_id: str

    @property
    def lead_time_hours(self) -> int:
        return int((self.valid_time - self.run_time).total_seconds() // 3600)


def parse_ippf_coverages(capabilities: bytes) -> tuple[CimaCoverage, ...]:
    coverages: dict[str, CimaCoverage] = {}
    for match in CIMA_IPPF_PATTERN.finditer(capabilities):
        coverage_id = match.group(1).decode("utf-8")
        run_time = datetime.fromtimestamp(int(match.group(2)) / 1000, tz=timezone.utc)
        valid_time = datetime.fromtimestamp(int(match.group(3)) / 1000, tz=timezone.utc)
        coverages[coverage_id] = CimaCoverage(run_time, valid_time, coverage_id)
    return tuple(sorted(coverages.values()))


class CimaRisicoWcsClient:
    """Public numeric CIMA DDS adapter; no myDEWETRA session is required."""

    def __init__(self, base_url: str, timeout_seconds: int = 120):
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "cnrs-cima-risico-wcs/1.0"})

    def _get(self, params: dict[str, str]) -> requests.Response:
        try:
            response = self.session.get(
                self.base_url,
                params=params,
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            raise PipelineError(
                ErrorCategory.SOURCE_UNAVAILABLE,
                f"CIMA DDS WCS request failed: {exc}",
                retryable=True,
            ) from exc

    def discover_ippf(self) -> tuple[CimaCoverage, ...]:
        response = self._get({"service": "WCS", "request": "GetCapabilities"})
        coverages = parse_ippf_coverages(response.content)
        if not coverages:
            raise PipelineError(
                ErrorCategory.PRODUCT_NOT_FOUND,
                "CIMA DDS does not currently advertise RISICOLIBANO IPPF coverages",
            )
        return coverages

    def download(self, coverage: CimaCoverage) -> bytes:
        response = self._get(
            {
                "service": "WCS",
                "version": "2.0.1",
                "request": "GetCoverage",
                "coverageId": coverage.coverage_id,
                "format": "image/tiff",
            }
        )
        content_type = response.headers.get("content-type", "").lower()
        if "tiff" not in content_type and not response.content.startswith((b"II*\x00", b"MM\x00*")):
            raise PipelineError(
                ErrorCategory.INVALID_CONTENT_TYPE,
                f"CIMA GetCoverage returned {content_type or 'an unknown content type'}",
            )
        return response.content


def _normalize_coverage(source_path: Path, destination: Path) -> dict:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(source_path) as source:
        values = source.read(1).astype("float32")
        invalid = ~np.isfinite(values) | (values < 0)
        if source.nodata is not None:
            invalid |= np.isclose(values, source.nodata)
        values[invalid] = -9999.0
        valid = values != -9999.0
        if not np.any(valid):
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"CIMA coverage contains no non-negative IPPF values: {source_path.name}",
            )
        profile = source.profile.copy()
        profile.update(
            driver="GTiff",
            count=1,
            dtype="float32",
            nodata=-9999.0,
            compress="deflate",
        )
        bounds = source.bounds
        with rasterio.open(destination, "w", **profile) as target:
            target.write(values, 1)
        return {
            "west": bounds.left,
            "south": bounds.bottom,
            "east": bounds.right,
            "north": bounds.top,
            "minimum": float(values[valid].min()),
            "maximum": float(values[valid].max()),
            "valid_cells": int(valid.sum()),
        }


def _publish_coverage(coverage: CimaCoverage, cog_path: Path, metadata: dict, base_url: str) -> None:
    dataset_id = str(uuid5(NAMESPACE_URL, f"cnrs-cima:{CIMA_IPPF_DATASET_NAME}"))
    style_definition = fireline_intensity_style()
    style = {
        "nodata": -9999,
        "rescale": style_definition["rescale"],
        "colormap": style_definition["colormap"],
        "opacity": 0.82,
        "class_breaks": style_definition["class_breaks"],
        "class_labels": style_definition["class_labels"],
        "legendMode": style_definition["legend_mode"],
        "resampling": "nearest",
        "source_product": "RISICOLIBANO IPPF",
        "authoritative_portrayal": True,
        "render_mode": "authoritative-cog",
        "provider_wms_style": "ACR4RisicoI",
    }
    with db.get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO datasets (
                    id, name, provider, category, data_type, format,
                    license, is_free, access_type, base_url, notes,
                    bbox, min_time, max_time, time_step_seconds
                ) VALUES (
                    %(id)s, %(name)s, 'CIMA Research Foundation / RISICO',
                    'forecast', 'raster', 'COG', 'Provider terms', true,
                    'public', %(base_url)s, %(notes)s,
                    ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                    %(time)s, %(time)s, 10800
                )
                ON CONFLICT (id) DO UPDATE SET
                    provider = EXCLUDED.provider,
                    base_url = EXCLUDED.base_url,
                    notes = EXCLUDED.notes,
                    bbox = EXCLUDED.bbox,
                    min_time = LEAST(datasets.min_time, EXCLUDED.min_time),
                    max_time = GREATEST(datasets.max_time, EXCLUDED.max_time),
                    updated_at = now()
                """,
                {
                    "id": dataset_id,
                    "name": CIMA_IPPF_DATASET_NAME,
                    "base_url": base_url,
                    "notes": (
                        "Operational RISICOLIBANO IPPF numeric coverage ingested directly "
                        "from the public CIMA DDS WCS. Values and valid-cell coverage are "
                        "preserved; negative provider sentinels are transparent NoData. "
                        "This is distinct from the local CNRS research reconstruction."
                    ),
                    "west": metadata["west"],
                    "south": metadata["south"],
                    "east": metadata["east"],
                    "north": metadata["north"],
                    "time": coverage.valid_time,
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_variables (
                    dataset_id, variable_key, display_name, units,
                    priority, min_value, max_value, style_default
                ) VALUES (
                    %(dataset_id)s, %(variable)s, 'Fireline Intensity - PPF', 'kW/m',
                    'high', 0, 5000, %(style)s
                )
                ON CONFLICT (dataset_id, variable_key) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    units = EXCLUDED.units,
                    min_value = EXCLUDED.min_value,
                    max_value = EXCLUDED.max_value,
                    style_default = EXCLUDED.style_default,
                    updated_at = now()
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": CIMA_IPPF_VARIABLE,
                    "style": Json(style),
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_assets (
                    dataset_id, variable_key, asset_type, time, uri, checksum,
                    model_run_time, lead_time_hours
                ) VALUES (
                    %(dataset_id)s, %(variable)s, 'raster_cog', %(time)s,
                    %(uri)s, %(checksum)s, %(run_time)s, %(lead_time)s
                )
                ON CONFLICT (dataset_id, variable_key, time, uri) DO UPDATE SET
                    checksum = EXCLUDED.checksum,
                    model_run_time = EXCLUDED.model_run_time,
                    lead_time_hours = EXCLUDED.lead_time_hours
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": CIMA_IPPF_VARIABLE,
                    "time": coverage.valid_time,
                    "uri": f"file://{cog_path.as_posix()}",
                    "checksum": sha256_file(cog_path),
                    "run_time": coverage.run_time,
                    "lead_time": coverage.lead_time_hours,
                },
            )
        conn.commit()


def _upper_tail_persistence(stack: np.ndarray) -> np.ndarray:
    """Mean the upper quartile at each cell, matching RISICO persistence logic."""
    result, _ = daily_persistence(stack, percentile=75, tail="upper")
    return result


def _publish_cima_aggregate(
    *,
    valid_time: datetime,
    run_time: datetime,
    source_paths: list[Path],
    output_root: Path,
    base_url: str,
) -> dict:
    arrays = []
    profile = None
    bounds = None
    for source_path in source_paths:
        with rasterio.open(source_path) as source:
            data = source.read(1).astype("float32")
            if source.nodata is not None:
                data[np.isclose(data, source.nodata)] = np.nan
            if profile is None:
                profile = source.profile.copy()
                bounds = source.bounds
            elif (
                source.crs != profile["crs"]
                or source.transform != profile["transform"]
                or source.width != profile["width"]
                or source.height != profile["height"]
            ):
                raise PipelineError(
                    ErrorCategory.OUTPUT_VALIDATION_FAILED,
                    "CIMA IPPF grids differ within one aggregation day",
                )
            arrays.append(data)
    if not arrays or profile is None or bounds is None:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No CIMA IPPF slices are available for daily aggregation",
        )

    aggregate = _upper_tail_persistence(np.stack(arrays))
    stamp = valid_time.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    source_tif = output_root / "geotiff" / f"ippf-daily-persistent-{stamp}.tif"
    source_tif.parent.mkdir(parents=True, exist_ok=True)
    profile.update(
        driver="GTiff",
        count=1,
        dtype="float32",
        nodata=-9999.0,
        compress="deflate",
    )
    with rasterio.open(source_tif, "w", **profile) as target:
        target.write(np.where(np.isfinite(aggregate), aggregate, -9999.0), 1)
    cog_path = to_cog(source_tif, f"risico-libano-aggr-{stamp}")

    dataset_id = str(uuid5(NAMESPACE_URL, f"cnrs-cima:{CIMA_IPPF_AGGR_DATASET_NAME}"))
    style_definition = fireline_intensity_style()
    style = {
        "nodata": -9999,
        "rescale": style_definition["rescale"],
        "colormap": style_definition["colormap"],
        "opacity": 0.82,
        "class_breaks": style_definition["class_breaks"],
        "class_labels": style_definition["class_labels"],
        "legendMode": style_definition["legend_mode"],
        "resampling": "nearest",
        "source_product": "RISICOLIBANO IPPF",
        "aggregation": "daily upper-quartile persistence mean",
        "authoritative_input": True,
        "independent_derivation": True,
        "render_mode": "authoritative-cog",
    }
    with db.get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO datasets (
                    id, name, provider, category, data_type, format,
                    license, is_free, access_type, base_url, notes,
                    bbox, min_time, max_time, time_step_seconds
                ) VALUES (
                    %(id)s, %(name)s, 'CNRS Lebanon / CIMA-derived',
                    'forecast', 'raster', 'COG', 'Provider terms', true,
                    'public', %(base_url)s, %(notes)s,
                    ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                    %(time)s, %(time)s, 86400
                )
                ON CONFLICT (id) DO UPDATE SET
                    provider = EXCLUDED.provider,
                    notes = EXCLUDED.notes,
                    bbox = EXCLUDED.bbox,
                    min_time = LEAST(datasets.min_time, EXCLUDED.min_time),
                    max_time = GREATEST(datasets.max_time, EXCLUDED.max_time),
                    updated_at = now()
                """,
                {
                    "id": dataset_id,
                    "name": CIMA_IPPF_AGGR_DATASET_NAME,
                    "base_url": base_url,
                    "notes": (
                        "Independent CNRS daily persistent aggregate derived from the "
                        "authoritative CIMA RISICOLIBANO IPPF slices. It is not a copy "
                        "of the restricted myDEWETRA RISICO LIBANO AGGR layer."
                    ),
                    "west": bounds.left,
                    "south": bounds.bottom,
                    "east": bounds.right,
                    "north": bounds.top,
                    "time": valid_time,
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_variables (
                    dataset_id, variable_key, display_name, units,
                    priority, min_value, max_value, style_default
                ) VALUES (
                    %(dataset_id)s, %(variable)s,
                    'Daily Persistent Fireline Intensity - PPF', 'kW/m',
                    'high', 0, 5000, %(style)s
                )
                ON CONFLICT (dataset_id, variable_key) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    units = EXCLUDED.units,
                    min_value = EXCLUDED.min_value,
                    max_value = EXCLUDED.max_value,
                    style_default = EXCLUDED.style_default,
                    updated_at = now()
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": CIMA_IPPF_AGGR_VARIABLE,
                    "style": Json(style),
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_assets (
                    dataset_id, variable_key, asset_type, time, uri, checksum,
                    model_run_time, lead_time_hours
                ) VALUES (
                    %(dataset_id)s, %(variable)s, 'raster_cog', %(time)s,
                    %(uri)s, %(checksum)s, %(run_time)s, %(lead_time)s
                )
                ON CONFLICT (dataset_id, variable_key, time, uri) DO UPDATE SET
                    checksum = EXCLUDED.checksum,
                    model_run_time = EXCLUDED.model_run_time,
                    lead_time_hours = EXCLUDED.lead_time_hours
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": CIMA_IPPF_AGGR_VARIABLE,
                    "time": valid_time,
                    "uri": f"file://{cog_path.as_posix()}",
                    "checksum": sha256_file(cog_path),
                    "run_time": run_time,
                    "lead_time": int((valid_time - run_time).total_seconds() // 3600),
                },
            )
        conn.commit()
    return {
        "dataset": CIMA_IPPF_AGGR_DATASET_NAME,
        "valid_time": valid_time.isoformat(),
        "source_slices": len(source_paths),
        "cog_path": str(cog_path),
    }


def publish_cima_ippf_aggregates_from_catalog(
    settings,
    *,
    requested_run_time: datetime | None = None,
    requested_local_day: str | None = None,
) -> list[dict]:
    dataset_id = str(uuid5(NAMESPACE_URL, f"cnrs-cima:{CIMA_IPPF_DATASET_NAME}"))
    rows = db.fetch_all(
        """
        SELECT time, uri, model_run_time
        FROM dataset_assets
        WHERE dataset_id = %(dataset_id)s
          AND variable_key = %(variable)s
          AND asset_type = 'raster_cog'
          AND time IS NOT NULL
          AND model_run_time = COALESCE(%(run_time)s, (
              SELECT model_run_time
              FROM dataset_assets
              WHERE dataset_id = %(dataset_id)s
                AND variable_key = %(variable)s
                AND model_run_time IS NOT NULL
              GROUP BY model_run_time
              HAVING COUNT(*) >= 4
              ORDER BY model_run_time DESC
              LIMIT 1
          ))
        ORDER BY time
        """,
        {
            "dataset_id": dataset_id,
            "variable": CIMA_IPPF_VARIABLE,
            "run_time": requested_run_time,
        },
    )
    if not rows:
        return []

    local_zone = ZoneInfo("Asia/Beirut")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["time"].astimezone(local_zone).date().isoformat()].append(row)

    output_root = settings.data_root / "derived" / "cima" / "risico-libano-aggr"
    published = []
    selected_run_time = rows[0]["model_run_time"]
    for local_day, day_rows in grouped.items():
        if requested_local_day and local_day != requested_local_day:
            continue
        if len(day_rows) < 2:
            continue
        valid_time = max(row["time"] for row in day_rows)
        published.append(
            _publish_cima_aggregate(
                valid_time=valid_time,
                run_time=selected_run_time,
                source_paths=[
                    Path(row["uri"].removeprefix("file://")) for row in day_rows
                ],
                output_root=output_root,
                base_url=settings.cima_wcs_url or CIMA_WCS_DEFAULT_URL,
            )
        )
    if published:
        aggregate_dataset_id = str(
            uuid5(NAMESPACE_URL, f"cnrs-cima:{CIMA_IPPF_AGGR_DATASET_NAME}")
        )
        with db.get_conn() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE datasets
                    SET min_time = bounds.min_time,
                        max_time = bounds.max_time,
                        updated_at = now()
                    FROM (
                        SELECT MIN(time) AS min_time, MAX(time) AS max_time
                        FROM dataset_assets
                        WHERE dataset_id = %(dataset_id)s
                    ) AS bounds
                    WHERE datasets.id = %(dataset_id)s
                    """,
                    {"dataset_id": aggregate_dataset_id},
                )
            conn.commit()
    return published


def ingest_cima_ippf(
    settings,
    *,
    requested_run_time: datetime | None = None,
    valid_start: datetime | None = None,
    valid_end: datetime | None = None,
    include_aggregates: bool = False,
) -> dict:
    base_url = settings.cima_wcs_url or CIMA_WCS_DEFAULT_URL
    client = CimaRisicoWcsClient(base_url, settings.request_timeout_seconds)
    discovered = client.discover_ippf()
    available_runs = sorted({item.run_time for item in discovered})
    selected_run = requested_run_time or available_runs[-1]
    selected_run = selected_run.astimezone(timezone.utc)
    if selected_run not in available_runs:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"CIMA run {selected_run.isoformat()} is unavailable",
        )
    selected = [
        item
        for item in discovered
        if item.run_time == selected_run
        and (valid_start is None or item.valid_time >= valid_start)
        and (valid_end is None or item.valid_time <= valid_end)
    ]
    if not selected:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No CIMA IPPF coverages match the requested run and validity window",
        )
    raw_root = settings.data_root / "raw" / "cima" / "risicolibano-ippf"
    interim_root = settings.data_root / "interim" / "cima" / "risicolibano-ippf"
    published = []
    for coverage in selected:
        raw_path = raw_root / f"{coverage.coverage_id}.tif"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if not raw_path.exists():
            raw_path.write_bytes(client.download(coverage))
        normalized_path = interim_root / f"{coverage.coverage_id}-normalized.tif"
        metadata = _normalize_coverage(raw_path, normalized_path)
        cog_path = to_cog(normalized_path, coverage.coverage_id)
        _publish_coverage(coverage, cog_path, metadata, base_url)
        published.append(
            {
                "coverage_id": coverage.coverage_id,
                "run_time": coverage.run_time.isoformat(),
                "valid_time": coverage.valid_time.isoformat(),
                "lead_time_hours": coverage.lead_time_hours,
                "cog_path": str(cog_path),
                "valid_cells": metadata["valid_cells"],
                "minimum": metadata["minimum"],
                "maximum": metadata["maximum"],
            }
        )
    aggregates = (
        publish_cima_ippf_aggregates_from_catalog(
            settings,
            requested_run_time=selected_run,
        )
        if include_aggregates
        else []
    )
    return {
        "status": "complete",
        "source": base_url,
        "aggregates": aggregates,
        "latest_run": selected_run.isoformat(),
        "discovered_coverages": len(discovered),
        "published_coverages": published,
    }
