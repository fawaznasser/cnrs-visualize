from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import rasterio
import requests
from psycopg.types.json import Json
from rasterio.features import rasterize
from rasterio.transform import from_origin
from requests.adapters import HTTPAdapter
from requests.exceptions import JSONDecodeError
from shapely import make_valid
from shapely.geometry import MultiPolygon, mapping, shape
from urllib3.util.retry import Retry

from app import db
from app.raster_utils import to_cog
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.portrayal import aggregated_rate_of_spread_style
from app.risico.storage import sha256_file


CIMA_WFS_DEFAULT_URL = "https://dds.cimafoundation.org/dds/wfs"
CIMA_AGGR_DATASET_NAME = "RISICO LIBANO AGGR"
CIMA_AGGR_DATASET_ID = str(
    uuid5(NAMESPACE_URL, "cnrs-cima:RISICO LIBANO AGGR")
)
CIMA_AGGR_VARIABLE = "GEN-PERC75-V"
CIMA_AGGR_SPATIAL_RESOLUTION = "Mohafaza"
CIMA_AGGR_PROVIDER_STYLE = "ACR4RISICO_V_AGGR"
CIMA_AGGR_LEGACY_VARIABLE = "IPPF_DAILY_PERSISTENT"
CIMA_AGGR_LAYER_PATTERN = re.compile(
    rb"(RISICOLIBANO_AGGR_RISICOLIBANO_AGGR_RISICOLIBANO_"
    rb"Mohafaza_GEN-PERC75-V_(\d{13})_(\d{13}))"
)
EXPECTED_GOVERNORATES = {
    "akkar",
    "baalbekhermel",
    "beirut",
    "bekaa",
    "mountlebanon",
    "nabatiye",
    "north",
    "south",
}


@dataclass(frozen=True, order=True)
class CimaAggregateLayer:
    run_time: datetime
    valid_time: datetime
    layer_name: str

    @property
    def lead_time_hours(self) -> int:
        return int((self.valid_time - self.run_time).total_seconds() // 3600)


def parse_cima_aggregate_layers(capabilities: bytes) -> tuple[CimaAggregateLayer, ...]:
    layers: dict[str, CimaAggregateLayer] = {}
    for match in CIMA_AGGR_LAYER_PATTERN.finditer(capabilities):
        layer_name = match.group(1).decode("utf-8")
        run_time = datetime.fromtimestamp(int(match.group(2)) / 1000, tz=timezone.utc)
        valid_time = datetime.fromtimestamp(int(match.group(3)) / 1000, tz=timezone.utc)
        layers[layer_name] = CimaAggregateLayer(run_time, valid_time, layer_name)
    return tuple(sorted(layers.values()))


def cima_wfs_url(wcs_url: str | None) -> str:
    value = (wcs_url or CIMA_WFS_DEFAULT_URL).rstrip("/")
    if value.lower().endswith("/wcs"):
        return f"{value[:-4]}/wfs"
    return value


class CimaRisicoAggregateWfsClient:
    """Numeric adapter for CIMA's public governorate-level RISICO aggregate."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: int = 120,
        retries: int = 4,
    ):
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "cnrs-cima-risico-aggr-wfs/1.0"})
        retry = Retry(
            total=max(0, retries),
            connect=max(0, retries),
            read=max(0, retries),
            status=max(0, retries),
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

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
                f"CIMA DDS WFS request failed: {exc}",
                retryable=True,
            ) from exc

    def discover(self) -> tuple[CimaAggregateLayer, ...]:
        response = self._get(
            {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetCapabilities",
            }
        )
        layers = parse_cima_aggregate_layers(response.content)
        if not layers:
            raise PipelineError(
                ErrorCategory.PRODUCT_NOT_FOUND,
                (
                    "CIMA DDS does not currently advertise the Mohafaza "
                    "GEN-PERC75-V RISICO LIBANO AGGR layer"
                ),
                retryable=True,
            )
        return layers

    def download(self, layer: CimaAggregateLayer) -> dict:
        response = self._get(
            {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": layer.layer_name,
                "outputFormat": "application/json",
                "srsName": "EPSG:4326",
            }
        )
        try:
            payload = response.json()
        except JSONDecodeError as exc:
            raise PipelineError(
                ErrorCategory.INVALID_CONTENT_TYPE,
                "CIMA RISICO LIBANO AGGR GetFeature did not return GeoJSON",
            ) from exc
        validate_feature_collection(payload)
        return payload


def _normalized_name(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())


def _feature_name(properties: dict) -> str:
    values = {str(key).lower(): value for key, value in properties.items()}
    for key in ("mohafaza", "name", "adm1_name"):
        if values.get(key) not in (None, ""):
            return str(values[key])
    raise PipelineError(
        ErrorCategory.OUTPUT_VALIDATION_FAILED,
        "CIMA aggregate feature is missing its Mohafaza name",
    )


def _valid_polygonal_geometry(geometry, name: str):
    repaired = not geometry.is_valid
    candidate = make_valid(geometry) if repaired else geometry
    if candidate.geom_type == "GeometryCollection":
        polygons = []
        for part in candidate.geoms:
            if part.geom_type == "Polygon":
                polygons.append(part)
            elif part.geom_type == "MultiPolygon":
                polygons.extend(part.geoms)
        candidate = MultiPolygon(polygons)
    if (
        candidate.is_empty
        or candidate.geom_type not in {"Polygon", "MultiPolygon"}
        or not candidate.is_valid
    ):
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"CIMA aggregate geometry cannot be repaired for {name}",
        )
    return candidate, repaired


def validate_feature_collection(payload: dict) -> list[dict]:
    if payload.get("type") != "FeatureCollection" or not isinstance(
        payload.get("features"), list
    ):
        raise PipelineError(
            ErrorCategory.INVALID_CONTENT_TYPE,
            "CIMA aggregate response is not a GeoJSON FeatureCollection",
        )

    validated = []
    names = set()
    for feature in payload["features"]:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                "CIMA aggregate response contains an invalid feature",
            )
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                "CIMA aggregate feature has no properties",
            )
        try:
            value = float(properties["VALUE"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                "CIMA aggregate feature has no numeric VALUE",
            ) from exc
        if not np.isfinite(value) or value < -1000 or value > 1000:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"CIMA aggregate VALUE is outside the provider range: {value}",
            )
        name = _feature_name(properties)
        try:
            geometry = shape(feature.get("geometry"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"CIMA aggregate geometry cannot be decoded for {name}",
            ) from exc
        if geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"CIMA aggregate geometry is invalid for {name}",
            )
        geometry, geometry_repaired = _valid_polygonal_geometry(geometry, name)
        normalized_name = _normalized_name(name)
        if normalized_name in names:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"CIMA aggregate response contains duplicate Mohafaza {name}",
            )
        names.add(normalized_name)
        validated.append(
            {
                "name": name,
                "value": value,
                "geometry": mapping(geometry),
                "bounds": geometry.bounds,
                "geometry_repaired": geometry_repaired,
            }
        )

    if names != EXPECTED_GOVERNORATES:
        missing = sorted(EXPECTED_GOVERNORATES - names)
        unexpected = sorted(names - EXPECTED_GOVERNORATES)
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            (
                "CIMA aggregate governorate coverage is incomplete "
                f"(missing={missing}, unexpected={unexpected})"
            ),
        )
    return validated


def _rasterize_features(
    features: list[dict],
    destination: Path,
    *,
    pixel_size_degrees: float = 0.001,
) -> dict:
    west = min(item["bounds"][0] for item in features)
    south = min(item["bounds"][1] for item in features)
    east = max(item["bounds"][2] for item in features)
    north = max(item["bounds"][3] for item in features)
    width = max(1, math.ceil((east - west) / pixel_size_degrees))
    height = max(1, math.ceil((north - south) / pixel_size_degrees))
    transform = from_origin(west, north, pixel_size_degrees, pixel_size_degrees)
    values = rasterize(
        [(item["geometry"], item["value"]) for item in features],
        out_shape=(height, width),
        transform=transform,
        fill=-9999.0,
        dtype="float32",
        all_touched=False,
    )
    valid = values != -9999.0
    if not np.any(valid):
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "CIMA aggregate rasterization produced no valid cells",
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        destination,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
        compress="deflate",
    ) as target:
        target.write(values, 1)
        target.update_tags(
            1,
            variable=CIMA_AGGR_VARIABLE,
            units="m/h",
            spatial_resolution=CIMA_AGGR_SPATIAL_RESOLUTION,
            provider_style=CIMA_AGGR_PROVIDER_STYLE,
        )
    return {
        "west": west,
        "south": south,
        "east": east,
        "north": north,
        "minimum": float(values[valid].min()),
        "maximum": float(values[valid].max()),
        "valid_cells": int(valid.sum()),
        "feature_count": len(features),
        "repaired_features": sorted(
            item["name"] for item in features if item["geometry_repaired"]
        ),
        "governorate_values": {
            item["name"]: item["value"] for item in sorted(features, key=lambda item: item["name"])
        },
    }


def _publish_layer(
    layer: CimaAggregateLayer,
    cog_path: Path,
    metadata: dict,
    base_url: str,
) -> None:
    # Keep the CIMA UUID stable across ingestion and catalog migrations.
    dataset_id = CIMA_AGGR_DATASET_ID
    style_definition = aggregated_rate_of_spread_style()
    style = {
        "nodata": -9999,
        "rescale": style_definition["rescale"],
        "colormap": style_definition["colormap"],
        "opacity": 0.82,
        "class_breaks": style_definition["class_breaks"],
        "class_labels": style_definition["class_labels"],
        "legendMode": style_definition["legend_mode"],
        "legend_subtitle": "CIMA 75th-percentile mean rate of spread by Mohafaza",
        "resampling": "nearest",
        "source_product": "RISICOLIBANO_AGGR",
        "source_variable": CIMA_AGGR_VARIABLE,
        "statistic": "75th percentile mean rate of spread (PPF)",
        "spatial_resolution": CIMA_AGGR_SPATIAL_RESOLUTION,
        "authoritative_portrayal": True,
        "render_mode": "authoritative-cog",
        "provider_wms_style": CIMA_AGGR_PROVIDER_STYLE,
    }
    with db.get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM dataset_assets
                WHERE dataset_id = %(dataset_id)s
                  AND variable_key = %(legacy_variable)s
                """,
                {
                    "dataset_id": dataset_id,
                    "legacy_variable": CIMA_AGGR_LEGACY_VARIABLE,
                },
            )
            cursor.execute(
                """
                DELETE FROM dataset_variables
                WHERE dataset_id = %(dataset_id)s
                  AND variable_key = %(legacy_variable)s
                """,
                {
                    "dataset_id": dataset_id,
                    "legacy_variable": CIMA_AGGR_LEGACY_VARIABLE,
                },
            )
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
                    %(time)s, %(time)s, 86400
                )
                ON CONFLICT (id) DO UPDATE SET
                    name = EXCLUDED.name,
                    provider = EXCLUDED.provider,
                    category = EXCLUDED.category,
                    data_type = EXCLUDED.data_type,
                    format = EXCLUDED.format,
                    base_url = EXCLUDED.base_url,
                    notes = EXCLUDED.notes,
                    bbox = EXCLUDED.bbox,
                    updated_at = now()
                """,
                {
                    "id": dataset_id,
                    "name": CIMA_AGGR_DATASET_NAME,
                    "base_url": base_url,
                    "notes": (
                        "Authoritative CIMA RISICOLIBANO_AGGR GEN-PERC75-V numeric "
                        "features at Mohafaza resolution, archived from the public DDS "
                        "WFS and rasterized without interpolation. This is the product "
                        "shown by DEWETRA as Lebanon Wildfire Risk Index."
                    ),
                    "west": metadata["west"],
                    "south": metadata["south"],
                    "east": metadata["east"],
                    "north": metadata["north"],
                    "time": layer.valid_time,
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_variables (
                    dataset_id, variable_key, display_name, units,
                    priority, min_value, max_value, style_default
                ) VALUES (
                    %(dataset_id)s, %(variable)s,
                    '75th Percentile Mean Rate of Spread (PPF)', 'm/h',
                    'high', 0, 1000, %(style)s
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
                    "variable": CIMA_AGGR_VARIABLE,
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
                    "variable": CIMA_AGGR_VARIABLE,
                    "time": layer.valid_time,
                    "uri": f"file://{cog_path.as_posix()}",
                    "checksum": sha256_file(cog_path),
                    "run_time": layer.run_time,
                    "lead_time": layer.lead_time_hours,
                },
            )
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
                      AND variable_key = %(variable)s
                ) AS bounds
                WHERE datasets.id = %(dataset_id)s
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": CIMA_AGGR_VARIABLE,
                },
            )
        conn.commit()


def latest_cima_aggregate_run(settings) -> datetime:
    client = CimaRisicoAggregateWfsClient(
        cima_wfs_url(settings.cima_wcs_url),
        settings.request_timeout_seconds,
        settings.request_retries,
    )
    return max(layer.run_time for layer in client.discover())


def ingest_cima_aggregate(
    settings,
    *,
    requested_run_time: datetime | None = None,
    requested_valid_day: str | None = None,
) -> dict:
    base_url = cima_wfs_url(settings.cima_wcs_url)
    client = CimaRisicoAggregateWfsClient(
        base_url,
        settings.request_timeout_seconds,
        settings.request_retries,
    )
    discovered = client.discover()
    available_runs = sorted({layer.run_time for layer in discovered})
    selected_run = requested_run_time or available_runs[-1]
    if selected_run.tzinfo is None:
        selected_run = selected_run.replace(tzinfo=timezone.utc)
    selected_run = selected_run.astimezone(timezone.utc)
    selected = [
        layer
        for layer in discovered
        if layer.run_time == selected_run
        and (
            requested_valid_day is None
            or layer.valid_time.date().isoformat() == requested_valid_day
        )
    ]
    if not selected:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            (
                "No CIMA RISICO LIBANO AGGR Mohafaza GEN-PERC75-V layer matches "
                f"run={selected_run.isoformat()} valid_day={requested_valid_day or 'any'}; "
                "the generated upstream WFS layer may no longer be advertised"
            ),
            retryable=True,
        )

    raw_root = settings.data_root / "raw" / "cima" / "risicolibano-aggr"
    interim_root = settings.data_root / "interim" / "cima" / "risicolibano-aggr"
    published = []
    for layer in selected:
        payload = client.download(layer)
        features = validate_feature_collection(payload)
        raw_path = raw_root / f"{layer.layer_name}.geojson"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )
        source_tif = interim_root / f"{layer.layer_name}.tif"
        metadata = _rasterize_features(features, source_tif)
        cog_path = to_cog(source_tif, layer.layer_name.lower())
        _publish_layer(layer, cog_path, metadata, base_url)
        published.append(
            {
                "layer_name": layer.layer_name,
                "run_time": layer.run_time.isoformat(),
                "valid_time": layer.valid_time.isoformat(),
                "lead_time_hours": layer.lead_time_hours,
                "source_path": str(raw_path),
                "cog_path": str(cog_path),
                **metadata,
            }
        )
    return {
        "status": "complete",
        "source": base_url,
        "latest_run": selected_run.isoformat(),
        "discovered_layers": len(discovered),
        "published": published,
    }
