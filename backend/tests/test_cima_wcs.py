from datetime import datetime, timezone

import numpy as np

from app.risico.cima_wcs import _upper_tail_persistence, parse_ippf_coverages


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


def test_upper_tail_persistence_uses_the_worst_quartile_per_cell():
    stack = np.array(
        [
            [[1.0, 10.0], [np.nan, 4.0]],
            [[2.0, 20.0], [2.0, 3.0]],
            [[3.0, 30.0], [4.0, 2.0]],
            [[8.0, 80.0], [8.0, 1.0]],
        ],
        dtype="float32",
    )

    aggregate = _upper_tail_persistence(stack)

    np.testing.assert_allclose(
        aggregate,
        np.array([[8.0, 80.0], [8.0, 4.0]], dtype="float32"),
    )
