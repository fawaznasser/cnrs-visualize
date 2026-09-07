from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

import fiona
from fiona.model import to_dict as fiona_to_dict
import numpy as np
import requests
from rasterio.features import geometry_mask, rasterize
from rasterio.warp import transform_geom

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.portrayal import aggregated_rate_of_spread_style
from app.risico.storage import sha256_file


def _upper_tail_mean(values: np.ndarray, percentile: int) -> float:
    """Return the deterministic mean of the largest (100-percentile)% samples."""
    samples = np.asarray(values, dtype="float64").reshape(-1)
    if samples.size == 0:
        raise ValueError("Upper-tail mean requires at least one sample")
    tail_fraction = (100 - percentile) / 100
    tail_size = max(1, int(np.ceil(samples.size * tail_fraction)))
    first_tail_index = samples.size - tail_size
    tail = np.partition(samples, first_tail_index)[first_tail_index:]
    return float(np.mean(tail))


STATISTICS: dict[str, tuple[str, Callable[[np.ndarray], float]]] = {
    "MEAN_V": ("Mean Rate of Spread", lambda values: float(np.mean(values))),
    "P50_MEAN_V": (
        "50th Percentile Mean Rate of Spread",
        lambda values: _upper_tail_mean(values, 50),
    ),
    "P75_MEAN_V": (
        "75th Percentile Mean Rate of Spread",
        lambda values: _upper_tail_mean(values, 75),
    ),
    "P90_MEAN_V": (
        "90th Percentile Mean Rate of Spread",
        lambda values: _upper_tail_mean(values, 90),
    ),
}

RESOLUTIONS = ("Mohafaza", "Caza", "Cadast")
MINIMUM_FEATURE_COUNTS = {"Mohafaza": 8, "Caza": 20, "Cadast": 100}


@dataclass(frozen=True)
class BoundaryCollection:
    resolution: str
    source_url: str
    cache_path: Path
    checksum: str
    features: list[dict]


@dataclass(frozen=True)
class ZonalRateOfSpread:
    raster: np.ndarray
    zone_values: dict[str, float]
    statistic_code: str
    statistic_label: str
    spatial_resolution: str
    source_valid_cells: int
    output_valid_cells: int
    minimum: float
    maximum: float
    method: str = "spatial_zonal_statistic_of_local_risico_rate_of_spread"
    time_step_count: int = 1

    def metadata(self) -> dict:
        return {
            "zone_values": self.zone_values,
            "zone_count": len(self.zone_values),
            "statistic_code": self.statistic_code,
            "statistic": self.statistic_label,
            "spatial_resolution": self.spatial_resolution,
            "source_valid_cells": self.source_valid_cells,
            "output_valid_cells": self.output_valid_cells,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "method": self.method,
            "time_step_count": self.time_step_count,
        }


def _boundary_url(settings, resolution: str) -> str:
    urls = {
        "Mohafaza": settings.cnrs_adm1_geojson_url,
        "Caza": settings.cnrs_adm2_geojson_url,
        "Cadast": settings.cnrs_adm3_geojson_url,
    }
    try:
        return urls[resolution]
    except KeyError as exc:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"Unsupported RISICOLEBANON aggregate resolution: {resolution}",
        ) from exc


def _boundary_path(settings, resolution: str) -> Path | None:
    paths = {
        "Mohafaza": getattr(settings, "cnrs_adm1_path", None),
        "Caza": getattr(settings, "cnrs_adm2_path", None),
        "Cadast": getattr(settings, "cnrs_adm3_path", None),
    }
    try:
        return paths[resolution]
    except KeyError as exc:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"Unsupported RISICOLEBANON aggregate resolution: {resolution}",
        ) from exc


def _load_local_boundaries(path: Path, resolution: str) -> BoundaryCollection:
    try:
        with fiona.open(path) as source:
            source_crs = source.crs_wkt or source.crs
            if not source_crs:
                raise PipelineError(
                    ErrorCategory.CRS_TRANSFORM_FAILED,
                    f"Local {resolution} boundaries have no CRS: {path}",
                )
            features = []
            for raw_feature in source:
                feature = fiona_to_dict(raw_feature)
                geometry = feature.get("geometry")
                if not geometry:
                    continue
                features.append(
                    {
                        "type": "Feature",
                        "id": feature.get("id"),
                        "properties": dict(feature.get("properties") or {}),
                        "geometry": transform_geom(
                            source_crs,
                            "EPSG:4326",
                            geometry,
                            precision=7,
                        ),
                    }
                )
    except PipelineError:
        raise
    except (OSError, ValueError, fiona.errors.FionaError) as exc:
        raise PipelineError(
            ErrorCategory.CORRUPT_FILE,
            f"Unable to read local {resolution} boundaries: {path}",
        ) from exc

    minimum = MINIMUM_FEATURE_COUNTS[resolution]
    if len(features) < minimum:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"{resolution} boundaries contain {len(features)} features; "
            f"at least {minimum} are required",
        )
    return BoundaryCollection(
        resolution=resolution,
        source_url=f"local:{path.name}",
        cache_path=path,
        checksum=sha256_file(path),
        features=features,
    )


def load_boundary_collection(settings, resolution: str) -> BoundaryCollection:
    local_path = _boundary_path(settings, resolution)
    if local_path and local_path.exists():
        return _load_local_boundaries(local_path, resolution)

    source_url = _boundary_url(settings, resolution)
    if not source_url:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"No boundary source is configured for {resolution}",
        )
    cache_path = (
        settings.data_root
        / "raw"
        / "boundaries"
        / f"lebanon-{resolution.lower()}-boundaries.geojson"
    )
    if not cache_path.exists():
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            response = requests.get(
                source_url,
                timeout=settings.request_timeout_seconds,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise PipelineError(
                ErrorCategory.SOURCE_UNAVAILABLE,
                f"Unable to retrieve {resolution} boundaries: {exc}",
                retryable=True,
            ) from exc
        temporary = cache_path.with_suffix(".geojson.part")
        temporary.write_bytes(response.content)
        temporary.replace(cache_path)

    try:
        collection = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(
            ErrorCategory.CORRUPT_FILE,
            f"Invalid cached {resolution} boundary collection: {cache_path}",
        ) from exc
    features = [
        feature
        for feature in collection.get("features", [])
        if feature.get("geometry")
    ]
    minimum = MINIMUM_FEATURE_COUNTS[resolution]
    if len(features) < minimum:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"{resolution} boundaries contain {len(features)} features; "
            f"at least {minimum} are required",
        )
    return BoundaryCollection(
        resolution=resolution,
        source_url=source_url,
        cache_path=cache_path,
        checksum=sha256_file(cache_path),
        features=features,
    )


def _zone_name(feature: dict, index: int) -> str:
    properties = feature.get("properties") or {}
    for key in (
        "MOH_New_En",
        "CAZA_Eng",
        "CAD_NAME_1",
        "ACS_NAME",
        "ACS_CODE",
        "Name",
        "NAME",
        "name",
        "shapeName",
        "ADM3_EN",
        "ADM2_EN",
        "ADM1_EN",
        "OBJECTID",
    ):
        value = properties.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return str(feature.get("id") or f"zone-{index + 1}")


def aggregate_rate_of_spread(
    values: np.ndarray,
    *,
    profile: dict,
    boundaries: BoundaryCollection,
    statistic_code: str,
) -> ZonalRateOfSpread:
    return aggregate_rate_of_spread_statistics(
        values,
        profile=profile,
        boundaries=boundaries,
        statistic_codes=(statistic_code,),
    )[statistic_code]


def aggregate_rate_of_spread_statistics(
    values: np.ndarray,
    *,
    profile: dict,
    boundaries: BoundaryCollection,
    statistic_codes: tuple[str, ...] | None = None,
) -> dict[str, ZonalRateOfSpread]:
    source_values = np.asarray(values, dtype="float32").squeeze()
    if source_values.ndim != 2:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"Rate-of-spread aggregation requires a 2D raster, got {source_values.shape}",
        )
    requested_codes = statistic_codes or tuple(STATISTICS)
    for statistic_code in requested_codes:
        if statistic_code not in STATISTICS:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"Unsupported rate-of-spread statistic: {statistic_code}",
            )
    source_crs = profile.get("crs")
    transform = profile.get("transform")
    if source_crs is None or transform is None:
        raise PipelineError(
            ErrorCategory.CRS_TRANSFORM_FAILED,
            "Rate-of-spread raster profile must include CRS and transform",
        )
    source_valid = np.isfinite(source_values) & (source_values >= 0)
    if not np.any(source_valid):
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "Local rate-of-spread raster contains no valid non-negative values",
        )

    shapes_by_statistic: dict[str, list[tuple[dict, float]]] = {
        code: [] for code in requested_codes
    }
    zone_values_by_statistic: dict[str, dict[str, float]] = {
        code: {} for code in requested_codes
    }
    for index, feature in enumerate(boundaries.features):
        projected = transform_geom("EPSG:4326", source_crs, feature["geometry"])
        mask = geometry_mask(
            [projected],
            out_shape=source_values.shape,
            transform=transform,
            invert=True,
            all_touched=False,
        )
        samples = source_values[mask & source_valid]
        if samples.size == 0:
            continue
        base_name = _zone_name(feature, index)
        for statistic_code in requested_codes:
            _, reducer = STATISTICS[statistic_code]
            value = reducer(samples)
            zone_values = zone_values_by_statistic[statistic_code]
            name = base_name
            if name in zone_values:
                name = f"{name} ({index + 1})"
            zone_values[name] = value
            shapes_by_statistic[statistic_code].append((projected, value))

    minimum_zones = MINIMUM_FEATURE_COUNTS[boundaries.resolution]
    overlapping_zones = len(zone_values_by_statistic[requested_codes[0]])
    if overlapping_zones < minimum_zones:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"Only {overlapping_zones} {boundaries.resolution} zones overlap the local "
            f"rate-of-spread grid; at least {minimum_zones} are required",
        )
    results = {}
    for statistic_code in requested_codes:
        output = rasterize(
            shapes_by_statistic[statistic_code],
            out_shape=source_values.shape,
            transform=transform,
            fill=np.nan,
            all_touched=False,
            dtype="float32",
        )
        output_valid = np.isfinite(output)
        if not np.any(output_valid):
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"{statistic_code} zonal rate-of-spread output contains no valid cells",
            )
        results[statistic_code] = ZonalRateOfSpread(
            raster=output,
            zone_values=dict(
                sorted(zone_values_by_statistic[statistic_code].items())
            ),
            statistic_code=statistic_code,
            statistic_label=STATISTICS[statistic_code][0],
            spatial_resolution=boundaries.resolution,
            source_valid_cells=int(np.count_nonzero(source_valid)),
            output_valid_cells=int(np.count_nonzero(output_valid)),
            minimum=float(np.nanmin(output)),
            maximum=float(np.nanmax(output)),
        )
    return results


def aggregate_daily_rate_of_spread_statistics(
    values: np.ndarray,
    *,
    profile: dict,
    boundaries: BoundaryCollection,
    expected_steps: int = 8,
    statistic_codes: tuple[str, ...] | None = None,
) -> dict[str, ZonalRateOfSpread]:
    """Aggregate pooled zone-cell samples over a complete tri-hourly UTC day."""
    frames = np.asarray(values, dtype="float32")
    if frames.ndim != 3:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"Daily rate-of-spread aggregation requires a 3D time stack, got {frames.shape}",
        )
    if frames.shape[0] != expected_steps:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"Daily rate-of-spread aggregation requires {expected_steps} complete "
            f"tri-hourly slices, received {frames.shape[0]}",
        )

    requested_codes = statistic_codes or tuple(STATISTICS)
    for statistic_code in requested_codes:
        if statistic_code not in STATISTICS:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"Unsupported rate-of-spread statistic: {statistic_code}",
            )
    source_crs = profile.get("crs")
    transform = profile.get("transform")
    if source_crs is None or transform is None:
        raise PipelineError(
            ErrorCategory.CRS_TRANSFORM_FAILED,
            "Rate-of-spread raster profile must include CRS and transform",
        )
    source_valid = np.isfinite(frames) & (frames >= 0)
    if not np.any(source_valid):
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "Daily local rate-of-spread stack contains no valid non-negative values",
        )
    common_valid = np.all(source_valid, axis=0)
    changing_mask_cells = int(
        np.count_nonzero(np.any(source_valid != source_valid[0], axis=0))
    )
    if changing_mask_cells:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "Daily rate-of-spread validity mask changes between tri-hourly slices "
            f"({changing_mask_cells} cells); aggregation would be temporally biased",
        )

    shapes_by_statistic: dict[str, list[tuple[dict, float]]] = {
        code: [] for code in requested_codes
    }
    zone_values_by_statistic: dict[str, dict[str, float]] = {
        code: {} for code in requested_codes
    }
    for index, feature in enumerate(boundaries.features):
        projected = transform_geom("EPSG:4326", source_crs, feature["geometry"])
        mask = geometry_mask(
            [projected],
            out_shape=frames.shape[1:],
            transform=transform,
            invert=True,
            all_touched=False,
        )
        base_name = _zone_name(feature, index)
        spatial_mask = mask & common_valid
        if not np.any(spatial_mask):
            continue
        samples = frames[:, spatial_mask].reshape(-1)
        for statistic_code in requested_codes:
            _, reducer = STATISTICS[statistic_code]
            value = reducer(samples)
            zone_values = zone_values_by_statistic[statistic_code]
            name = base_name
            if name in zone_values:
                name = f"{name} ({index + 1})"
            zone_values[name] = value
            shapes_by_statistic[statistic_code].append((projected, value))

    minimum_zones = MINIMUM_FEATURE_COUNTS[boundaries.resolution]
    overlapping_zones = len(zone_values_by_statistic[requested_codes[0]])
    if overlapping_zones < minimum_zones:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"Only {overlapping_zones} {boundaries.resolution} zones have all "
            f"{expected_steps} daily slices; at least {minimum_zones} are required",
        )

    results = {}
    for statistic_code in requested_codes:
        output = rasterize(
            shapes_by_statistic[statistic_code],
            out_shape=frames.shape[1:],
            transform=transform,
            fill=np.nan,
            all_touched=False,
            dtype="float32",
        )
        output_valid = np.isfinite(output)
        if not np.any(output_valid):
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"{statistic_code} daily zonal output contains no valid cells",
            )
        results[statistic_code] = ZonalRateOfSpread(
            raster=output,
            zone_values=dict(
                sorted(zone_values_by_statistic[statistic_code].items())
            ),
            statistic_code=statistic_code,
            statistic_label=STATISTICS[statistic_code][0],
            spatial_resolution=boundaries.resolution,
            source_valid_cells=int(np.count_nonzero(source_valid)),
            output_valid_cells=int(np.count_nonzero(output_valid)),
            minimum=float(np.nanmin(output)),
            maximum=float(np.nanmax(output)),
            method="daily_upper_tail_mean_of_pooled_tri_hourly_zone_values",
            time_step_count=expected_steps,
        )
    return results


def aggregate_variable_key(resolution: str, statistic_code: str) -> str:
    return f"{resolution.upper()}__{statistic_code}"


def aggregate_definition(resolution: str, statistic_code: str) -> dict:
    label = STATISTICS[statistic_code][0]
    return {
        "dataset_name": "RISICOLEBANON_AGGR",
        "dataset_id_seed": "RISICOLEBANON_AGGR",
        "display_name": f"{label} - {resolution}",
        "units": "m/h",
        "slug": f"risicolebanon-aggr-{resolution.lower()}-{statistic_code.lower()}",
        "notes": (
            "Independent CNRS Lebanon daily persistence aggregation generated from "
            "locally executed RISICO-2023 Rate of Spread (V). Each complete UTC day "
            "uses eight tri-hourly frames pooled by administrative zone. Percentile "
            "products average the highest 50, 25, or 10 percent of pooled samples. "
            "It does not ingest CIMA "
            "aggregate values and requires external numerical validation."
        ),
        "time_step_seconds": 86400,
        "statistic": label,
        "statistic_code": statistic_code,
        "spatial_resolution": resolution,
        "aggregate_default": resolution == "Caza" and statistic_code == "P75_MEAN_V",
        "classification_reference": "ACR4RISICO_V_AGGR thresholds",
        "temporal_aggregation": "daily_upper_tail_mean_of_pooled_tri_hourly_zone_values",
        **aggregated_rate_of_spread_style(),
    }
