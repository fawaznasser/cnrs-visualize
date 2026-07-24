import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

from app.risico.aggregation import aggregate_raster
from app.risico.terrain import calculate_slope_aspect


def test_metric_slope_aspect_and_aggregation(tmp_path):
    dem = tmp_path / "dem.tif"
    data = np.arange(100, dtype="float32").reshape(10, 10)
    with rasterio.open(
        dem,
        "w",
        driver="GTiff",
        width=10,
        height=10,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(35.0, 34.0, 0.01, 0.01),
        nodata=-9999,
    ) as dst:
        dst.write(data, 1)

    outputs = calculate_slope_aspect(dem, tmp_path / "terrain", processing_crs="EPSG:32636")
    with rasterio.open(outputs["slope"]) as slope:
        bounds = slope.bounds
        assert slope.crs.is_projected
        assert float(slope.read(1, masked=True).mean()) > 0

    stats = aggregate_raster(
        outputs["slope"],
        [("all", box(*bounds))],
        [0.1, 1.0],
    )
    assert stats[0].maximum >= stats[0].mean
    assert all(0 <= value <= 100 for value in stats[0].threshold_percentages.values())
