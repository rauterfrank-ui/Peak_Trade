"""Source quality at the slot entry boundary, independent of scenario magnitudes."""

from dataclasses import replace
import json

import pytest

from src.ops.first_entry_mark_clock_v2 import run_first_entry_mark_cycle_v2
from src.ops.full_core_live_path_composition_root_v1.current_productive_numeric_entry_admission_v1 import (
    restrict_slot_scenario_entry_v1,
)
from tests.ops.test_first_entry_mark_clock_v2 import market_kwargs, mark_kwargs
from tests.trading.master_v2.test_integrated_offline_trading_logic_replay_v1 import _replay_input
from trading.master_v2.double_play_entry_exit_policy_v0 import (
    ExistingPositionSide,
    PolicySignalV0,
    PositionState,
    TradingGate,
)
from trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
    run_integrated_offline_trading_logic_replay_v1 as replay,
)


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("prechecked", [True, False])
def test_paper_card_does_not_promote_a_scenario_pass(tmp_path, direction, prechecked):
    inputs = market_kwargs(tmp_path, direction)
    review = {"sides": {side: {"eligible": True} for side in ("BUY", "SELL")}}
    for index, seconds in enumerate((2, 4, 6, 8, 10)):
        tick = mark_kwargs(seconds, round(0.11 + direction * index * 0.001, 5))
        result = run_first_entry_mark_cycle_v2(
            **inputs,
            **tick,
            review_paper_card=None if prechecked else lambda event, price: review,
            paper_card_prechecked=prechecked,
        )
        assert result.status == "EVALUATED"
        cycle = result.cycle
        assert cycle.replay.intermediate.canonical_order_intent is None
        if cycle.input_blocker:
            break
    assert cycle.decision_outcome == "blocked"
    assert "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in cycle.fail_reasons
    assert "trading_gate_blocks_entry" in cycle.replay.evidence.reason_codes
    frame = cycle.outgoing_cursor.entry_assessment_frame["components"]
    lane = "bull" if direction == 1 else "bear"
    assert json.loads(frame[lane + "_assessment"]["canonical"])["status"] == "confirmed"
    assert json.loads(frame[lane + "_survival"]["canonical"])["status"] == "pass"
    assert json.loads(frame["entry"]["canonical"])["decision_outcome"] == "blocked"


def test_restriction_binds_this_input_and_preserves_original():
    inp = _replay_input()
    bound, reasons = restrict_slot_scenario_entry_v1(inp)
    assert bound.trading_gate is TradingGate.EXIT_ONLY
    assert inp.trading_gate is TradingGate.ENTRY_ALLOWED
    assert bound.input_digest != inp.input_digest
    assert restrict_slot_scenario_entry_v1(inp) == (bound, reasons)
    assert restrict_slot_scenario_entry_v1(bound) == (bound, ())
    alternate = replace(inp, trading_epoch=inp.trading_epoch + 1)
    assert restrict_slot_scenario_entry_v1(alternate)[0].input_digest != bound.input_digest
    assert bound.canonical_market_context is inp.canonical_market_context
    assert bound.policies == inp.policies
    assert bound.observation_acceptance_result is inp.observation_acceptance_result


@pytest.mark.parametrize("gate", [TradingGate.BLOCKED, TradingGate.EXIT_ONLY])
def test_preserve_stronger_restriction(gate):
    inp = _replay_input(trading_gate=gate)
    assert restrict_slot_scenario_entry_v1(inp) == (inp, ())


@pytest.mark.parametrize("side", [ExistingPositionSide.SHORT, ExistingPositionSide.LONG])
def test_preserve_mandatory_exit(side):
    inp = _replay_input(
        venue_flat=False,
        existing_position_side=side,
        position_state=PositionState.OPEN_FULL,
        safety_exit_signal=PolicySignalV0(True, "safety"),
    )
    bound, reasons = restrict_slot_scenario_entry_v1(inp)
    assert bound is inp and not reasons
    assert replay(bound).evidence.decision_outcome == "exit"


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize("short", [True, False])
def test_ranked_shadow_preserves_confirmation_without_simulated_purchase(
    tmp_path, monkeypatch, short, base
):
    from decimal import Decimal
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == base)
    row = dict(
        ranked._perp(scope.native_id, base=base, ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    config, assignment = ranked.ranked_config(tmp_path, monkeypatch, row, scope)
    cycles, state, _ = ranked.exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=ranked.OBSERVED_UNIX,
        price=Decimal("2"),
    )
    assert cycles
    assert not state.fill_ledger and state.venue_flat
    assert all(c["fill"] is None and not c.get("ranked_shadow_first_purchase") for c in cycles)
    rejected = [c for c in cycles if "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in c["reason_codes"]]
    assert rejected, [(c["decision_outcome"], c["reason_codes"]) for c in cycles]
    assert all(c["decision_outcome"] == "blocked" for c in rejected)
