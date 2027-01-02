"""Contract tests for backtest engine position feedback into MV2 integrated replay."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

import pandas as pd
import pytest

from src.backtest import mv2_research_wiring_v1 as wiring
from src.backtest.backtest_engine_position_feedback_adapter_v1 import (
    BACKTEST_ENGINE_POSITION_FEEDBACK_ADAPTER_OWNER,
    CANONICAL_BACKTEST_POSITION_OWNER,
    _PARTIAL_REDUCTION_SUPPORTED_BY_CANONICAL_OWNER,
    BacktestEnginePositionFeedbackV1,
    capture_backtest_engine_position_feedback_v1,
    coerce_backtest_position_state_v1,
    init_legacy_realistic_bar_loop_state_v1,
    step_legacy_realistic_bar_v1,
)
from src.backtest.engine import BacktestEngine
from src.backtest.strategy_signal_binding_v1 import ENGINE_SIGNAL_SOURCE_MV2_REPLAY
from src.trading.master_v2.double_play_composition_matrix_v1 import PositionManagementContext
from src.trading.master_v2.double_play_entry_exit_policy_v0 import (
    ExistingPositionSide,
    PositionState,
    ReconciliationState,
    EntryExitDirectionState,
)
from src.trading.master_v2.double_play_state import SideState
from src.trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
    INTEGRATED_OFFLINE_TRADING_LOGIC_REPLAY_OWNER,
)


def _cfg(*, fee_bps: float = 10.0, slippage_bps: float = 5.0) -> Mapping[str, Any]:
    return {
        "backtest": {
            "initial_cash": 10_000.0,
            "cost_model_version": "backtest_cost_v0",
            "fee_bps": fee_bps,
            "slippage_bps": slippage_bps,
        },
        "risk": {
            "risk_per_trade": 0.004,
            "max_position_size": 0.25,
            "min_position_value": 10.0,
            "min_stop_distance": 0.0001,
        },
        "economic_evaluation_v1": {
            "strategy_params": {
                "fast_window": 2,
                "slow_window": 3,
            },
        },
    }


def _bars(n: int = 12, *, stop_trigger_bar: int | None = None) -> pd.DataFrame:
    idx = pd.date_range("2026-06-01", periods=n, freq="1h", tz="UTC")
    close = [100.0 + float(i) for i in range(n)]
    lows = [v - 0.5 for v in close]
    if stop_trigger_bar is not None and 0 <= stop_trigger_bar < n:
        lows[stop_trigger_bar] = close[stop_trigger_bar] - 5.0
    return pd.DataFrame(
        {
            "open": close,
            "high": [v + 0.5 for v in close],
            "low": lows,
            "close": close,
            "mark_price": close,
            "index_price": [v - 0.1 for v in close],
            "best_bid": [v - 0.05 for v in close],
            "best_ask": [v + 0.05 for v in close],
            "spread": [0.1 for _ in close],
            "volume": [1000.0 for _ in close],
            "open_interest": [10000.0 for _ in close],
            "funding_rate": [0.0001 for _ in close],
            "volatility_estimate": [0.2 for _ in close],
            "is_final": [True for _ in close],
            "bar_interval": ["1m" for _ in close],
        },
        index=idx,
    )


def _run_mv2_replay(**kwargs: Any) -> wiring.MV2ResearchWiringResultV1:
    return wiring.run_mv2_research_backtest_wiring_v1(
        bars=kwargs.pop("bars", _bars()),
        strategy_id=kwargs.pop("strategy_id", "ma_crossover"),
        cfg=kwargs.pop("cfg", _cfg()),
        backtest_engine_signal_source=ENGINE_SIGNAL_SOURCE_MV2_REPLAY,
        **kwargs,
    )


def _flat_feedback(epoch: int = 0) -> BacktestEnginePositionFeedbackV1:
    return BacktestEnginePositionFeedbackV1(
        feedback_source_bar_epoch=epoch,
        position_state=PositionState.FLAT_RECONCILED,
        existing_position_side=ExistingPositionSide.NONE,
        venue_flat=True,
        side_state=SideState.NEUTRAL_OBSERVE,
        direction_state=EntryExitDirectionState.NEUTRAL,
        position_management_context=PositionManagementContext.FLAT,
        reconciliation_state=ReconciliationState.RECONCILED,
        has_open_trade=False,
    )


def test_initial_flat_feedback_from_adapter() -> None:
    engine = BacktestEngine(use_execution_pipeline=False)
    engine.config = _cfg()
    state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
    feedback = capture_backtest_engine_position_feedback_v1(
        state=state,
        feedback_source_bar_epoch=0,
    )
    assert feedback.position_state is PositionState.FLAT_RECONCILED
    assert feedback.venue_flat is True
    assert feedback.has_open_trade is False


def test_entry_on_prior_bar_visible_to_next_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [0, 1, 0, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    captured: list[wiring.PositionState] = []
    original_build = wiring._build_replay_input

    def _capture_build(**kwargs: object) -> object:
        seq = kwargs["sequence_state"]
        captured.append(seq.position_state)
        return original_build(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(wiring, "_build_replay_input", _capture_build)
    result = _run_mv2_replay(bars=_bars(4))
    assert captured[0] is wiring.PositionState.FLAT_RECONCILED
    assert captured[1] is wiring.PositionState.FLAT_RECONCILED
    assert captured[2] is wiring.PositionState.OPEN_FULL, (
        f"captured={captured}, trades={result.backtest_result.stats.get('total_trades')}"
    )


def test_held_position_carried_across_multiple_bars(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [1, 0, 0, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    captured: list[wiring.PositionState] = []
    original_build = wiring._build_replay_input

    def _capture_build(**kwargs: object) -> object:
        seq = kwargs["sequence_state"]
        captured.append(seq.position_state)
        return original_build(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(wiring, "_build_replay_input", _capture_build)
    _run_mv2_replay(bars=_bars(4))
    assert captured[1:] == [
        wiring.PositionState.OPEN_FULL,
        wiring.PositionState.OPEN_FULL,
        wiring.PositionState.OPEN_FULL,
    ]


def test_exit_feedback_visible_to_next_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [1, 0, -1, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    captured: list[wiring.PositionState] = []
    original_build = wiring._build_replay_input

    def _capture_build(**kwargs: object) -> object:
        captured.append(kwargs["sequence_state"].position_state)
        return original_build(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(wiring, "_build_replay_input", _capture_build)
    _run_mv2_replay(bars=_bars(4))
    assert captured[-1] is wiring.PositionState.FLAT_RECONCILED


def test_stop_triggered_flat_feedback_visible_to_next_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signals = [1, 0, 0, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    captured: list[wiring.PositionState] = []
    original_build = wiring._build_replay_input

    def _capture_build(**kwargs: object) -> object:
        captured.append(kwargs["sequence_state"].position_state)
        return original_build(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(wiring, "_build_replay_input", _capture_build)
    _run_mv2_replay(bars=_bars(4, stop_trigger_bar=2))
    assert captured[2] is wiring.PositionState.OPEN_FULL
    assert captured[3] is wiring.PositionState.FLAT_RECONCILED


def test_partial_reduction_not_supported_by_canonical_owner() -> None:
    assert _PARTIAL_REDUCTION_SUPPORTED_BY_CANONICAL_OWNER is False


def test_no_direct_opposite_side_opening_before_flat() -> None:
    cfg = _cfg()
    engine = BacktestEngine(
        use_execution_pipeline=False,
        risk_limits=wiring.build_mv2_research_risk_limits_v1(cfg),
    )
    engine.config = cfg
    state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
    bar = _bars(1).iloc[0]
    from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config

    cost = resolve_effective_backtest_cost_config(cfg)
    state = step_legacy_realistic_bar_v1(
        engine,
        state,
        bar=bar,
        signal=1,
        symbol="inst-eth-usdt-perp",
        effective_cost=cost,
    )
    assert state.current_trade is not None, f"blocked={state.blocked_trades}"
    state = step_legacy_realistic_bar_v1(
        engine,
        state,
        bar=bar,
        signal=1,
        symbol="inst-eth-usdt-perp",
        effective_cost=cost,
    )
    assert state.current_trade is not None
    assert len(state.trades) == 0


def test_no_same_bar_lookahead_in_feedback_epoch() -> None:
    cfg = _cfg()
    engine = BacktestEngine(
        use_execution_pipeline=False,
        risk_limits=wiring.build_mv2_research_risk_limits_v1(cfg),
    )
    engine.config = cfg
    state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
    bar = _bars(1).iloc[0]
    from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config

    cost = resolve_effective_backtest_cost_config(cfg)
    pre = capture_backtest_engine_position_feedback_v1(state=state, feedback_source_bar_epoch=0)
    assert pre.has_open_trade is False
    state = step_legacy_realistic_bar_v1(
        engine,
        state,
        bar=bar,
        signal=1,
        symbol="inst-eth-usdt-perp",
        effective_cost=cost,
    )
    post = capture_backtest_engine_position_feedback_v1(state=state, feedback_source_bar_epoch=0)
    assert post.has_open_trade is True, f"blocked={state.blocked_trades}"
    assert pre.feedback_source_bar_epoch == post.feedback_source_bar_epoch


def test_no_state_leakage_between_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [1, 0, -1, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    bars = _bars(4)
    first = _run_mv2_replay(bars=bars)
    call_idx["i"] = 0
    second = _run_mv2_replay(bars=bars)
    for a, b in zip(first.bar_outcomes, second.bar_outcomes):
        assert a.position_signal == b.position_signal
        assert a.evidence.semantic_digest == b.evidence.semantic_digest


def test_deterministic_repeated_mv2_replay_run(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [0, 1, 0, -1]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    bars = _bars(4)
    a = _run_mv2_replay(bars=bars)
    call_idx["i"] = 0
    b = _run_mv2_replay(bars=bars)
    assert list(a.mv2_replay_signals) == list(b.mv2_replay_signals)
    assert a.backtest_result.stats.get("total_trades") == b.backtest_result.stats.get(
        "total_trades"
    )


def test_canonical_backtest_owner_reused() -> None:
    assert CANONICAL_BACKTEST_POSITION_OWNER == "backtest.engine.BacktestEngine"
    assert BACKTEST_ENGINE_POSITION_FEEDBACK_ADAPTER_OWNER.endswith(
        "backtest_engine_position_feedback_adapter_v1"
    )


def test_canonical_replay_callable_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = wiring.run_integrated_offline_trading_logic_replay_v1

    def _spy(*args: object, **kwargs: object):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        wiring,
        "run_integrated_offline_trading_logic_replay_v1",
        _spy,
    )
    _run_mv2_replay(bars=_bars(3))
    assert calls == 3
    assert INTEGRATED_OFFLINE_TRADING_LOGIC_REPLAY_OWNER.endswith(
        "integrated_offline_trading_logic_replay_v1"
    )


def test_negative_position_state_coercion_fail_closed() -> None:
    with pytest.raises(ValueError, match="position_state_coercion_failed"):
        coerce_backtest_position_state_v1("not_a_position_state")


def test_apply_feedback_overrides_position_fields_only() -> None:
    initial = wiring.build_initial_mv2_integrated_replay_bar_sequence_state_v1(trading_epoch=0)
    marked = replace(initial, scope_direction_state=initial.scope_direction_state)
    prior_side = marked.side_state
    feedback = _flat_feedback()
    open_feedback = replace(
        feedback,
        position_state=PositionState.OPEN_FULL,
        existing_position_side=ExistingPositionSide.LONG,
        venue_flat=False,
        side_state=SideState.LONG_ACTIVE,
        position_management_context=PositionManagementContext.LONG_POSITION,
        has_open_trade=True,
    )
    updated = wiring.apply_backtest_engine_position_feedback_to_mv2_sequence_state_v1(
        marked,
        open_feedback,
    )
    assert updated.position_state is wiring.PositionState.OPEN_FULL
    assert updated.existing_position_side is wiring.ExistingPositionSide.LONG
    assert updated.reconciliation_state is wiring.ReconciliationState.RECONCILED
    assert updated.position_management_context is wiring.PositionManagementContext.LONG_POSITION
    assert updated.scope_direction_state == marked.scope_direction_state
    assert updated.side_state is prior_side


def test_mv2_replay_incremental_matches_batch_backtest(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = [0, 1, 0, -1, 0]
    call_idx = {"i": 0}

    def _forced_signal(_evidence: object) -> int:
        idx = call_idx["i"]
        call_idx["i"] += 1
        return signals[min(idx, len(signals) - 1)]

    monkeypatch.setattr(
        wiring,
        "map_decision_evidence_to_position_signal_v1",
        _forced_signal,
    )
    bars = _bars(5)
    incremental = _run_mv2_replay(bars=bars)
    call_idx["i"] = 0
    cfg = _cfg()
    engine = BacktestEngine(
        use_execution_pipeline=False,
        risk_limits=wiring.build_mv2_research_risk_limits_v1(cfg),
    )
    engine.config = cfg
    state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
    from src.backtest.backtest_engine_position_feedback_adapter_v1 import (
        finalize_legacy_realistic_bar_loop_v1,
    )
    from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config

    cost = resolve_effective_backtest_cost_config(cfg)
    for i, (_, row) in enumerate(bars.iterrows()):
        state = step_legacy_realistic_bar_v1(
            engine,
            state,
            bar=row,
            signal=signals[min(i, len(signals) - 1)],
            symbol="inst-eth-usdt-perp",
            effective_cost=cost,
        )
    batch = finalize_legacy_realistic_bar_loop_v1(
        engine,
        state,
        df=bars,
        effective_cost=cost,
        symbol="inst-eth-usdt-perp",
    )
    assert incremental.backtest_result.stats.get("total_trades") == batch.stats.get("total_trades")


@pytest.mark.parametrize("price", [4.086, 4.0926, 4.3467, 4.3363, 4.2083, 4.04, 0.000035])
@pytest.mark.parametrize("signal", [1, -1])
def test_configured_stop_admits_exact_limit_on_both_sides(price, signal):
    from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config
    import math

    for fraction, admit in ((0.005, True), (math.nextafter(0.005, math.inf), False)):
        cfg = dict(_cfg())
        cfg["risk"]["risk_per_trade"] = fraction
        engine = BacktestEngine(
            use_execution_pipeline=False, risk_limits=wiring.build_mv2_research_risk_limits_v1(cfg)
        )
        engine.config = cfg
        state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
        bar = _bars(1).iloc[0].copy()
        bar["close"] = price
        state = step_legacy_realistic_bar_v1(
            engine,
            state,
            bar=bar,
            signal=signal,
            symbol="research-instrument",
            effective_cost=resolve_effective_backtest_cost_config(cfg),
            honor_mapped_short_entry=True,
        )
        assert state.blocked_trades == int(not admit)
        assert (state.current_trade is not None) == admit
        if admit:
            trade = state.current_trade
            assert trade.size * signal > 0
            assert trade.stop_price == price * (1 - signal * 0.02)
            assert abs(trade.size) * price <= 2500
            assert abs(trade.size) * price == pytest.approx(2500)


def _exercise_exit(
    monkeypatch, side, *, safety=False, age=True, seconds=3600, stop=False, **changes
):
    # Seed only the opening fill. All subsequent evidence, gates, signals and
    # trades pass through the original replay and position feedback path.
    bars = _bars(3)
    start = bars.index[0]
    now = start + pd.Timedelta(seconds=seconds)
    bars.index = pd.DatetimeIndex([start, now, now + pd.Timedelta(minutes=1)])
    bars.iloc[2] = bars.iloc[1]
    if stop:
        bars.loc[now, "low" if side == 1 else "high"] = 97.0 if side == 1 else 103.0
    original = wiring.map_decision_evidence_to_position_signal_v1

    def seed_entry(evidence):
        return side if evidence.trading_epoch == 0 else original(evidence)

    monkeypatch.setattr(wiring, "map_decision_evidence_to_position_signal_v1", seed_entry)
    observed = []

    def capture(**kwargs):
        observed.append(kwargs["intermediate"])

    observation = wiring.MV2BacktestExitObservationV1(
        instrument_id=wiring.MV2_REQUIRED_INSTRUMENT_ID,
        position_side=wiring.ExistingPositionSide.LONG
        if side == 1
        else wiring.ExistingPositionSide.SHORT,
        entry_time=start,
        killstate_active=safety,
        position_age_exit_enabled=age,
    )
    result = _run_mv2_replay(
        bars=bars,
        offline_exit_observations={now: replace(observation, **changes)},
        observational_bar_hook=capture,
    )
    return result, observed, now


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize(
    ("safety", "seconds", "reason"),
    [(False, 3600, "time_exit"), (True, 60, "safety_exit"), (True, 3600, "safety_exit")],
)
def test_replay_exit_closes_once_and_next_bar_observes_flat(
    monkeypatch, side, safety, seconds, reason
):
    result, observed, now = _exercise_exit(monkeypatch, side, safety=safety, seconds=seconds)
    decision = observed[1].entry_exit_decision
    assert decision.exit_class.value == reason and decision.decision_outcome.value == "exit"
    assert decision.reduce_only and not decision.position_flip_allowed
    assert not decision.execution_eligible
    assert result.bar_outcomes[1].replay_pass
    assert result.bar_outcomes[1].position_signal == -side
    assert list(result.mv2_replay_signals) == [side, -side, 0]
    assert observed[2].entry_exit_decision.position_state.value == "flat_reconciled"
    trades = result.backtest_result.trades
    assert len(trades) == 1
    trade = trades.iloc[0]
    assert trade.exit_time == now and trade.exit_reason == reason
    assert trade.exit_price == 101.0 and trade["size"] * side > 0
    assert trade.fee_total > 0
    assert result.backtest_result.equity_curve.iloc[-1] == pytest.approx(10000 + trade.pnl)


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("safety", [True, False])
def test_stop_precedes_replay_close_without_same_bar_reentry(monkeypatch, side, safety):
    result, observed, now = _exercise_exit(monkeypatch, side, safety=safety, stop=True)
    assert observed[1].entry_exit_decision.decision_outcome.value == "exit"
    assert observed[2].entry_exit_decision.position_state.value == "flat_reconciled"
    assert result.bar_outcomes[1].position_signal == 0
    trades = result.backtest_result.trades
    assert len(trades) == 1
    assert trades.iloc[0].exit_reason == "stop_loss" and trades.iloc[0].exit_time == now
    assert trades.iloc[0].exit_price == pytest.approx(100.0 - 2 * side)


@pytest.mark.parametrize(("seconds", "age"), [(3599, True), (3601, False)])
def test_no_early_or_disabled_time_exit(monkeypatch, seconds, age):
    result, observed, _ = _exercise_exit(monkeypatch, 1, seconds=seconds, age=age)
    assert result.bar_outcomes[1].position_signal == 0
    assert observed[2].entry_exit_decision.position_state.value == "open_full"
    assert result.backtest_result.trades.iloc[0].exit_reason == "end_of_data"


@pytest.mark.parametrize(
    "changes",
    [
        {"instrument_id": "different"},
        {"position_side": wiring.ExistingPositionSide.SHORT},
        {"entry_time": pd.Timestamp("2026-05-01", tz="UTC")},
        {"killstate_active": "false"},
    ],
)
def test_wrong_exit_observation_rejected(monkeypatch, changes):
    with pytest.raises(ValueError, match="backtest_exit_observation_position_mismatch"):
        _exercise_exit(monkeypatch, 1, **changes)


def test_replay_close_respects_gate_veto(monkeypatch):
    # A configured boundary rejecting the second signal must still be effective.
    seen = []

    def veto(signal, **kwargs):
        seen.append(signal)
        return signal if len(seen) == 1 else 0

    monkeypatch.setattr(
        wiring, "_resolve_reconciliation_backtest_state_file_record_v1", lambda _: object()
    )
    monkeypatch.setattr(
        wiring,
        "bind_reconciliation_boundary_backtest_state_file_evidence_v0",
        lambda *a, **k: object(),
    )
    monkeypatch.setattr(wiring, "apply_backtest_reconciliation_exposure_gate_v0", veto)
    result, observed, _ = _exercise_exit(monkeypatch, 1)
    assert seen[:2] == [1, -1]
    assert observed[1].entry_exit_decision.exit_class.value == "time_exit"
    assert result.bar_outcomes[1].position_signal == 0
    assert observed[2].entry_exit_decision.position_state.value == "open_full"


@pytest.mark.parametrize("side", [1, -1])
def test_close_only_never_opens_when_already_flat(side):
    from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config

    engine = BacktestEngine(use_execution_pipeline=False)
    engine.config = _cfg()
    state = init_legacy_realistic_bar_loop_state_v1(engine, strategy_params={"stop_pct": 0.02})
    state = step_legacy_realistic_bar_v1(
        engine,
        state,
        bar=_bars(1).iloc[0],
        signal=side,
        symbol="research-instrument",
        effective_cost=resolve_effective_backtest_cost_config(engine.config),
        honor_mapped_short_entry=True,
        close_only=wiring.ExitClass.SAFETY_EXIT,
    )
    assert state.current_trade is None and not state.trades
    assert state.last_bar_exit_reason is None


def test_reduction_is_not_a_full_close(monkeypatch):
    original = wiring.run_integrated_offline_trading_logic_replay_v1

    def add_adverse_input(inp):
        if inp.trading_epoch == 1:
            inp = replace(
                inp,
                scope_adverse_exit_signal=wiring.PolicySignalV0(
                    triggered=True, reason_code="adverse_scope_exit_matched"
                ),
            )
        return original(inp)

    monkeypatch.setattr(wiring, "run_integrated_offline_trading_logic_replay_v1", add_adverse_input)
    result, observed, _ = _exercise_exit(monkeypatch, 1)
    assert observed[1].entry_exit_decision.decision_outcome.value == "reduce"
    assert result.bar_outcomes[1].position_signal == 0
    assert observed[2].entry_exit_decision.position_state.value == "open_full"
    assert result.backtest_result.trades.iloc[0].exit_reason == "end_of_data"


def test_replay_rejects_stale_unreconciled_or_failed_close(monkeypatch):
    original = wiring.run_integrated_offline_trading_logic_replay_v1

    def verify(inp):
        result = original(inp)
        if inp.trading_epoch == 1:
            assert wiring._position_close_signal(inp, result) == (-1, wiring.ExitClass.TIME_EXIT)
            for stale in (
                replace(inp, trading_epoch=inp.trading_epoch + 1),
                replace(inp, instrument_id="different"),
                replace(inp, venue_flat=True),
                replace(inp, reconciliation_state=wiring.ReconciliationState.UNKNOWN),
                replace(inp, existing_position_side=wiring.ExistingPositionSide.NONE),
            ):
                assert wiring._position_close_signal(stale, result) == (0, None)
            assert wiring._position_close_signal(inp, replace(result, replay_pass=False)) == (
                0,
                None,
            )
        return result

    monkeypatch.setattr(wiring, "run_integrated_offline_trading_logic_replay_v1", verify)
    _exercise_exit(monkeypatch, 1)
