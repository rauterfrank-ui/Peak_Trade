"""Use original offline gate, captures and cards. No historical admission override."""

from decimal import Decimal as D
import json

import pytest

from src.experiments.slot_entry_economics_v1 import compare_entry_range_v1
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.instrument_card_stream_v1 import (
    InstrumentCardStreamV1,
    paper_budget_source_v1,
    shadow_budget_source_v1,
)
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1
from tests.ops.test_instrument_card_stream_v1 import SOPH, HardenedBridgeSessionStateV2, bound
from tests.ops.test_slot_entry_economics_v1 import _card, _run
from tests.ops.test_up_paper_card_entry_v1 import ZkpPaperEntryV1, XperpPaperSlotV1
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market, UP_PAPER_SLOT


def check(review, mode, side):
    receipt = review["entry_economics"]
    body = receipt["body"]
    assert receipt["sha256"] == canonical_digest_v1(body)
    assert body["mode"] == mode and body["observed_side"] == side
    assert body["action"] == "KEEP_FLAT" and not body["productive_entry_admitted"]
    assert body["expected_net_quote"] is body["holding_seconds"] is None
    assert body["reasons"][-1] == "NO_FLAT_FORECAST", body["reasons"]
    assert body["comparison"]["windows"]
    assert body["comparison"]["inputs"]["mode"] == mode
    return body


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_each_window_reproduces_the_original_cost_and_risk(side):
    card = _card()
    lane = card.market.slot.lane_id
    now = card.market.observed_unix
    review = review_entry_cards_v1({lane: card}, now=now)[lane]
    report = compare_entry_range_v1(card, review, side=side, mode="PAPER")
    qty = D(report["quantity_contracts"])
    assert qty == D(review["sides"][side]["minimum_contracts"])
    assert len(report["windows"]) > 1
    for i, row in enumerate(report["windows"], 1):
        assert row["minutes"] == i
        original = _run(card, side, qty, i)
        for key in ("costs_quote", "total_cost_quote", "notional_quote", "stress_mark"):
            assert report[key] == original[key]
        assert row["count"] == original["window_count"]
        assert row["above_cost"] == original["windows_above_cost"]
        assert D(row["net_quote"]) == D(original["net_quote"])
        for k, metric in (("step", "volatility"), ("run", "sequence"), ("drawdown", "drawdown")):
            assert float(row[k]) == original["metric_inputs"][metric + "_survival_ratio"]
    with pytest.raises(ValueError, match="FUNDING_OR_EXPIRY|NO_COMPLETE_WINDOW"):
        _run(card, side, qty, i + 1)
    for key in ("budget_digest", "book_digest", "mark_digest", "instrument_id"):
        with pytest.raises(ValueError, match="REVIEW_MISMATCH"):
            compare_entry_range_v1(card, dict(review, **{key: "changed"}), side=side, mode="PAPER")


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize(
    "slot,locked",
    [
        (UP_PAPER_SLOT, True),
        (XperpPaperSlotV1("LANE_5", "SOL", "310919"), True),
        (UP_PAPER_SLOT, False),
    ],
)
def test_paper_review_is_consumed_before_replay_and_reread(tmp_path, slot, locked, direction):
    root = tmp_path.resolve() / "flat"
    session = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision="f" * 40,
        duration=60,
        initial_market=_market(slot=slot),
        slot=slot,
    )
    cards = InstrumentCardStreamV1(
        root=root,
        bound=session.bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper_budget_source_v1(lambda: session),
    )
    for step in range(6):
        market = _market(step, slot=slot, direction=direction)
        now = market.observed_unix + 0.01
        version = cards.update_v1(market, now=now)["version"]
        if locked:
            kwargs = dict(paper_card=(cards, version))
        else:
            card = cards.entry_card_v1()
            review = review_entry_cards_v1({slot.lane_id: card}, now=now)[slot.lane_id]
            kwargs = dict(
                prechecked_card=dict(review, card_version=version), prechecked_source=card
            )
        with cards.observe_v1():
            result = session.step_v1(market, clock=lambda: now, **kwargs)
        cards.complete_v1(result)
        if result.get("reason"):
            break
    body = check(result["entry_review"], "PAPER", "BUY" if direction > 0 else "SELL")
    assert body["card_version"] == version
    assert "SLOT_ENTRY_NO_FLAT_FORECAST" in result["reason"]
    assert result["decision_outcome"] == "blocked"
    path = root / "decisions" / f"{int(market.market_event_unix * 1000)}.json"
    assert json.loads(path.read_bytes())["entry_review"] == result["entry_review"]
    durable = json.loads((cards.root / "versions" / version / "decision.json").read_bytes())
    assert durable["body"]["master_v2"]["decision"]["entry_review"] == result["entry_review"]
    assert session.accounting.position is None and not (root / "opening-plan.json").exists()


@pytest.mark.parametrize("short", [True, False])
def test_ranked_shadow(tmp_path, monkeypatch, short):
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "UP")
    row = dict(
        ranked._perp(scope.native_id, base="UP", ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    cfg, assignment = ranked.ranked_config(tmp_path, monkeypatch, row, scope)
    cycles, state, _ = ranked.exercise_ranked_entry(
        tmp_path, cfg, assignment, row, short=short, start=ranked.OBSERVED_UNIX, price=D(2)
    )
    rejected = [c for c in cycles if "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in c["reason_codes"]]
    assert rejected and state.venue_flat and not state.fill_ledger
    for c in rejected:
        body = check(c["instrument_card_entry_review"], "RANKED_SHADOW", "SELL" if short else "BUY")
        assert "SLOT_ENTRY_MAINTENANCE_TIER_UNPROVEN" in c["reason_codes"]
        assert body["comparison"]["margin_proxy"] is None
        assert D(body["comparison"]["quantity_contracts"]) == D("0.2")


def test_regular_shadow(tmp_path):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
    )
    from tests.ops.test_soph_shadow_capital_risk_binding_v1 import _regular_card_tick

    state = HardenedBridgeSessionStateV2(
        instrument_id=SOPH.instrument_id, venue_instrument_id=SOPH.native_id
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    for i, price in enumerate(("0.03349", "0.03350")):
        m = _market(i, slot=SOPH, price=D(price), depth=10000)
        if i == 0:
            g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                evidence_store_root=tmp_path,
                bound_instrument=bound(m),
                mark_candles_payload=m.g17_payload,
                receive_or_capture_timestamp=m.g17_acquired_at,
            )
            state.typed_volatility_cmc_binding_host = (
                CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(producer=g17.producer)
            )
        outcome = _regular_card_tick(
            state, m, source(market=m, now=m.observed_unix), sequence=i + 1
        )
        assert outcome.ok and outcome.bridge_cycle
    check(outcome.bridge_cycle["instrument_card_entry_review"], "SHADOW", "BUY")
    assert state.venue_flat and not state.fill_ledger


def test_receipt_reaches_gate_once_and_never_weakens_it():
    from dataclasses import replace
    from src.ops.full_core_live_path_composition_root_v1.current_productive_numeric_entry_admission_v1 import (
        restrict_slot_scenario_entry_v1 as restrict,
    )
    from src.ops.slot_entry_review_v1 import slot_entry_review_v1
    from tests.trading.master_v2.test_integrated_offline_trading_logic_replay_v1 import (
        _replay_input,
    )
    from trading.market_state import distinct_market_observation_acceptor_v1 as c1
    from trading.master_v2.double_play_entry_exit_policy_v0 import TradingGate

    card = _card()
    m = card.market
    lane = m.slot.lane_id
    review = review_entry_cards_v1({lane: card}, now=m.observed_unix)[lane]
    symbol = card.bound.instrument_id
    state = c1.initial_observation_acceptance_state_v1()
    for delta in (1, 0):
        observation = c1.evaluate_distinct_market_observation_v1(
            state,
            c1.ObservationCandidateV1(
                "OKX", symbol, symbol, m.market_event_unix - delta, float(m.mark) - delta * 0.00001
            ),
        )
        state = c1.commit_observation_acceptance_v1(current_state=state, result=observation)
    sample = _replay_input()
    inp = replace(
        sample,
        instrument_id=symbol,
        observation_acceptance_result=observation,
        canonical_market_context=replace(
            sample.canonical_market_context, instrument_id=symbol, mark_price=float(m.mark)
        ),
    )
    baseline = restrict(inp)
    hashes = {baseline[0].input_digest}
    for fault, reason in [
        ({}, "NO_FLAT_FORECAST"),
        (dict(venue_native_id="foreign"), "ENTRY_COMPARISON_MARK_BINDING"),
        (dict(opening_order_side="SELL"), "ENTRY_COMPARISON_SIDE_MISMATCH"),
        (dict(mark_digest="old"), "ENTRY_COMPARISON_REVIEW_MISMATCH"),
    ]:
        row = dict(review, **fault)
        with slot_entry_review_v1() as bind:
            bind(card, row, "PAPER")
            decision, reasons = restrict(inp)
            assert decision.trading_gate is TradingGate.EXIT_ONLY
            assert "SLOT_ENTRY_" + reason in reasons
            assert decision.input_digest not in hashes
            hashes.add(decision.input_digest)
            assert row["entry_economics"]["body"]["action"] == "KEEP_FLAT"
            assert restrict(inp) == baseline
    with slot_entry_review_v1() as bind:
        bind(card, review, "PAPER")
        blocked = replace(inp, trading_gate=TradingGate.BLOCKED)
        assert restrict(blocked) == (blocked, ())
        assert "entry_economics" not in review
    assert restrict(inp) == baseline
