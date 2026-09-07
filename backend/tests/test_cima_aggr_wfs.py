from datetime import datetime, timezone

import pytest
from shapely.geometry import shape

from app.risico.cima_aggr_wfs import (
    CIMA_AGGR_DATASET_ID,
    CIMA_AGGR_DATASET_NAME,
    CIMA_AGGR_VARIABLE,
    cima_wfs_url,
    parse_cima_aggregate_layers,
    validate_feature_collection,
)
from app.risico.errors import PipelineError
from app.risico.portrayal import aggregated_rate_of_spread_style


LAYER_NAME = (
    "RISICOLIBANO_AGGR_RISICOLIBANO_AGGR_RISICOLIBANO_"
    "Mohafaza_GEN-PERC75-V_1784851200000_1784764800000"
)
GOVERNORATES = (
    "Akkar",
    "Baalbek_Hermel",
    "Beirut",
    "Bekaa",
    "Mount Lebanon",
    "Nabatiye",
    "North",
    "South",
)


def _feature_collection(names=GOVERNORATES):
    features = []
    for index, name in enumerate(names):
        west = 35.0 + index * 0.1
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "Mohafaza": name,
                    "VALUE": 25.0 + index * 25.0,
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [west, 33.0],
                            [west + 0.05, 33.0],
                            [west + 0.05, 33.05],
                            [west, 33.05],
                            [west, 33.0],
                        ]
                    ],
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def test_parses_exact_mohafaza_gen_perc75_layer():
    capabilities = (
        f"<wfs:Name>dds:{LAYER_NAME}</wfs:Name>"
        "<wfs:Name>dds:RISICOLIBANO_AGGR_OTHER_LAYER</wfs:Name>"
    ).encode()
    layers = parse_cima_aggregate_layers(capabilities)

    assert len(layers) == 1
    assert layers[0].layer_name == LAYER_NAME
    assert layers[0].run_time == datetime(2026, 7, 24, tzinfo=timezone.utc)
    assert layers[0].valid_time == datetime(2026, 7, 23, tzinfo=timezone.utc)
    assert layers[0].lead_time_hours == -24


def test_wfs_url_is_derived_from_configured_wcs_endpoint():
    assert (
        cima_wfs_url("https://dds.cimafoundation.org/dds/wcs")
        == "https://dds.cimafoundation.org/dds/wfs"
    )


def test_cima_operational_product_preserves_catalog_id():
    assert CIMA_AGGR_DATASET_ID == "8de54645-4e1e-5f30-8c83-0e7bedffd6f3"
    assert CIMA_AGGR_DATASET_NAME == "RISICO LIBANO AGGR"


def test_validates_all_eight_governorates_and_numeric_values():
    features = validate_feature_collection(_feature_collection())

    assert len(features) == 8
    assert {item["name"] for item in features} == set(GOVERNORATES)
    assert all(item["value"] >= 0 for item in features)


def test_rejects_incomplete_governorate_coverage():
    with pytest.raises(PipelineError, match="coverage is incomplete"):
        validate_feature_collection(_feature_collection(GOVERNORATES[:-1]))


def test_rejects_duplicate_governorates():
    with pytest.raises(PipelineError, match="duplicate Mohafaza"):
        validate_feature_collection(
            _feature_collection((*GOVERNORATES[:-1], GOVERNORATES[0]))
        )


def test_repairs_invalid_provider_polygon_deterministically():
    payload = _feature_collection()
    payload["features"][0]["geometry"]["coordinates"] = [
        [
            [35.0, 33.0],
            [35.05, 33.05],
            [35.05, 33.0],
            [35.0, 33.05],
            [35.0, 33.0],
        ]
    ]

    features = validate_feature_collection(payload)

    assert features[0]["geometry_repaired"] is True
    assert shape(features[0]["geometry"]).is_valid


def test_uses_exact_cima_aggregated_rate_of_spread_classes():
    style = aggregated_rate_of_spread_style()

    assert CIMA_AGGR_VARIABLE == "GEN-PERC75-V"
    assert style["legend_mode"] == "risico-aggr-categorical"
    assert style["rescale"] == [-1000, 1000]
    assert style["class_breaks"] == [-1000, 0, 20, 50, 100, 150, 250, 300]
    assert style["class_labels"] == [
        "NULL",
        "VERY LOW",
        "LOW",
        "MEDIUM-LOW",
        "MEDIUM",
        "MEDIUM-HIGH",
        "HIGH",
        "EXTREME",
    ]
    assert [entry[1] for entry in style["colormap"]] == [
        [0, 0, 0, 255],
        [0, 0, 255, 255],
        [0, 255, 0, 255],
        [173, 255, 47, 255],
        [255, 255, 0, 255],
        [255, 128, 0, 255],
        [255, 0, 0, 255],
        [255, 64, 255, 255],
    ]
    # TiTiler truncates the rescaled zero value to uint8 index 127. That
    # index belongs to VERY LOW, never to the preceding provider NULL class.
    assert style["colormap"][0][0][1] == 127
    assert style["colormap"][1][0][0] == 127
