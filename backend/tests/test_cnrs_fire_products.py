import numpy as np
from affine import Affine

from app.risico.derived_products import (
    aggregate_daily_native_field,
    aggregate_daily_persistence,
    aggregate_governorates,
    calculate_fire_danger,
    classify_fire_danger,
)


CALIBRATION = {
    "weights": {
        "fuel_dryness": 0.30,
        "rate_of_spread": 0.25,
        "fireline_intensity": 0.25,
        "meteorological_danger": 0.20,
    },
    "normalization": {
        "dffm_wet_percent": 35.0,
        "dffm_dry_percent": 5.0,
        "rate_of_spread_reference_m_h": 250.0,
        "fireline_intensity_reference_kw_m": 2500.0,
        "meteorological_index_reference": 4.0,
    },
}


def test_fire_danger_is_bounded_and_increases_with_hazard():
    low = calculate_fire_danger(
        np.array([[35.0]]),
        np.array([[0.0]]),
        np.array([[0.0]]),
        np.array([[0.0]]),
        CALIBRATION,
    )
    high = calculate_fire_danger(
        np.array([[5.0]]),
        np.array([[250.0]]),
        np.array([[2500.0]]),
        np.array([[4.0]]),
        CALIBRATION,
    )
    assert low.item() == 0
    assert high.item() == 100
    assert high.item() > low.item()


def test_fire_danger_preserves_nodata_and_classifies_breaks():
    index = np.array([[np.nan, 0, 20, 40, 60, 80, 100]], dtype="float32")
    classes = classify_fire_danger(index, [20, 40, 60, 80])
    assert np.isnan(classes[0, 0])
    assert classes[0, 1:].tolist() == [1, 2, 3, 4, 5, 5]


def test_governorate_aggregation_rasterizes_p90():
    index = np.array([[10, 20], [30, 40]], dtype="float32")
    feature = {
        "type": "Feature",
        "properties": {"shapeName": "Test"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]],
        },
    }
    result = aggregate_governorates(index, Affine(1, 0, 0, 0, -1, 2), [feature])
    assert np.allclose(result, np.percentile(index, 90))


def test_daily_persistence_uses_documented_quarter_tail_mean():
    stack = np.arange(1, 9, dtype="float32").reshape(8, 1, 1)
    assert aggregate_daily_persistence(stack, lower_tail=False).item() == 7.5
    assert aggregate_daily_persistence(stack, lower_tail=True).item() == 1.5


def test_daily_native_summaries_follow_documented_half_day_and_mean_methods():
    stack = np.arange(1, 9, dtype="float32").reshape(8, 1, 1)

    assert aggregate_daily_native_field(stack, select="driest-half").item() == 2.5
    assert aggregate_daily_native_field(stack, select="highest-half").item() == 6.5
    assert aggregate_daily_native_field(stack, select="mean").item() == 4.5


def test_daily_native_summaries_require_complete_days_and_cells():
    with np.testing.assert_raises_regex(ValueError, "exactly eight"):
        aggregate_daily_native_field(
            np.ones((7, 1, 1), dtype="float32"), select="mean"
        )
    stack = np.ones((8, 1, 1), dtype="float32")
    stack[0, 0, 0] = np.nan
    assert np.isnan(aggregate_daily_native_field(stack, select="mean").item())
