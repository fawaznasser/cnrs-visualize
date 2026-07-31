from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import rasterio
import requests
from psycopg.types.json import Json

from app import db
from app.raster_utils import to_cog
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.portrayal import fireline_intensity_style
from app.risico.storage import sha256_file


CIMA_WCS_DEFAULT_URL = "https://dds.cimafoundation.org/dds/wcs"
CIMA_IPPF_DATASET_NAME = "RISICO LIBANO"
CIMA_IPPF_DATASET_ID = str(
    uuid5(
        NAMESPACE_URL,
        "cnrs-cima:RISICO Lebanon Operational Fireline Intensity - PPF",
    )
)
CIMA_IPPF_VARIABLE = "IPPF"
CIMA_IPPF_PATTERN = re.compile(
    rb"(dds__RISICOLIBANO_RISICOLIBANO_IPPF_-_(\d{13})_(\d{13}))"
)
CIMA_RISICOLEBANON_DATASET_NAME = (
    "RISICOLEBANON CIMA Reference Fireline Intensity"
)
CIMA_RISICOLEBANON_DATASET_ID = str(
    uuid5(
        NAMESPACE_URL,
        "cnrs-cima:RISICOLEBANON Operational Fireline Intensity - I",
    )
)
CIMA_RISICOLEBANON_VARIABLE = "I"
CIMA_RISICOLEBANON_PATTERN = re.compile(
    rb"(dds__RISICOLEBANON_RISICOLEBANON_I_-_(\d{13})_(\d{13}))"
)


@dataclass(frozen=True)
class CimaRasterProduct:
    dataset_id: str
    dataset_name: str
    variable_key: str
    display_name: str
    coverage_pattern: re.Pattern[bytes]
    storage_slug: str
    source_product: str
    notes: str


CIMA_IPPF_PRODUCT = CimaRasterProduct(
    dataset_id=CIMA_IPPF_DATASET_ID,
    dataset_name=CIMA_IPPF_DATASET_NAME,
    variable_key=CIMA_IPPF_VARIABLE,
    display_name="Fireline Intensity - PPF",
    coverage_pattern=CIMA_IPPF_PATTERN,
    storage_slug="risicolibano-ippf",
    source_product="RISICOLIBANO IPPF",
    notes=(
        "Operational RISICOLIBANO IPPF numeric coverage ingested directly "
        "from the public CIMA DDS WCS. Values and valid-cell coverage are "
        "preserved; negative provider sentinels are transparent NoData. "
        "This is the authoritative RISICO LIBANO dashboard product and is "
        "distinct from the local CNRS research reconstruction."
    ),
)

CIMA_RISICOLEBANON_PRODUCT = CimaRasterProduct(
    dataset_id=CIMA_RISICOLEBANON_DATASET_ID,
    dataset_name=CIMA_RISICOLEBANON_DATASET_NAME,
    variable_key=CIMA_RISICOLEBANON_VARIABLE,
    display_name="Fireline Intensity",
    coverage_pattern=CIMA_RISICOLEBANON_PATTERN,
    storage_slug="risicolebanon-i",
    source_product="RISICOLEBANON I",
    notes=(
        "External CIMA RISICOLEBANON fireline-intensity coverage retained only "
        "for numerical validation. It is not the locally executed dashboard "
        "RISICOLEBANON Rate of Spread product."
    ),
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
    return parse_product_coverages(capabilities, CIMA_IPPF_PRODUCT)


def parse_risicolebanon_coverages(capabilities: bytes) -> tuple[CimaCoverage, ...]:
    return parse_product_coverages(capabilities, CIMA_RISICOLEBANON_PRODUCT)


def parse_product_coverages(
    capabilities: bytes,
    product: CimaRasterProduct,
) -> tuple[CimaCoverage, ...]:
    coverages: dict[str, CimaCoverage] = {}
    for match in product.coverage_pattern.finditer(capabilities):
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
        return self.discover(CIMA_IPPF_PRODUCT)

    def discover_risicolebanon(self) -> tuple[CimaCoverage, ...]:
        return self.discover(CIMA_RISICOLEBANON_PRODUCT)

    def discover(self, product: CimaRasterProduct) -> tuple[CimaCoverage, ...]:
        response = self._get({"service": "WCS", "request": "GetCapabilities"})
        coverages = parse_product_coverages(response.content, product)
        if not coverages:
            raise PipelineError(
                ErrorCategory.PRODUCT_NOT_FOUND,
                f"CIMA DDS does not currently advertise {product.source_product} coverages",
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


def _publish_coverage(
    coverage: CimaCoverage,
    cog_path: Path,
    metadata: dict,
    base_url: str,
    product: CimaRasterProduct,
) -> None:
    # Preserve the original catalog UUID so historical CIMA assets retain lineage.
    dataset_id = product.dataset_id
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
        "source_product": product.source_product,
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
                    name = EXCLUDED.name,
                    provider = EXCLUDED.provider,
                    category = EXCLUDED.category,
                    data_type = EXCLUDED.data_type,
                    format = EXCLUDED.format,
                    access_type = EXCLUDED.access_type,
                    base_url = EXCLUDED.base_url,
                    notes = EXCLUDED.notes,
                    bbox = EXCLUDED.bbox,
                    min_time = LEAST(datasets.min_time, EXCLUDED.min_time),
                    max_time = GREATEST(datasets.max_time, EXCLUDED.max_time),
                    updated_at = now()
                """,
                {
                    "id": dataset_id,
                    "name": product.dataset_name,
                    "base_url": base_url,
                    "notes": product.notes,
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
                    %(dataset_id)s, %(variable)s, %(display_name)s, 'kW/m',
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
                    "variable": product.variable_key,
                    "display_name": product.display_name,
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
                    "variable": product.variable_key,
                    "time": coverage.valid_time,
                    "uri": f"file://{cog_path.as_posix()}",
                    "checksum": sha256_file(cog_path),
                    "run_time": coverage.run_time,
                    "lead_time": coverage.lead_time_hours,
                },
            )
        conn.commit()


def ingest_cima_ippf(
    settings,
    *,
    requested_run_time: datetime | None = None,
    valid_start: datetime | None = None,
    valid_end: datetime | None = None,
) -> dict:
    return ingest_cima_raster_product(
        settings,
        product=CIMA_IPPF_PRODUCT,
        requested_run_time=requested_run_time,
        valid_start=valid_start,
        valid_end=valid_end,
    )


def ingest_cima_risicolebanon(
    settings,
    *,
    requested_run_time: datetime | None = None,
    valid_start: datetime | None = None,
    valid_end: datetime | None = None,
) -> dict:
    return ingest_cima_raster_product(
        settings,
        product=CIMA_RISICOLEBANON_PRODUCT,
        requested_run_time=requested_run_time,
        valid_start=valid_start,
        valid_end=valid_end,
    )


def ingest_cima_raster_product(
    settings,
    *,
    product: CimaRasterProduct,
    requested_run_time: datetime | None = None,
    valid_start: datetime | None = None,
    valid_end: datetime | None = None,
) -> dict:
    base_url = settings.cima_wcs_url or CIMA_WCS_DEFAULT_URL
    client = CimaRisicoWcsClient(base_url, settings.request_timeout_seconds)
    discovered = client.discover(product)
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
            f"No CIMA {product.source_product} coverages match the requested run and validity window",
        )
    raw_root = settings.data_root / "raw" / "cima" / product.storage_slug
    interim_root = settings.data_root / "interim" / "cima" / product.storage_slug
    published = []
    for coverage in selected:
        raw_path = raw_root / f"{coverage.coverage_id}.tif"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if not raw_path.exists():
            raw_path.write_bytes(client.download(coverage))
        normalized_path = interim_root / f"{coverage.coverage_id}-normalized.tif"
        metadata = _normalize_coverage(raw_path, normalized_path)
        cog_path = to_cog(normalized_path, coverage.coverage_id)
        _publish_coverage(coverage, cog_path, metadata, base_url, product)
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
    return {
        "status": "complete",
        "source": base_url,
        "product": product.source_product,
        "dataset_id": product.dataset_id,
        "variable_key": product.variable_key,
        "latest_run": selected_run.isoformat(),
        "discovered_coverages": len(discovered),
        "published_coverages": published,
    }
