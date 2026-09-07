from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np
import rasterio
import yaml
from rasterio.crs import CRS
from rasterio.warp import Resampling, reproject, transform

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.fuel import load_fuel_mapping
from app.risico.storage import sha256_file


FUEL_MAP_NODATA = 255
NON_FUEL_CODE = 0


@dataclass(frozen=True)
class FuelValidationPoint:
    longitude: float
    latitude: float


def _aligned_boolean_mask(path: Path, reference: rasterio.DatasetReader) -> np.ndarray:
    destination = np.zeros((reference.height, reference.width), dtype="uint8")
    with rasterio.open(path) as source:
        if source.crs is None:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                f"Mask raster has no CRS: {path}",
            )
        reproject(
            source=rasterio.band(source, 1),
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=0,
            resampling=Resampling.nearest,
        )
    return destination > 0


def _mapping_metadata(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def build_versioned_fuel_map(
    *,
    land_cover_path: Path,
    mapping_path: Path,
    output_directory: Path,
    water_mask_path: Path | None = None,
    urban_mask_path: Path | None = None,
    bare_mask_path: Path | None = None,
) -> dict:
    """Build a categorical fuel raster without interpolating class values."""
    for path in (land_cover_path, mapping_path):
        if not path.exists():
            raise PipelineError(ErrorCategory.PRODUCT_NOT_FOUND, f"Fuel-map input is missing: {path}")

    mappings = load_fuel_mapping(mapping_path)
    metadata = _mapping_metadata(mapping_path)
    fuel_names = sorted(
        {item.risico_fuel_class for item in mappings.values() if item.risico_fuel_class}
    )
    fuel_codes = {name: index + 1 for index, name in enumerate(fuel_names)}
    code_labels = {NON_FUEL_CODE: "NON_FUEL", **{code: name for name, code in fuel_codes.items()}}

    output_directory.mkdir(parents=True, exist_ok=True)
    version = str(metadata.get("profile") or metadata.get("version") or "unversioned")
    output_path = output_directory / f"lebanon-fuel-map-{version}.tif"
    manifest_path = output_directory / f"lebanon-fuel-map-{version}.json"

    mask_paths = {
        "water": water_mask_path,
        "urban": urban_mask_path,
        "bare": bare_mask_path,
    }
    for name, path in mask_paths.items():
        if path is not None and not path.exists():
            raise PipelineError(ErrorCategory.PRODUCT_NOT_FOUND, f"{name.title()} mask is missing: {path}")

    with rasterio.open(land_cover_path) as source:
        if source.crs is None:
            raise PipelineError(ErrorCategory.CRS_TRANSFORM_FAILED, "Land-cover raster has no CRS")
        land_cover = source.read(1).astype("int32")
        source_valid = np.ones(land_cover.shape, dtype=bool)
        if source.nodata is not None:
            source_valid &= land_cover != int(source.nodata)
        source_valid &= land_cover != 0

        fuel = np.full(land_cover.shape, FUEL_MAP_NODATA, dtype="uint8")
        for source_class, item in mappings.items():
            cells = source_valid & (land_cover == source_class)
            if item.risico_fuel_class:
                fuel[cells] = fuel_codes[item.risico_fuel_class]
            elif item.validation_status.startswith("excluded_"):
                fuel[cells] = NON_FUEL_CODE

        applied_masks: dict[str, int] = {}
        for name, path in mask_paths.items():
            if path is None:
                continue
            mask = _aligned_boolean_mask(path, source) & source_valid
            applied_masks[name] = int(np.count_nonzero(mask))
            fuel[mask] = NON_FUEL_CODE

        unknown = source_valid & (fuel == FUEL_MAP_NODATA)
        unknown_classes = {
            str(value): int(np.count_nonzero(land_cover[unknown] == value))
            for value in sorted(int(item) for item in np.unique(land_cover[unknown]))
        }
        source_class_audit = []
        for source_class in sorted(int(item) for item in np.unique(land_cover[source_valid])):
            mapping = mappings.get(source_class)
            cells = source_valid & (land_cover == source_class)
            mapped_values = fuel[cells]
            if mapping is None:
                disposition = "unknown"
            elif mapping.risico_fuel_class:
                disposition = "combustible"
            elif mapping.validation_status.startswith("excluded_"):
                disposition = "explicit_non_fuel"
            else:
                disposition = "unknown"
            source_class_audit.append(
                {
                    "source_class": source_class,
                    "source_description": (
                        mapping.source_description if mapping else "Unmapped source class"
                    ),
                    "cell_count": int(np.count_nonzero(cells)),
                    "disposition": disposition,
                    "risico_fuel_class": (
                        mapping.risico_fuel_class if mapping else None
                    ),
                    "validation_status": (
                        mapping.validation_status if mapping else "missing_mapping"
                    ),
                    "rendered_zero_cells": int(
                        np.count_nonzero(mapped_values == NON_FUEL_CODE)
                    ),
                    "unknown_cells": int(
                        np.count_nonzero(mapped_values == FUEL_MAP_NODATA)
                    ),
                }
            )

        profile = source.profile.copy()
        profile.update(
            driver="GTiff",
            count=1,
            dtype="uint8",
            nodata=FUEL_MAP_NODATA,
            compress="deflate",
            predictor=2,
            tiled=True,
            blockxsize=256,
            blockysize=256,
        )
        with rasterio.open(output_path, "w", **profile) as target:
            target.write(fuel, 1)
            target.update_tags(
                product="CNRS Lebanon derived fuel map",
                profile=version,
                validation_status=str(metadata.get("status") or "unknown"),
                source=str(metadata.get("source") or land_cover_path.name),
                categorical="true",
                resampling="nearest",
            )
            target.update_tags(1, **{f"class_{code}": label for code, label in code_labels.items()})

        counts = Counter(int(item) for item in fuel.ravel())
        valid_count = fuel.size - counts[FUEL_MAP_NODATA]
        combustible_count = sum(counts[code] for code in fuel_codes.values())
        report = {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": metadata.get("status") or "unknown",
            "profile": version,
            "source": metadata.get("source") or land_cover_path.name,
            "output_path": str(output_path),
            "output_sha256": sha256_file(output_path),
            "inputs": {
                "land_cover": {"path": str(land_cover_path), "sha256": sha256_file(land_cover_path)},
                "mapping": {"path": str(mapping_path), "sha256": sha256_file(mapping_path)},
                "masks": {
                    name: ({"path": str(path), "sha256": sha256_file(path)} if path else None)
                    for name, path in mask_paths.items()
                },
            },
            "grid": {
                "crs": source.crs.to_string(),
                "width": source.width,
                "height": source.height,
                "transform": list(source.transform),
                "bounds": list(source.bounds),
                "resampling": "nearest",
            },
            "class_codes": {str(code): label for code, label in sorted(code_labels.items())},
            "class_counts": {
                str(code): counts[code]
                for code in sorted({FUEL_MAP_NODATA, *code_labels.keys()})
            },
            "valid_cells": valid_count,
            "combustible_cells": combustible_count,
            "combustible_fraction": combustible_count / valid_count if valid_count else 0.0,
            "unknown_source_classes": unknown_classes,
            "source_class_audit": source_class_audit,
            "applied_mask_cells": applied_masks,
            "model_ready": metadata.get("status") in {"validated", "operational"} and not unknown_classes,
            "limitations": metadata.get("notes"),
        }
        manifest_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return {**report, "manifest_path": str(manifest_path)}


def validate_fuel_map_points(
    fuel_map_path: Path,
    points: Iterable[FuelValidationPoint],
) -> dict:
    points = list(points)
    if not fuel_map_path.exists():
        raise PipelineError(ErrorCategory.PRODUCT_NOT_FOUND, f"Fuel map is missing: {fuel_map_path}")
    if not points:
        return {
            "status": "insufficient_data",
            "point_count": 0,
            "reason": "No reference fire detections were supplied",
        }

    with rasterio.open(fuel_map_path) as source:
        xs = [point.longitude for point in points]
        ys = [point.latitude for point in points]
        if source.crs != CRS.from_epsg(4326):
            xs, ys = transform(CRS.from_epsg(4326), source.crs, xs, ys)
        values = [int(item[0]) for item in source.sample(zip(xs, ys), masked=False)]

    counts = Counter(values)
    combustible = sum(count for value, count in counts.items() if value not in {NON_FUEL_CODE, FUEL_MAP_NODATA})
    sampled = len(values)
    outside_or_unknown = counts[FUEL_MAP_NODATA]
    usable = sampled - outside_or_unknown
    return {
        "status": "complete" if usable else "insufficient_data",
        "fuel_map": str(fuel_map_path),
        "fuel_map_sha256": sha256_file(fuel_map_path),
        "point_count": sampled,
        "usable_point_count": usable,
        "combustible_hits": combustible,
        "non_fuel_hits": counts[NON_FUEL_CODE],
        "outside_or_unknown": outside_or_unknown,
        "combustible_hit_rate": combustible / usable if usable else None,
        "sampled_class_counts": {str(value): count for value, count in sorted(counts.items())},
        "interpretation": (
            "A high hit rate is necessary but not sufficient for calibration; compare against "
            "random/background points and validate class-specific fire behaviour with local experts."
        ),
    }
