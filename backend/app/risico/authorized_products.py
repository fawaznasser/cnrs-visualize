import re
from dataclasses import dataclass
from typing import Any, Iterable


def _canonical(value: str | None) -> str:
    # GeoServer commonly prefixes layer identifiers with a workspace name.
    layer_value = (value or "").rsplit(":", 1)[-1]
    return re.sub(r"[^A-Z0-9]+", "", layer_value.upper())


@dataclass(frozen=True)
class AuthorizedRisicoProduct:
    key: str
    title: str
    aliases: tuple[str, ...]

    @property
    def canonical_aliases(self) -> frozenset[str]:
        return frozenset(_canonical(alias) for alias in self.aliases)


AUTHORIZED_RISICO_PRODUCTS = (
    AuthorizedRisicoProduct(
        key="risico-libano",
        title="RISICO LIBANO",
        aliases=("RISICO LIBANO", "RISICOLIBANO"),
    ),
    AuthorizedRisicoProduct(
        key="risico-libano-aggr",
        title="RISICO LIBANO AGGR",
        aliases=("RISICO LIBANO AGGR", "RISICOLIBANO_AGGR"),
    ),
    AuthorizedRisicoProduct(
        key="risico-lebanon",
        title="RISICOLEBANON",
        aliases=("RISICOLEBANON", "RISICO LEBANON"),
    ),
    AuthorizedRisicoProduct(
        key="risico-lebanon-aggr-2024",
        title="RISICOLEBANON_AGGR (2024)",
        aliases=(
            "RISICOLEBANON_AGGR (2024)",
            "RISICOLEBANON_AGGR_2024",
            "RISICO LEBANON AGGR 2024",
        ),
    ),
)


def authorized_product_statuses(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    indexed_rows: dict[str, dict[str, Any]] = {}
    for row in rows:
        for value in (row.get("layer_name"), row.get("layer_title")):
            canonical = _canonical(value)
            if canonical:
                indexed_rows.setdefault(canonical, row)

    products = []
    for definition in AUTHORIZED_RISICO_PRODUCTS:
        match = next(
            (indexed_rows[alias] for alias in definition.canonical_aliases if alias in indexed_rows),
            None,
        )
        products.append(
            {
                "key": definition.key,
                "title": definition.title,
                "provider": "CIMA Research Foundation / myDEWETRA",
                "category": "forecast",
                "hazard_family": "fire",
                "coverage": "Lebanon",
                "access": "authorized",
                "aliases": list(definition.aliases),
                "discovered": match is not None,
                "layer_name": match.get("layer_name") if match else None,
                "layer_title": match.get("layer_title") if match else None,
                "service_type": match.get("service_type") if match else None,
                "data_classification": match.get("data_classification") if match else None,
                "last_successful_retrieval": match.get("last_successful_retrieval") if match else None,
            }
        )
    return products
