from pathlib import Path

from app.risico.products import FireProductKey, get_product, product_list
from app.risico.portrayal import fireline_intensity_style
from app.risico.publication import OUTPUT_DEFINITIONS
from app.risico.derived_products import DAILY_NATIVE_DEFINITIONS


def test_fire_products_have_stable_unique_contracts():
    products = product_list()
    assert {product.key for product in products} == set(FireProductKey)
    assert len({product.dataset_name for product in products}) == 5
    assert all(len(product.configuration_checksum) == 64 for product in products)


def test_aggregates_declare_their_upstream_product():
    assert get_product("risico-libano-aggr").source_product == FireProductKey.RISICO_LIBANO
    assert get_product("risicolebanon-aggr").source_product == FireProductKey.RISICOLEBANON
    aggregate = get_product("risico-libano-aggr")
    assert aggregate.variable_key == "GEN-PERC75-V"
    assert aggregate.authority == "authoritative_cima_public_wfs"
    assert aggregate.aggregation.timezone == "UTC"
    assert aggregate.aggregation.statistic == "provider_gen_perc75_v"
    assert aggregate.aggregation.expected_interval_hours == 24

    local_aggregate = get_product("risicolebanon-aggr")
    assert local_aggregate.processing_version == "risico-local-daily-zonal-ros-v3"
    assert local_aggregate.aggregation.timezone == "UTC"
    assert local_aggregate.aggregation.minimum_slices == 8
    assert local_aggregate.aggregation.expected_interval_hours == 3
    assert (
        local_aggregate.aggregation.statistic
        == "daily_upper_tail_mean_of_pooled_tri_hourly_zone_values"
    )


def test_libano_is_authoritative_and_risicolebanon_is_local_rate_of_spread():
    libano = get_product("risico-libano")
    local = get_product("risicolebanon")

    assert libano.dataset_name == "RISICO LIBANO"
    assert libano.authority == "authoritative_cima_public_wcs"
    assert local.dataset_name == "RISICOLEBANON"
    assert local.variable_key == "V"
    assert local.authority == "local_risico_2023_requires_validation"
    assert local.processing_version == "risico-2023-rate-of-spread-v1"


def test_local_ppf_reconstruction_remains_a_separate_product():
    product = get_product("risicolebanon-local-ppf")

    assert product.dataset_name == "RISICOLEBANON Local PPF Reconstruction"
    assert product.variable_key == "IPPF"
    assert product.source_product == FireProductKey.RISICOLEBANON
    assert product.authority == "experimental_local_reconstruction_requires_validation"


def test_fireline_style_declares_zero_class_semantics():
    style = fireline_intensity_style()

    assert style["zero_class"] == {
        "value": 0,
        "label": "Non-burnable land",
        "operational_color": [0, 255, 255, 255],
        "analytical_display": "transparent",
        "water_and_unknown_display": "nodata",
    }


def test_run_completion_merges_jsonb_metadata():
    source = Path("app/risico/run_tracking.py").read_text(encoding="utf-8")
    assert "metadata = metadata || %(metadata)s::jsonb" in source


def test_native_outputs_keep_a_tri_hourly_dataset_cadence():
    assert all(
        definition["time_step_seconds"] == 10800
        for definition in OUTPUT_DEFINITIONS.values()
    )
    assert all(
        definition["time_step_seconds"] == 86400
        and definition["dataset_time_step_seconds"] == 10800
        for definition in DAILY_NATIVE_DEFINITIONS.values()
    )
