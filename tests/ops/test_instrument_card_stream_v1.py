"""Real owner flow, per-instrument isolation and consumer-side expiry, offline."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import json
import socket

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    IRYS_PAPER_SLOT,
    UP_PAPER_SLOT,
    ZKP_PAPER_SLOT,
    XperpPaperSlotV1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.instrument_card_stream_v1 import (
    InstrumentCardStreamV1,
    bind_shadow_slot_entry_budget_v1,
    read_instrument_card_v1,
    shadow_budget_source_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
    HardenedBridgeSessionStateV2,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market
from scripts.ops import run_zkp_lane1_paper_v1 as paper_cli
from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    run_two_hour_shadow,
    SOPH_I17,
)

D = Decimal
SOPH = XperpPaperSlotV1("LANE_2", "SOPH", "310912")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def fail(*a, **kw):
        raise AssertionError("OFFLINE_ONLY")

    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(socket.socket, "connect_ex", fail)


def bound(market):
    return BoundInstrumentV1(
        instrument_id=market.slot.instrument_id,
        venue_native_id=market.slot.native_id,
        ranking_snapshot_id="",
        ranking_integrity_digest="",
        universe_snapshot_id="",
        selection_id="explicit-offline-test",
        selection_integrity_digest="a" * 64,
        selection_state="EXPLICIT_SINGLE_INSTRUMENT_PAPER",
    )


def budget_source(amount):
    def capture(*, market, now):
        original = {"available_usdc": amount[0]}
        return dict(
            status="BOUND",
            owner="EXPLICIT_OFFLINE_BUDGET_FIXTURE",
            currency="USDC",
            lane_id=market.slot.lane_id,
            instrument_id=market.slot.instrument_id,
            observed_unix=now,
            available_amount=amount[0],
            available_for_new_entry=amount[0],
            original_snapshot=original,
            source_digest=canonical_digest_v1(original),
        )

    return capture


def stream(tmp_path, market, amount=None):
    return InstrumentCardStreamV1(
        root=tmp_path,
        bound=bound(market),
        lane_id=market.slot.lane_id,
        source_mode="SHADOW" if market.slot == SOPH else "PAPER",
        session_id="offline",
        budget_source=budget_source(["25"] if amount is None else amount),
    )


@pytest.mark.parametrize("slot", [ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT, SOPH])
def test_successive_original_sources_change_only_their_own_card(tmp_path, slot):
    market = _market(slot=slot)
    other = _market(slot=UP_PAPER_SLOT if slot != UP_PAPER_SLOT else ZKP_PAPER_SLOT)
    current, isolated = stream(tmp_path, market), stream(tmp_path, other)
    before = isolated.update_v1(other, now=other.observed_unix)
    versions, prices = [], []
    for step in range(3):
        fresh = _market(step, slot=slot)
        card = current.update_v1(fresh, now=fresh.observed_unix)
        versions.append(card["version"])
        prices.append(card["market"]["mark_price"])
        assert card["market"]["funding_rate"] == float(fresh.funding_rate)
        assert card["market"]["open_interest_contracts"] == float(fresh.oi_contracts)
        assert card["market"]["volume_contracts_24h"] == float(fresh.volume_contracts)
        assert len(card["sources"]) == 13
        receipts = json.loads(
            (current.root / "versions" / card["version"] / "source-receipts.json").read_bytes()
        )
        for label, receipt in receipts.items():
            assert receipt["payload"] == fresh.source_observations[label].payload
            assert (current.root / "sources" / receipt["body_sha256"]).is_file()
        assert card["assignment_status"] == "EXPLICIT_ISOLATED_TEST_BINDING"
    assert len(set(versions)) == len(set(prices)) == 3
    assert isolated.current == before
    assert (
        read_instrument_card_v1(
            tmp_path, bound=bound(market), lane_id=slot.lane_id, now=fresh.observed_unix
        )["version"]
        == versions[-1]
    )


def test_current_budget_change_clears_previous_evaluation_and_reader_expires(tmp_path):
    market = _market()
    amount = ["25"]
    card = stream(tmp_path, market, amount)
    before = card.update_v1(market, now=market.observed_unix)
    card.current["master_v2"] = {"decision": "PREVIOUS_ORIGINAL_DECISION"}
    amount[0] = "7"
    changed = card.current_v1(now=market.observed_unix)
    assert changed["version"] != before["version"]
    assert changed["master_v2"] is None
    assert D(changed["budget_assessment"]["BUY"]["available_budget_usdc"]) == 7
    expired = read_instrument_card_v1(
        tmp_path, bound=bound(market), lane_id=market.slot.lane_id, now=market.observed_unix + 6
    )
    assert (
        expired["status"] == "BLOCKED"
        and expired["market"] is None
        and expired["master_v2"] is None
    )
    assert expired["budget_assessment"] is None
    # Cold reader never declares a stored version current without fresh inputs.
    cold = stream(tmp_path, market)
    assert cold.current_v1(now=market.observed_unix)["status"] == "BLOCKED"


@pytest.mark.parametrize("fault", ["foreign", "derived", "bytes", "clock", "budget"])
def test_invalid_update_removes_previous_values_and_does_not_touch_other_slot(tmp_path, fault):
    market, other = _market(), _market(slot=UP_PAPER_SLOT)
    amount = ["25"]
    current, isolated = stream(tmp_path, market, amount), stream(tmp_path, other)
    current.update_v1(market, now=market.observed_unix)
    before = isolated.update_v1(other, now=other.observed_unix)
    update = market
    now = market.observed_unix
    if fault == "foreign":
        update = other
    if fault == "derived":
        update = replace(market, oi_contracts=market.oi_contracts + 1)
    if fault == "bytes":
        update = replace(market, original_bodies={"mark": b"{}"})
    if fault == "clock":
        now += 6
    if fault == "budget":
        amount[0] = "NaN"
    with pytest.raises((ValueError, ArithmeticError)):
        current.update_v1(update, now=now)
    assert current.current["status"] == "BLOCKED" and current.current["market"] is None
    assert isolated.current == before


def test_shadow_budget_reads_original_portfolio_and_does_not_offer_occupied_capital_twice(tmp_path):
    market = _market(slot=SOPH)
    state = HardenedBridgeSessionStateV2(
        instrument_id=market.slot.instrument_id, venue_instrument_id=market.slot.native_id
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    budget = source(market=market, now=market.observed_unix)
    assert D(budget["available_amount"]) == 25
    assert D(state.portfolio.snapshot()["params"]["initial_equity"]) == 25
    state.portfolio.apply_intended_action(
        instrument_id=state.instrument_id,
        side="BUY",
        quantity=D(1),
        mark_price=market.mark,
        intent_id="original-analytical-intent",
        fill_id="original-analytical-fill",
    )
    original = state.portfolio.snapshot()
    current = source(market=_market(1, slot=SOPH), now=market.observed_unix + 2)
    assert D(current["available_amount"]) <= 25 and current["available_for_new_entry"] == "0"
    assert current["reserved_amount"] is None
    assert state.portfolio.snapshot() == original


@pytest.mark.parametrize("direction,order_side", [("long", "BUY"), ("short", "SELL")])
def test_shadow_budget_owner_binds_once_to_the_selected_slot_without_a_booking(
    direction, order_side
):
    market = _market(slot=SOPH)
    selection = bound(market)
    state = HardenedBridgeSessionStateV2(
        session_id="soph-budget-test",
        instrument_id=market.slot.instrument_id,
        venue_instrument_id=market.slot.native_id,
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    budget = source(market=market, now=market.observed_unix)
    original = state.portfolio.snapshot()
    entry = dict(
        budget_owner=budget["owner"],
        binding_scope="ANALYTICAL_SLOT_ENTRY",
        session_id=state.session_id,
        lane_id=SOPH.lane_id,
        instrument_id=selection.instrument_id,
        venue_native_id=selection.venue_native_id,
        selection_id=selection.selection_id,
        selection_integrity_digest=selection.selection_integrity_digest,
        entry_action="FIRST_PURCHASE",
        direction=direction,
        first_purchase_side=order_side,
        budget_source_digest=budget["source_digest"],
        nominal_usdc="9.8",
    )
    for change in (
        {"lane_id": "LANE_5"},
        {"venue_native_id": "other"},
        {"selection_id": "older-selection"},
        {"first_purchase_side": "SELL" if order_side == "BUY" else "BUY"},
        {"entry_action": "CLOSE"},
        {"direction": "neutral"},
        {"nominal_usdc": "25.01"},
    ):
        with pytest.raises(ValueError, match="MISMATCH"):
            bind_shadow_slot_entry_budget_v1(
                state=state, bound=selection, budget=budget, entry=entry | change
            )
        assert state.soph_confirmed_entry_budget is None

    for _ in range(2):
        bind_shadow_slot_entry_budget_v1(state=state, bound=selection, budget=budget, entry=entry)
    with pytest.raises(ValueError, match="ALREADY_BOUND"):
        bind_shadow_slot_entry_budget_v1(
            state=state, bound=selection, budget=budget, entry=entry | {"nominal_usdc": "9.9"}
        )
    current = source(market=market, now=market.observed_unix)
    assert current["original_snapshot"]["confirmed_entry_budget"] == entry
    assert current["available_for_new_entry"] == "0"
    assert current["reserved_amount"] is None
    assert state.portfolio.snapshot() == original
    # Read old receipts as written. An opposite-side first purchase is never reused.
    legacy = dict(entry)
    del legacy["entry_action"]
    state.soph_confirmed_entry_budget = legacy
    assert (
        source(market=market, now=market.observed_unix)["original_snapshot"][
            "confirmed_entry_budget"
        ]
        == legacy
    )
    state.soph_confirmed_entry_budget = legacy | {
        "first_purchase_side": "SELL" if order_side == "BUY" else "BUY"
    }
    with pytest.raises(ValueError, match="MISMATCH"):
        source(market=market, now=market.observed_unix)


def test_reader_rejects_changed_bytes_and_foreign_binding(tmp_path):
    market = _market()
    card = stream(tmp_path, market)
    card.update_v1(market, now=market.observed_unix)
    with pytest.raises(ValueError, match="IDENTITY"):
        read_instrument_card_v1(
            tmp_path,
            bound=bound(_market(slot=UP_PAPER_SLOT)),
            lane_id=market.slot.lane_id,
            now=market.observed_unix,
        )
    latest = card.root / "latest.json"
    record = json.loads(latest.read_bytes())
    record["body"]["market"]["mark_price"] += 1
    latest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="DIGEST"):
        read_instrument_card_v1(
            tmp_path, bound=bound(market), lane_id=market.slot.lane_id, now=market.observed_unix
        )


def test_ranking_assignment_carries_original_generation_and_rejects_rebinding(tmp_path):
    market = _market()
    original = bound(market)
    ranked = replace(
        original,
        ranking_snapshot_id="ranking-fixture",
        ranking_integrity_digest="2" * 64,
        universe_snapshot_id="universe-fixture",
        selection_id="cap23-original-selection",
    )
    args = dict(
        root=tmp_path,
        bound=original,
        lane_id=market.slot.lane_id,
        source_mode="PAPER",
        session_id="offline",
        budget_source=budget_source(["25"]),
    )
    card = InstrumentCardStreamV1(**args, ranking_bound=ranked)
    row = card.update_v1(market, now=market.observed_unix)
    assert row["ranking_binding"] == ranked.to_dict()
    assert row["slot_identity"]["selection_id"] == ranked.selection_id
    assert row["slot_identity"]["instrument_epoch"]
    assert (
        read_instrument_card_v1(
            tmp_path,
            bound=original,
            lane_id=market.slot.lane_id,
            now=market.observed_unix,
            ranking_bound=ranked,
        )["version"]
        == row["version"]
    )
    with pytest.raises(ValueError, match="IDENTITY"):
        read_instrument_card_v1(
            tmp_path,
            bound=original,
            lane_id=market.slot.lane_id,
            now=market.observed_unix,
            ranking_bound=replace(ranked, ranking_snapshot_id="other"),
        )
    with pytest.raises(ValueError, match="RANKING_ASSIGNMENT_CHANGED"):
        InstrumentCardStreamV1(**args, ranking_bound=replace(ranked, ranking_snapshot_id="other"))
    with pytest.raises(ValueError, match="RANKING_ASSIGNMENT_MISMATCH"):
        InstrumentCardStreamV1(**args, ranking_bound=replace(ranked, instrument_id="wrong"))


@pytest.mark.parametrize("entry_limit", [None, D("10")])
@pytest.mark.parametrize("historical", [False, True], ids=["current", "historical"])
def test_shadow_runtime_projects_real_full_inputs_to_actual_core_with_own_budget(
    historical,
    entry_limit,
    run_two_hour_shadow,
    monkeypatch,
):
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        session_runtime_v1 as shadow_runtime,
    )
    from trading.master_v2 import capital_risk_sizing_offline_replay_binding_adapter_v0 as sizing

    first = _market(slot=SOPH)
    captures = []
    consumed_assignments = []
    consumed_capital = []
    original_cycle = shadow_runtime.run_hardened_wallclock_bridge_observation_cycle_v2
    original_sizing = sizing.bind_capital_risk_sizing_offline_replay_evidence_v0

    def observe_capital(evidence, *, capital_context=None):
        consumed_capital.append(capital_context)
        return original_sizing(evidence, capital_context=capital_context)

    monkeypatch.setattr(
        sizing, "bind_capital_risk_sizing_offline_replay_evidence_v0", observe_capital
    )

    def observe_consumer(**kwargs):
        state = kwargs["bridge_state"]
        market = kwargs["instrument_card_market"]
        consumed_assignments.append(
            (market.slot.lane_id, state.instrument_id, state.venue_instrument_id)
        )
        return original_cycle(**kwargs)

    monkeypatch.setattr(
        shadow_runtime, "run_hardened_wallclock_bridge_observation_cycle_v2", observe_consumer
    )

    def source(*, slot, capture_id, clock):
        assert slot == SOPH
        step = round((clock() - first.observed_unix) / 2)
        market = _market(step, slot=slot, funding_cut=(int(clock()) // 3600 + 1) * 3600)
        captures.append(market)
        return market

    from contextlib import nullcontext

    with historical_slot_scenario() if historical else nullcontext():
        root, result, _ = run_two_hour_shadow(
            flat=False,
            instrument=SOPH_I17,
            card_source=source,
            start_wall=first.observed_unix + 0.01,
            entry_limit=entry_limit,
        )
    assert result.terminal_verdict == "PASS", result.to_dict()
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    verified = verify_wallclock_evidence_bundle_v1(
        evidence_root=root, select_first_typed_shadow_decision=True
    )
    assert verified.typed_ddo_requirement_met, verified.to_dict()
    assert verified.selected_shadow_decision["lane_id"] == "LANE_2"
    cycles = [
        json.loads(line) for line in (root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    marks = [
        json.loads(line) for line in (root / "market_data_sequence.jsonl").read_text().splitlines()
    ]
    if not historical and entry_limit is not None:
        # Without a purchase, the later rising quotes still see the flat-entry
        # cost cap. Account for every deferred mark before matching core cycles.
        reviews = sorted(
            (
                json.loads(p.read_bytes())["body"]
                for p in root.parent.glob(
                    "instrument-card-stream/*/instrument-cards/LANE_2/versions/*/entry-review-*.json"
                )
            ),
            key=lambda row: row["mark_event_unix"],
        )
        assert reviews
        for row, mark in zip(reviews, marks[len(cycles) :], strict=True):
            assert row["master_v2"] is None
            assert row["entry_review"]["reasons"] == ["CARD_MINIMUM_LOT_COST_NOT_ADMITTED"]
            assert row["mark_event_unix"] == mark["event_ts_unix"]
            assert row["market"]["mark_price"] == mark["mark_px"]
        marks = marks[: len(cycles)]
    for cycle, mark in zip(cycles, marks, strict=True):
        assert cycle["price_basis"]["price_field"] == mark["mark_price_field"] == "markPx"
        assert cycle["price_basis"]["mid_price"] == mark["mark_px"]
        assert cycle["price_basis"]["best_bid"] == mark["price_basis_quote"]["bid_px"]
        assert cycle["price_basis"]["best_ask"] == mark["price_basis_quote"]["ask_px"]
        assert cycle["price_basis"]["bid_ask_policy"] == "EXPLICIT_BID_ASK_FROM_PUBLIC_BOOK"
    cards = (
        root.parent
        / "instrument-card-stream"
        / root.parent.name
        / "instrument-cards"
        / SOPH.lane_id
    )
    # The runtime places projections beside, not into, the sealed source archive.
    if not cards.exists():
        (cards,) = root.parent.glob("instrument-card-stream/*/instrument-cards/LANE_2")
    versions = [
        json.loads(p.read_bytes())["body"] for p in (cards / "versions").glob("*/decision.json")
    ]
    evaluated = [row for row in versions if row["master_v2"] is not None]
    assert len(evaluated) > 1
    assert len(captures) > 1
    assert len(consumed_assignments) > 1
    assert len(consumed_capital) == len(cycles)
    assert all(context is not None for context in consumed_capital)
    for context, cycle in zip(consumed_capital, cycles, strict=True):
        assert context.reference_price == D(str(cycle["price_basis"]["mid_price"]))
        assert context.instrument.lot_size == context.instrument.minimum_quantity == 1
        assert context.instrument.contract_multiplier == 10
        assert context.total_capital_limit == 25
        assert context.capital_risk_mode == "OFFLINE_ALGEBRA"
        assert "CAPITAL_RISK_CONTEXT_UNRESOLVED" not in cycle["reason_codes"]
        assert cycle["soph_shadow_capital_binding"]["authority"] == "NONE"
    assert set(consumed_assignments) == {(SOPH.lane_id, SOPH.instrument_id, SOPH.native_id)}
    for row in evaluated:
        assert (
            row["lane_id"],
            row["instrument_id"],
            row["venue_native_id"],
        ) in consumed_assignments
        assert row["binding"]["instrument_id"] == SOPH.instrument_id
        assert row["binding"]["venue_native_id"] == SOPH.native_id
        assert row["budget"]["lane_id"] == SOPH.lane_id
        assert row["budget"]["instrument_id"] == SOPH.instrument_id
        assert row["ranking_binding"] is None
        assert row["assignment_status"] == "EXPLICIT_ISOLATED_TEST_BINDING"
        inp = row["master_v2"]["prepared_input"]
        assert inp["instrument_id"] == SOPH.instrument_id
        boundary = inp["current_instrument_capital_risk_sizing_boundary_state_file"]
        marked = row["budget"]["original_snapshot"]["marked_portfolio"]["economic_metrics"]
        assert D(boundary["account_equity"]) == D(marked["equity"])
        assert D(boundary["total_capital_limit"]) == 25
        assert D(boundary["scope_capital_limit"]) <= 25
        assert D(boundary["lot_size"]) == 1
        assert D(boundary["instrument_quantity_constraints"]["contract_multiplier"]) == 10
        assert boundary["raw_payload"]["budget_source_digest"] == row["budget"]["source_digest"]
        assert (
            inp["productive_offline_simulated_portfolio_position_observation_v1"]["instrument_id"]
            == SOPH.instrument_id
        )
        ctx = inp["canonical_market_context"]
        assert ctx["market_type"] == "futures" and ctx["bar_interval"] == "1m"
        assert ctx["mark_price"] == row["market"]["mark_price"]
        assert ctx["index_price"] == row["market"]["index_price"]
        assert ctx["volume"] == row["market"]["volume_contracts_24h"]
        assert ctx["open_interest"] == row["market"]["open_interest_contracts"]
        assert ctx["funding_rate"] == row["market"]["funding_rate"]
        assert D(row["budget"]["available_amount"]) <= 25
        assert ctx["canonical_volatility_estimate"] is not None
        assert row["master_v2"]["decision"] is not None
    prepared = {
        row["master_v2"]["decision"]["cycle_id"]: row["master_v2"]["prepared_input"]
        for row in evaluated
    }
    # The first confirmed budget comes from a natural C3 decision in this ascending fixture.
    if not historical:
        assert all(c["fill"] is None and not c["soph_confirmed_entry_budget"] for c in cycles)
        assert any(
            c["decision_outcome"] == "blocked"
            and "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in c["reason_codes"]
            for c in cycles
        )
        return
    entry_idx = next(i for i, c in enumerate(cycles) if c["soph_confirmed_entry_budget"])
    entry = cycles[entry_idx]
    assert entry["decision_outcome"] == "enter_long" and not entry["forced_wiring"]
    assert all(
        prepared[c["cycle_id"]]["runtime_scope_state"] is None for c in cycles[: entry_idx + 1]
    )
    receipt = entry["soph_shadow_capital_binding"]["flat_entry_cost_bound"]
    bound = prepared[entry["cycle_id"]][
        "current_instrument_capital_risk_sizing_boundary_state_file"
    ]
    assert bound["raw_payload"]["flat_entry_cost_bound"] == receipt
    assert (
        D(bound["account_equity"])
        == D(bound["total_capital_limit"])
        == D(receipt["available_usdc"])
        == 25
    )
    assert D(bound["scope_capital_limit"]) == D(receipt["maximum_mark_notional_usd"])
    assert bound["state_file_digest_ref"] == canonical_digest_v1(bound["raw_payload"])
    assert receipt["side"] == "BUY" and receipt["configured_entry_cost_limit_usdc"] == (
        None if entry_limit is None else str(entry_limit)
    )
    allocation = entry["soph_confirmed_entry_budget"]
    assert allocation["cycle_id"] == entry["cycle_id"] and allocation["direction"] == "long"
    assert allocation["first_purchase_side"] == "BUY"
    assert allocation["entry_action"] == "FIRST_PURCHASE"
    assert allocation["binding_scope"] == "ANALYTICAL_SLOT_ENTRY"
    assert allocation["budget_owner"] == "I17_ORIGINAL_ANALYTICAL_PORTFOLIO_AND_SLOT_TEST_POLICY"
    assert allocation["instrument_id"] == SOPH.instrument_id
    assert D(allocation["quantity_contracts"]) > 0
    nominal = (
        D(allocation["quantity_contracts"])
        * D(bound["instrument_quantity_constraints"]["contract_multiplier"])
        * D(str(entry["price_basis"]["mid_price"]))
    )
    assert D(allocation["nominal_usd"]) == nominal
    assert D(allocation["nominal_usdc"]) == nominal / D(allocation["usd_per_usdc"])
    limit = D(receipt["effective_entry_cost_limit_usd"])
    assert limit == (D(25) if entry_limit is None else entry_limit) * D(allocation["usd_per_usdc"])
    assert nominal + D(allocation["cost_allowance_usd"]) <= limit
    assert all(c["fill"] is None and c["instrument_card_execution_check"] is None for c in cycles)
    assert all(c["portfolio_snapshot"]["state"]["positions"] == {} for c in cycles)
    assert entry["intended_action"]["intended_side"] == "HOLD"
    assert entry["intended_action"]["intended_quantity"] == "0"
    assert entry["soph_simulated_first_purchase"]["reason_codes"] == [
        "SOPH_FIRST_PURCHASE_RANKING_UNIVERSE_BINDING_REQUIRED"
    ]
    assert entry_idx < len(cycles) - 1
    for c in cycles[entry_idx + 1 :]:
        inp = prepared[c["cycle_id"]]
        assert c["soph_confirmed_entry_budget"] == allocation
        assert inp["runtime_scope_state"] is None
        assert c["instrument_card_entry_review"] is None
    for row in evaluated:
        decision = row["master_v2"]["decision"]
        if decision["cycle_index"] > entry["cycle_index"]:
            assert row["budget"]["original_snapshot"]["confirmed_entry_budget"] == allocation
            assert D(row["budget"]["available_for_new_entry"]) == 0
            assert D(row["budget"]["available_amount"]) == 25
            assert row["budget"]["reserved_amount"] is None
    assert json.loads((root / "full_economic_reconstruction_verifier.json").read_bytes())["ok"]
    assert json.loads((cards / "latest.json").read_bytes())["body"]["status"] == "BLOCKED"


def _published_soph_lane(root, instrument, now, repository_sha, monkeypatch, *, assigned_slot=True):
    from tests.ops import test_current_mf_n5_boundary_occupied_lane_cap24_n1_bind_join_v1 as n5
    from src.ops.soph_slot_assignment_v1 import SophSlotSourcesV1

    root.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(n5, "OBSERVED_UNIX", now)
        patch.setattr(n5, "SOURCE_EVENT", str(int((now - 1) * 1000)))
        patch.setattr(n5, "REPO_SHA", repository_sha)
        portfolio = n5._empty_portfolio(now)
        patch.setattr(n5, "_empty_portfolio", lambda: portfolio)
        from functools import partial

        features = partial(
            n5.synthesize_ready_feature_production_snapshot_v1,
            volatility_by_id={SOPH.instrument_id: 0.15},
            amplitude_by_id={SOPH.instrument_id: 0.30},
        )
        patch.setattr(n5, "synthesize_ready_feature_production_snapshot_v1", features)
        chain = n5._persist_universe_and_ranking(root, [*n5._five_rows()[:4], instrument])
        ids = [n5._cid(chain["ranking"], row["instId"]) for row in n5._five_rows()[:4]]
        ids.insert(1 if assigned_slot else 4, SOPH.instrument_id)
        selections = n5._produce_selections(chain, ids, root)
        from src.ops.current_mf_n5_full_autonomy_productive_runtime_orchestrator_v1.orchestrator_v1 import (
            ProductiveFullAutonomyCap24BindContextV1,
        )

        cap24 = ProductiveFullAutonomyCap24BindContextV1(
            ranking_state_root=chain["ranking_root"],
            universe_state_root=chain["universe_root"],
            reconciliation_state_root=chain["recon_root"],
            observed_portfolio=portfolio,
            mark_price_by_native_id=chain["mark_price_by_native_id"],
            session_id="cap24-bind",
            now_unix=now,
        )
        bindings = n5._bind(selections, root, chain)
    return SophSlotSourcesV1(root, chain["ranking_root"], chain["universe_root"]), bindings, cap24


def _repeat_soph_gate(source, selection, cap24):
    from src.ops.current_mf_n5_boundary_occupied_lane_cap24_n1_bind_join_v1 import (
        bind_occupied_lane_cap24_n1_instruments_v1,
    )

    return bind_occupied_lane_cap24_n1_instruments_v1(
        selections={SOPH.lane_id: selection},
        topology_state_root_base=source.topology_root,
        ranking_state_root=cap24.ranking_state_root,
        universe_state_root=cap24.universe_state_root,
        reconciliation_state_root=cap24.reconciliation_state_root,
        observed_portfolio=cap24.observed_portfolio,
        mark_price_by_native_id=cap24.mark_price_by_native_id,
        repository_sha=selection.repository_sha,
        session_id=cap24.session_id,
        now_unix=cap24.now_unix,
    )


def test_soph_slot_cap24_requires_the_original_completed_gate(tmp_path, monkeypatch):
    from tests.ops import test_current_mf_n5_boundary_occupied_lane_cap24_n1_bind_join_v1 as n5
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        SHA,
    )

    market = _market(slot=SOPH)
    now = market.observed_unix
    source, bindings, cap24 = _published_soph_lane(
        tmp_path / "n5", _soph_instrument(market), now, SHA, monkeypatch
    )
    original = source.inspect(SHA)
    ranked = bindings[SOPH.lane_id]
    selection = original.selection
    (path,) = source.topology_root.glob("*/soph_slot_cap24_v1/*.json")
    record = json.loads(path.read_bytes())
    assert path.parent.parent.name == SOPH.lane_id
    assert record["body"]["gate"]["reconciliation_result"]["alpha_enabled"] is True
    assert record["body"]["gate"]["evidence"]["bound"] == original.entry_binding().to_dict()
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1 import (
        retention_v1,
    )

    with retention_v1.exclusive_v1(path.with_suffix(".lock")):
        assert _repeat_soph_gate(source, selection, cap24) == {}
    with monkeypatch.context() as patch:

        def fail_completed(file, value):
            raise OSError("fixture receipt store unavailable")

        patch.setattr(retention_v1, "immutable_json_v1", fail_completed)
        assert _repeat_soph_gate(source, selection, cap24) == {SOPH.lane_id: ranked}
        assert source.inspect(SHA).cap24.status == "PENDING"
    assert _repeat_soph_gate(source, selection, cap24) == {SOPH.lane_id: ranked}
    # A repeat may carry new reconciliation evidence; use its actual retained result.
    original = source.inspect(SHA)
    record = json.loads(path.read_bytes())
    retained = path.parent / "receipts" / (original.cap24.digest + ".json")
    active_bytes = path.read_bytes()
    read_bytes = Path.read_bytes

    def replace_during_read(file):
        data = read_bytes(file)
        if file == retained:
            pending = dict(record["body"], status="PENDING", gate=None)
            path.write_text(json.dumps(dict(body=pending, sha256=canonical_digest_v1(pending))))
        return data

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", replace_during_read)
        with pytest.raises(ValueError, match="CHANGED_DURING_READ"):
            source.inspect(SHA)
    path.write_bytes(active_bytes)
    retained_bytes = retained.read_bytes()
    retained.unlink()
    with pytest.raises(ValueError, match="ORIGINAL_RECEIPT_REQUIRED"):
        source.inspect(SHA)
    retained.write_bytes(retained_bytes)
    path.unlink()
    missing = source.inspect(SHA)
    assert missing.cap24.status == "MISSING" and missing.entry_binding() is None
    assert "cap24_receipt_digest" not in missing.card_reference()
    isolated = bound(market)
    card = InstrumentCardStreamV1(
        root=tmp_path,
        bound=isolated,
        lane_id=SOPH.lane_id,
        session_id="passive",
        source_mode="SHADOW",
        slot_assignment=missing,
    )
    card.update_v1(market, now=now)
    passive = read_instrument_card_v1(
        tmp_path, bound=isolated, lane_id=SOPH.lane_id, now=now, slot_assignment=missing
    )
    assert (
        passive["ranking_binding"] is None
        and passive["original_slot_assignment"] == missing.card_reference()
    )
    with pytest.raises(ValueError, match="ORIGINAL_BINDING_REQUIRED"):
        missing.entry_binding(ranked)
    with pytest.raises(ValueError, match="CAP24_MISSING"):
        missing.require_entry_receipt(ranked, original.cap24.digest, now)

    for key, value in (
        ("selection_integrity_digest", "f" * 64),
        ("lane_id", "LANE_1"),
        ("repository_sha", "other"),
    ):
        foreign = dict(record["body"], **{key: value})
        path.write_text(json.dumps(dict(body=foreign, sha256=canonical_digest_v1(foreign))))
        with pytest.raises(ValueError, match="REFERENCE_MISMATCH"):
            source.inspect(SHA)
    earlier = dict(record["body"], publication_digest="f" * 64)
    path.write_text(json.dumps(dict(body=earlier, sha256=canonical_digest_v1(earlier))))
    with pytest.raises(ValueError, match="CAP24_SUPERSEDED"):
        source.inspect(SHA).require_entry_receipt(ranked, original.cap24.digest, now)
    record["body"]["gate"]["reconciliation_result"]["alpha_enabled"] = False
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="REFERENCE_MISMATCH"):
        source.inspect(SHA)
    record["sha256"] = canonical_digest_v1(record["body"])
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="ENTRY_EVIDENCE_MISMATCH"):
        source.inspect(SHA)

    assert _repeat_soph_gate(source, selection, replace(cap24, session_id="reissued")) == {
        SOPH.lane_id: ranked
    }
    historical = path.parent / "receipts" / (original.cap24.digest + ".json")
    assert canonical_digest_v1(json.loads(historical.read_bytes())) == original.cap24.digest
    renewed = source.inspect(SHA)
    assert renewed.entry_binding() == ranked
    with pytest.raises(ValueError, match="ENTRY_RECEIPT_CHANGED"):
        renewed.require_entry_receipt(ranked, original.cap24.digest, now)

    def interrupt_gate(**kwargs):
        assert source.inspect(SHA).cap24.status == "PENDING"
        raise RuntimeError("fixture interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(n5.JOIN_GATE_PATH, interrupt_gate)
        with pytest.raises(RuntimeError, match="fixture interrupted"):
            _repeat_soph_gate(source, selection, cap24)
    with pytest.raises(ValueError, match="CAP24_PENDING"):
        source.inspect(SHA).require_entry_receipt(ranked, renewed.cap24.digest, now)
    assert not _repeat_soph_gate(source, selection, replace(cap24, mark_price_by_native_id={}))
    blocked = source.inspect(SHA)
    assert blocked.cap24.status == "ENTRY_BLOCKED" and blocked.entry_binding() is None
    assert "MARK_PRICE_MISSING" in json.loads(path.read_bytes())["body"]["gate"]["blockers"]
    with pytest.raises(ValueError, match="ORIGINAL_BINDING_REQUIRED"):
        blocked.entry_binding(ranked)


def _soph_instrument(market):
    return dict(
        market.source_observations["instrument"].payload["data"][0],
        baseCcy="SOPH",
        quoteCcy="USD",
        expTime="1946966400000",
        uly="SOPH-USD",
    )


def test_soph_card_reads_only_its_committed_slot_sources(tmp_path, monkeypatch):
    from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
        PENDING_SELECTION_PUBLICATION,
        checkpoint_root_for,
    )
    from src.ops.soph_shadow_first_purchase_v1 import _selection_window
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        SHA,
    )

    market = _market(slot=SOPH)
    native = _soph_instrument(market)
    now = market.observed_unix
    source, bindings, _ = _published_soph_lane(tmp_path / "assigned", native, now, SHA, monkeypatch)
    assignment = source.inspect(SHA)
    card = InstrumentCardStreamV1(
        root=tmp_path,
        bound=bound(market),
        lane_id=SOPH.lane_id,
        source_mode="SHADOW",
        session_id="offline",
        slot_assignment=assignment,
    )
    row = card.update_v1(market, now=now)
    reference = row["original_slot_assignment"]
    assert reference["selected_rank"] == assignment.selection.selected_rank != 2
    assert reference["universe_snapshot_id"] == bindings[SOPH.lane_id].universe_snapshot_id
    assert reference["ranking_integrity_digest"] == bindings[SOPH.lane_id].ranking_integrity_digest
    assert (
        reference["selection_integrity_digest"] == bindings[SOPH.lane_id].selection_integrity_digest
    )
    assert row["ranking_binding"] == bindings[SOPH.lane_id].to_dict()
    read_args = dict(bound=bound(market), lane_id=SOPH.lane_id, now=now, slot_assignment=assignment)
    assert read_instrument_card_v1(tmp_path, **read_args)["original_slot_assignment"] == reference
    latest = card.root / "latest.json"
    altered = dict(row, original_slot_assignment=dict(reference, selected_rank=2))
    latest.write_text(json.dumps(dict(body=altered, sha256=canonical_digest_v1(altered))))
    with pytest.raises(ValueError, match="IDENTITY"):
        read_instrument_card_v1(tmp_path, **read_args)
    assert row["productive_entry_admitted"] is False
    digest = assignment.cap24.digest
    assert digest == reference["cap24_receipt_digest"]
    with pytest.raises(ValueError, match="CAP24_ENTRY_RECEIPT_CHANGED"):
        _selection_window(source, SHA, card.entry_card_v1().bound, market, now)
    with pytest.raises(ValueError, match="NOT_YET_AVAILABLE"):
        _selection_window(source, SHA, bindings[SOPH.lane_id], market, now - 1, digest)
    with pytest.raises(ValueError, match="STALE"):
        _selection_window(source, SHA, bindings[SOPH.lane_id], market, now + 86400, digest)
    wrong, _, _ = _published_soph_lane(
        tmp_path / "other", native, now - 10, SHA, monkeypatch, assigned_slot=False
    )
    with pytest.raises(ValueError, match="ORIGINAL_LANE_MISMATCH"):
        wrong.inspect(SHA)
    with pytest.raises(ValueError, match="ORIGINAL_REFERENCE_MISMATCH"):
        replace(source, ranking_root=wrong.ranking_root).inspect(SHA)
    with pytest.raises(ValueError, match="ORIGINAL_REFERENCE_MISMATCH"):
        replace(source, universe_root=wrong.universe_root).inspect(SHA)
    with pytest.raises(ValueError):
        assignment.require_matching_binding(bindings["LANE_1"])
    checkpoint = checkpoint_root_for(source.topology_root)
    (checkpoint / PENDING_SELECTION_PUBLICATION).write_text("{}")
    with pytest.raises(ValueError, match="LANE_SELECTION_PUBLICATION_INCOMPLETE"):
        _selection_window(source, SHA, bindings[SOPH.lane_id], market, now)


@pytest.mark.parametrize(
    ("direction", "mismatch", "lane_sources"),
    [
        (1, None, False),
        (-1, None, False),
        (1, "ranking_integrity_digest", False),
        (-1, "universe_snapshot_id", False),
        (1, "expired", False),
        pytest.param(1, None, True, id="n5-long"),
        pytest.param(-1, None, True, id="n5-short"),
        pytest.param(1, "revoked", True, id="n5-revoked-before-booking"),
    ],
)
@historical_slot_scenario()
def test_soph_ranked_shadow_books_only_the_bound_first_purchase(
    tmp_path, monkeypatch, run_two_hour_shadow, direction, mismatch, lane_sources
):
    from tests.ops import (
        test_full_core_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1 as sources,
    )
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        SHA,
    )

    market = _market(slot=SOPH)
    instrument = _soph_instrument(market)
    if lane_sources:
        root, bindings, cap24 = _published_soph_lane(
            tmp_path / "n5", instrument, market.observed_unix, SHA, monkeypatch
        )
        ranked = bindings[SOPH.lane_id]
        if mismatch == "revoked":
            from src.ops.full_core_live_path_composition_root_v1 import (
                current_productive_venue_plan_v1 as venue,
            )

            original_plan = venue.try_bind_current_productive_venue_plan_v1
            original_selection = root.inspect(SHA).selection

            def revoke_after_planning(*args, **kwargs):
                result = original_plan(*args, **kwargs)
                if (
                    kwargs.get("execution_mode") == "INTERNAL_SIMULATED_EXECUTION"
                    and kwargs.get("bound_instrument") == ranked
                ):
                    assert (
                        _repeat_soph_gate(
                            root, original_selection, replace(cap24, mark_price_by_native_id={})
                        )
                        == {}
                    )
                return result

            monkeypatch.setattr(
                venue, "try_bind_current_productive_venue_plan_v1", revoke_after_planning
            )
    else:
        with monkeypatch.context() as patch:
            published = market.observed_unix - (86400 if mismatch == "expired" else 0)
            patch.setattr(sources.time, "time", lambda: published)
            chain = sources._build_fresh_chain(
                tmp_path / "build", repository_sha=SHA, instrument_rows=[instrument]
            )
        root = sources._materialize_productivity_root(tmp_path, chain)
        handoff = (
            sources.acquire_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1(
                productivity_root=root,
                repository_sha=SHA,
                binding_epoch=chain["binding_epoch"],
                observed_portfolio=sources._empty_portfolio(),
                observation_now_unix=published - 30,
            )
        )
        ranked = handoff.bound_instrument

    def capture(*, slot, capture_id, clock):
        step = round((clock() - market.observed_unix) / 2)
        mark = (D("0.0335") * (1 + direction * D(step) / (1000 + step))).quantize(D("0.00001"))
        return _market(
            step,
            slot=slot,
            price=mark,
            direction=direction,
            funding_cut=(int(clock()) // 3600 + 1) * 3600,
        )

    if mismatch in ("ranking_integrity_digest", "universe_snapshot_id"):
        ranked = replace(ranked, **{mismatch: "f" * 64})
    evidence, result, _ = run_two_hour_shadow(
        flat=False,
        instrument=SOPH_I17,
        card_source=capture,
        start_wall=market.observed_unix + 0.01,
        entry_limit=D("10"),
        ranking_bound=None if lane_sources else ranked,
        selection_root=root,
    )
    assert result.terminal_verdict == "PASS", result.to_dict()
    cycles = [
        json.loads(line)
        for line in (evidence / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    attempts = [c for c in cycles if c["soph_simulated_first_purchase"]]
    assert len(attempts) == 1
    cycle = attempts[0]
    purchase = cycle["soph_simulated_first_purchase"]
    if lane_sources:
        (latest,) = evidence.parent.glob(
            "instrument-card-stream/*/instrument-cards/LANE_2/latest.json"
        )
        card = json.loads(latest.read_bytes())["body"]
        if mismatch == "revoked":
            assert root.inspect(SHA).cap24.status == "ENTRY_BLOCKED"
            assert purchase["status"] == "BLOCKED" and purchase["reason_codes"] == [
                "SOPH_SLOT_CAP24_ENTRY_BLOCKED"
            ]
            assert (
                purchase["cap24_receipt_digest"]
                == card["original_slot_assignment"]["cap24_receipt_digest"]
            )
            assert not any(c["fill"] for c in cycles)
            return
        assert card["original_slot_assignment"] == root.inspect(SHA).card_reference()
        assert card["ranking_binding"] == purchase["binding"] == ranked.to_dict()
        assert (
            purchase["cap24_receipt_digest"]
            == card["original_slot_assignment"]["cap24_receipt_digest"]
        )
        assert (
            purchase["cap24_receipt_digest"]
            == cycle["soph_confirmed_entry_budget"]["cap24_receipt_digest"]
        )
    elif mismatch:
        assert purchase["status"] == "BLOCKED" and purchase["reason_codes"]
        if mismatch == "expired":
            assert purchase["reason_codes"] == ["SELECTION_STALE_FOR_BINDING_EPOCH"]
        assert not any(c["fill"] for c in cycles)
        return
    assert purchase["status"] == "FILLED", (purchase, cycle["cycle_index"])
    entry, fill = cycle["soph_confirmed_entry_budget"], cycle["fill"]
    assert purchase["decision_id"] == entry["decision_id"]
    assert fill["side"] == entry["first_purchase_side"] == ("BUY" if direction == 1 else "SELL")
    assert purchase["envelope"]["envelope_digest"] == fill["opening_envelope_digest"]
    assert purchase["fill_id"] == fill["fill_id"]
    assert D(fill["quantity_contracts"]) == D(entry["quantity_contracts"])
    assert D(
        cycle["portfolio_snapshot"]["state"]["positions"][SOPH.instrument_id]["quantity"]
    ) == direction * D(fill["quantity"])
    assert cycle["instrument_card_geometry"]["position_anchor_before"] is None
    assert cycle["instrument_card_geometry"]["position_anchor_after"] == float(fill["fill_price"])
    assert cycle["cycle_index"] == 3 and cycles[-1]["cycle_index"] == 120
    occupied = [c for c in cycles if c["cycle_index"] > cycle["cycle_index"]]
    assert [c["cycle_index"] for c in occupied] == list(range(4, 121))
    assert (
        cycles[63]["price_basis"]["receive_ts_unix"] - occupied[0]["price_basis"]["receive_ts_unix"]
        == 3600
    )
    anchor = float(fill["fill_price"])
    for c in occupied:
        timer = c["cap65_exit_producers"]["time_exit"]
        assert not timer["triggered"] and timer["reason_code"] == "ROTATION_CLOSE_SOURCES_MISSING"
        assert c["decision_outcome"] == "hold" and c["fill"] is None
        assert c["soph_confirmed_entry_budget"] == entry
        position = c["soph_shadow_capital_binding"]["crs_position_contracts"]
        assert D(position["signed_quantity"]) == direction * D(entry["quantity_contracts"])
        assert D(c["portfolio_snapshot"]["state"]["positions"][SOPH.instrument_id]["quantity"]) == (
            direction * D(fill["quantity"])
        )
        geometry = c["instrument_card_geometry"]
        assert geometry["core_distance_verified"] and geometry["position_anchor_before"] == anchor
        anchor = geometry["position_anchor_after"]
        assert anchor == geometry["mark"] == c["price_basis"]["mid_price"]
    from src.ops.soph_shadow_first_purchase_v1 import verify_soph_shadow_purchase_receipt_v1

    assert not verify_soph_shadow_purchase_receipt_v1(
        dict(cycle, fill=dict(fill, quantity_contracts="0"))
    )
    assert json.loads((evidence / "full_economic_reconstruction_verifier.json").read_bytes())["ok"]


@pytest.mark.parametrize("slot", [ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT])
@pytest.mark.parametrize(
    "carry_ranking", [False, True], ids=["consumer-binding", "existing-ranking"]
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_interrupted_paper_driver_resumes_cards_with_original_opening_and_cursor(
    tmp_path, monkeypatch, slot, carry_ranking
):
    root = tmp_path.resolve() / "original-session"
    initial = _market(slot=slot, depth=1000)
    latest = initial
    elapsed, index = 0, 0
    interrupted = False
    assignment = (
        replace(
            bound(initial),
            selection_id="original-cap23-fixture",
            ranking_snapshot_id="original-ranking-fixture",
            ranking_integrity_digest="2" * 64,
            universe_snapshot_id="original-universe-fixture",
        )
        if carry_ranking
        else None
    )
    consumer_calls = []

    def observe_consumer(original, stage):
        def step(consumer, market, **kwargs):
            row = json.loads(
                (root / "instrument-cards" / slot.lane_id / "latest.json").read_bytes()
            )["body"]
            assert row["binding"] == consumer.bound.to_dict()
            assert (row["lane_id"], row["instrument_id"], row["venue_native_id"]) == (
                consumer.slot.lane_id,
                consumer.bound.instrument_id,
                consumer.bound.venue_native_id,
            )
            assert row["ranking_binding"] == (None if assignment is None else assignment.to_dict())
            consumer_calls.append((stage, consumer.bound.to_dict()))
            return original(consumer, market, **kwargs)

        return step

    for owner, stage in (
        (paper_cli.ZkpPaperEntryV1, "opening"),
        (paper_cli.ZkpPaperContinuationV1, "occupied"),
    ):
        monkeypatch.setattr(owner, "step_v1", observe_consumer(owner.step_v1, stage))

    def capture(policy, *, label, output):
        nonlocal latest, index, elapsed
        index += 1
        latest = _market(index, slot=slot, depth=1000)
        # A recorded tick advances the fixture's wall clock by two seconds.
        # Include that elapsed time on resume, even during faster occupied polls.
        elapsed = max(elapsed, latest.observed_unix - initial.observed_unix)
        return latest

    def pause(seconds):
        nonlocal elapsed, interrupted
        elapsed += seconds
        if (root / "opening-fill.json").exists() and not interrupted:
            interrupted = True
            raise OSError("SIMULATED_PROCESS_INTERRUPTION")

    monkeypatch.setattr(paper_cli, "monotonic", lambda: elapsed)
    monkeypatch.setattr(paper_cli, "time", lambda: latest.observed_unix + 0.01)
    monkeypatch.setattr(paper_cli, "sleep", pause)
    with pytest.raises(OSError, match="SIMULATED_PROCESS_INTERRUPTION"):
        paper_cli._run(
            root,
            initial,
            policy=initial.policy,
            duration=60,
            started_at=initial.observed_unix,
            deadline=60,
            revision="f" * 40,
            capture=capture,
            card_assignment=assignment,
        )
    original = (root / "opening-fill.json").read_bytes()
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )
    assert cursor.exists() and not (root / "closeout.json").exists()
    cards = root / "instrument-cards" / slot.lane_id
    versions = set((cards / "versions").iterdir())
    if assignment is not None:
        preserved = {p: p.read_bytes() for p in (cursor, cards / "latest.json")}
        calls_before = list(consumer_calls)
        with pytest.raises(ValueError, match="PAPER_ORIGINAL_CARD_ASSIGNMENT_CHANGED"):
            paper_cli._resume(
                root,
                policy=initial.policy,
                revision="f" * 40,
                capture=capture,
                slot=slot,
                card_assignment=replace(assignment, ranking_snapshot_id="foreign-generation"),
            )
        assert {p: p.read_bytes() for p in preserved} == preserved
        assert consumer_calls == calls_before
    paper_cli._resume(root, policy=initial.policy, revision="f" * 40, capture=capture, slot=slot)
    assert (root / "opening-fill.json").read_bytes() == original
    assert len(set((cards / "versions").iterdir()) - versions) > 0
    assert json.loads((cards / "latest.json").read_bytes())["body"]["status"] == "BLOCKED"
    assert {stage for stage, _ in consumer_calls} == {"opening", "occupied"}
    original_binding = json.loads((root / "paper-profile.json").read_bytes())["instrument_binding"]
    assert all(binding == original_binding for _, binding in consumer_calls)
    assert not (root / "instrument-cards" / "LANE_3").exists()
    if assignment is not None:
        assert json.loads((root / "card-assignment.json").read_bytes()) == assignment.to_dict()
    for decision in (cards / "versions").glob("*/decision.json"):
        row = json.loads(decision.read_bytes())["body"]
        assert row["binding"] == original_binding
        assert row["ranking_binding"] == (None if assignment is None else assignment.to_dict())
        if row["master_v2"] is not None:
            assert row["master_v2"]["prepared_input"]["instrument_id"] == slot.instrument_id


@pytest.mark.parametrize("legacy", [False, True])
def test_irys_starter_reads_both_explicit_slot_config_formats(tmp_path, legacy):
    original = dict(
        lane=IRYS_PAPER_SLOT.lane_id,
        canonical_instrument_id=IRYS_PAPER_SLOT.instrument_id,
        native_instrument_id=IRYS_PAPER_SLOT.native_id,
        authority="NONE",
    )
    original.update({"environment": "PAPER"} if legacy else {"surface": "PAPER_EXCHANGE"})
    path = tmp_path / "slot-config.json"
    path.write_text(json.dumps(original))
    before = path.read_bytes()
    assert paper_cli._read_paper_slot(path) == IRYS_PAPER_SLOT
    assert path.read_bytes() == before
    original["environment"] = "LIVE"
    path.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="ENVIRONMENT_MISMATCH"):
        paper_cli._read_paper_slot(path)


def test_card_observer_cannot_mutate_original_governed_input():
    from dataclasses import dataclass
    from types import MappingProxyType
    from src.ops.instrument_card_input_observation_v1 import (
        observe_instrument_card_input_v1,
        record_instrument_card_input_v1,
    )

    @dataclass(frozen=True)
    class Input:
        seam: object

    original = Input(MappingProxyType({"parameters": {"value": 7}}))

    def mutate(snapshot):
        snapshot.seam["parameters"]["value"] = 999

    with observe_instrument_card_input_v1(mutate):
        record_instrument_card_input_v1(original)
    assert original.seam["parameters"]["value"] == 7


@pytest.mark.parametrize(
    "action",
    [
        "native",
        "off_grid",
        "over_budget",
        "expired_before_fill",
        "unavailable_clock",
        "invalid_clock",
        "event_time",
        "cost_envelope",
        "close",
    ],
)
def test_shadow_exact_quantity_guard_uses_native_units_and_preserves_close_owner(tmp_path, action):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
    )
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        run_hardened_bridge_cycle_v2,
    )

    market = _market(
        slot=SOPH, depth=1000, **({"price": D("0.02498")} if action == "cost_envelope" else {})
    )
    state = HardenedBridgeSessionStateV2(
        instrument_id=market.slot.instrument_id, venue_instrument_id=market.slot.native_id
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    budget = source(market=market, now=market.observed_unix)
    g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=tmp_path,
        bound_instrument=bound(market),
        mark_candles_payload=market.g17_payload,
        receive_or_capture_timestamp=market.g17_acquired_at,
    )
    assert g17.estimate_present
    state.typed_volatility_cmc_binding_host = (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(producer=g17.producer)
    )
    base = market.native_contract.contract_size
    quantity = (
        base / 2 if action == "off_grid" else base * 1000 if action == "over_budget" else base
    )
    if action == "cost_envelope":
        quantity = D(1000)
    side = "BUY"
    if action == "close":
        state.portfolio.apply_intended_action(
            instrument_id=state.instrument_id,
            side="BUY",
            quantity=base,
            mark_price=market.mark,
            intent_id="seed",
            fill_id="seed-fill",
        )
        budget = source(market=market, now=market.observed_unix)
        assert budget["available_for_new_entry"] == "0"
        quantity, side = base, "SELL"

    def clock():
        if action == "unavailable_clock":
            raise ValueError("ARCHIVE_POST_CORE_EXECUTION_CLOCK_UNAVAILABLE")
        if action == "invalid_clock":
            return float("nan")
        return market.observed_unix + (6 if action == "expired_before_fill" else 0)

    cycle = run_hardened_bridge_cycle_v2(
        state,
        mid_price=float(market.mark),
        event_ts_unix=market.observed_unix,
        session_id="explicit-forced-wiring-fixture",
        instrument_card_market=market,
        instrument_card_budget=budget,
        instrument_card_execution_clock=None if action == "event_time" else clock,
        forced_actionable={"intended_side": side, "intended_quantity": str(quantity)},
    )
    check = cycle["instrument_card_execution_check"]
    if action in {"unavailable_clock", "invalid_clock"}:
        assert cycle["fill"] is None and not check["measurement_admitted"]
        assert check["reason_codes"] == [
            "ARCHIVE_POST_CORE_EXECUTION_CLOCK_UNAVAILABLE"
            if action == "unavailable_clock"
            else "CARD_BOUND_INSTRUMENT_SOURCE_OR_CLOCK_MISMATCH"
        ]
        assert "checked_at_unix" not in check and "check_time_source" not in check
    elif action in {"off_grid", "over_budget", "expired_before_fill", "cost_envelope"}:
        assert cycle["fill"] is None
        assert not check["measurement_admitted"]
        assert check["check_time_source"] == "EXECUTION_CLOCK"
        assert check["checked_at_unix"] == clock()
        if action == "expired_before_fill":
            assert check["reason_codes"] == ["ZKP_PAPER_SOURCE_STALE_OR_FUTURE"]
        if action == "cost_envelope":
            assert check["reason_codes"] == ["SOPH_SHADOW_MODEL_COST_ENVELOPE_EXCEEDED"]
    else:
        assert cycle["fill"]["side"] == side
        if action == "close":
            assert check is None
        else:
            assert D(check["quantity_contracts"]) == 1
            assert check["checked_at_unix"] == market.observed_unix
            assert check["check_time_source"] == (
                "EVENT_TIME" if action == "event_time" else "EXECUTION_CLOCK"
            )


def test_five_slot_card_review_isolates_missing_wrong_and_unaffordable(tmp_path):
    from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

    cards = {"LANE_3": None}
    for slot in (ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT, SOPH):
        market = _market(slot=slot)
        source = stream(tmp_path, market, ["0"] if slot == ZKP_PAPER_SLOT else ["25"])
        source.update_v1(market, now=market.observed_unix)
        cards[slot.lane_id] = source.entry_card_v1()
    cards["LANE_2"] = replace(cards["LANE_2"], bound=cards["LANE_5"].bound)
    results = review_entry_cards_v1(cards, now=market.observed_unix)
    assert not any(side["eligible"] for side in results["LANE_1"]["sides"].values())
    assert not results["LANE_2"]["sides"] and not results["LANE_3"]["sides"]
    for lane in ("LANE_4", "LANE_5"):
        assert all(side["eligible"] for side in results[lane]["sides"].values())
        assert results[lane]["binding"] == cards[lane].bound.to_dict()


@pytest.mark.parametrize(
    ("side", "marks", "expected"),
    [
        ("long", [103, 102, 104], [103, 103, 104]),
        ("short", [97, 98, 96], [97, 97, 96]),
        ("neutral", [103, 97, 104], [100, 100, 100]),
    ],
)
def test_scope_anchor_follows_position_side(side, marks, expected):
    from trading.market_state.time_sample_epoch_semantics_v1 import InstrumentObservationKeyV1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.analytical_card_scope_v1 import (
        AnalyticalCardGeometryV1,
    )
    from trading.master_v2.double_play_state import ActiveSide, RuntimeScopeState

    scope = RuntimeScopeState(anchor_price=100)
    geometry = AnalyticalCardGeometryV1(
        InstrumentObservationKeyV1("OKX", SOPH.instrument_id, SOPH.native_id),
        ActiveSide[side.upper()],
        0.5,
        "test",
    )
    for mark, anchor in zip(marks, expected, strict=True):
        scope = geometry.advance(scope, mark)
        assert (
            scope.anchor_price,
            scope.current_downscope_boundary,
            scope.current_upscope_boundary,
        ) == (anchor, anchor - 0.5, anchor + 0.5)


@pytest.mark.parametrize("side", ["long", "short"])
def test_booked_position_advances_its_own_anchor_through_regular_card_tick(tmp_path, side):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from src.ops.instrument_card_input_observation_v1 import observe_instrument_card_input_v1
    from tests.ops.test_soph_shadow_capital_risk_binding_v1 import _regular_card_tick
    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
    )
    from trading.master_v2.double_play_state import RuntimeScopeState, SideState

    market = _market(slot=SOPH)
    state = HardenedBridgeSessionStateV2(
        instrument_id=SOPH.instrument_id,
        venue_instrument_id=SOPH.native_id,
        side_state=SideState.LONG_ACTIVE if side == "long" else SideState.SHORT_ACTIVE,
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    source(market=market, now=market.observed_unix)
    opening = state.portfolio.apply_intended_action(
        instrument_id=SOPH.instrument_id,
        side="BUY" if side == "long" else "SELL",
        quantity=market.native_contract.contract_size,
        mark_price=market.mark * (D("0.99") if side == "long" else D("1.01")),
        intent_id="fixture-opening",
        fill_id="fixture-fill",
    )
    state.card_position_scope = RuntimeScopeState(anchor_price=float(opening.fill_price))
    g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=tmp_path,
        bound_instrument=bound(market),
        mark_candles_payload=market.g17_payload,
        receive_or_capture_timestamp=market.g17_acquired_at,
    )
    state.typed_volatility_cmc_binding_host = (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(producer=g17.producer)
    )
    inputs = []
    with observe_instrument_card_input_v1(inputs.append):
        result = _regular_card_tick(
            state, market, source(market=market, now=market.observed_unix), sequence=1
        )
    assert result.ok and result.bridge_cycle is not None
    assert result.bridge_cycle["instrument_card_entry_review"] is None
    assert inputs[0].runtime_scope_state.anchor_price == float(market.mark)
    assert inputs[0].runtime_scope_bound_instrument_id == SOPH.instrument_id
    assert result.bridge_cycle["instrument_card_geometry"]["position_anchor_before"] == float(
        opening.fill_price
    )
    assert state.soph_confirmed_entry_budget is None

    # At the old holding deadline a separate operator kill must still reach the portfolio.
    state.killstate_active = True
    state.killstate_trigger = "OFFLINE_OPERATOR_KILL"
    later = _market(
        1800, slot=SOPH, price=market.mark, funding_cut=int(market.observed_unix) + 7200
    )
    assert later.observed_unix - state.exit_policy_binding.entry_event_time == 3600
    killed = _regular_card_tick(
        state, later, source(market=later, now=later.observed_unix), sequence=2
    ).bridge_cycle
    assert killed["cap65_exit_producers"]["time_exit"]["triggered"] is False
    safety = killed["cap65_exit_producers"]["safety_exit"]
    assert safety["triggered"] and safety["reason_code"] == state.killstate_trigger
    assert killed["fill"]["side"] == ("SELL" if side == "long" else "BUY")
    assert (
        D(killed["portfolio_snapshot"]["state"]["positions"][SOPH.instrument_id]["quantity"]) == 0
    )


@pytest.mark.parametrize("field", ["selection_id", "selection_integrity_digest"])
def test_confirmed_market_entry_is_bound_to_original_card(field):
    from types import SimpleNamespace
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        _prepare_card_observation,
    )

    market = _market(slot=SOPH)
    original = bound(market)
    state = HardenedBridgeSessionStateV2(
        session_id="offline",
        instrument_id=SOPH.instrument_id,
        venue_instrument_id=SOPH.native_id,
        soph_confirmed_entry_budget=dict(
            session_id="offline",
            lane_id=SOPH.lane_id,
            instrument_id=original.instrument_id,
            venue_native_id=original.venue_native_id,
            selection_id=original.selection_id,
            selection_integrity_digest=original.selection_integrity_digest,
        ),
    )
    with pytest.raises(ValueError, match="CARD_CONFIRMED_ENTRY_BINDING_MISMATCH"):
        _prepare_card_observation(
            state,
            market=market,
            bound=replace(original, **{field: "b" * 64}),
            budget=None,
            observation=SimpleNamespace(venue_flat=True),
            price_basis=None,
            now=market.observed_unix,
        )
    assert state.card_observations is None and state.cycle_index == 0


def test_duplicate_mark_preserves_cursor_and_blocked_side_cannot_confirm(tmp_path):
    from types import SimpleNamespace
    from src.ops.master_v2_card_precheck_v1 import CardEntryDeferredV1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        _prepare_card_observation,
    )
    from trading.market_state.distinct_market_observation_acceptor_v1 import (
        commit_observation_acceptance_v1,
    )

    state = HardenedBridgeSessionStateV2(
        instrument_id=SOPH.instrument_id, venue_instrument_id=SOPH.native_id
    )
    first = _market(slot=SOPH)
    card = stream(tmp_path, first)

    def prepare(market, *, amount="25"):
        budget = budget_source([amount])(market=market, now=market.observed_unix)
        basis = SimpleNamespace(
            event_ts_unix=market.market_event_unix,
            receive_ts_unix=market.observed_unix,
            mid_price=float(market.mark),
        )
        return _prepare_card_observation(
            state,
            market=market,
            budget=budget,
            bound=card.bound,
            observation=SimpleNamespace(venue_flat=True),
            price_basis=basis,
            now=market.observed_unix,
        )

    _, accepted, _ = prepare(first)
    before = commit_observation_acceptance_v1(current_state=accepted.state_before, result=accepted)
    state.card_observations = before
    with pytest.raises(CardEntryDeferredV1) as duplicate:
        prepare(first)
    assert "duplicate" in duplicate.value.args[0]["reasons"][0]
    assert state.card_observations is before
    assert state.cycle_index == 0 and state.card_position_scope is None
    with pytest.raises(CardEntryDeferredV1) as blocked:
        prepare(_market(1, slot=SOPH), amount="0")
    assert not any(r["eligible"] for r in blocked.value.args[0]["sides"].values())
    assert state.card_confirmation is None and state.card_position_scope is None
    assert state.card_observations.market_observation_epoch != before.market_observation_epoch


@pytest.mark.parametrize("side,close,delta", [("BUY", "SELL", "0.001"), ("SELL", "BUY", "-0.001")])
def test_soph_model_marks_linear_collateral_on_both_sides(side, close, delta):
    from src.ops.integrated_paper_shadow_observation_session_v1.portfolio_economics_model_v1 import (
        PortfolioEconomicsModelParamsV1,
        SimulatedPortfolioEconomicsModelV1,
    )

    model = SimulatedPortfolioEconomicsModelV1(
        PortfolioEconomicsModelParamsV1(initial_equity=D("25"), linear_futures_collateral=True)
    )
    mark, qty = D("0.024"), D("1000")
    first = model.apply_intended_action(
        instrument_id=SOPH.instrument_id, side=side, quantity=qty, mark_price=mark
    )
    assert model.state.cash == D(25) - first.fee
    assert model.state.equity == D(25) - first.fee - first.slippage_cost
    last = model.apply_intended_action(
        instrument_id=SOPH.instrument_id, side=close, quantity=qty, mark_price=mark + D(delta)
    )
    assert model.state.unrealized_pnl == 0
    assert (
        model.state.equity
        == model.state.cash
        == D(25)
        + abs(D(delta)) * qty
        - first.slippage_cost
        - last.slippage_cost
        - first.fee
        - last.fee
    )


def test_card_geometry_rejects_foreign_native_and_divergent_measured_distance():
    from types import SimpleNamespace as NS
    from trading.market_state.time_sample_epoch_semantics_v1 import InstrumentObservationKeyV1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.analytical_card_scope_v1 import (
        AnalyticalCardGeometryV1,
    )
    from trading.master_v2.double_play_state import ActiveSide

    key = InstrumentObservationKeyV1("OKX", SOPH.instrument_id, SOPH.native_id)
    foreign = replace(key, venue_instrument_id="other-native-id")
    identity = NS(instrument_key=lambda: foreign, mark_price=1.0)
    context = NS(instrument_id=SOPH.instrument_id, mark_price=1.0)
    with pytest.raises(ValueError, match="CARD_GEOMETRY_INSTRUMENT_MISMATCH"):
        AnalyticalCardGeometryV1.from_context(
            key=key, context=context, position=None, acceptance=NS(observation_identity=identity)
        )
    geometry = AnalyticalCardGeometryV1(key, ActiveSide.NEUTRAL, 0.2, "fixture")
    inter = NS(
        market_context=context,
        scope_event=NS(instrument_id=SOPH.instrument_id, semantic_binding=NS(current_price=1.0)),
        effective_scope_magnitude=0.1,
    )
    with pytest.raises(ValueError, match="CARD_GEOMETRY_CONSUMPTION_MISMATCH"):
        geometry.verify_consumption(inter, mark=1.0, carried=None)


def test_swapped_slots_separate_new_bindings_from_archive_readback(tmp_path):
    from scripts.ops.run_zkp_lane1_paper_v1 import _read_paper_slot
    from scripts.ops.run_i17_shadow_learning_companion_v1 import _instrument_binding
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        SOPH_I17_ARCHIVED_SLOT5,
    )
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.venue_instrument_mapping_v1 import (
        resolve_okx_venue_instrument_mapping_v1,
    )
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        _instrument_metadata,
    )

    paper_config = tmp_path / "paper.json"
    up = dict(
        lane="LANE_5",
        canonical_instrument_id=UP_PAPER_SLOT.instrument_id,
        native_instrument_id=UP_PAPER_SLOT.native_id,
        surface="PAPER_EXCHANGE",
        authority="NONE",
    )
    paper_config.write_text(json.dumps(up))
    assert _read_paper_slot(paper_config) == UP_PAPER_SLOT
    paper_config.write_text(json.dumps(dict(up, lane="LANE_2")))
    with pytest.raises(ValueError, match="PAPER_SLOT_CONFIG_MISMATCH"):
        _read_paper_slot(paper_config)
    assert _read_paper_slot(paper_config, resume=True).lane_id == "LANE_2"

    metadata = _instrument_metadata(SOPH_I17)
    mappings = {}
    for scope in (SOPH_I17, SOPH_I17_ARCHIVED_SLOT5):
        mapping = resolve_okx_venue_instrument_mapping_v1(
            canonical_instrument_id=scope.canonical_id,
            instruments_inventory=[metadata],
            i17_scope=scope,
        )
        payload = dict(
            venue="OKX",
            lane_id=scope.lane_id,
            canonical_instrument_id=scope.canonical_id,
            native_instrument_id=scope.native_id,
            instrument_metadata=metadata,
            mapping_digest=mapping.mapping_digest,
        )
        encoded = json.dumps(payload).encode()
        assert _instrument_binding(encoded, instrument=scope) == payload
        mappings[scope.lane_id] = encoded
    assert set(mappings) == {"LANE_2", "LANE_5"}
    with pytest.raises(ValueError, match="PILOT_INSTRUMENT_BINDING_MISMATCH"):
        _instrument_binding(mappings["LANE_5"], instrument=SOPH_I17)
    relabelled = dict(json.loads(mappings["LANE_5"]), lane_id="LANE_2")
    with pytest.raises(ValueError, match="PILOT_INSTRUMENT_BINDING_MISMATCH"):
        _instrument_binding(json.dumps(relabelled).encode(), instrument=SOPH_I17)
