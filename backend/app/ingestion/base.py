from dataclasses import dataclass
from typing import Iterable


@dataclass
class AssetRecord:
    dataset_id: str
    variable_key: str
    uri: str
    time: str | None = None
    asset_type: str = "raster_cog"


class SourceAdapter:
    name: str = "base"

    def list_new_assets(self) -> Iterable[AssetRecord]:
        return []

    def fetch_and_prepare(self, asset: AssetRecord) -> AssetRecord:
        return asset