"""Replay the scalar block sampler, including its effect on subsequent trials."""

import numpy as np
import pandas as pd
import pytest

from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments import monte_carlo as mc


def _scalar_blocks(returns, n_samples, block_size, rng):
    """Reference from the original per-block draw and concatenation."""
    high = len(returns) - block_size + 1
    if high <= 0:
        return mc._simple_bootstrap(returns, n_samples, rng)
    blocks = []
    for _ in range(0, n_samples, block_size):
        start = rng.integers(0, high)
        blocks.append(returns.iloc[start : start + block_size])
    return pd.concat(blocks, ignore_index=True).iloc[:n_samples].reset_index(drop=True)


@pytest.mark.parametrize(
    "length, samples, block",
    [(1440, 1440, 5), (17, 17, 5), (11, 3, 5), (9, 23, 1), (7, 18, 7), (7, 11, 8)],
)
@pytest.mark.parametrize("seed", [0, 42, 2**40 + 1])
def test_same_positions_and_rng_after_each_draw(length, samples, block, seed):
    data = pd.Series(
        np.arange(length, dtype="float32"),
        index=pd.date_range("2026-01-01", periods=length, freq="min", tz="UTC"),
        name="return",
    )
    data.attrs["unit"] = "fraction"
    before = data.copy()
    old, new = np.random.default_rng(seed), np.random.default_rng(seed)
    for _ in range(3):
        expected = _scalar_blocks(data, samples, block, old)
        actual = mc._block_bootstrap(data, samples, block, new)
        pd.testing.assert_series_equal(actual, expected, check_exact=True, check_index_type=True)
        assert actual.attrs == expected.attrs
        assert old.bit_generator.state == new.bit_generator.state
    pd.testing.assert_series_equal(data, before, check_exact=True)


@pytest.mark.parametrize("strict", [False, True])
def test_repeated_positions_keep_index_policy_and_nullable_values(strict):
    data = pd.Series(
        [None, 1, -2, 0, 4], dtype="Float64", name="r", index=[5, 4, 3, 2, 1 if strict else 2]
    ).set_flags(allows_duplicate_labels=not strict)
    expected = _scalar_blocks(data, 19, 3, np.random.default_rng(42))
    actual = mc._block_bootstrap(data, 19, 3, np.random.default_rng(42))
    pd.testing.assert_series_equal(actual, expected, check_exact=True, check_index_type=True)
    actual.iloc[0] = 123
    assert 123 not in data.dropna().tolist()


def test_empty_request_still_raises_without_consuming_randomness():
    rng = np.random.default_rng(42)
    state = rng.bit_generator.state
    with pytest.raises(ValueError):
        mc._block_bootstrap(pd.Series([0.1, 0.2]), 0, 1, rng)
    assert rng.bit_generator.state == state


@pytest.mark.parametrize("fail_at", [None, 2])
def test_exact_distributions_after_optional_failed_trial(monkeypatch, fail_at):
    config = mc.MonteCarloConfig(num_runs=9, method="block_bootstrap", block_size=4, seed=7)
    data = pd.Series([0.002, -0.003, 0.005, -0.001, 0.003, -0.008, 0.007])

    def evaluate():
        seen = []

        def stats(sample):
            seen.append(sample.to_numpy().tobytes())
            if len(seen) == fail_at:
                raise ValueError("unscorable trial")
            return suite._suite_stats(sample)

        return mc.run_monte_carlo_from_returns(data, config, stats_fn=stats), seen

    actual, draws = evaluate()
    monkeypatch.setattr(mc, "_block_bootstrap", _scalar_blocks)
    expected, reference = evaluate()
    assert draws == reference
    assert actual.num_runs == expected.num_runs == (9 if fail_at is None else 8)
    assert actual.metric_quantiles == expected.metric_quantiles
    for key, series in expected.metric_distributions.items():
        pd.testing.assert_series_equal(actual.metric_distributions[key], series, check_exact=True)


@pytest.mark.parametrize("case", ["pass", "fail", "incomplete", "too_large"])
def test_sl04_block_verdict_matches_reference(monkeypatch, case):
    policy = dict(suite.canonical_robustness_policy_v1())
    data = [0.002, -0.001, 0.003, -0.002, 0.001] * 30 + [0.004]
    if case == "fail":
        data = [-0.01 + i * 0.00001 for i in range(len(data))]
    if case == "too_large":
        policy["mc_block_size"] = len(data)
    original_stats = suite._suite_stats

    def evaluate():
        calls = 0

        def stats(series):
            nonlocal calls
            calls += 1
            if case == "incomplete" and calls == 3:
                raise ValueError("unscorable trial")
            return original_stats(series)

        monkeypatch.setattr(suite, "_suite_stats", stats)
        return suite._eval_monte_carlo(
            data, policy, 42, method="block_bootstrap", test_id="BLOCK_BOOTSTRAP"
        )

    actual = evaluate()
    monkeypatch.setattr(mc, "_block_bootstrap", _scalar_blocks)
    assert actual == evaluate()
    assert actual["status"] == {"pass": "PASS", "fail": "FAIL"}.get(case, "BLOCKED")
