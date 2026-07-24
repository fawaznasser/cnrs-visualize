from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.risico.errors import ErrorCategory, PipelineError


@dataclass(frozen=True)
class FuelMapping:
    source_class: int
    source_description: str
    risico_fuel_class: str | None
    fuel_description: str
    parameter_source: str | None
    confidence_level: str
    validation_status: str


def load_fuel_mapping(path: Path) -> dict[int, FuelMapping]:
    document: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    mappings: dict[int, FuelMapping] = {}
    for item in document.get("classes", []):
        mapping = FuelMapping(
            source_class=int(item["source_land_cover_class"]),
            source_description=str(item["source_description"]),
            risico_fuel_class=item.get("risico_fuel_class"),
            fuel_description=str(item.get("fuel_description") or "Unknown"),
            parameter_source=item.get("parameter_source"),
            confidence_level=str(item.get("confidence_level") or "unknown"),
            validation_status=str(item.get("validation_status") or "pending"),
        )
        if mapping.risico_fuel_class and not mapping.parameter_source:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"Fuel class {mapping.source_class} is mapped without a parameter source",
            )
        mappings[mapping.source_class] = mapping
    return mappings


def map_land_cover(values, mappings: dict[int, FuelMapping]):
    import numpy as np

    result = np.full(np.asarray(values).shape, None, dtype=object)
    for source_class, mapping in mappings.items():
        if mapping.risico_fuel_class:
            result[np.asarray(values) == source_class] = mapping.risico_fuel_class
    return result
