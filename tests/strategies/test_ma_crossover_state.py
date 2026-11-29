import pandas as pd

from src.strategies.ma_crossover import MACrossoverStrategy


def test_downward_cross_stays_flat_until_next_upward_cross():
    index = pd.date_range("2026-01-01", periods=13, freq="min", tz="UTC")
    bars = pd.DataFrame({"close": [3, 2, 1, 2, 3, 4, 3, 2, 1, 1, 1, 2, 3]}, index=index)

    target = MACrossoverStrategy(fast_window=2, slow_window=3).generate_signals(bars)

    # Flat through warm-up, long on the first cross, flat through equality, then long again.
    expected = pd.Series([0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 1, 1], index=index)
    pd.testing.assert_series_equal(target, expected)
