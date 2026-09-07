from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum


class FireProductKey(str, Enum):
    RISICO_LIBANO = "risico-libano"
    RISICO_LIBANO_AGGR = "risico-libano-aggr"
    RISICOLEBANON = "risicolebanon"
    RISICOLEBANON_LOCAL_PPF = "risicolebanon-local-ppf"
    RISICOLEBANON_AGGR = "risicolebanon-aggr"


@dataclass(frozen=True)
class AggregationPolicy:
    timezone: str = "UTC"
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
        dataset_name="RISICO LIBANO",
        variable_key="IPPF",
        provider="CIMA Research Foundation / RISICO",
        authority="authoritative_cima_public_wcs",
        product_type="authoritative_upstream_forecast",
        processing_version="cima-dds-wcs-ippf-v2",
        cadence="daily synchronization after CIMA publication",
        supports_forecast=True,
    ),
    FireProductKey.RISICO_LIBANO_AGGR: FireProduct(
        key=FireProductKey.RISICO_LIBANO_AGGR,
        title="RISICO LIBANO AGGR",
        dataset_name="RISICO LIBANO AGGR",
        variable_key="GEN-PERC75-V",
        provider="CIMA Research Foundation / RISICO",
        authority="authoritative_cima_public_wfs",
        product_type="authoritative_upstream_zonal_forecast",
        processing_version="cima-dds-wfs-gen-perc75-v-v2",
        cadence="daily synchronization after CIMA publication",
        supports_forecast=True,
        source_product=FireProductKey.RISICO_LIBANO,
        aggregation=AggregationPolicy(
            timezone="UTC",
            statistic="provider_gen_perc75_v",
            percentile=75.0,
            minimum_slices=1,
            expected_interval_hours=24,
        ),
    ),
    FireProductKey.RISICOLEBANON: FireProduct(
        key=FireProductKey.RISICOLEBANON,
        title="RISICOLEBANON",
        dataset_name="RISICOLEBANON",
        variable_key="V",
        provider="CNRS Lebanon",
        authority="local_risico_2023_requires_validation",
        product_type="local_rate_of_spread_forecast",
        processing_version="risico-2023-rate-of-spread-v1",
        cadence="every 6 hours after weather availability",
        supports_forecast=True,
    ),
    FireProductKey.RISICOLEBANON_LOCAL_PPF: FireProduct(
        key=FireProductKey.RISICOLEBANON_LOCAL_PPF,
        title="RISICOLEBANON LOCAL PPF",
        dataset_name="RISICOLEBANON Local PPF Reconstruction",
        variable_key="IPPF",
        provider="CNRS Lebanon",
        authority="experimental_local_reconstruction_requires_validation",
        product_type="local_ppf_adjusted_fireline_intensity_forecast",
        processing_version="risico-2023-local-ppf-reconstruction-v2",
        cadence="every 6 hours after weather availability",
        supports_forecast=True,
        source_product=FireProductKey.RISICOLEBANON,
    ),
    FireProductKey.RISICOLEBANON_AGGR: FireProduct(
        key=FireProductKey.RISICOLEBANON_AGGR,
        title="RISICOLEBANON_AGGR",
        dataset_name="RISICOLEBANON_AGGR",
        variable_key="CAZA__P75_MEAN_V",
        provider="CNRS Lebanon",
        authority="derived_from_local_risico_2023",
        product_type="local_zonal_rate_of_spread_forecast",
        processing_version="risico-local-daily-zonal-ros-v3",
        cadence="daily after eight complete UTC tri-hourly forecast frames",
        supports_forecast=True,
        source_product=FireProductKey.RISICOLEBANON,
        aggregation=AggregationPolicy(
            timezone="UTC",
            statistic="daily_upper_tail_mean_of_pooled_tri_hourly_zone_values",
            percentile=75.0,
            minimum_slices=8,
            expected_interval_hours=3,
        ),
    ),
}


def get_product(value: str | FireProductKey) -> FireProduct:
    return PRODUCTS[FireProductKey(value)]


def product_list() -> list[FireProduct]:
    return list(PRODUCTS.values())
