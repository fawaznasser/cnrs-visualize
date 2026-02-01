from app.ingestion.base import SourceAdapter


_registry: dict[str, SourceAdapter] = {}


def register(adapter: SourceAdapter):
    _registry[adapter.name] = adapter


def get_adapter(name: str) -> SourceAdapter | None:
    return _registry.get(name)


def list_adapters() -> list[str]:
    return sorted(_registry.keys())