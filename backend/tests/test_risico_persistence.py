import numpy as np

from app.risico.aggregation import daily_persistence


def test_daily_persistence_uses_upper_tail_without_spatial_smoothing():
    stack = np.array(
        [
            [[1, 10], [4, np.nan]],
            [[2, 20], [3, np.nan]],
            [[3, 30], [2, 8]],
            [[4, 40], [1, 9]],
        ],
        dtype="float32",
    )
    result, statistics = daily_persistence(stack, percentile=75, tail="upper")
    np.testing.assert_allclose(result, [[4, 40], [4, 9]], equal_nan=True)
    assert statistics.slice_count == 4
    assert statistics.valid_cells == 4


def test_daily_persistence_is_reproducible():
    stack = np.arange(24, dtype="float32").reshape(6, 2, 2)
    first, first_stats = daily_persistence(stack)
    second, second_stats = daily_persistence(stack.copy())
    np.testing.assert_array_equal(first, second)
    assert first_stats == second_stats
