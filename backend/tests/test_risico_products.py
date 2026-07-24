from pathlib import Path

from app.risico.products import FireProductKey, get_product, product_list


def test_four_fire_products_have_stable_unique_contracts():
    products = product_list()
    assert {product.key for product in products} == set(FireProductKey)
    assert len({product.dataset_name for product in products}) == 4
    assert all(len(product.configuration_checksum) == 64 for product in products)


def test_aggregates_declare_their_upstream_product():
    assert get_product("risico-libano-aggr").source_product == FireProductKey.RISICO_LIBANO
    assert get_product("risicolebanon-aggr").source_product == FireProductKey.RISICOLEBANON
    assert get_product("risico-libano-aggr").aggregation.timezone == "Asia/Beirut"


def test_run_completion_merges_jsonb_metadata():
    source = Path("app/risico/run_tracking.py").read_text(encoding="utf-8")
    assert "metadata = metadata || %(metadata)s::jsonb" in source
