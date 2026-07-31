from datetime import datetime, timezone

from app.risico.cima_wcs import (
    CIMA_IPPF_DATASET_ID,
    CIMA_IPPF_DATASET_NAME,
    CIMA_RISICOLEBANON_DATASET_NAME,
    parse_ippf_coverages,
    parse_risicolebanon_coverages,
)


def test_parse_ippf_coverages_deduplicates_and_decodes_times():
    coverage_id = (
        b"dds__RISICOLIBANO_RISICOLIBANO_IPPF_-_"
        b"1784592000000_1784624400000"
    )
    capabilities = b"<CoverageId>" + coverage_id + b"</CoverageId>" * 2

    coverages = parse_ippf_coverages(capabilities)

    assert len(coverages) == 1
    assert coverages[0].coverage_id == coverage_id.decode()
    assert coverages[0].run_time == datetime(2026, 7, 21, tzinfo=timezone.utc)
    assert coverages[0].valid_time == datetime(2026, 7, 21, 9, tzinfo=timezone.utc)
    assert coverages[0].lead_time_hours == 9


def test_cima_operational_product_preserves_catalog_id():
    assert CIMA_IPPF_DATASET_ID == "4fcdeee4-887a-5f28-b5d5-c7eadc34e877"
    assert CIMA_IPPF_DATASET_NAME == "RISICO LIBANO"


def test_parse_risicolebanon_coverages_preserves_provider_time_semantics():
    coverage_id = (
        b"dds__RISICOLEBANON_RISICOLEBANON_I_-_"
        b"1785369600000_1785294000000"
    )
    capabilities = b"<CoverageId>" + coverage_id + b"</CoverageId>"

    coverages = parse_risicolebanon_coverages(capabilities)

    assert len(coverages) == 1
    assert coverages[0].coverage_id == coverage_id.decode()
    assert coverages[0].run_time == datetime(2026, 7, 30, tzinfo=timezone.utc)
    assert coverages[0].valid_time == datetime(2026, 7, 29, 3, tzinfo=timezone.utc)
    assert coverages[0].lead_time_hours == -21
    assert CIMA_RISICOLEBANON_DATASET_NAME == (
        "RISICOLEBANON CIMA Reference Fireline Intensity"
    )
