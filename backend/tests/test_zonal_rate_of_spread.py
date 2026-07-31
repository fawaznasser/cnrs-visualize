import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from rasterio.transform import from_origin

from app.risico.zonal_rate_of_spread import (
    BoundaryCollection,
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
        ("P50_MEAN_V", 6.5, 8.5),
        ("P75_MEAN_V", 9.75, 11.75),
        ("P90_MEAN_V", 12.3, 14.3),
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
    definition = aggregate_definition("Mohafaza", "P75_MEAN_V")

    assert aggregate_variable_key("Mohafaza", "P75_MEAN_V") == "MOHAFAZA__P75_MEAN_V"
    assert definition["dataset_name"] == "RISICOLEBANON_AGGR"
    assert definition["spatial_resolution"] == "Mohafaza"
    assert definition["statistic_code"] == "P75_MEAN_V"
    assert definition["aggregate_default"] is True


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
    assert results["P90_MEAN_V"].zone_values["right-0"] == pytest.approx(14.3)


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
