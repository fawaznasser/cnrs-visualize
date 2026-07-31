from datetime import datetime, timezone

import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.risico.parity import _catalog_asset, _class_counts, _comparison, _raster_frame, _utc


def test_utc_requires_an_explicit_offset():
    assert _utc("2026-07-21T09:00:00Z") == datetime(
        2026, 7, 21, 9, tzinfo=timezone.utc
    )


def test_catalog_asset_casts_optional_dataset_name(monkeypatch):
    captured = {}

    def fetch_one(query, params):
        captured["query"] = query
        captured["params"] = params
        return None

    monkeypatch.setattr("app.risico.parity.db.fetch_one", fetch_one)

    _catalog_asset(
        dataset_id="4fcdeee4-887a-5f28-b5d5-c7eadc34e877",
        run_time=_utc("2026-07-21T00:00:00Z"),
        valid_time=_utc("2026-07-21T09:00:00Z"),
    )

    assert "%(dataset_name)s::text IS NULL" in captured["query"]
    assert captured["params"]["dataset_name"] is None


def test_comparison_reports_value_coverage_and_class_agreement():
    reference = np.array([[0.0, 100.0], [400.0, np.nan]])
    candidate = np.array([[0.0, 90.0], [500.0, 10.0]])
    result = _comparison(reference, candidate, [0, 86, 345, 1724])
    assert result["common_valid_cells"] == 3
    assert result["candidate_extra_cells"] == 1
    assert result["candidate_missing_cells"] == 0
    assert result["class_agreement"] == 1.0
    assert result["exact_value_agreement"] == 1 / 3


def test_class_counts_use_left_closed_intervals():
    values = np.array([0.0, 85.9, 86.0, 344.9, 345.0, 4000.0, np.nan])
    counts = _class_counts(values, [0, 86, 345, 1724, 2000, 3500, 4000])
    assert [item["count"] for item in counts] == [2, 2, 1, 0, 0, 0, 1]


def test_raster_frame_masks_untagged_negative_wcs_sentinel(tmp_path):
    path = tmp_path / "reference.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=2,
        height=1,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(35, 34, 0.01, 0.01),
    ) as target:
        target.write(np.array([[-8999.0, 345.0]], dtype="float32"), 1)

    values, metadata = _raster_frame(path)

    assert np.isnan(values[0, 0])
    assert values[0, 1] == 345.0
    assert metadata["inferred_negative_nodata_cells"] == 1
