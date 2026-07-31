from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

import numpy as np
from rasterio.features import geometry_mask, rasterize
from rasterio.warp import transform_geom

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.portrayal import aggregated_rate_of_spread_style


LIBANO_AGGR_DEFINITION = {
    "dataset_name": "RISICOLEBANON Local Mohafaza P75-V Reconstruction",
    "dataset_id_seed": "RISICO LIBANO AGGR",
    "display_name": "75th Percentile Mean Rate of Spread (PPF)",
    "units": "m/h",
    "slug": "risico-libano-aggr",
    "notes": (
        "Research-only Mohafaza aggregation of the local RISICO-2023 VPPF "
        "field. Each governorate is assigned the spatial 75th percentile of "
        "PPF-adjusted mean rate of spread for the selected forecast step. "
        "It is not the authoritative CIMA RISICO LIBANO AGGR product."
    ),
    "time_step_seconds": 10800,
    "statistic": "75th percentile mean rate of spread (PPF)",
    "spatial_resolution": "Mohafaza",
    "classification_reference": "ACR4RISICO_V_AGGR thresholds",
    **aggregated_rate_of_spread_style(),
}


@dataclass(frozen=True)
class MohafazaAggregation:
    raster: np.ndarray
    governorate_values: dict[str, float]
    feature_count: int
    source_feature_count: int
    source_valid_cells: int
    output_valid_cells: int
    minimum: float
    maximum: float
    percentile: float

    def metadata(self) -> dict:
        return {
            "governorate_values": self.governorate_values,
            "feature_count": self.feature_count,
            "source_feature_count": self.source_feature_count,
            "source_valid_cells": self.source_valid_cells,
            "output_valid_cells": self.output_valid_cells,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "percentile": self.percentile,
            "statistic": "spatial_percentile_of_vppf",
            "spatial_resolution": "Mohafaza",
            "boundary_contract": "historical_eight_mohafaza",
        }


def _feature_name(feature: dict) -> str:
    properties = feature.get("properties") or {}
    for key in ("shapeName", "mohafaza", "name", "adm1_name"):
        value = properties.get(key)
        if value:
            return str(value).strip()
    value = feature.get("id")
    if value:
        return str(value).strip()
    raise PipelineError(
        ErrorCategory.CONFIGURATION_ERROR,
        "Lebanon ADM1 feature is missing a stable governorate name",
    )


def _canonical_mohafaza_name(feature: dict) -> str:
    raw_name = _feature_name(feature)
    normalized = unicodedata.normalize("NFKD", raw_name)
    normalized = "".join(character for character in normalized if not unicodedata.combining(character))
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized.lower()).strip()
    aliases = {
        "aakkar": "Akkar",
        "akkar": "Akkar",
        "baalbek hermel": "Baalbek-Hermel",
        "beqaa": "Bekaa",
        "bekaa": "Bekaa",
        "beyrouth": "Beirut",
        "beirut": "Beirut",
        "keserwan jbeil": "Mount Lebanon",
        "liban nord": "North Lebanon",
        "north lebanon": "North Lebanon",
        "liban sud": "South Lebanon",
        "south lebanon": "South Lebanon",
        "mont liban": "Mount Lebanon",
        "mount lebanon": "Mount Lebanon",
        "nabatiye": "Nabatieh",
        "nabatieh": "Nabatieh",
    }
    return aliases.get(normalized, raw_name)


def aggregate_vppf_by_mohafaza(
    values: np.ndarray,
    *,
    profile: dict,
    features: list[dict],
    percentile: float = 75.0,
) -> MohafazaAggregation:
    source_values = np.asarray(values, dtype="float32").squeeze()
    if source_values.ndim != 2:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            f"VPPF aggregation requires a two-dimensional raster, got {source_values.shape}",
        )
    if not 0 < percentile < 100:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Mohafaza aggregation percentile must be between 0 and 100",
        )
    source_valid = np.isfinite(source_values)
    if not np.any(source_valid):
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "VPPF source raster contains no valid values",
        )
    source_crs = profile.get("crs")
    transform = profile.get("transform")
    if source_crs is None or transform is None:
        raise PipelineError(
            ErrorCategory.CRS_TRANSFORM_FAILED,
            "VPPF raster profile must include CRS and transform",
        )

    geometries_by_governorate: dict[str, list[dict]] = {}
    for feature in features:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        name = _canonical_mohafaza_name(feature)
        projected = transform_geom("EPSG:4326", source_crs, geometry)
        geometries_by_governorate.setdefault(name, []).append(projected)

    if len(geometries_by_governorate) != 8:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "RISICO LIBANO AGGR requires the historical eight-Mohafaza contract; "
            f"received {len(features)} source features normalized to "
            f"{len(geometries_by_governorate)} regions",
        )

    shapes: list[tuple[dict, float]] = []
    governorate_values: dict[str, float] = {}
    for name, projected_geometries in geometries_by_governorate.items():
        mask = geometry_mask(
            projected_geometries,
            out_shape=source_values.shape,
            transform=transform,
            invert=True,
            all_touched=False,
        )
        samples = source_values[mask & source_valid]
        if samples.size == 0:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"VPPF grid has no valid cells inside governorate {name}",
            )
        value = float(np.nanpercentile(samples, percentile))
        governorate_values[name] = value
        shapes.extend((geometry, value) for geometry in projected_geometries)
    output = rasterize(
        shapes,
        out_shape=source_values.shape,
        transform=transform,
        fill=np.nan,
        all_touched=False,
        dtype="float32",
    )
    output_valid = np.isfinite(output)
    return MohafazaAggregation(
        raster=output,
        governorate_values=dict(sorted(governorate_values.items())),
        feature_count=len(governorate_values),
        source_feature_count=len(features),
        source_valid_cells=int(np.count_nonzero(source_valid)),
        output_valid_cells=int(np.count_nonzero(output_valid)),
        minimum=float(np.nanmin(output)),
        maximum=float(np.nanmax(output)),
        percentile=percentile,
    )
