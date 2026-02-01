from app.ingestion.base import AssetRecord, SourceAdapter
from app.ingestion.registry import register


class ChirpsAdapter(SourceAdapter):
    name = "chirps"

    def list_new_assets(self):
        return []


register(ChirpsAdapter())