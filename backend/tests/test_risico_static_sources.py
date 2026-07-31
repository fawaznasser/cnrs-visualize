from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.risico.static_sources import (
    build_jrc_surface_water_mask,
    jrc_surface_water_urls,
)


def _write_raster(path: Path, values: np.ndarray, *, nodata=None) -> None:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=values.shape[1],
        height=values.shape[0],
        count=1,
        dtype=str(values.dtype),
        crs="EPSG:4326",
        transform=from_origin(35.0, 34.0, 0.01, 0.01),
        nodata=nodata,
    ) as target:
        target.write(values, 1)


def test_jrc_surface_water_urls_cover_lebanon() -> None:
    assert jrc_surface_water_urls((35.0, 33.0, 36.7, 34.8)) == [
        (
            "https://storage.googleapis.com/global-surface-water/"
            "downloads2021/occurrence/"
            "occurrence_30E_40Nv1_4_2021.tif"
        )
    ]


def test_build_jrc_surface_water_mask_uses_occurrence_threshold(
    tmp_path: Path,
) -> None:
    reference_path = tmp_path / "reference.tif"
    occurrence_path = tmp_path / "occurrence.tif"
    destination = tmp_path / "water-mask.tif"
    _write_raster(
        reference_path,
        np.ones((2, 3), dtype=np.uint8),
    )
    _write_raster(
        occurrence_path,
        np.array([[0, 49, 50], [100, 255, 75]], dtype=np.uint8),
        nodata=255,
    )

    build_jrc_surface_water_mask(
        tile_paths=[occurrence_path],
        reference_path=reference_path,
        destination=destination,
        occurrence_threshold=50,
    )

    with rasterio.open(destination) as result:
        assert result.read(1).tolist() == [[0, 0, 1], [1, 0, 1]]
        assert result.tags()["source_version"] == "v1_4_2021"
