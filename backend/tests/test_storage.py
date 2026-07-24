from io import BytesIO

import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.storage import validate_raster_bytes


def test_validates_wcs_geotiff_response():
    profile = {
        "driver": "GTiff",
        "width": 2,
        "height": 2,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": from_origin(35, 34, 0.1, 0.1),
    }
    with MemoryFile() as memory:
        with memory.open(**profile) as dataset:
            dataset.write(np.ones((2, 2), dtype="float32"), 1)
        content = memory.read()
    metadata = validate_raster_bytes(content)
    assert metadata["driver"] == "GTiff"
    assert metadata["crs"] == "EPSG:4326"


def test_rejects_html_returned_with_http_200():
    try:
        validate_raster_bytes(b"<html><body>Access denied</body></html>")
    except PipelineError as exc:
        assert exc.category == ErrorCategory.INVALID_CONTENT_TYPE
    else:
        raise AssertionError("HTML error response was accepted as raster")
