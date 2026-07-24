from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum


class FireProductKey(str, Enum):
    RISICO_LIBANO = "risico-libano"
    RISICO_LIBANO_AGGR = "risico-libano-aggr"
    RISICOLEBANON = "risicolebanon"
    RISICOLEBANON_AGGR = "risicolebanon-aggr"


@dataclass(frozen=True)
class AggregationPolicy:
    timezone: str = "Asia/Beirut"
    statistic: str = "upper_tail_mean"
    percentile: float = 75.0
    minimum_slices: int = 4
    expected_interval_hours: int = 3


@dataclass(frozen=True)
class FireProduct:
    key: FireProductKey
    title: str
    dataset_name: str
    variable_key: str
    provider: str
    authority: str
    product_type: str
    processing_version: str
    cadence: str
    supports_forecast: bool
    source_product: FireProductKey | None = None
    aggregation: AggregationPolicy | None = None

    @property
    def configuration_checksum(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def public_dict(self) -> dict:
        value = asdict(self)
        value["key"] = self.key.value
        value["source_product"] = self.source_product.value if self.source_product else None
        value["configuration_checksum"] = self.configuration_checksum
        return value


PRODUCTS: dict[FireProductKey, FireProduct] = {
    FireProductKey.RISICO_LIBANO: FireProduct(
        key=FireProductKey.RISICO_LIBANO,
        title="RISICO LIBANO",
        dataset_name="RISICO Lebanon Operational Fireline Intensity - PPF",
        variable_key="IPPF",
        provider="CIMA Research Foundation",
        authority="authoritative_upstream",
        product_type="source_forecast",
        processing_version="cima-wcs-v1",
        cadence="hourly synchronization; upstream forecast cycle",
        supports_forecast=True,
    ),
    FireProductKey.RISICO_LIBANO_AGGR: FireProduct(
        key=FireProductKey.RISICO_LIBANO_AGGR,
        title="RISICO LIBANO AGGR",
        dataset_name="RISICO LIBANO AGGR",
        variable_key="IPPF_DAILY_PERSISTENT",
        provider="CIMA Research Foundation / CNRS Lebanon",
        authority="derived_from_authoritative_upstream",
        product_type="daily_aggregation",
        processing_version="cima-ippf-daily-persistence-v2",
        cadence="after upstream synchronization and daily reconciliation",
        supports_forecast=True,
        source_product=FireProductKey.RISICO_LIBANO,
        aggregation=AggregationPolicy(),
    ),
    FireProductKey.RISICOLEBANON: FireProduct(
        key=FireProductKey.RISICOLEBANON,
        title="RISICOLEBANON",
        dataset_name="RISICO Local Potential Fireline Intensity",
        variable_key="I",
        provider="CNRS Lebanon",
        authority="local_risico_2023_execution",
        product_type="local_forecast",
        processing_version="risico-2023-7b3dff7ace2f",
        cadence="every 6 hours after weather availability",
        supports_forecast=True,
    ),
    FireProductKey.RISICOLEBANON_AGGR: FireProduct(
        key=FireProductKey.RISICOLEBANON_AGGR,
        title="RISICOLEBANON_AGGR",
        dataset_name="RISICO Lebanon Daily Persistent FLI",
        variable_key="I_daily_persistent",
        provider="CNRS Lebanon",
        authority="derived_from_local_risico_2023",
        product_type="daily_aggregation",
        processing_version="risico-local-fli-daily-persistence-v2",
        cadence="after local model execution and daily reconciliation",
        supports_forecast=True,
        source_product=FireProductKey.RISICOLEBANON,
        aggregation=AggregationPolicy(),
    ),
}


def get_product(value: str | FireProductKey) -> FireProduct:
    return PRODUCTS[FireProductKey(value)]


def product_list() -> list[FireProduct]:
    return list(PRODUCTS.values())
