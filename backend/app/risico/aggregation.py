from dataclasses import dataclass
from typing import Iterable

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import mapping

from app.risico.errors import ErrorCategory, PipelineError


@dataclass(frozen=True)
class AreaAggregation:
    area_id: str
    mean: float | None
    maximum: float | None
    percentile_90: float | None
    threshold_areas: dict[str, float]
    threshold_percentages: dict[str, float]
    pixel_count: int


@dataclass(frozen=True)
class PersistenceStatistics:
    slice_count: int
    valid_cells: int
    minimum: float | None
    maximum: float | None
    mean: float | None
    percentile: float
    tail: str


def daily_persistence(
    stack: np.ndarray,
    *,
    percentile: float = 75.0,
    tail: str = "upper",
) -> tuple[np.ndarray, PersistenceStatistics]:
    """Compute deterministic pixel-wise persistence without spatial resampling."""
    if stack.ndim != 3 or stack.shape[0] == 0:
        raise PipelineError(
            ErrorCategory.OUTPUT_VALIDATION_FAILED,
            "Daily persistence requires a non-empty time,y,x stack",
        )
    if tail not in {"upper", "lower"}:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, "tail must be upper or lower")
    with np.errstate(all="ignore"):
        threshold = np.nanpercentile(stack, percentile, axis=0)
    selected = np.isfinite(stack) & (
        stack >= threshold if tail == "upper" else stack <= threshold
    )
    count = np.sum(selected, axis=0)
    total = np.sum(np.where(selected, stack, 0.0), axis=0)
    result = np.divide(
        total,
        count,
        out=np.full(total.shape, np.nan, dtype="float32"),
        where=count > 0,
    ).astype("float32")
    values = result[np.isfinite(result)]
    return result, PersistenceStatistics(
        slice_count=int(stack.shape[0]),
        valid_cells=int(values.size),
        minimum=float(values.min()) if values.size else None,
        maximum=float(values.max()) if values.size else None,
        mean=float(values.mean()) if values.size else None,
        percentile=float(percentile),
        tail=tail,
    )


def aggregate_raster(
    raster_path,
    areas: Iterable[tuple[str, object]],
    thresholds: Iterable[float],
) -> list[AreaAggregation]:
    results = []
    with rasterio.open(raster_path) as src:
        array = src.read(1, masked=True)
        pixel_area = abs(src.transform.a * src.transform.e)
        for area_id, geometry in areas:
            mask = geometry_mask(
                [mapping(geometry)],
                transform=src.transform,
                invert=True,
                out_shape=(src.height, src.width),
            )
            values = array[mask].compressed()
            if values.size == 0:
                results.append(AreaAggregation(area_id, None, None, None, {}, {}, 0))
                continue
            mean = float(np.mean(values))
            maximum = float(np.max(values))
            if maximum < mean:
                raise PipelineError(ErrorCategory.OUTPUT_VALIDATION_FAILED, "Aggregated maximum is below mean")
            threshold_areas = {}
            threshold_percentages = {}
            for threshold in thresholds:
                count = int(np.count_nonzero(values >= threshold))
                key = str(float(threshold))
                threshold_areas[key] = count * pixel_area
                threshold_percentages[key] = 100.0 * count / values.size
                if not 0 <= threshold_percentages[key] <= 100:
                    raise PipelineError(ErrorCategory.OUTPUT_VALIDATION_FAILED, "Area percentage is outside 0-100%")
            results.append(
                AreaAggregation(
                    area_id=area_id,
                    mean=mean,
                    maximum=maximum,
                    percentile_90=float(np.percentile(values, 90)),
                    threshold_areas=threshold_areas,
                    threshold_percentages=threshold_percentages,
                    pixel_count=int(values.size),
                )
            )
    return results
