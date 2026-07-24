import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_bounds
from shapely.geometry import box

from app.risico.aggregation import aggregate_raster
from app.risico.storage import sha256_file, validate_raster


def run_small_lebanon_test(output_directory: Path) -> dict:
    output_directory.mkdir(parents=True, exist_ok=True)
    west, south, east, north = 35.0, 33.0, 36.7, 34.8
    width, height = 34, 36
    transform = from_bounds(west, south, east, north, width, height)
    y, x = np.mgrid[0:height, 0:width]
    # Synthetic numerical fixture only; it is never registered as operational data.
    risk = (15 + 65 * np.exp(-(((x - 18) / 8) ** 2 + ((y - 14) / 10) ** 2))).astype("float32")
    raster_path = output_directory / "synthetic_fire_danger.tif"
    with rasterio.open(
        raster_path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999,
        compress="deflate",
    ) as dst:
        dst.write(risk, 1)

    areas = [
        ("north_fixture", box(west, (south + north) / 2, east, north)),
        ("south_fixture", box(west, south, east, (south + north) / 2)),
    ]
    aggregations = aggregate_raster(raster_path, areas, [20, 40, 60])
    report = {
        "fixture": True,
        "operational_data": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "raster": str(raster_path),
        "checksum": sha256_file(raster_path),
        "validation": validate_raster(raster_path),
        "aggregations": [
            {
                "area_id": item.area_id,
                "mean": item.mean,
                "maximum": item.maximum,
                "percentile_90": item.percentile_90,
                "threshold_areas": item.threshold_areas,
                "threshold_percentages": item.threshold_percentages,
                "pixel_count": item.pixel_count,
            }
            for item in aggregations
        ],
    }
    (output_directory / "quality-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
