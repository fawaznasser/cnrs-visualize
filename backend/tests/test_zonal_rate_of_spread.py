import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import fiona
from fiona.crs import CRS
from rasterio.transform import from_origin

from app.risico.zonal_rate_of_spread import (
    BoundaryCollection,
    aggregate_daily_rate_of_spread_statistics,
    aggregate_definition,
    aggregate_rate_of_spread,
    aggregate_rate_of_spread_statistics,
    aggregate_variable_key,
    load_boundary_collection,
)


def _feature(name: str, west: float, south: float, east: float, north: float) -> dict:
    return {
        "type": "Feature",
        "properties": {"Name": name},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [west, south],
                [east, south],
                [east, north],
                [west, north],
                [west, south],
            ]],
        },
    }


def _boundaries(features: list[dict]) -> BoundaryCollection:
    return BoundaryCollection(
        resolution="Mohafaza",
        source_url="https://example.test/adm1",
        cache_path=Path("adm1.geojson"),
        checksum="test",
        features=features,
    )


@pytest.mark.parametrize(
    ("code", "expected_left", "expected_right"),
    [
        ("MEAN_V", 6.5, 8.5),
        ("P50_MEAN_V", 10.5, 12.5),
        ("P75_MEAN_V", 12.5, 14.5),
        ("P90_MEAN_V", 13.0, 15.0),
    ],
)
def test_zonal_statistics_are_computed_from_local_rate_of_spread(
    code,
    expected_left,
    expected_right,
):
    values = np.arange(16, dtype="float32").reshape(4, 4)
    features = [
        *[_feature(f"left-{index}", 0, 0, 2, 4) for index in range(4)],
        *[_feature(f"right-{index}", 2, 0, 4, 4) for index in range(4)],
    ]
    result = aggregate_rate_of_spread(
        values,
        profile={"crs": "EPSG:4326", "transform": from_origin(0, 4, 1, 1)},
        boundaries=_boundaries(features),
        statistic_code=code,
    )

    assert result.zone_values["left-0"] == pytest.approx(expected_left)
    assert result.zone_values["right-0"] == pytest.approx(expected_right)
    assert result.source_valid_cells == 16
    assert result.output_valid_cells == 16


def test_aggregate_definition_exposes_linked_dashboard_dimensions():
    definition = aggregate_definition("Caza", "P75_MEAN_V")

    assert aggregate_variable_key("Caza", "P75_MEAN_V") == "CAZA__P75_MEAN_V"
    assert definition["dataset_name"] == "RISICOLEBANON_AGGR"
    assert definition["spatial_resolution"] == "Caza"
    assert definition["statistic_code"] == "P75_MEAN_V"
    assert definition["aggregate_default"] is True

    assert aggregate_definition("Mohafaza", "P75_MEAN_V")["aggregate_default"] is False


def test_all_statistics_share_one_zonal_sample_pass():
    values = np.arange(16, dtype="float32").reshape(4, 4)
    features = [
        *[_feature(f"left-{index}", 0, 0, 2, 4) for index in range(4)],
        *[_feature(f"right-{index}", 2, 0, 4, 4) for index in range(4)],
    ]

    results = aggregate_rate_of_spread_statistics(
        values,
        profile={"crs": "EPSG:4326", "transform": from_origin(0, 4, 1, 1)},
        boundaries=_boundaries(features),
    )

    assert set(results) == {"MEAN_V", "P50_MEAN_V", "P75_MEAN_V", "P90_MEAN_V"}
    assert results["MEAN_V"].zone_values["left-0"] == pytest.approx(6.5)
    assert results["P90_MEAN_V"].zone_values["right-0"] == pytest.approx(15.0)


def test_daily_zonal_statistics_pool_complete_tri_hourly_zone_samples():
    first = np.arange(16, dtype="float32").reshape(4, 4)
    features = [
        *[_feature(f"left-{index}", 0, 0, 2, 4) for index in range(4)],
        *[_feature(f"right-{index}", 2, 0, 4, 4) for index in range(4)],
    ]

    results = aggregate_daily_rate_of_spread_statistics(
        np.stack([first, first * 2]),
        profile={"crs": "EPSG:4326", "transform": from_origin(0, 4, 1, 1)},
        boundaries=_boundaries(features),
        expected_steps=2,
        statistic_codes=("P75_MEAN_V",),
    )

    result = results["P75_MEAN_V"]
    assert result.zone_values["left-0"] == pytest.approx(21.0)
    assert result.zone_values["right-0"] == pytest.approx(25.0)
    assert result.method == "daily_upper_tail_mean_of_pooled_tri_hourly_zone_values"
    assert result.time_step_count == 2


def test_daily_zonal_statistics_reject_changing_validity_mask():
    frames = np.ones((2, 4, 4), dtype="float32")
    frames[1, 0, 0] = np.nan

    with pytest.raises(Exception, match="validity mask changes"):
        aggregate_daily_rate_of_spread_statistics(
            frames,
            profile={"crs": "EPSG:4326", "transform": from_origin(0, 4, 1, 1)},
            boundaries=_boundaries([
                _feature(f"zone-{index}", 0, 0, 4, 4) for index in range(8)
            ]),
            expected_steps=2,
        )


def test_daily_zonal_statistics_reject_incomplete_stack():
    with pytest.raises(Exception, match="requires 8 complete tri-hourly slices"):
        aggregate_daily_rate_of_spread_statistics(
            np.zeros((7, 4, 4), dtype="float32"),
            profile={"crs": "EPSG:4326", "transform": from_origin(0, 4, 1, 1)},
            boundaries=_boundaries([]),
        )


def test_boundary_collection_uses_cached_version_without_network(tmp_path):
    cache = tmp_path / "raw" / "boundaries" / "lebanon-mohafaza-boundaries.geojson"
    cache.parent.mkdir(parents=True)
    cache.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    _feature(str(index), index, 0, index + 1, 1)
                    for index in range(8)
                ],
            }
        ),
        encoding="utf-8",
    )
    settings = SimpleNamespace(
        data_root=tmp_path,
        cnrs_adm1_geojson_url="https://example.test/adm1",
        cnrs_adm2_geojson_url="https://example.test/adm2",
        cnrs_adm3_geojson_url="https://example.test/adm3",
        request_timeout_seconds=1,
    )

    result = load_boundary_collection(settings, "Mohafaza")

    assert len(result.features) == 8
    assert result.checksum


def test_boundary_collection_prefers_local_projected_shapefile(tmp_path):
    shapefile = tmp_path / "Mohafaza.shp"
    schema = {"geometry": "Polygon", "properties": {"MOH_New_En": "str:20"}}
    with fiona.open(
        shapefile,
        "w",
        driver="ESRI Shapefile",
        crs=CRS.from_epsg(32636),
        schema=schema,
    ) as sink:
        for index in range(8):
            west = 700_000 + index * 1_000
            sink.write(
                {
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[
                            (west, 3_700_000),
                            (west + 900, 3_700_000),
                            (west + 900, 3_700_900),
                            (west, 3_700_900),
                            (west, 3_700_000),
                        ]],
                    },
                    "properties": {"MOH_New_En": f"zone-{index}"},
                }
            )
    settings = SimpleNamespace(
        data_root=tmp_path,
        cnrs_adm1_path=shapefile,
        cnrs_adm2_path=None,
        cnrs_adm3_path=None,
        cnrs_adm1_geojson_url="https://example.test/adm1",
        cnrs_adm2_geojson_url="https://example.test/adm2",
        cnrs_adm3_geojson_url="https://example.test/adm3",
        request_timeout_seconds=1,
    )

    result = load_boundary_collection(settings, "Mohafaza")

    assert len(result.features) == 8
    assert result.source_url == "local:Mohafaza.shp"
    longitude, latitude = result.features[0]["geometry"]["coordinates"][0][0]
    assert 34 < longitude < 38
    assert 32 < latitude < 36
