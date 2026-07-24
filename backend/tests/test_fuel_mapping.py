from pathlib import Path

from app.risico.fuel import load_fuel_mapping


def test_default_fuel_mapping_does_not_invent_parameters():
    roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1])
    path = next(root / "config" / "fuel_mapping.yaml" for root in roots if (root / "config" / "fuel_mapping.yaml").exists())
    mappings = load_fuel_mapping(path)
    assert mappings
    assert all(mapping.risico_fuel_class is None for mapping in mappings.values())
    assert all(mapping.validation_status == "pending" for mapping in mappings.values())


def test_research_mapping_documents_fuels_and_explicit_exclusions():
    roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1])
    path = next(
        root / "config" / "risico" / "fuel_mapping_worldcover_research.yaml"
        for root in roots
        if (root / "config" / "risico" / "fuel_mapping_worldcover_research.yaml").exists()
    )
    mappings = load_fuel_mapping(path)
    assert mappings[10].risico_fuel_class == "B2"
    assert mappings[20].risico_fuel_class == "S2"
    assert mappings[30].risico_fuel_class == "G2"
    assert mappings[40].risico_fuel_class == "G2"
    for source_class in (50, 60, 70, 80, 90, 95, 100):
        assert mappings[source_class].risico_fuel_class is None
        assert mappings[source_class].validation_status == "excluded_non_fuel"


def test_lebanon_mapping_covers_every_supplied_lulc_class():
    roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1])
    path = next(
        root / "config" / "risico" / "fuel_mapping_lebanon_research.yaml"
        for root in roots
        if (root / "config" / "risico" / "fuel_mapping_lebanon_research.yaml").exists()
    )
    mappings = load_fuel_mapping(path)

    assert set(mappings) == set(range(100, 7000, 100))
    assert mappings[2200].risico_fuel_class == "G2"
    assert mappings[4300].risico_fuel_class == "B2"
    assert mappings[5700].risico_fuel_class == "S2"
    assert mappings[3900].risico_fuel_class == "C2"
    for source_class in (200, 1300, 2900, 4500, 6000, 6300, 6700, 6900):
        assert mappings[source_class].risico_fuel_class is None
        assert mappings[source_class].validation_status == "excluded_non_fuel"
