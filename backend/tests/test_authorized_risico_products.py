from app.risico.authorized_products import authorized_product_statuses


def test_authorized_products_are_listed_when_not_discovered():
    products = authorized_product_statuses([])
    assert [product["title"] for product in products] == [
        "RISICO LIBANO",
        "RISICO LIBANO AGGR",
        "RISICOLEBANON",
        "RISICOLEBANON_AGGR (2024)",
    ]
    assert not any(product["discovered"] for product in products)


def test_authorized_product_matches_exact_normalized_alias():
    products = authorized_product_statuses(
        [
            {
                "layer_name": "fire:RISICOLEBANON_AGGR_2024",
                "layer_title": "RISICO Lebanon aggregate 2024",
                "service_type": "WCS",
                "data_classification": "numerical",
                "last_successful_retrieval": None,
            }
        ]
    )
    match = next(product for product in products if product["key"] == "risico-lebanon-aggr-2024")
    assert match["discovered"] is True
    assert match["service_type"] == "WCS"
    assert sum(1 for product in products if product["discovered"]) == 1
