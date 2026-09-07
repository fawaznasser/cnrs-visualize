import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.risico.fuel_map import (
    FUEL_MAP_NODATA,
    FuelValidationPoint,
    build_versioned_fuel_map,
    validate_fuel_map_points,
)


def _config_path() -> Path:
    return Path(__file__).resolve().parent / "fixtures" / "worldcover_fuel_mapping.yaml"


def _write_raster(path: Path, values: np.ndarray) -> None:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=values.shape[0],
        width=values.shape[1],
        count=1,
        dtype=values.dtype,
        crs="EPSG:4326",
        transform=from_origin(35, 34, 0.01, 0.01),
        nodata=0,
    ) as target:
        target.write(values, 1)


def test_build_fuel_map_preserves_categories_and_applies_masks(tmp_path):
    land_cover = tmp_path / "land-cover.tif"
    water_mask = tmp_path / "water-mask.tif"
    _write_raster(
        land_cover,
        np.asarray([[10, 20, 30], [40, 50, 123]], dtype="uint8"),
    )
    _write_raster(
        water_mask,
        np.asarray([[0, 1, 0], [0, 0, 0]], dtype="uint8"),
    )

    report = build_versioned_fuel_map(
        land_cover_path=land_cover,
        mapping_path=_config_path(),
        output_directory=tmp_path / "output",
        water_mask_path=water_mask,
    )

    with rasterio.open(report["output_path"]) as source:
        values = source.read(1)
        assert values[0, 1] == 0
        assert values[1, 1] == 0
        assert values[1, 2] == FUEL_MAP_NODATA
        assert source.tags()["resampling"] == "nearest"
    manifest = json.loads(Path(report["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["unknown_source_classes"] == {"123": 1}
    assert manifest["applied_mask_cells"] == {"water": 1}
    audit = {item["source_class"]: item for item in manifest["source_class_audit"]}
    assert audit[10]["disposition"] == "combustible"
    assert audit[50]["disposition"] == "explicit_non_fuel"
    assert audit[50]["rendered_zero_cells"] == 1
    assert audit[123]["disposition"] == "unknown"
    assert audit[123]["unknown_cells"] == 1
    assert manifest["model_ready"] is False


def test_validate_fuel_map_samples_fire_points(tmp_path):
    land_cover = tmp_path / "land-cover.tif"
    _write_raster(land_cover, np.asarray([[10, 50], [20, 80]], dtype="uint8"))
    built = build_versioned_fuel_map(
        land_cover_path=land_cover,
        mapping_path=_config_path(),
        output_directory=tmp_path / "output",
    )

    report = validate_fuel_map_points(
        Path(built["output_path"]),
        [
            FuelValidationPoint(35.005, 33.995),
            FuelValidationPoint(35.015, 33.995),
        ],
    )

    assert report["point_count"] == 2
    assert report["combustible_hits"] == 1
    assert report["non_fuel_hits"] == 1
    assert report["combustible_hit_rate"] == 0.5
