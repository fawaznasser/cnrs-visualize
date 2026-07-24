from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject

from app.risico.errors import ErrorCategory, PipelineError


def _reproject_dem(
    source: Path,
    target: Path,
    processing_crs: str,
    resolution_meters: float | None,
) -> Path:
    with rasterio.open(source) as src:
        if src.crs is None:
            raise PipelineError(ErrorCategory.CRS_TRANSFORM_FAILED, "DEM has no CRS")
        transform_args = {}
        if resolution_meters is not None:
            transform_args["resolution"] = resolution_meters
        transform, width, height = calculate_default_transform(
            src.crs,
            processing_crs,
            src.width,
            src.height,
            *src.bounds,
            **transform_args,
        )
        profile = src.profile.copy()
        profile.update(crs=processing_crs, transform=transform, width=width, height=height, dtype="float32")
        target.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(target, "w", **profile) as dst:
            reproject(
                source=rasterio.band(src, 1),
                destination=rasterio.band(dst, 1),
                src_transform=src.transform,
                src_crs=src.crs,
                dst_transform=transform,
                dst_crs=processing_crs,
                resampling=Resampling.bilinear,
            )
    return target


def calculate_slope_aspect(
    dem_path: Path,
    output_directory: Path,
    *,
    processing_crs: str,
    resolution_meters: float | None = None,
) -> dict[str, Path]:
    output_directory.mkdir(parents=True, exist_ok=True)
    metric_dem = output_directory / "elevation_metric.tif"
    _reproject_dem(dem_path, metric_dem, processing_crs, resolution_meters)

    with rasterio.open(metric_dem) as src:
        if src.crs is None or not src.crs.is_projected:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                "Slope/aspect must be calculated in a projected metric CRS",
            )
        elevation = src.read(1, masked=True).astype("float64").filled(np.nan)
        x_resolution = abs(src.transform.a)
        y_resolution = abs(src.transform.e)
        dz_dy, dz_dx = np.gradient(elevation, y_resolution, x_resolution)
        slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy))).astype("float32")
        aspect = ((90.0 - np.degrees(np.arctan2(-dz_dy, dz_dx))) % 360.0).astype("float32")
        flat = np.hypot(dz_dx, dz_dy) < 1e-9
        aspect[flat] = 0.0
        profile = src.profile.copy()
        profile.update(dtype="float32", nodata=-9999.0, compress="deflate")

        outputs = {
            "elevation": metric_dem,
            "slope": output_directory / "slope_degrees.tif",
            "aspect": output_directory / "aspect_degrees.tif",
        }
        for name, data in (("slope", slope), ("aspect", aspect)):
            rendered = np.where(
                np.isfinite(elevation) & np.isfinite(data), data, -9999.0
            ).astype("float32")
            with rasterio.open(outputs[name], "w", **profile) as dst:
                dst.write(rendered, 1)
    return outputs
