"""Retrospective walk-forward observations for a historical MA selection procedure."""

from copy import deepcopy
from math import isfinite

from src.backtest.admissible_versioned_futures_dataset_v1 import load_profile_binding_from_cfg
from src.backtest.mv2_research_wiring_v1 import (
    bind_walk_forward_windows_v1,
    run_mv2_research_backtest_wiring_v1,
)
from src.backtest.stats import compute_backtest_stats
from src.backtest.walkforward import _expand_param_grid, _select_best_candidate
from src.experiments.canonical_robustness_suite_v1 import (
    canonical_robustness_policy_v1,
    _eval_walk_forward,
    _eval_rolling_oos,
)


def prepare_windows(bars, sizes, axes):
    train, test, step = sizes
    if step < test:
        raise ValueError("WALK_FORWARD_OVERLAPPING_TEST_WINDOWS")
    if set(axes) != {"fast_window", "slow_window"}:
        raise ValueError("WALK_FORWARD_MA_AXES_REQUIRED")
    candidates = _expand_param_grid(axes)
    if not candidates or any(type(v) is not int or v <= 0 for p in candidates for v in p.values()):
        raise ValueError("WALK_FORWARD_INVALID_MA_GRID")
    if any(p["fast_window"] >= p["slow_window"] for p in candidates):
        raise ValueError("WALK_FORWARD_INVALID_MA_WINDOWS")
    splits = bind_walk_forward_windows_v1(bars, train_bars=train, test_bars=test, step_bars=step)
    return splits, candidates


def _measure(frame, parameters, cfg, instrument):
    config = deepcopy(cfg)
    config["economic_evaluation_v1"]["strategy_params"] = parameters
    run = run_mv2_research_backtest_wiring_v1(
        frame.copy(deep=True),
        strategy_id="ma_crossover",
        cfg=config,
        instrument_id=instrument,
        profile_binding=load_profile_binding_from_cfg(config),
    )
    equity = run.backtest_result.equity_curve
    if (
        not equity.index[1:].equals(frame.index)
        or equity.index[0] != frame.index[0]
        or not equity.map(isfinite).all()
        or run.strategy_signal_provenance.to_dict()["effective_strategy_params"] != parameters
    ):
        raise ValueError("WALK_FORWARD_ENGINE_RECEIPT_MISMATCH")
    trades = run.backtest_result.trades
    stats = compute_backtest_stats(
        trades=[] if trades is None else trades.to_dict(orient="records"),
        equity_curve=equity,
        periods_per_year=1,
    )
    scores = {k: float(stats[k]) for k in ("sharpe", "max_drawdown", "total_return")}
    if not all(map(isfinite, scores.values())):
        raise ValueError("WALK_FORWARD_NONFINITE_SCORE")
    return dict(
        parameters=parameters,
        scores=scores,
        sample_size=len(equity) - 1,
        closed_trades=0 if trades is None else len(trades),
        equity=equity.tolist(),
        signal_digest=run.mv2_replay_signal_digest,
    )


def measure_windows(bars, cfg, instrument, splits, candidates):
    folds, windows = [], []
    for train_slice, test_slice in splits:
        train = bars.iloc[train_slice]
        trials = [_measure(train, params, cfg, instrument) for params in candidates]
        ranking = [
            (
                i,
                t["scores"]["sharpe"],
                t["scores"]["max_drawdown"],
                t["scores"]["total_return"],
                t["parameters"],
            )
            for i, t in enumerate(trials)
        ]
        winner, train_sharpe, _, _, params = _select_best_candidate(ranking)
        test = bars.iloc[test_slice]
        measured = _measure(test, params, cfg, instrument)
        folds.append(
            dict(
                train_start=train.index[0].isoformat(),
                train_end=train.index[-1].isoformat(),
                test_start=test.index[0].isoformat(),
                test_end=test.index[-1].isoformat(),
                training=trials,
                selected_index=winner,
                test=measured,
            )
        )
        windows.append(
            dict(
                train_sharpe=train_sharpe,
                test_sharpe=measured["scores"]["sharpe"],
                sample_size=measured["sample_size"],
            )
        )
    observations = {"walk_forward_windows": windows}
    policy = canonical_robustness_policy_v1()
    return dict(
        folds=folds,
        robustness_observations=observations,
        evaluations=[
            _eval_walk_forward(observations, policy),
            _eval_rolling_oos(observations, policy, None),
        ],
        policy=policy,
    )
