import numpy as np
import pytest
from rasterio.transform import from_origin

from app.risico.libano_aggregation import aggregate_vppf_by_mohafaza


def _feature(name: str, west: float, south: float, east: float, north: float) -> dict:
    return {
        "type": "Feature",
        "properties": {"shapeName": name},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]
            ],
        },
    }


def test_vppf_is_reduced_to_spatial_p75_per_mohafaza():
    values = np.arange(16, dtype="float32").reshape(4, 4)
    features = []
    for row_block, (south, north) in enumerate(((2.0, 4.0), (0.0, 2.0))):
        for column in range(4):
            features.append(
                _feature(
                    f"Governorate-{row_block}-{column}",
                    float(column),
                    south,
                    float(column + 1),
                    north,
                )
            )

    result = aggregate_vppf_by_mohafaza(
        values,
        profile={
            "crs": "EPSG:4326",
            "transform": from_origin(0, 4, 1, 1),
        },
        features=features,
        percentile=75,
    )

    assert result.feature_count == 8
    assert result.source_valid_cells == 16
    assert result.output_valid_cells == 16
    assert result.governorate_values["Governorate-0-0"] == pytest.approx(3.0)
    assert result.governorate_values["Governorate-1-3"] == pytest.approx(14.0)
    assert np.all(np.isfinite(result.raster))


def test_current_nine_adm1_features_normalize_to_historical_eight_mohafaza():
    values = np.arange(9, dtype="float32").reshape(3, 3)
    names = (
        "Baalbek-Hermel",
        "Beyrouth",
        "Liban-Nord",
        "Mont-Liban",
        "Liban-Sud",
        "Nabatîyé",
        "Béqaa",
        "Aakkâr",
        "Keserwan-Jbeil",
    )
    features = [
        _feature(
            name,
            float(index % 3),
            float(2 - index // 3),
            float(index % 3 + 1),
            float(3 - index // 3),
        )
        for index, name in enumerate(names)
    ]

    result = aggregate_vppf_by_mohafaza(
        values,
        profile={
            "crs": "EPSG:4326",
            "transform": from_origin(0, 3, 1, 1),
        },
        features=features,
        percentile=75,
    )

    assert result.feature_count == 8
    assert result.source_feature_count == 9
    assert set(result.governorate_values) == {
        "Akkar",
        "Baalbek-Hermel",
        "Beirut",
        "Bekaa",
        "Mount Lebanon",
        "Nabatieh",
        "North Lebanon",
        "South Lebanon",
    }
    assert result.governorate_values["Mount Lebanon"] == pytest.approx(6.75)
