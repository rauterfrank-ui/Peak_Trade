"""The two flat ranked Shadow swaps consume a genuine decision and native sized amount."""

from dataclasses import replace
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from src.ops import ranked_shadow_entry_selection_v1 as selection
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.integrated_paper_shadow_observation_session_v1.market_data_policy_v1 import (
    ObservationMarketTickV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_HOST,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    RANKED_SWAP_SCOPES,
)
from src.ops.phase_9_2_wallclock_outcome_telemetry_and_verifier_completeness_binding_v1 import (
    aggregate_wallclock_outcome_telemetry_from_cycles_v1 as outcome_totals,
)
from src.ops.phase_9_2_wallclock_outcome_telemetry_and_verifier_completeness_binding_v1.terminal_outcome_projection_v1 import (
    classify_intent_bucket_v1,
    matching_terminal_outcome_predicates_v1,
    project_terminal_outcome_class_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowFirstPurchaseV1
from src.ops.ranked_slot_run_source_v1 import RankedRunSlotV1
from src.ops.ranked_swap_shadow_observation_v1 import collect_ranked_swap_observation_v1
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
    HardenedBridgeSessionStateV2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.wallclock_hardening_binding_v2 import (
    run_hardened_wallclock_bridge_observation_cycle_v2,
)
from tests.ops.test_single_selected_future_runtime_binding_v1 import (
    _build_chain,
    _perp,
    OBSERVED_UNIX,
    REPO_SHA,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("short", [False, True], ids=["long-short", "short-long"])
@pytest.mark.parametrize("thin", [False, True], ids=["two-levels", "blocked-then-two-levels"])
def test_csop_close_to_flat_then_separately_confirmed_reentry(tmp_path, monkeypatch, short, thin):
    from copy import deepcopy
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == "CSOPSKHYNIX2L")
    row = dict(_perp(scope.native_id, base=scope.base, ct_val="1"), tickSz="0.001", maxMktSz="1000")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    depth = [(1, "2"), (3, "30")]
    steps = [(D(k) / 100, [(1, "1")] if thin and k <= 6 else depth) for k in range(1, 12)]
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=OBSERVED_UNIX,
        price=D("1.838"),
        move=D("0.01"),
        initial_equity=D("10.40"),
        after_opening=steps,
    )
    opening, closing, reopening = [c for c in cycles if c["fill"]]
    first = opening["ranked_shadow_first_purchase"]
    exit_receipt = closing["ranked_shadow_exit"]
    again = reopening["ranked_shadow_first_purchase"]
    assert D(first["capacity"]["entry_limit_usdc"]) == 10
    assert closing["decision_outcome"] in {"reduce", "exit"}
    assert exit_receipt["opening_fill_id"] == opening["fill_id"]
    assert D(exit_receipt["position_after_contracts"]) == 0
    assert closing["cycle_index"] < reopening["cycle_index"]
    assert again["entry"]["previous_exit_fill_id"] == closing["fill_id"]
    assert again["confirmation"]["progress"]["distinct_confirmation_observation_count"] >= 2
    assert again["entry"]["direction"] == ("long" if short else "short")
    assert (
        again["entry"]["entry_action"] == "REENTRY" and D(again["entry"]["entry_limit_usdc"]) <= 10
    )
    assert closing["fill"]["side"] == reopening["fill"]["side"] != opening["fill"]["side"]
    totals = outcome_totals(cycles)
    assert (
        totals.entry_fill_count,
        totals.reduce_fill_count,
        totals.reversal_fill_count,
        totals.productive_fill_count,
    ) == (2, 1, 0, 3)
    assert totals.terminal_outcome_counts["ENTRY_FILL"] == 2
    assert totals.terminal_outcome_counts["REDUCE_FILL"] == 1
    assert [c["intended_action"]["intent_action"] for c in (opening, reopening)] == [
        "FIRST_PURCHASE",
        "REENTRY",
    ]
    detached = deepcopy(reopening)
    detached["ranked_shadow_first_purchase"]["entry"]["previous_exit_fill_id"] = "foreign"
    assert classify_intent_bucket_v1(detached) == "NONE"

    for c in (closing, reopening):
        f = c["fill"]
        px, qty = D(f["fill_price"]), D(f["quantity_contracts"])
        mark = D(f["mark_price"])
        assert qty > 2
        # The two best contracts fill one tick away. The remainder fills three ticks away.
        ticks = ((2 + (qty - 2) * 3) / qty).to_integral_value(rounding=ROUND_CEILING)
        assert px == mark + (1 if short else -1) * ticks * D("0.001")
        assert D(f["fee"]) == px * qty * D("0.0002")
    blocked = [c for c in cycles if (c.get("ranked_shadow_exit") or {}).get("status") == "BLOCKED"]
    assert bool(blocked) == thin
    assert all(
        c["fill"] is None
        and c["ranked_shadow_exit"]["reason"] == "SHADOW_INSUFFICIENT_EXECUTABLE_DEPTH"
        for c in blocked
    )

    def check(ledger):
        return verify_full_economic_reconstruction_v2(
            cycle_ledger=ledger,
            fill_ledger=state.fill_ledger,
            final_portfolio_snapshot=state.portfolio.snapshot(),
            economic_metrics=state.portfolio.economic_metrics().to_dict(),
        )

    assert check(cycles).ok
    bad = deepcopy(cycles)
    bad[closing["cycle_index"] - 1]["ranked_shadow_exit"]["opening_fill_id"] = "other"
    assert not check(bad).ok


@pytest.mark.parametrize(
    "short, prices, total_fees, final_equity",
    [
        pytest.param(
            False,
            ("1.842", "1.819", "1.799", "1.823", "1.843"),
            "0.009126",
            "9.742354",
            id="long-short-long",
        ),
        pytest.param(
            True,
            ("1.840", "1.863", "1.883", "1.859", "1.839"),
            "0.009284",
            "9.772196",
            id="short-long-short",
        ),
    ],
)
def test_csop_slot4_two_switches_on_one_budget(
    tmp_path, monkeypatch, short, prices, total_fees, final_equity
):
    positions = (-5, 0, 5, 0, -5) if short else (5, 0, -5, 0, 5)
    check_csop_slot4_sequence(tmp_path, monkeypatch, positions, prices, total_fees, final_equity)


@pytest.mark.parametrize(
    "positions, prices, third_switch_fees, total_fees, final_equity",
    [
        pytest.param(
            (5, 0, -5, 0, 5, 0, -5),
            ("1.842", "1.819", "1.799", "1.823", "1.843", "1.797", "1.777"),
            "0.0035740",
            "0.0127000",
            "9.5287800",
            id="long-short-long-short",
        ),
        pytest.param(
            (-5, 0, 5, 0, -5, 0, 4),
            ("1.840", "1.863", "1.883", "1.859", "1.839", "1.885", "1.904"),
            "0.0034082",
            "0.0126922",
            "9.5097878",
            id="short-long-short-long",
        ),
    ],
)
def test_csop_slot4_three_switches_on_one_budget(
    tmp_path, monkeypatch, positions, prices, third_switch_fees, total_fees, final_equity
):
    _, filled = check_csop_slot4_sequence(
        tmp_path,
        monkeypatch,
        positions,
        prices,
        total_fees,
        final_equity,
        extra_steps=csop_switch_steps((-10, 20, 30, 40, 50, 60)),
    )
    close, reentry = filled[-2:]
    check_csop_switch_depth_and_fees(close, reentry, third_switch_fees)
    purchase = reentry["ranked_shadow_first_purchase"]
    available = D(close["portfolio_snapshot"]["state"]["cash"])
    mark = D(purchase["valuation"]["mark_usdt_per_base"])
    allowance = D(purchase["entry"]["cost_allowance_usdt"])
    cap = D(purchase["sizing"]["decision"]["pre_sizing_risk"]["capital_cap_quantity"])
    assert cap == abs(positions[-1])
    assert cap * mark + allowance <= available
    if positions[-1] == 4:
        # Five contracts at the mark would fit, but even the cost allowance for four
        # takes that five-contract amount over the remaining cash.
        assert 5 * mark < available < 5 * mark + allowance


@pytest.mark.parametrize(
    "positions, prices, fourth_switch_fees, total_fees, final_equity",
    [
        pytest.param(
            (5, 0, -5, 0, 5, 0, -5, 0, 4),
            ("1.842", "1.819", "1.799", "1.823", "1.843", "1.797", "1.777", "1.825", "1.844"),
            "0.0033002",
            "0.0160002",
            "9.2664798",
            id="long-short-long-short-long",
        ),
        pytest.param(
            (-5, 0, 5, 0, -5, 0, 4, 0, -5),
            ("1.840", "1.863", "1.883", "1.859", "1.839", "1.885", "1.904", "1.858", "1.837"),
            "0.0033234",
            "0.0160156",
            "9.3414644",
            id="short-long-short-long-short",
        ),
    ],
)
def test_csop_slot4_four_switches_across_minute_on_one_budget(
    tmp_path, monkeypatch, positions, prices, fourth_switch_fees, total_fees, final_equity
):
    # Both opening fills occur at second 58.420; follow-on observation 20 closes the minute.
    start = OBSERVED_UNIX + (58.02 if positions[0] < 0 else 57.82)
    cycles, filled = check_csop_slot4_sequence(
        tmp_path,
        monkeypatch,
        positions,
        prices,
        total_fees,
        final_equity,
        start=start,
        followup_interval=0.080,
        extra_steps=csop_switch_steps((-10, 20, 30, 40, 50, 60))
        + csop_switch_steps((70, 40, 30, 20, 10, 0)),
    )
    (rollover,) = [
        c
        for prev, c in zip(cycles, cycles[1:])
        if c["price_basis"]["event_ts_unix"] // 60 > prev["price_basis"]["event_ts_unix"] // 60
    ]
    assert rollover["cycle_index"] == filled[6]["cycle_index"] + 1 == filled[0]["cycle_index"] + 20
    assert rollover["canonical_volatility_typed_binding"]["producer_outcome"] == "PRODUCED"
    assert all(
        c["canonical_market_context_typed_estimate_present"]
        for c in cycles[rollover["cycle_index"] - 1 :]
    )
    check_csop_switch_depth_and_fees(*filled[-2:], fourth_switch_fees)


def csop_switch_steps(offsets_in_ticks):
    # Only one contract on the second and third observation; otherwise two at
    # the touch and the rest four ticks away.
    deep = [(1, "2"), (5, "30")]
    thin = [(1, "1")]
    return [
        (D("0.001") * ticks, thin if index in (2, 3) else deep)
        for index, ticks in enumerate(offsets_in_ticks, 1)
    ]


def check_csop_switch_depth_and_fees(close, reentry, expected_fees):
    purchase = reentry["ranked_shadow_first_purchase"]
    entry = purchase["entry"]
    for cycle, receipt in ((close, close["ranked_shadow_exit"]), (reentry, entry)):
        fill = cycle["fill"]
        quantity = D(fill["quantity_contracts"])
        buy = fill["side"] == "BUY"
        (book,) = json.loads(receipt["fill_book"]["body"])["data"]
        best, next_level = book["asks" if buy else "bids"][:2]
        best_price, best_size = D(best[0]), D(best[1])
        next_price, next_size = D(next_level[0]), D(next_level[1])
        assert best_size == 2 and 0 < quantity - best_size <= next_size
        assert next_price - best_price == (D("0.004") if buy else D("-0.004"))
        vwap = (best_size * best_price + (quantity - best_size) * next_price) / quantity
        rounded_price = vwap.quantize(D("0.001"), rounding=ROUND_CEILING if buy else ROUND_FLOOR)
        assert D(fill["fill_price"]) == rounded_price
    assert D(close["fill"]["fee"]) + D(reentry["fill"]["fee"]) == D(expected_fees)


def test_csop_slot4_finalized_minute_continues_g17_history(tmp_path, monkeypatch):
    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == "CSOPSKHYNIX2L")
    row = dict(_perp(scope.native_id, base=scope.base, ct_val="1"), tickSz="0.001")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    start = OBSERVED_UNIX + 59.2
    quotes = RecordedQuotes(assignment.instrument, start)
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=False,
        start=start,
        price=D("1.808"),
        move=D("0.010"),
        after_opening=[(D("0.002"), [(1, "30")])] * 3,
        transport=quotes,
    )
    history = state.typed_volatility_cmc_binding_host.producer.history
    previous, added = history.records[-2:]
    (rollover,) = [
        i
        for i in range(1, len(cycles))
        if cycles[i]["price_basis"]["event_ts_unix"] // 60
        > cycles[i - 1]["price_basis"]["event_ts_unix"] // 60
    ]
    cycle = cycles[rollover]
    assert history.observation_count_prices == 62
    assert added.venue == previous.venue == "OKX"
    assert (added.canonical_instrument_id, added.venue_instrument_id) == (
        scope.canonical_id,
        scope.native_id,
    )
    assert added.event_time.unix_seconds == previous.event_time.unix_seconds + 60 == OBSERVED_UNIX
    assert added.mark_price == cycles[rollover - 1]["price_basis"]["mid_price"]
    assert added.receive_time == cycle["price_basis"]["receive_ts_unix"] >= OBSERVED_UNIX + 60
    assert cycle["canonical_volatility_typed_binding"]["producer_outcome"] == "PRODUCED"
    assert all(c["canonical_market_context_typed_estimate_present"] for c in cycles[rollover:])

    quotes.now += 60
    market = collect_ranked_swap_observation_v1(
        assignment, tmp_path / "mismatch", lambda: quotes.now, transport=quotes
    )
    tick = ObservationMarketTickV1(
        scope.canonical_id,
        "OKX",
        "FUTURES",
        len(cycles) + 1,
        quotes.now,
        quotes.now,
        0,
        market.mark,
    )
    for foreign, reason in (
        (replace(market, native_id="OTHER-SWAP"), "RANKED_MARK_INSTRUMENT_MISMATCH"),
        (replace(market, canonical_id="other"), "RANKED_MARK_INSTRUMENT_MISMATCH"),
        (replace(market, mark=market.mark + 1), "RANKED_MARK_OBSERVATION_BASIS_MISMATCH"),
    ):
        rejected = run_hardened_wallclock_bridge_observation_cycle_v2(
            bridge_state=state,
            ticks=[tick],
            reference_price=quotes.mark,
            wall_now_unix=quotes.now,
            session_id=state.session_id,
            price_field="markPx",
            ranked_swap_observation=foreign,
        )
        assert not rejected.ok and reason in rejected.md_blockers
    assert history.records[-1] == added


def check_csop_slot4_sequence(
    tmp_path,
    monkeypatch,
    positions,
    prices,
    total_fees,
    final_equity,
    *,
    extra_steps=(),
    start=OBSERVED_UNIX,
    followup_interval=0.2,
):
    from copy import deepcopy
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    scope = next(s for s in RANKED_SWAP_SCOPES if s.base == "CSOPSKHYNIX2L")
    row = dict(_perp(scope.native_id, base=scope.base, ct_val="1"), tickSz="0.001", maxMktSz="1000")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    fx = D("1.001148")  # USDT per USDC
    quotes = RecordedQuotes(assignment.instrument, start)
    quotes.usdt_per_usdc = str(fx)
    # Archived opening mark 1.838, best bid 1.840 and ask 1.842.
    quotes.book_mid_offset = D("0.003")
    offsets_in_ticks = [2, 10, 20, 30, 40, 50, 60, 50, 40, 30, 20, 10, 0]
    two_levels = [(1, "2"), (2, "30")]
    steps = [
        (ticks * D("0.001"), [(1, "1")] if observation in (9, 10) else two_levels)
        for observation, ticks in enumerate(offsets_in_ticks, 1)
    ]
    initial_cash = D(10) * fx
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=positions[0] < 0,
        start=start,
        price=D("1.858") if positions[0] < 0 else D("1.808"),
        move=D("0.010"),
        initial_equity=initial_cash,
        after_opening=[*steps, *extra_steps],
        followup_interval=followup_interval,
        transport=quotes,
    )
    filled = [cycle for cycle in cycles if cycle["fill"]]
    assert len(filled) == len(positions)
    assert [c["fill"] for c in filled] == state.fill_ledger
    opening, final = filled[0], filled[-1]
    assert D(opening["ranked_shadow_first_purchase"]["capacity"]["slot_available_usdc"]) == 10
    assert opening["ranked_shadow_first_purchase"]["entry"]["entry_action"] == "FIRST_PURCHASE"
    assert final is cycles[-1]
    assert all(not c["forced_wiring"] and not c["orders_authorized"] for c in cycles)
    assert all(
        D(c["portfolio_snapshot"]["params"]["initial_equity"]) == initial_cash for c in cycles
    )

    # Carry cash through each close and charge every fee on the executed quantity.
    cash = initial_cash
    position = 0
    fees = D(0)
    entry_price = D(0)
    for c, expected_price, next_position in zip(filled, prices, positions, strict=True):
        fill = c["fill"]
        price = D(expected_price)
        assert D(fill["fill_price"]) == price
        quantity = abs(next_position - position)
        assert D(fill["quantity_contracts"]) == D(fill["quantity"]) == quantity
        assert fill["side"] == ("BUY" if next_position > position else "SELL")
        fee = price * quantity * D("0.0002")
        assert D(fill["fee"]) == fee
        if position == 0:
            purchase = c["ranked_shadow_first_purchase"]
            assert (purchase["lane_id"], purchase["entry"]["venue_native_id"]) == (
                "LANE_4",
                scope.native_id,
            )
            assert D(purchase["valuation"]["usdc_per_usdt"]) == 1 / fx
            assert D(purchase["entry"]["entry_limit_usdc"]) == cash * (1 / fx)
            assert quantity * price + fee <= cash
            entry_price = price
        else:
            cash += position * (price - entry_price)
        cash -= fee
        fees += fee
        position = next_position
        account = c["portfolio_snapshot"]["state"]
        assert D(account["cash"]) == cash
        assert D(account["positions"][scope.canonical_id]["quantity"]) == position
        assert D(account["cumulative_fees"]) == fees

    openings = filled[::2]
    closes = filled[1::2]
    blocked_exits = [
        c for c in cycles if (c.get("ranked_shadow_exit") or {}).get("status") == "BLOCKED"
    ]
    for prior, blocked, close in zip(openings[1:-1], blocked_exits, closes[1:], strict=True):
        assert prior["cycle_index"] < blocked["cycle_index"] < close["cycle_index"]
        assert blocked["ranked_shadow_exit"]["reason"] == "SHADOW_INSUFFICIENT_EXECUTABLE_DEPTH"
        assert blocked["fill"] is None and blocked["intended_action"]["intended_side"] == "HOLD"
        held = blocked["portfolio_snapshot"]["state"]
        booked = prior["portfolio_snapshot"]["state"]
        assert (
            held["positions"][scope.canonical_id]["quantity"]
            == booked["positions"][scope.canonical_id]["quantity"]
        )
        assert held["cash"] == booked["cash"]

    for prior, close, reentry in zip(openings[:-1], closes, openings[1:], strict=True):
        assert close["ranked_shadow_exit"]["opening_fill_id"] == prior["fill_id"]
        assert close["ranked_shadow_position_scope"]["anchor_after"] is None
        receipt = reentry["ranked_shadow_first_purchase"]
        assert receipt["entry"]["entry_action"] == "REENTRY"
        assert receipt["entry"]["previous_exit_fill_id"] == close["fill_id"]
        progress = receipt["confirmation"]["progress"]
        assert progress["candidate_started_at_epoch"]["value"] > close["trading_epoch"]
        assert progress["distinct_confirmation_observation_count"] >= 2

    assert fees == D(total_fees)
    assert D(state.portfolio.snapshot()["state"]["equity"]) == D(final_equity)

    def reconstruct(journal):
        return verify_full_economic_reconstruction_v2(
            cycle_ledger=journal,
            fill_ledger=state.fill_ledger,
            final_portfolio_snapshot=state.portfolio.snapshot(),
            economic_metrics=state.portfolio.economic_metrics().to_dict(),
        )

    proof = reconstruct(cycles)
    assert proof.ok, proof.blockers
    assert proof.reconstructed_fill_count == len(positions)

    # A genuine fill from the preceding switch must not validate the last switch.
    last_close = closes[-1]
    wrong_close = deepcopy(cycles)
    exit_receipt = wrong_close[last_close["cycle_index"] - 1]["ranked_shadow_exit"]
    exit_receipt["opening_fill_id"] = openings[-3]["fill_id"]
    assert (
        f"RANKED_SHADOW_EXIT_LINKAGE_BREAK_{last_close['cycle_index']}"
        in reconstruct(wrong_close).blockers
    )
    wrong_reentry = deepcopy(cycles)
    entry = wrong_reentry[-1]["ranked_shadow_first_purchase"]["entry"]
    entry["previous_exit_fill_id"] = closes[-2]["fill_id"]
    assert (
        f"RANKED_REENTRY_LINKAGE_BREAK_{final['cycle_index']}"
        in reconstruct(wrong_reentry).blockers
    )
    return cycles, filled


class RecordedQuotes:
    def __init__(self, instrument, now):
        self.venue_instrument_id = instrument.venue_native_inst_id
        self.instrument_type = instrument.instrument_type
        self.base = instrument.base_currency
        self.quote = instrument.quote_currency
        self.tick = D(instrument.tick_size)
        self.book_mid_offset = D(0)
        self.usdt_per_usdc = "1.04"
        self.now = now
        self.before_card_fx = False
        self.card_requests = []
        self.fx_requests = 0
        self.after_fx = lambda: None
        self.depth = [(1, "100000")]
        self.other_book = False

    def get_json(self, path, query):
        row = dict(
            instId=query["instId"], instType=self.instrument_type, ts=str(int(self.now * 1000))
        )
        if row["instId"] == f"USDC-{self.quote}":
            row.update(idxPx=self.usdt_per_usdc)
            if self.before_card_fx:
                self.card_requests.append("fx")
                self.before_card_fx = False
            else:
                self.fx_requests += 1
                self.after_fx()
        elif path.endswith("/books"):
            if self.other_book:
                row.pop("instId")
                query = dict(query, instId="OTHER-USDT-SWAP")
            mid = self.mark + self.book_mid_offset
            row.update(
                bids=[[str(mid - ticks * self.tick), size] for ticks, size in self.depth],
                asks=[[str(mid + ticks * self.tick), size] for ticks, size in self.depth],
            )
        else:
            row.update(
                markPx=str(self.mark),
                idxPx=str(self.mark),
                oi="1000",
                vol24h="150000",
                fundingRate="0.001",
                fundingTime=str(int((self.now + 3600) * 1000)),
                minFundingRate="-0.01",
                maxFundingRate="0.01",
            )
        if path.endswith("/mark-price") and self.base in {"UP", "PIEVERSE"}:
            self.before_card_fx = True
        payload = dict(code="0", data=[row])
        if "candles" in path:
            self.card_requests.append(path)
            last = int(self.now // 60) * 60 - 60
            bars = []
            for j in range(100):
                close = str(D("2") + ((last // 60 - j) % 3) * self.tick)
                volume = [] if "mark-price" in path else ["1", "1", "1"]
                bars.append([str((last - j * 60) * 1000), close, close, close, close, *volume, "1"])
            payload["data"] = bars
        return SimpleNamespace(
            payload=payload,
            body=json.dumps(payload).encode(),
            status=200,
            path=path,
            url=f"https://{CANONICAL_HOST}{path}?{urlencode(query)}",
        )


def prepare_ranked_entry(
    root,
    config,
    assignment,
    inventory,
    *,
    short,
    start,
    price,
    fault=None,
    move=None,
    initial_equity=None,
    transport=None,
    observations=None,
    journal=None,
    session_ends_at=None,
):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
    )

    i = assignment.instrument
    sid = json.loads(config.read_text())["session_id"]
    state = HardenedBridgeSessionStateV2(
        session_id=sid,
        instrument_id=i.canonical_instrument_id,
        venue_instrument_id=i.venue_native_inst_id,
    )
    state.portfolio = state.portfolio.from_params(
        replace(
            state.portfolio.model.params,
            linear_futures_collateral=True,
            initial_equity=initial_equity
            if initial_equity is not None
            else state.portfolio.model.params.initial_equity,
        )
    )
    tick = D(i.tick_size)
    move = tick if move is None else move
    last_minute = int(start // 60) * 60 - 60
    bars = []
    for j in range(61):
        close = str(price + (j % 3) * move)
        bars.append([str((last_minute - (60 - j) * 60) * 1000), close, close, close, close, "1"])
    g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=root / "g17",
        bound_instrument=SimpleNamespace(
            instrument_id=i.canonical_instrument_id, venue_native_id=i.venue_native_inst_id
        ),
        mark_candles_payload=dict(code="0", data=bars[::-1]),
        receive_or_capture_timestamp=str(int(start * 1000)),
    )
    assert g17.estimate_present, g17
    state.typed_volatility_cmc_binding_host = (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(producer=g17.producer)
    )
    if transport is None:
        transport = RecordedQuotes(i, start)
    if i.venue_native_inst_id == "CSOPSKHYNIX2L-USDT-SWAP":
        if fault == "ten":
            transport.depth = [(1, "0.5"), (4, "100000")]
        if fault == "thin":
            transport.depth = [(1, "0.1")]
        transport.other_book = fault == "other_book"
    policy = load_slot_entry_budget_v1(
        REPO / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"
    )
    handoff = RankedShadowFirstPurchaseV1(
        config,
        assignment,
        dict(code="0", data=[inventory]),
        policy,
        root / "recon",
        transport,
        lambda: transport.now + 0.05,
        offline_replay=journal,
        session_ends_at=session_ends_at,
    )
    if fault == "selection":

        def change():
            cfg = json.loads(config.read_text())
            cfg["session_id"] = "other"
            config.write_text(json.dumps(cfg))

        transport.after_fx = change
    if fault == "stale":
        transport.after_fx = lambda: setattr(transport, "now", transport.now + 300)
    cycles = []
    state.mid_prices = [float(price + (j % 3) * move) for j in range(12)]

    def observe(j):
        market = collect_ranked_swap_observation_v1(
            assignment, root / sid / str(j), lambda: transport.now, transport=transport
        )
        event = ObservationMarketTickV1(
            i.canonical_instrument_id,
            "OKX",
            "FUTURES",
            j + 1,
            market.market_event_unix,
            transport.now,
            0.0,
            float(transport.mark),
        )
        out = run_hardened_wallclock_bridge_observation_cycle_v2(
            bridge_state=state,
            ticks=[event],
            reference_price=transport.mark,
            wall_now_unix=transport.now,
            session_id=sid,
            price_field="markPx",
            ranked_swap_observation=market,
            ranked_entry=handoff,
        )
        if observations is not None:
            carrier = state.card_confirmation
            count = (
                0
                if carrier is None
                else (
                    carrier.bear_confirmation_state if short else carrier.bull_confirmation_state
                ).distinct_confirmation_observation_count
            )
            observations.append((out, count))
        if out.bridge_cycle is not None:
            cycles.append(out.bridge_cycle)

        return out

    return observe, cycles, state, transport, move


def exercise_ranked_entry(
    root,
    config,
    assignment,
    inventory,
    *,
    short,
    start,
    price,
    fault=None,
    move=None,
    after_opening=(),
    followup_interval=0.2,
    initial_equity=None,
    transport=None,
    observations=None,
):
    observe, cycles, state, transport, move = prepare_ranked_entry(
        root,
        config,
        assignment,
        inventory,
        short=short,
        start=start,
        price=price,
        fault=fault,
        move=move,
        initial_equity=initial_equity,
        transport=transport,
        observations=observations,
    )
    for j in range(8):
        transport.now = start + j * 0.2
        transport.mark = price + (-1 if short else 1) * j * move
        if fault == "hold":
            transport.mark = price
        observe(j)
        if cycles and cycles[-1].get("ranked_shadow_first_purchase") and (fault or after_opening):
            break
    opened_at = transport.mark
    opening_time = transport.now
    for k, (offset, depth) in enumerate(after_opening, start=j + 1):
        transport.now = opening_time + (k - j) * followup_interval
        transport.mark = opened_at + (offset if short else -offset)
        transport.depth = depth
        observe(k)
    return cycles, state, transport.fx_requests


def ranked_config(tmp_path, monkeypatch, row, scope):
    chain = _build_chain(tmp_path, [row])
    universe = load_and_validate_universe_snapshot_v1(
        chain["universe_root"], expected_repository_sha=REPO_SHA
    ).snapshot
    assignment = RankedRunSlotV1(
        scope.lane_id,
        chain["selection"],
        universe.instruments[0],
        universe.snapshot_id,
        "fixture-transition",
        chain["selection_root"],
    )
    monkeypatch.setattr(selection, "read_ranked_run_slot_v1", lambda config: assignment)
    config = tmp_path / "slot.json"
    config.write_text(
        json.dumps(
            dict(
                session_id="ranked-test",
                lane=scope.lane_id,
                surface="SHADOW",
                native_instrument_id=scope.native_id,
                canonical_instrument_id=scope.canonical_id,
                n5_source={k: str(chain[k]) for k in ("ranking_root", "universe_root")},
            )
        )
    )
    return config, assignment


@pytest.mark.parametrize("count", [1, 2, 4, 5])
@pytest.mark.parametrize(
    ("kind", "quote", "settle"),
    [
        *(
            (kind, quote, settle)
            for kind in ("SWAP", "FUTURES")
            for quote, settle in (("USDT", "USDT"), ("USD", "USDC"), ("USDC", "USDC"))
        ),
        ("XPERP", "USD", "USDC"),
    ],
)
def test_rotated_global_slot_requires_fresh_card_before_booking(
    tmp_path, monkeypatch, count, kind, quote, settle
):
    _check_rotated_global_slot(tmp_path, monkeypatch, count, kind, quote, settle)


def _delayed_offline_mark_worker(connection, options, profile, component, slot4_session=None):
    """Run the actual isolated HTTP path with a stalled socket substitute."""
    import os
    from time import sleep
    from unittest.mock import patch
    from src.ops import shadow_slot1_capture_deadline_v1 as capture
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
        real_http_fetcher_v1 as wire,
    )

    class DelayedMark:
        def open(self, request, timeout):
            assert "/public/mark-price?" in request.full_url
            profile.with_suffix(".offline-reader-pid").write_text(str(os.getpid()))
            sleep(45.401)
            raise AssertionError("The timed-out physical reader survived")

    with (
        patch.object(wire, "_build_no_redirect_opener", return_value=DelayedMark()),
        patch.object(wire, "_is_private_or_loopback", return_value=False),
    ):
        capture._network_worker(connection, options, profile, component, slot4_session)


@pytest.mark.parametrize("lane", [1, 4])
@pytest.mark.parametrize("outage_seconds", [49, 125])
def test_independent_shadow_dns_gap(tmp_path, monkeypatch, lane, outage_seconds):
    _check_rotated_global_slot(
        tmp_path, monkeypatch, lane, "SWAP", "USDT", "USDT", outage_seconds=outage_seconds
    )


@pytest.mark.parametrize("lane", [1, 4])
def test_shadow_dns_gap_rejects_replaced_booking(tmp_path, monkeypatch, lane):
    _check_rotated_global_slot(
        tmp_path,
        monkeypatch,
        lane,
        "SWAP",
        "USDT",
        "USDT",
        outage_seconds=49,
        replace_booking=True,
    )


def test_slot1_discards_late_mark_and_rechecks_booked_position(tmp_path, monkeypatch):
    _check_rotated_global_slot(tmp_path, monkeypatch, 1, "SWAP", "USDT", "USDT", delayed_mark=True)


def test_prepared_slot4_discards_late_mark_and_updates_status(tmp_path, monkeypatch):
    _check_rotated_global_slot(tmp_path, monkeypatch, 4, "SWAP", "USDT", "USDT", delayed_mark=True)


@pytest.mark.parametrize(
    ("kind", "quote", "settle"),
    [
        ("SWAP", "USDT", "USDT"),
        ("SWAP", "USDC", "USDC"),
        ("SWAP", "USD", "USDC"),
        ("FUTURES", "USDT", "USDT"),
        ("FUTURES", "USDC", "USDC"),
        ("FUTURES", "USD", "USDC"),
        ("XPERP", "USD", "USDC"),
    ],
)
def test_slot1_independent_card_close_and_reentry(tmp_path, monkeypatch, kind, quote, settle):
    _check_rotated_global_slot(tmp_path, monkeypatch, 1, kind, quote, settle, solo=True)


def test_prepared_slot4_matches_frozen_six_river_switches(tmp_path, monkeypatch):
    _check_rotated_global_slot(tmp_path, monkeypatch, 4, "SWAP", "USDT", "USDT", base="RIVER")


def test_prepared_slot4_reconstructs_between_tick_book_fills(tmp_path, monkeypatch):
    # The same marks must still drive one opening and six switches. Split a
    # single lot at the best level to force off-grid VWAPs in both directions.
    _check_rotated_global_slot(
        tmp_path,
        monkeypatch,
        4,
        "SWAP",
        "USDT",
        "USDT",
        base="RIVER",
        river_depth=[(1, "1"), (2, "100000")],
    )
    archive = tmp_path / "river-reversals" / "slot4-booking.json"
    ledger = json.loads(archive.read_bytes())["cycle_ledger"]
    booked = [cycle for cycle in ledger if cycle.get("fill_id")]
    assert len(booked) == 7
    assert {c["fill"]["side"] for c in booked} == {"BUY", "SELL"}
    for cycle in booked:
        fill = cycle["fill"]
        assert D(fill["fill_price"]) % D("0.0001") != 0
        if "ranked_shadow_reversal" in cycle:
            rec = cycle["ranked_shadow_reversal"]
            assert D(rec["liquidity_price"]) != D(rec["price"]) == D(fill["fill_price"])


def test_prepared_slot4_retains_csop_execution_terms(tmp_path, monkeypatch):
    _check_rotated_global_slot(
        tmp_path, monkeypatch, 4, "SWAP", "USDT", "USDT", base="CSOPSKHYNIX2L"
    )


@pytest.mark.parametrize(
    ("kind", "quote", "settle", "base"),
    [
        ("SWAP", "USDT", "USDT", "RIVER"),
        ("XPERP", "USD", "USDC", "CNPY"),
    ],
)
def test_prepared_slot4_g17_survives_deferred_entry(
    tmp_path, monkeypatch, kind, quote, settle, base
):
    _check_rotated_global_slot(
        tmp_path, monkeypatch, 4, kind, quote, settle, base=base, deferred_minute=True
    )


@pytest.mark.parametrize("kind,quote", [("SWAP", "USDT"), ("XPERP", "USD")])
def test_independent_slot1_g17_survives_deferred_entry(tmp_path, monkeypatch, kind, quote):
    _check_rotated_global_slot(
        tmp_path,
        monkeypatch,
        1,
        kind,
        quote,
        "USDT" if kind == "SWAP" else "USDC",
        solo=True,
        deferred_minute=True,
    )


def test_slot1_deferred_close_respects_binding_readback_and_real_gap(tmp_path):
    from src.ops.ranked_slot_run_source_v1 import RankedRunSlotV1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        _retain_slot1_close_on_card_failure,
    )
    from trading.market_state.distinct_market_observation_acceptor_v1 import (
        ObservationTransportMetadataV1,
    )
    from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
        CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
        REQUIRED_PRICE_OBSERVATIONS,
    )

    identity = dict(venue="OKX", canonical_instrument_id="test", venue_instrument_id="TEST-SWAP")
    producer = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(**identity)
    state = SimpleNamespace(
        session_id="solo",
        instrument_id="test",
        venue_instrument_id="TEST-SWAP",
        ranked_card_history_pending=True,
        typed_volatility_cmc_binding_host=SimpleNamespace(producer=producer),
    )
    assigned = RankedRunSlotV1(
        lane_id="LANE_1",
        global_assignment=True,
        independent_shadow_session="solo",
        selection=SimpleNamespace(
            instrument_id="test", venue_native_id="TEST-SWAP", integrity_digest="selection"
        ),
        instrument=None,
        universe_id="universe",
        transition_id="transition",
    )
    entry = SimpleNamespace(
        assignment=assigned, transport=SimpleNamespace(venue_instrument_id="TEST-SWAP")
    )
    start = 1_700_004_000.0

    def retain(index=0, *, offset=60.1, venue="OKX", source="solo"):
        minute = start + 60 * index
        market = SimpleNamespace(
            receipt_path=tmp_path / source / str(index) / "market.json",
            market_event_unix=minute + offset,
        )
        return _retain_slot1_close_on_card_failure(
            state,
            entry,
            "solo",
            market,
            venue=venue,
            minute=minute,
            mark=2 + index % 3 / 100,
            transport=ObservationTransportMetadataV1(
                receive_time=minute + 60.2, wallclock_now=minute + 60.2
            ),
        )

    assert retain() is None
    state.ranked_card_history_pending = False
    for other in (
        replace(assigned, global_assignment=False),
        replace(assigned, independent_shadow_session="foreign"),
        replace(assigned, lane_id="LANE_4", prepared_slot4_session="solo"),
    ):
        entry.assignment = other
        assert retain() is None
    entry.assignment = assigned
    for invalid in (dict(offset=59), dict(offset=61), dict(venue="wrong"), dict(source="foreign")):
        with pytest.raises(ValueError, match="SLOT1_DEFERRED_CLOSE_BINDING_MISMATCH"):
            retain(**invalid)
    assert producer.history.observation_count_prices == 0
    producer.persistence_path = tmp_path / "history.json"
    first = retain()
    assert retain()["outcome"] == "DUPLICATE_NOOP"
    restored = producer.restore_from_persistence_v1(persistence_path=producer.persistence_path)
    assert restored.history.history_digest == first["history_digest"]
    assert restored.history.observation_count_prices == 1
    state.typed_volatility_cmc_binding_host.producer = restored
    # Leave minute 1 genuinely absent. No exchange candle may be substituted.
    restored.persistence_path = None
    for i in range(2, REQUIRED_PRICE_OBSERVATIONS):
        assert retain(i)["outcome"] == "WARMUP"
    assert retain(REQUIRED_PRICE_OBSERVATIONS)["outcome"] == "HISTORY_GAP_REJECTED"
    assert restored.output_port_v1().estimate is None
    restored.persistence_path = tmp_path / "history.json" / "invalid-child"
    with pytest.raises(ValueError, match="SLOT1_DEFERRED_CLOSE_PERSISTENCE_REJECTED"):
        retain(REQUIRED_PRICE_OBSERVATIONS + 1)


def check_slot1_card_transport(root, path, assigned, row, now):
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
        EeaPublicMdTransportError,
    )
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        NetworkBoundaryError,
    )

    class Interrupted(RecordedQuotes):
        error = None

        def get_json(self, path, query):
            if self.error and path.endswith("mark-price-candles"):
                raise self.error("interrupted")
            return super().get_json(path, query)

    start = now + (60 - now % 60) - 0.3
    for error in (OSError, EeaPublicMdTransportError, NetworkBoundaryError):
        quotes = Interrupted(assigned.instrument, start)
        step, cycles, state, _, move = prepare_ranked_entry(
            root / error.__name__,
            path,
            assigned,
            row,
            short=False,
            start=start,
            price=D("2"),
            move=D("0.01"),
            transport=quotes,
        )
        quotes.mark = D("2")
        step(0)
        history = state.typed_volatility_cmc_binding_host.producer.history
        before = history.records[-1].event_time.unix_seconds
        quotes.error = error
        quotes.now += 0.5
        quotes.mark += move
        with pytest.raises(error, match="interrupted"):
            step(1)
        assert history.records[-1].event_time.unix_seconds == before + (
            0 if error is NetworkBoundaryError else 60
        )
        assert len(cycles) == 1 and not state.fill_ledger and state.card_confirmation is None


def check_deferred_minute(root, path, assigned, row, now):
    class DelayedCandle(RecordedQuotes):
        delay = False

        def get_json(self, path, query):
            response = super().get_json(path, query)
            if self.delay and path.endswith("mark-price-candles"):
                response.payload["data"].pop(0)
                response.body = json.dumps(response.payload).encode()
            return response

    start = now + (60 - now % 60) - 0.3
    quotes = DelayedCandle(assigned.instrument, start)
    step, cycles, state, _, move = prepare_ranked_entry(
        root,
        path,
        assigned,
        row,
        short=False,
        start=start,
        price=D("2"),
        move=D("0.01"),
        transport=quotes,
    )
    quotes.mark = D("2")
    first = step(0)
    assert first.bridge_cycle is not None
    producer = state.typed_volatility_cmc_binding_host.producer
    before = producer.history.records[-1]
    quotes.now = start + 0.5
    quotes.mark += move
    quotes.delay = True
    missed = step(1)
    assert missed.labels["deferred_card"]["reasons"] == ["SHADOW_CARD_WINDOW_MINUTE_MISMATCH"]
    assert missed.bridge_cycle is None and not state.fill_ledger and state.card_confirmation is None
    added = producer.history.records[-1]
    assert added.event_time.unix_seconds == before.event_time.unix_seconds + 60
    assert added.mark_price == 2 and added.receive_time == quotes.now
    if assigned.lane_id == "LANE_1":
        assert missed.finalized_pt1m_emitted
        receipt = missed.labels["deferred_card"]["slot1_g17_close"]
        assert receipt["outcome"] == "PRODUCED"
        assert receipt["sample_digest"] == added.sample_digest
        assert receipt["history_digest"] == producer.history.history_digest
        assert receipt["minute_open_unix"] == added.event_time.unix_seconds
        assert receipt["known_at_unix"] == added.receive_time
        assert receipt["selection_digest"] == assigned.selection.integrity_digest
        assert state.cycle_index == first.bridge_cycle["cycle_index"]
    quotes.delay = False
    quotes.now += 0.2
    quotes.mark += move
    resumed = step(2)
    assert (
        resumed.bridge_cycle["canonical_volatility_typed_binding"]["producer_outcome"] == "PRODUCED"
    )
    assert producer.history.records[-1] == added
    assert not state.fill_ledger
    for j in range(3, 17):
        quotes.now += 0.2
        quotes.mark = D("2") + (j if j < 8 else 16 - j) * move
        step(j)
    opening, switch = [c for c in cycles if c.get("fill_id")]
    assert opening["ranked_shadow_first_purchase"]["entry"]["lane_id"] == assigned.lane_id
    assert switch["ranked_shadow_reversal"]["previous_fill_id"] == opening["fill_id"]
    assert switch.get("instrument_card_entry_review") is None
    assert switch["canonical_volatility_typed_binding"]["producer_outcome"] == "PRODUCED"
    assert producer.history.records[-1] == added
    # Reuse of the previous estimate can hide a missing minute until the next close.
    quotes.now = start + 60.6
    quotes.mark -= move
    following = step(17)
    assert (
        following.bridge_cycle["canonical_volatility_typed_binding"]["producer_outcome"]
        == "PRODUCED"
    )
    assert producer.history.records[-2] == added
    assert (
        producer.history.records[-1].event_time.unix_seconds == added.event_time.unix_seconds + 60
    )


@historical_slot_scenario()
def _check_rotated_global_slot(
    tmp_path,
    monkeypatch,
    count,
    kind,
    quote,
    settle,
    *,
    restart_cut=None,
    deferred_minute=False,
    delayed_mark=False,
    solo=False,
    prepared_ws_scenario=False,
    base="SOL",
    outage_seconds=0,
    scheduled=False,
    replace_booking=False,
    river_depth=None,
    standalone_id=None,
):
    from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
        load_completed_selection_publication_v1,
    )
    from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import (
        INITIAL_ASSIGNMENT_POLICY,
    )
    from src.ops.productive_futures_ranking_producer_v1.models_v1 import (
        ProductiveFuturesRankingSnapshotV1,
    )
    from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
        load_and_validate_ranking_snapshot_v1,
        persist_ranking_bundle_atomic_v1,
    )
    from src.ops.productive_futures_ranking_producer_v1.single_writer_v1 import (
        ProductiveRankingSingleWriterV1,
    )
    from tests.ops.test_checked_lane_selection_publication_v1 import (
        DurableLaneAssignmentSingleWriterV1,
        checkpoint_root_for,
        publication,
        _membership,
        _replacement,
    )

    if prepared_ws_scenario:
        assert count == 4 and not solo
    extended = solo or prepared_ws_scenario
    full_window = extended and kind == "SWAP" and quote == "USDT"
    xperp = kind == "XPERP"
    if xperp:
        kind = "FUTURES"
    native = f"{base}-{quote}-SWAP" if kind == "SWAP" else f"{base}-{quote}-310919"
    if xperp:
        native = "SOL-USD_UM_XPERP-310919"
    if extended and native == "SOL-USDT-SWAP":
        native = "RIVER-USDT-SWAP"
    row = dict(
        _perp(
            native,
            base=native.split("-")[0],
            ct_val="0.1" if extended or base == "RIVER" else "2",
            exp="" if kind == "SWAP" else "1947542400000",
        ),
        instType=kind,
        quoteCcy=quote,
        settleCcy=settle,
        uly=f"{native.split('-')[0]}-{quote}",
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    if count == 4 and base == "RIVER":
        row.update(lotSz="1", minSz="1", tickSz="0.0001", maxMktSz="780000")
    row["ctMult"] = "2" if quote == "USD" else "1"
    paper = count in (2, 5)
    if paper:
        row.update(ctVal="10", tickSz="0.00001", lotSz="1", minSz="2" if quote == "USD" else "1")
    incumbents = [
        _perp(f"{base}-USDT-SWAP", base=base)
        for base in ["ADA", "LINK", "APT", "XRP", "DOT"][:count]
    ]
    chain = _build_chain(tmp_path, [*incumbents, row])
    snapshot = load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=REPO_SHA
    ).snapshot
    rank = snapshot.to_dict()
    members = [
        c.canonical_instrument_id for c in snapshot.ranked_candidates if c.venue_native_id != native
    ]
    topology = tmp_path / "topology"
    lane = f"LANE_{count}"
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))

    def config(selected, rank_root):
        receipt = load_completed_selection_publication_v1(topology)
        return dict(
            session_id=standalone_id
            if standalone_id
            else f"scheduled-124-s{count}"
            if scheduled
            else f"solo-{native}"
            if solo
            else "rotation-test",
            **(
                {"independent_shadow_cycle": True}
                if solo or ((delayed_mark or outage_seconds) and count == 1)
                else {}
            ),
            lane=lane,
            surface="PAPER_EXCHANGE" if paper else "SHADOW",
            authority="NONE",
            assignment_policy=INITIAL_ASSIGNMENT_POLICY,
            native_instrument_id=selected.venue_native_id,
            canonical_instrument_id=selected.instrument_id,
            n5_source=dict(
                topology_root=str(topology),
                ranking_root=str(rank_root),
                universe_root=str(chain["universe_root"]),
                repository_sha=REPO_SHA,
                transition_id=receipt["transition_id"],
                selection_id=selected.selection_id,
                selection_digest=selected.integrity_digest,
            ),
        )

    now = OBSERVED_UNIX + 4000
    writer.acquire()
    try:
        initial = publication.publish_checked_lane_selections_v1(
            membership=_membership(rank, members),
            ranking_snapshot=rank,
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=REPO_SHA,
            producer_observed_at_unix=OBSERVED_UNIX,
        )
        old_config = config(initial.selections[lane], chain["ranking_root"])
        previous = selection.read_ranked_run_slot_v1(old_config)
        options, changed, _, _ = _replacement((topology, writer, rank), initial, now)
        assert changed == lane
        from datetime import datetime, timezone

        replacement_rank = (
            replace(
                ProductiveFuturesRankingSnapshotV1.from_dict(options["ranking_snapshot"]),
                event_time=datetime.fromtimestamp(now, timezone.utc).isoformat(),
            )
            .with_integrity_digest()
            .to_dict()
        )
        options.update(
            ranking_snapshot=replacement_rank,
            membership=_membership(
                replacement_rank,
                list(options["membership"].ordered_instrument_ids),
                bootstrap=False,
                prior=initial.topology.membership_instance_id,
            ),
            repository_sha=REPO_SHA,
        )
        if solo:
            from scripts.ops.shadow_slot1_single_run_v1.selection import selection_horizon

            options["selection_validity_seconds"] = selection_horizon(
                replacement_rank["event_time"], now
            )
        if (prepared_ws_scenario and full_window) or scheduled:
            # Synthetic proposal covers the complete prepared observation.
            options["selection_validity_seconds"] = 7200 + 120
        updated = publication.publish_checked_lane_selections_v1(**options)
    finally:
        writer.release()
    rank_root = tmp_path / "successor-ranking"
    rank_writer = ProductiveRankingSingleWriterV1(
        state_root=rank_root, writer_identity="test_rank", session_id="rotation-test"
    )
    rank_writer.acquire(now_unix=now)
    try:
        persist_ranking_bundle_atomic_v1(
            state_root=rank_root,
            writer=rank_writer,
            snapshot=ProductiveFuturesRankingSnapshotV1.from_dict(options["ranking_snapshot"]),
            evidence={"ok": True, "capability_id": "CAPABILITY_2_2"},
        )
    finally:
        rank_writer.release()
    with pytest.raises(ValueError, match="PUBLICATION_MISMATCH"):
        selection.read_ranked_run_slot_v1(old_config)
    from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1

    cfg = current_global_run_config_v1(
        dict(old_config, shadow_cap24={"stale": True}, paper_cap24={"stale": True}),
        topology_root=topology,
        ranking_root=rank_root,
        universe_root=chain["universe_root"],
        revision=REPO_SHA,
    )
    assert cfg == config(updated.selections[lane], rank_root)
    path = tmp_path / "slot.json"
    path.write_text(json.dumps(cfg))
    assigned = selection.read_ranked_run_slot_v1(cfg)
    assert assigned.selection.venue_native_id == native
    assert assigned.transition_id != previous.transition_id
    if solo:
        check_independent_preparation(
            tmp_path / "standalone", path, assigned, row, now, monkeypatch
        )
    from scripts.ops import prepared_five_slot_run_v1 as five

    session_id = cfg["session_id"]
    folder = tmp_path / lane
    folder.mkdir()
    (folder / "slot.json").write_text(json.dumps(old_config))
    session_state = tmp_path / "run" / session_id
    target = session_state / "sources" / ("paper" if paper else "shadow") / session_id
    args = (
        {"--run-root": str(target)}
        if paper
        else {
            "--evidence-root": str(target / "evidence"),
            "--ranked-slot-config": str(folder / "slot.json"),
        }
    )
    producer = dict(module=five.MODULES[cfg["surface"]], mode="run", arguments=args)
    (folder / "vorbereitung.json").write_text(
        json.dumps(
            dict(
                sitzung=session_id,
                instrument=old_config["native_instrument_id"],
                modus=cfg["surface"],
                producer=producer,
            )
        )
    )
    target.parent.mkdir(parents=True)
    check = tmp_path / "entry-check"
    check.mkdir()
    source = dict(
        zuweisung=assigned.reference(),
        session=session_id,
        slot_config=cfg,
        status="CAP23_ACTIVE",
        selection_root=str(assigned.selection_root),
        selection_digest=assigned.selection.integrity_digest,
    )
    (check / "zulassungspruefung.json").write_text(
        json.dumps(
            dict(
                repository_sha=REPO_SHA,
                cap22_root=str(rank_root),
                cap21_root=str(chain["universe_root"]),
                paper_slots=[source] if paper else [],
                shadow_slots=[] if paper else [source],
            )
        )
    )
    plan_slot = dict(
        global_slot_config=old_config,
        prepared=str(folder / "vorbereitung.json"),
        lane_id=lane,
        session_id=session_id,
        native_id=old_config["native_instrument_id"],
        surface=cfg["surface"],
        producer=producer,
    )

    def admit(path, clock):
        return five.admit_entry_v1(
            dict(repository_sha=REPO_SHA, plan_digest="prepared"),
            plan_slot,
            dict(
                plan_digest="prepared", session_id=session_id, lane_id=lane, slot_config=str(path)
            ),
            now=clock,
        )[0]

    if paper:
        from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
        from scripts.ops import prepare_ranked_paper_entry_v1 as prep
        from scripts.ops.run_zkp_lane1_paper_v1 import _read_cap24_binding
        from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
            retain_public_paper_sources_v1,
        )
        from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1
        from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
            ZkpPaperEntryV1,
        )
        from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1

        _, slot = read_ranked_paper_slot_v1(cfg)
        monkeypatch.setattr(markets, "C1", int(now // 60) * 60)

        def market(tick):
            return markets._market(
                tick,
                slot=slot,
                depth=50,
                funding_cut=markets.C1 + 1200,
                ct_mult=int(row["ctMult"]),
                minimum=int(row["minSz"]),
            )

        first = market(0)
        if kind == "FUTURES" and not xperp:
            assert {"funding", "funding-history"}.isdisjoint(first.source_observations)
            assert first.funding_time_unix is None and first.funding_rate == 0

        def capture(_, *, label, output, slot):
            with retain_public_paper_sources_v1(output) as retain:
                for name, response in first.source_observations.items():
                    retain(name, response, json.dumps(response.payload).encode())
            return first

        monkeypatch.setattr(prep, "_capture", capture)
        monkeypatch.setattr(prep, "time", lambda: first.observed_unix)
        bound_path = prep.prepare(check, folder=folder)
        run_args = admit(bound_path, first.observed_unix)
        bound = _read_cap24_binding(
            Path(run_args["--card-cap24-evidence-root"]), entry_repository_sha=REPO_SHA
        )
        cfg = json.loads(Path(run_args["--slot-config"]).read_bytes())
        root = target
        session = ZkpPaperEntryV1(
            root=root,
            repo=REPO,
            revision=REPO_SHA,
            initial_market=first,
            duration=120,
            slot=slot,
            ranked_config=cfg,
            entry_bound=bound,
        )
        cards = InstrumentCardStreamV1(
            root=root,
            bound=session.bound,
            lane_id=lane,
            source_mode="PAPER",
            session_id=root.name,
            budget_source=paper_budget_source_v1(lambda: session),
            ranking_bound=bound,
        )
        for tick in range(10):
            observed = market(tick)
            clock = observed.observed_unix + 0.01
            card = cards.update_v1(observed, now=clock)
            result = session.step_v1(
                observed, clock=lambda: clock, paper_card=(cards, card["version"])
            )
            if result["status"] == "FIRST_FILL_BOOKED":
                break
        assert result["status"] == "FIRST_FILL_BOOKED", result.get(
            "entry_review", result.get("reason")
        )
        assert result["accounting"]["fill_count"] == 1
        assert result["fill"]["instrument_id"] == native
        assert result["costs"]["currency"] == assigned.instrument.quote_currency
        assert (
            cards.entry_card_v1().bound.selection_integrity_digest
            == assigned.selection.integrity_digest
        )
        return
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_observation_scope_v1,
        require_shadow_preregistration_scope_v1,
    )
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_url_allowed_v1,
    )
    from tests.ops import (
        test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
    )

    monkeypatch.setattr(auth, "NOW", int(now))
    monkeypatch.setattr(auth, "REPO_SHA", REPO_SHA)
    from scripts.ops import prepare_ranked_shadow_entry_v1 as prep

    monkeypatch.setattr(prep, "time", lambda: now)
    prep.prepare(folder, check)
    prepared_path = (
        check
        / "Shadowbindung"
        / assigned.selection.integrity_digest
        / session_id
        / "slot-gebunden.json"
    )
    assert admit(prepared_path, now)["--ranked-slot-config"] == str(prepared_path)
    path = prepared_path
    if count == 1 and solo and deferred_minute:
        assigned = selection.read_ranked_run_slot_v1(json.loads(path.read_bytes()))
        assert assigned.independent_shadow_session == session_id
        if kind == "SWAP":
            check_slot1_card_transport(tmp_path / "interrupted", path, assigned, row, now)
        return check_deferred_minute(tmp_path / "deferred", path, assigned, row, now)
    if count == 4:
        profile = json.loads(path.read_bytes())
        assigned = selection.read_ranked_run_slot_v1(profile)
        assert assigned.prepared_slot4_session == session_id
        for wrong in (
            dict(profile, session_id="foreign"),
            dict(
                profile,
                slot4_position_binding=dict(session_id=session_id, assignment=previous.reference()),
            ),
        ):
            with pytest.raises(ValueError, match="SLOT4_PREPARED_POSITION_BINDING_MISMATCH"):
                selection.read_ranked_run_slot_v1(wrong)
        if deferred_minute:
            return check_deferred_minute(tmp_path / "deferred", path, assigned, row, now)
        if restart_cut is not None:
            return check_slot4_process_restart(
                tmp_path, path, assigned, row, now, monkeypatch, restart_cut
            )
        if base == "RIVER":
            check_six_river_switches(
                tmp_path / "river-reversals", path, assigned, row, now, depth=river_depth
            )
            check_prepared_position_cycle(tmp_path / "protection", path, assigned, row, now)
            return
    with ranked_shadow_observation_scope_v1(path) as binding:
        prereg, go, _, token, issued = auth._issue_bundle(
            tmp_path,
            session_id=cfg["session_id"],
            venue_instrument_id=native,
            duration=7200 if full_window or outage_seconds else 120,
            reserve=120 if scheduled else 0,
        )
        assert require_shadow_preregistration_scope_v1(prereg) == binding.instrument
        assert prereg.instrument_allowlist == go.instrument_allowlist == (native,)
        url = f"https://eea.okx.com/api/v5/public/mark-price?instId={native}&instType={kind}"
        assert not assert_url_allowed_v1(url, venue_instrument_id=native)
        assert assert_url_allowed_v1(
            url.replace(native, previous.selection.venue_native_id), venue_instrument_id=native
        )
        assert assert_url_allowed_v1(
            url.replace("/public/mark-price", "/trade/order"), venue_instrument_id=native
        )
        with pytest.raises(ValueError):
            require_shadow_preregistration_scope_v1(
                replace(prereg, strategy_component_identities=("unbound",))
            )
        fresh_contents = path.read_bytes()
        if solo:
            without_solo = json.loads(fresh_contents)
            del without_solo["independent_shadow_cycle"]
            path.write_text(json.dumps(without_solo))
            with pytest.raises(ValueError, match="GENERATION_CHANGED"):
                binding.check_generation()
            path.write_bytes(fresh_contents)
        path.write_text(json.dumps(old_config))
        assert assert_url_allowed_v1(url, venue_instrument_id=native)
        path.write_bytes(fresh_contents)
        from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
            FakeClock,
        )
        from urllib.parse import urlsplit, parse_qsl

        clock = FakeClock(wall=now)
        quotes = RecordedQuotes(assigned.instrument, now)

        from time import monotonic

        stale_retry_events = []
        started_stall = []
        retry_started = []
        if delayed_mark:
            from src.ops import shadow_slot1_capture_deadline_v1 as capture
            from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.real_http_fetcher_v1 import (
                make_real_eea_public_md_fetcher_v1,
            )

            monkeypatch.setattr(capture, "_network_worker", _delayed_offline_mark_worker)
            bounded_fetch, _ = make_real_eea_public_md_fetcher_v1(
                environ={}, venue_instrument_id=native
            )

        interrupted = []
        reversal_at = None

        def fetch(url, method, headers, timeout):
            nonlocal reversal_at
            request = urlsplit(url)
            fills = root / "simulated_fills.jsonl"
            if (
                outage_seconds
                and not interrupted
                and request.path.endswith("/mark-price")
                and fills.is_file()
                and fills.stat().st_size
            ):
                from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
                    EeaPublicMdTransportError,
                )

                if replace_booking:
                    (checkpoint,) = (root / "shadow_booking_reconciliation").glob("*/booked.json")
                    original = json.loads(checkpoint.read_bytes())
                    checkpoint.write_text(json.dumps(dict(original, source_id="another-session")))
                interrupted.append(clock.time())
                clock.sleep(outage_seconds)
                raise EeaPublicMdTransportError("FETCH_FAILED:DNS_RESOLUTION_FAILED")
            if (
                delayed_mark
                and not started_stall
                and request.path.endswith("/mark-price")
                and fills.is_file()
                and fills.stat().st_size
            ):
                if count == 4:
                    clock.sleep(5.1)
                started_stall.append(monotonic())
                return bounded_fetch(url, method, headers, timeout)
            assert method == "GET"
            if (
                delayed_mark
                and started_stall
                and not retry_started
                and request.path.endswith("/index-tickers")
            ):
                retry_started.append(monotonic())
                if count == 4:
                    from scripts.ops.shadow_slot4_mark_price_v1 import market_price

                    assert market_price(path, root, clock=clock.time)["status"] == "VERALTET"
                else:
                    clock.sleep(5)
            if request.path.endswith("/instruments"):
                return (
                    200,
                    json.dumps(
                        dict(code="0", data=[dict(row, instFamily=native.rsplit("-", 1)[0])])
                    ).encode(),
                    {},
                )
            quotes.now = clock.time()
            quotes.mark = D("2") + round((quotes.now - now) / 0.2) * quotes.tick
            if full_window:
                elapsed = quotes.now - now
                displacement = min(8, int(elapsed // 9)) - min(
                    20, max(0, int((elapsed - 3660) // 9))
                )
                quotes.mark = D("2") + displacement * quotes.tick
            elif extended:
                elapsed = round((quotes.now - now) / 0.2)
                if reversal_at is None and fills.is_file() and fills.stat().st_size:
                    reversal_at = elapsed
                displacement = elapsed if reversal_at is None else 2 * reversal_at - elapsed
                quotes.mark = D("2") + displacement * quotes.tick
            response = quotes.get_json(request.path, dict(parse_qsl(request.query)))
            if (
                delayed_mark
                and count == 4
                and retry_started
                and not stale_retry_events
                and request.path.endswith("/mark-price")
            ):
                stale_retry_events.append(clock.time())
                # A completed retry can still carry the mark from the discard instant.
                response.payload["data"][0].update(
                    ts=str(int(clock.time() * 1000)), markPx="919191"
                )
                return 200, json.dumps(response.payload).encode(), {}
            return 200, response.body, {}

        artifact = (
            issued
            if full_window or outage_seconds
            else auth._write_v2_for_prereg(tmp_path, prereg=prereg, token=token)
        )
        root = Path(prereg.evidence_root)
        result = auth.run_productive_wallclock_session_v1(
            prereg=prereg,
            go=go,
            confirm_token=token,
            artifact_path=artifact,
            evidence_root=root,
            expected_repository_sha=REPO_SHA,
            fingerprint_ledger_path=root.parent / "ledger",
            transport=auth.EeaPublicMdTransportV1(
                fetcher=fetch, sleep=clock.sleep, environ={}, venue_instrument_id=native
            ),
            instrument_card_selection_root=path,
            runtime_config=auth.WallclockRuntimeConfigV1(
                max_cycles=None if full_window else (42 if extended else 18),
                poll_interval_seconds=9 if full_window else None,
                max_session_duration_seconds=7200
                if full_window or scheduled
                else (
                    outage_seconds + 10 if outage_seconds else 12 if delayed_mark or extended else 6
                ),
                min_quality_window_seconds=0,
            ),
            clock_wall=clock.time,
            clock_mono=clock.monotonic,
            sleep=clock.sleep,
            repo_root=REPO,
        )
        if outage_seconds:
            assert len(interrupted) == 1, (result.blockers, result.session_result)
            terminal = json.loads((root / "shutdown_reason.json").read_bytes())
            stats = json.loads((root / "transport_telemetry.json").read_bytes())
            assert stats["reconnect_success_count"] == 1
            (missed,) = [
                event
                for event in map(
                    json.loads, (root / "connectivity_events.jsonl").read_bytes().splitlines()
                )
                if event["event"] == "shadow_reconnect_heartbeat_gap"
            ]
            assert missed["session_id"] == session_id and missed["lane_id"] == lane
            assert missed["mono_ts"] - missed["last_beat_mono"] >= outage_seconds
            if replace_booking:
                assert "SHADOW_BOOKED_INVENTORY_MISMATCH" in terminal["blockers"]
                assert stats["post_reconnect_continuation_count"] == 0
                return
            if outage_seconds > 120:
                assert terminal["killstate"]["last_trigger"] == "DATA_GAP"
                assert stats["post_reconnect_continuation_count"] == 0
                return
            assert not terminal["killstate"]["active"], terminal
            assert stats["post_reconnect_reconciliation_count"] == 1
            assert stats["post_reconnect_continuation_count"] == 1
            if scheduled:
                (receipt,) = [
                    e
                    for e in map(
                        json.loads, (root / "connectivity_events.jsonl").read_bytes().splitlines()
                    )
                    if e["event"] == "scheduled_shadow_resume"
                ]
                assert receipt["session_id"] == session_id
                assert receipt["lane_id"] == lane
                loss = receipt["resumed_mono"] - receipt["interrupted_mono"]
                assert outage_seconds <= loss < outage_seconds + 3
                assert receipt["session_end"] == now + 7200 + loss
                from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_end

                assert shadow_end(root, session_id, count) == receipt["session_end"]
            evidence = json.loads(
                (
                    root
                    / "post_reconnect_reconciliation"
                    / "productive_reconciliation_evidence_v1.json"
                ).read_bytes()
            )
            assert evidence["classification"] == "MATCH" and evidence["alpha_enabled"]
            assert len((root / "simulated_fills.jsonl").read_bytes().splitlines()) == 1
            (anchor,) = [
                event
                for event in map(
                    json.loads, (root / "connectivity_events.jsonl").read_bytes().splitlines()
                )
                if event["event"] == "shadow_gap_recovery_anchor"
            ]
            assert anchor["lane_id"] == lane and anchor["session_id"] == session_id
            cycles = list(
                map(json.loads, (root / "bridge_cycle_ledger.jsonl").read_bytes().splitlines())
            )
            times = [c["shadow_decision_timing"]["decision_cycle_ts_unix"] for c in cycles]
            assert min(times) < interrupted[0] < anchor["event_ts_unix"] < max(times)
            assert all(t < interrupted[0] or t > anchor["event_ts_unix"] for t in times)
            return
        if delayed_mark:
            assert len(started_stall) == 1
            import os

            pid = int(path.with_suffix(".offline-reader-pid").read_text())
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            assert len(retry_started) == 1
            assert 4.5 < retry_started[0] - started_stall[0] < 5.5
            shutdown = json.loads((root / "shutdown_reason.json").read_bytes())
            assert not shutdown["killstate"]["active"]
            (discarded,) = [
                json.loads(line)
                for line in (root / "stale_events.jsonl").read_bytes().splitlines()
                if json.loads(line).get("event") == f"slot{count}_capture_deadline"
            ]
            assert discarded["last_accepted_sequence"] is not None
            marks = [
                json.loads(row)
                for row in (root / "market_data_sequence.jsonl").read_bytes().splitlines()
            ]
            assert any(
                row["sequence"] > discarded["last_accepted_sequence"]
                and row["event_ts_unix"] > discarded["wall_ts"]
                for row in marks
            )
            (fill,) = [
                json.loads(line)
                for line in (root / "simulated_fills.jsonl").read_bytes().splitlines()
            ]
            portfolio = json.loads((root / "portfolio_snapshot.json").read_bytes())
            assert portfolio["applied_fill_ids"] == [fill["fill_id"]]
            assert D(portfolio["state"]["positions"][fill["instrument_id"]]["quantity"]) == D(
                fill["quantity"]
            )
            (failure,) = (root.parent / "swap-public-facts").rglob("capture-deadline.json")
            audit = json.loads(failure.read_bytes())
            if count == 4:
                from scripts.ops.shadow_slot4_mark_price_v1 import market_price

                assert stale_retry_events and all(row["mark_px"] != 919191 for row in marks)
                current = market_price(path, root, clock=clock.time)
                assert current["status"] == "AKTUELL"
                assert current["instrument"] == native and current["sitzung"] == session_id
                assert current["markPx"] == marks[-1]["mark_px"]
                assert current["boersenzeit_unix"] == marks[-1]["event_ts_unix"]
                assert current["empfangszeit_unix"] == marks[-1]["mark_receive_ts_unix"]
                assert (
                    market_price(path, root, clock=lambda: clock.time() + 10)["status"]
                    == "VERALTET"
                )
                display = tmp_path / "status-readback"
                display.mkdir()
                assert market_price(path, display, clock=clock.time)["status"] == "KEINE_AUFNAHME"
                manifest = json.loads((root / "session_manifest.json").read_bytes())
                manifest_path = display / "session_manifest.json"
                manifest_path.write_text(json.dumps(manifest))
                sequence = display / "market_data_sequence.jsonl"
                sequence.write_text(json.dumps(marks[-1]) + '\n{"mark_px":')
                assert market_price(path, display, clock=clock.time) == current
                manifest_path.write_text(json.dumps(dict(manifest, session_id="foreign")))
                assert market_price(path, display, clock=clock.time)["status"] == "BELEG_UNLESBAR"
                manifest_path.write_text(json.dumps(manifest))
                sequence.write_text(
                    json.dumps(dict(marks[-1], venue_instrument_id="foreign")) + "\n"
                )
                assert market_price(path, display, clock=clock.time)["status"] == "BELEG_UNLESBAR"
                assert any(
                    c["cycle_index"] > fill["cycle_index"]
                    for c in (
                        json.loads(line)
                        for line in (root / "bridge_cycle_ledger.jsonl").read_bytes().splitlines()
                    )
                    if c["shadow_decision_timing"]["decision_cycle_ts_unix"] > discarded["wall_ts"]
                )
            assert audit["requests"][-1]["source"] == "mark"
            assert not (failure.parent / "receipts.json").exists()
        assert result.session_result is not None, result.blockers
        assert (root / "venue_instrument_binding.json").is_file(), result.session_result
        host_cycles = [
            json.loads(line)
            for line in (root / "bridge_cycle_ledger.jsonl").read_bytes().splitlines()
        ]
        purchases = [
            c for c in host_cycles if c.get("ranked_shadow_first_purchase") and c.get("fill_id")
        ]
        assert len(purchases) == (2 if full_window else 1), result.session_result
        totals = outcome_totals(host_cycles)
        assert totals.entry_intent_count == totals.entry_fill_count == len(purchases)
        assert totals.terminal_outcome_counts["ENTRY_FILL"] == len(purchases)
        from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
            verify_wallclock_evidence_bundle_v1,
        )

        verification = verify_wallclock_evidence_bundle_v1(
            evidence_root=root, select_first_typed_shadow_decision=True
        )
        assert (
            verification.verified and not verification.incomplete and verification.verdict == "PASS"
        ), (verification, result.session_result)
        assert verification.typed_ddo_requirement_met, verification.ddo_readback
        assert verification.selected_shadow_decision["lane_id"] == f"LANE_{count}"
        if kind == "SWAP" and quote == "USDC" and (solo or count == 4):
            _check_shadow_time_readback(root, host_cycles, purchases[0])

        marks = [
            json.loads(line)
            for line in (root / "market_data_sequence.jsonl").read_bytes().splitlines()
        ]
        for tick in marks:
            receipt_path = root.parent / tick["swap_public_facts"]["relative_receipt"]
            receipt = json.loads(receipt_path.read_bytes())["book"]
            quote_row = tick["price_basis_quote"]
            assert quote_row["acquired_at_unix"] == receipt["received_at_unix"]
            assert quote_row["body_sha256"] == receipt["sha256"]
        if extended:
            if full_window:
                first, close, again = [c for c in host_cycles if c.get("fill_id")]
                assert len(host_cycles) == 800 and clock.time() == now + 7200
                booked_at = [
                    c["shadow_decision_timing"]["decision_cycle_ts_unix"]
                    for c in (first, close, again)
                ]
                assert now < booked_at[0] < now + 3600 < booked_at[1] < booked_at[2] < clock.time()
                # The first occupied observation arms the clock, not the entry fill.
                armed = host_cycles[first["cycle_index"]]["ranked_shadow_time_exit_clock"]
                due = close["ranked_shadow_time_exit_clock"]
                assert (
                    due["evaluated_at_unix"] - armed["evaluated_at_unix"]
                    == due["max_hold_seconds"]
                    == 3600
                )
                assert close["cap65_exit_producers"]["time_exit"]["reason_code"] == "time_limit"
                assert close["ranked_shadow_exit"]["opening_fill_id"] == first["fill_id"]
                assert (
                    again["ranked_shadow_first_purchase"]["entry"]["previous_exit_fill_id"]
                    == close["fill_id"]
                )
            else:
                first, switched = [c for c in host_cycles if c.get("fill_id")]
                assert switched["ranked_shadow_reversal"]["opening_fill_id"] == first["fill_id"]
    with pytest.raises(ValueError):
        require_shadow_preregistration_scope_v1(prereg)
    if prepared_ws_scenario:
        return
    if solo:
        check_prepared_position_cycle(tmp_path / "independent", path, assigned, row, now + 3660)
        if kind == "SWAP" and quote == "USDT":
            from src.ops.ranked_shadow_first_purchase_v1 import IndependentShadowSessionEnded

            check_six_river_switches(tmp_path / "river-reversals", path, assigned, row, now)

            end = now + 7200
            observer, _, state, market, move = prepare_ranked_entry(
                tmp_path / "at-deadline",
                path,
                assigned,
                row,
                short=False,
                start=end - 0.6,
                price=D("1.83"),
                session_ends_at=end,
            )
            with pytest.raises(IndependentShadowSessionEnded):
                for i in range(8):
                    market.now = end - 0.6 + i * 0.2
                    market.mark = D("1.83") + i * move
                    observer(i)
            assert not state.fill_ledger and state.ranked_confirmed_entry_budget is None
        return
    observations = []
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        path,
        assigned,
        row,
        short=False,
        start=now,
        price=D("2.00"),
        observations=observations,
    )
    assert len(state.fill_ledger) == 1, str(observations[-1][0])
    purchase = next(c["ranked_shadow_first_purchase"] for c in cycles if c.get("fill_id"))
    assert purchase["entry"]["n5_assignment"] == assigned.reference()
    assert purchase["entry"]["selection_integrity_digest"] != previous.selection.integrity_digest
    from src.ops.ranked_shadow_first_purchase_v1 import verify_ranked_first_purchase_v1

    assert verify_ranked_first_purchase_v1(next(c for c in cycles if c.get("fill_id")))
    assert D(purchase["entry"]["base_per_contract"]) == D(row["ctVal"]) * D(row["ctMult"])
    assert state.fill_ledger[0]["instrument_id"] == assigned.selection.instrument_id
    assert (
        state.fill_ledger[0]["quote_currency"] == quote
        and state.fill_ledger[0]["settlement_currency"] == settle
    )

    if count == 4:
        check_prepared_slot4_position(tmp_path, path, assigned, row, now, incumbents)


def _check_shadow_time_readback(root, cycles, opening):
    from copy import deepcopy
    from shutil import copytree
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        _replace_cycle_rows_and_reseal,
    )

    copied = copytree(root, root.with_name("time-readback"))
    index = opening["cycle_index"]  # First evaluation with an open position.
    altered = deepcopy(cycles)
    signal = altered[index]["cap65_exit_producers"]
    assert signal["time_exit"]["reason_code"] == "time_exit_not_due"
    signal["time_exit"]["reason_code"] = "time_exit_not_applicable"
    signal["producers_digest"] = canonical_digest_v1(dict(signal, producers_digest=""))
    _replace_cycle_rows_and_reseal(copied, altered)
    result = verify_wallclock_evidence_bundle_v1(
        evidence_root=copied, select_first_typed_shadow_decision=True
    )
    assert result.blockers == [f"RANKED_SHADOW_TIME_EXIT_MISMATCH_{index + 1}"]
    assert not result.verified and result.selected_shadow_decision is None

    # Legacy wallclock records retain the original card and invocation clocks.
    archived = deepcopy(cycles)
    for row in archived:
        del row["ranked_shadow_time_exit_clock"]
    _replace_cycle_rows_and_reseal(copied, archived)
    assert verify_wallclock_evidence_bundle_v1(evidence_root=copied).typed_ddo_requirement_met

    # Inject a disagreement after validation of the DDO record itself. The
    # cross-check must also protect decisions earlier than the corrupted cycle.
    from unittest.mock import patch
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        bundle_verifier_v1 as verifier,
    )

    read = verifier.require_current_double_play_bundle_v1

    def changed_input(*, records_by_id, decision_event_ref):
        pair = read(records_by_id=records_by_id, decision_event_ref=decision_event_ref)
        record = records_by_id[pair.input_evidence_ref]
        if record["cycle_id"] == cycles[index]["ddo_capture"]["cycle_id"]:
            record["producer_input_fields"]["time_exit_signal"]["reason_code"] = (
                "time_exit_not_applicable"
            )
        return pair

    with patch.object(verifier, "require_current_double_play_bundle_v1", changed_input):
        result = verify_wallclock_evidence_bundle_v1(
            evidence_root=root, select_first_typed_shadow_decision=True
        )
    assert "DDO_SHADOW_TIME_EXIT_MISMATCH" in result.ddo_readback["blockers"]
    assert not result.typed_ddo_requirement_met and result.selected_shadow_decision is None


def check_prepared_slot4_position(root, path, assigned, row, now, incumbents):
    from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    runtime = root / "slot4-comparison"
    profile = json.loads(path.read_bytes())

    # The N5 publication is held fixed. Only the existence and activity of the
    # other runtime changes, so both executions retain identical source paths.
    def run(peer=None):
        step, cycles, state, quotes, move = prepare_ranked_entry(
            runtime, path, assigned, row, short=False, start=now, price=D("2"), move=D("0.01")
        )
        for j in range(34):
            if peer:
                peer_step, _, _, peer_quotes, peer_move = peer
                peer_quotes.now = now + j * 0.2
                peer_quotes.mark = D("2") + j * peer_move
                peer_step(j)
            quotes.now = now + j * 0.2
            quotes.mark = D("2") + (j if j < 8 else 16 - j) * move
            if j == 22:
                state.exit_policy_binding.time_exit_max_hold_seconds = 0.1
            if j == 23:
                state.exit_policy_binding.time_exit_max_hold_seconds = 3600
            step(j)
        booked = [c for c in cycles if c.get("fill_id")]
        assert len(booked) == 4, [
            (c["cycle_index"], c["intended_action"]["intent_action"]) for c in booked
        ]
        opening, reversal, closing, reentry = booked
        receipt = reversal["ranked_shadow_reversal"]
        assert receipt["opening_fill_id"] == opening["fill_id"]
        assert D(receipt["position_before_contracts"]) * D(receipt["position_after_contracts"]) < 0
        assert reversal.get("instrument_card_entry_review") is None
        assert closing["cap65_exit_producers"]["time_exit"]["triggered"]
        for c in (opening, reentry):
            assert (
                c["ranked_shadow_first_purchase"]["confirmation"]["progress"][
                    "distinct_confirmation_observation_count"
                ]
                >= 2
            )
        first = opening["ranked_shadow_first_purchase"]["entry"]
        if row["instId"] == "CSOPSKHYNIX2L-USDT-SWAP":
            assert "fill_book" in first and D(first["entry_limit_usdc"]) <= 10
            from scripts.ops.slot_economics_comparison_v1 import ShadowCosts
            from scripts.ops.slot_economics_execution_v1 import shadow_execution
            from scripts.ops.slot_economics_shadow_actions_v1 import ShadowActions

            reader = ShadowActions(4, state.session_id, opening["instrument_id"])
            costs = ShadowCosts()
            for c in booked:
                action = reader.observe(c)
                actual = shadow_execution(4, c, action)
                basis = costs.observe(c, action, actual)["basis"]
                if c is opening or c is reentry:
                    assert basis["entry_limit_usdc"] == actual["entry_limit_usdc"]
                if c is closing:
                    assert basis["exit_reason"] == "time_limit"
                assert actual["price_source"] == "BOOK_EXACT_VWAP"
                assert actual["book_digest"] and actual["fee_rounding"] == "HALF_EVEN_8DP"
                if c is opening or c is reentry:
                    assert (
                        0 < D(actual["opened_notional_usdc"]) <= D(actual["entry_limit_usdc"]) <= 10
                    )
                if c is reversal:
                    assert D(actual["replacement_capital_quote"]) > 0
                with pytest.raises(ValueError, match="B_SHADOW_EXECUTION_LANE"):
                    shadow_execution(1, c, action)
            price = D(receipt["price"])
            assert price == D(receipt["liquidity_price"]) == D(reversal["fill"]["fill_price"])
            target_base = abs(D(receipt["position_after_contracts"])) * D(
                first["base_per_contract"]
            )
            assert target_base * price * D(receipt["valuation"]["usdc_per_usdt"]) <= 10
        else:
            assert "liquidity_book" in first and "fill_book" not in first
        assert (
            opening["ranked_shadow_first_purchase"]["entry"]["slot4_position_session"]
            == state.session_id
        )
        assert closing["ranked_shadow_exit"]["opening_fill_id"] == opening["fill_id"]
        assert D(closing["ranked_shadow_exit"]["position_after_contracts"]) == 0
        assert (
            reentry["ranked_shadow_first_purchase"]["entry"]["previous_exit_fill_id"]
            == closing["fill_id"]
        )
        assert verify_full_economic_reconstruction_v2(
            cycle_ledger=cycles,
            fill_ledger=state.fill_ledger,
            final_portfolio_snapshot=state.portfolio.snapshot(),
            economic_metrics=state.portfolio.economic_metrics().to_dict(),
        ).ok
        # Compare decisions and their evidence even on cycles that produce no fill.
        causal_fields = (
            "cycle_index",
            "feature_regime",
            "intended_action",
            "instrument_card_entry_review",
            "ranked_shadow_first_purchase",
            "ranked_shadow_reversal",
            "ranked_shadow_exit",
            "fill_id",
        )
        decisions = [tuple(c.get(field) for field in causal_fields) for c in cycles]
        assert len(decisions) == 34
        return decisions, state.fill_ledger, state.portfolio.snapshot()

    source = profile["n5_source"]
    peer_lane = Path(source["topology_root"]) / "LANE_1"
    parked = root / "parked-peer-selection"
    peer_lane.rename(parked)
    try:
        solo = run()
        assert not peer_lane.exists()
    finally:
        parked.rename(peer_lane)
    runtime.rename(root / "solo-result")
    template = dict(profile, lane="LANE_1", session_id="other-shadow-session")
    del template["slot4_position_binding"]
    cfg = current_global_run_config_v1(
        template,
        topology_root=Path(source["topology_root"]),
        ranking_root=Path(source["ranking_root"]),
        universe_root=Path(source["universe_root"]),
        revision=source["repository_sha"],
    )
    other = root / "other-slot.json"
    other.write_text(json.dumps(cfg))
    peer_slot = selection.read_ranked_run_slot_v1(cfg)
    inventory = next(
        r for r in incumbents if r["instId"] == peer_slot.instrument.venue_native_inst_id
    )
    peer = prepare_ranked_entry(
        root / "other-runtime",
        other,
        peer_slot,
        dict(inventory, maxMktSz="1000", ctMult="1"),
        short=False,
        start=now,
        price=D("2"),
        move=D("0.01"),
    )
    assert run(peer) == solo
    assert peer[2].fill_ledger


def check_independent_preparation(root, source, assigned, row, now, monkeypatch):
    from hashlib import sha256
    from scripts.ops.shadow_slot1_single_run_v1 import controller, preflight, selection as single

    with monkeypatch.context() as patch:
        patch.setattr(
            controller.runner,
            "inspect_code_provenance_v1",
            lambda _: SimpleNamespace(git_sha=REPO_SHA, working_tree_status="CLEAN"),
        )
        controller.prepare_folder(root, source, "independent-prepared")
        with pytest.raises(ValueError, match="NEW_PREPARATION"):
            controller.prepare_folder(root, source, "unrelated")
    control = controller.Slot1Control(root)
    assert control.status()["status"] == control.stop()["status"] == "VORBEREITET"
    assert not control.state.exists() and not control.control.exists()
    assert control.prep["instrument"] == assigned.selection.venue_native_id
    assert {p.name for p in root.glob("LANE_*")} == {"LANE_1"}
    cfg = control.config
    original = Path(cfg["n5_source"]["topology_root"])
    hidden = original.with_name("unavailable-original-publication")
    original.rename(hidden)
    try:
        frozen = single.seed_reference(control.lane, cfg)
        assert frozen["selection_digest"] == assigned.selection.integrity_digest
        with pytest.raises(ValueError, match="SELECTION_CHANGED"):
            single.seed_reference(control.lane, dict(cfg, native_instrument_id="FOREIGN"))
    finally:
        hidden.rename(original)
    quotes = RecordedQuotes(assigned.instrument, now)
    quotes.mark = D("2")
    payloads = {
        k: (
            dict(code="0", data=[row]) if k == "inventory" else quotes.get_json(path, query).payload
        )
        for k, (path, query) in preflight.routes(assigned.instrument).items()
    }
    times = dict.fromkeys(payloads, now)
    hashes = {k: sha256(json.dumps(v).encode()).hexdigest() for k, v in payloads.items()}
    for budget, expected in (("25", True), ("0.00001", False)):
        result = preflight.assess(
            dict(cfg, shadow_entry_cost_limit_usdc=budget),
            assigned,
            payloads,
            times,
            hashes,
            now=now,
        )
        assert result["eligible"] is expected
        assert D(result["minimum_base"]) == D(result["minimum_contracts"]) * D(row["ctVal"]) * D(
            row["ctMult"]
        )
    assert ("funding" in payloads) == (row["instType"] == "SWAP" or "_UM_XPERP-" in row["instId"])


def check_slot4_booking(cycle):
    fill = cycle["fill"]
    receipt = cycle.get("ranked_shadow_reversal") or cycle.get("ranked_shadow_exit")
    if not receipt:
        receipt = cycle["ranked_shadow_first_purchase"]["entry"]
    book = receipt.get("fill_book") or receipt["liquidity_book"]
    levels = json.loads(book["body"])["data"][0]["asks" if fill["side"] == "BUY" else "bids"]
    count = left = D(fill["quantity_contracts"])
    turnover = D(0)
    for px, depth, *_ in levels:
        consumed = min(D(depth), left)
        turnover += D(px) * consumed
        left -= consumed
    assert left == 0
    assert turnover / count == D(fill["fill_price"])
    assert turnover * (D(fill["quantity"]) / count) == D(fill["notional"])
    raw_fee = D(fill["notional"]) * D("0.0002")
    assert D(receipt["slot4_execution"]["fee"]) == raw_fee
    assert D(fill["fee"]) == raw_fee.quantize(D("0.00000001"), rounding=ROUND_HALF_EVEN)
    assert (
        book["received_at_unix"]
        <= receipt["slot4_execution"]["checked_at_unix"]
        <= fill["booked_at_unix"]
    )
    assert fill["slot4_execution_digest"]


def check_slot4_depth_limits(opening, reversal):
    from hashlib import sha256
    from src.ops.ranked_shadow_first_purchase_v1 import (
        ReservationSizingBindingV1,
        _slot4_execution,
        slot4_booking_digest_v1,
    )

    entry = opening["ranked_shadow_first_purchase"]["entry"]
    native = ReservationSizingBindingV1.from_dict_v1(reversal["sizing"]).applied_input.instrument
    book = reversal["fill_book"]
    now = reversal["checked_at_unix"]
    count = D(reversal["quantity_contracts"])
    assert reversal["side"] == "SELL" and count == 250

    def depth(second):
        body = json.loads(book["body"])
        body["data"][0]["bids"] = [["2.0599", "125"], [second, "125"]]
        raw = json.dumps(body)
        return dict(book, body=raw, sha256=sha256(raw.encode()).hexdigest())

    multi = depth("2.0597")
    proof = _slot4_execution(entry, multi, native, "SELL", count, now, D(2))
    assert D(proof["price"]) == D("2.0598")
    assert D(proof["notional"]) == D("51.495")
    between = _slot4_execution(entry, depth("2.0598"), native, "SELL", count, now, D(2))
    assert D(between["price"]) == D("2.05985")
    assert D(between["notional"]) == D("51.49625")
    assert D(between["fee"]) == D("0.01029925")
    with pytest.raises(ValueError, match="INSUFFICIENT_EXECUTABLE_DEPTH"):
        _slot4_execution(entry, multi, native, "SELL", count + 1, now, D(2))
    with pytest.raises(ValueError, match="SLOT4_BOOK_SCOPE_MISMATCH"):
        _slot4_execution(dict(entry, lane_id="LANE_1"), multi, native, "SELL", count, now, D(2))
    for other, clock in ((multi, now - 1), (multi, now + 60), (book, now)):
        with pytest.raises(ValueError, match="BINDING_MISMATCH|STALE_OR_FUTURE"):
            slot4_booking_digest_v1(proof, other, clock, reversal["cycle_id"], reversal["fill_id"])


def check_six_river_switches(root, path, assigned, row, now, *, depth=None):
    """The 85 accepted marks and six N1 crossings of the December 3 RIVER comparison."""
    from unittest.mock import patch

    class RiverQuotes(RecordedQuotes):
        def get_json(self, path, query):
            if "candles" in path:
                with patch.object(self, "tick", D("0.01")):
                    return super().get_json(path, query)
            return super().get_json(path, query)

    transport = RiverQuotes(assigned.instrument, now)
    if depth is not None:
        transport.depth = depth
    observe, cycles, state, quotes, move = prepare_ranked_entry(
        root,
        path,
        assigned,
        row,
        short=False,
        start=now,
        price=D("2"),
        move=D("0.01"),
        transport=transport,
    )
    accepted = (*range(12), *range(19, 60), *range(61, 76), *range(82, 99))
    for sequence, step in enumerate(accepted):
        phase = step % 32
        offset = phase if phase <= 8 else 16 - phase if phase <= 24 else phase - 32
        quotes.now = now + step * 0.2
        quotes.mark = D("2") + offset * move
        observe(sequence)
    from src.ops.phase_9_2_wallclock_outcome_telemetry_and_verifier_completeness_binding_v1.ledger_summary_aggregator_v1 import (
        aggregate_wallclock_outcome_telemetry_from_cycles_v1,
    )

    totals = aggregate_wallclock_outcome_telemetry_from_cycles_v1(cycles)
    assert (totals.entry_fill_count, totals.reversal_fill_count, totals.productive_fill_count) == (
        1,
        6,
        7,
    )
    assert len(cycles) == 85
    booked = [c for c in cycles if c.get("fill_id")]
    assert len(set(state.portfolio.applied_fill_ids)) == len(booked) == 7
    assert [c["cycle_index"] for c in booked[1:]] == [11, 20, 36, 52, 67, 77]
    reference = json.loads(
        (REPO / "docs/ops/testbetrieb/shadow/slot-1/v1/Slot-1-Abnahme.json").read_bytes()
    )
    for cycle, expected in zip(booked[1:], reference["wechsel"], strict=True):
        r = cycle["ranked_shadow_reversal"]
        if assigned.lane_id == "LANE_4":
            assert (r["position_before_contracts"], r["position_after_contracts"]) == (
                expected["position_vorher"],
                expected["position_nachher"],
            )
        assert cycle["feature_regime"]["mark_price"] == expected["n1_mark"]
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    proof = verify_full_economic_reconstruction_v2(
        cycle_ledger=cycles,
        fill_ledger=state.fill_ledger,
        final_portfolio_snapshot=state.portfolio.snapshot(),
        economic_metrics=state.portfolio.economic_metrics().to_dict(),
    )
    assert proof.ok, proof
    if assigned.lane_id == "LANE_4":
        check_slot4_depth_limits(booked[0], booked[1]["ranked_shadow_reversal"])
        for cycle in booked:
            check_slot4_booking(cycle)
        archive = root / "slot4-booking.json"
        archive.write_text(
            json.dumps(
                dict(
                    cycle_ledger=cycles,
                    fill_ledger=state.fill_ledger,
                    final_portfolio_snapshot=state.portfolio.snapshot(),
                )
            )
        )
        assert verify_full_economic_reconstruction_v2(**json.loads(archive.read_bytes())).ok
        for n, field, wrong in (
            (11, "anchor_after", 2.0599),
            (18, "anchor_after", 1.97),
            (19, "anchor_after", 1.93),
            (35, "distance", 1.0),
            (35, "anchor_used", 2.07),
        ):
            data = json.loads(archive.read_bytes())
            truncated = data["cycle_ledger"][:n]
            truncated[-1]["ranked_shadow_position_scope"][field] = wrong
            result = verify_full_economic_reconstruction_v2(
                cycle_ledger=truncated,
                fill_ledger=[f for f in data["fill_ledger"] if f["cycle_index"] <= n],
                final_portfolio_snapshot=truncated[-1]["portfolio_snapshot"],
            )
            assert f"SLOT4_SCOPE_HISTORY_MISMATCH_{n}" in result.blockers
        for key in ("price", "notional", "fee", "contracts", "book_sha256", "schema"):
            data = json.loads(archive.read_bytes())
            data["cycle_ledger"][10]["ranked_shadow_reversal"]["slot4_execution"][key] = "0"
            assert not verify_full_economic_reconstruction_v2(**data).ok
        for key in (
            "fee_amount",
            "simulated_fill_price",
            "notional",
            "slot4_execution_digest",
            "booked_at_unix",
        ):
            data = json.loads(archive.read_bytes())
            for fill in (data["cycle_ledger"][10]["fill"], data["fill_ledger"][1]):
                fill[key] = 0
            assert not verify_full_economic_reconstruction_v2(**data).ok
    last = booked[0]
    for cycle in booked[1:]:
        receipt = cycle["ranked_shadow_reversal"]
        assert receipt["previous_fill_id"] == last["fill_id"]
        assert receipt["opening_fill_id"] == booked[0]["fill_id"]
        assert cycle.get("instrument_card_entry_review") is None
        assert D(receipt["position_after_contracts"]) * D(receipt["position_before_contracts"]) < 0
        assert abs(
            D(receipt["position_after_contracts"]) - D(receipt["position_before_contracts"])
        ) == D(cycle["fill"]["quantity_contracts"])
        last = cycle


def _check_b_action_links(assigned, opened, switched, closed, reopened):
    from copy import deepcopy
    from scripts.ops.slot_economics_shadow_actions_v1 import ShadowActions

    lane = int(assigned.lane_id[-1])

    def project(*rows, slot=lane):
        reader = ShadowActions(slot, opened["session_id"], opened["instrument_id"])
        return [reader.observe(c) for c in rows]

    with pytest.raises(ValueError, match="B_ENTRY_SCOPE_MISMATCH"):
        project(opened, slot=5 - lane)
    with pytest.raises(ValueError, match="B_POSITION_SCOPE_MISMATCH"):
        project(opened, dict(switched, session_id="other"))
    with pytest.raises(ValueError, match="B_POSITION_FILL_MISMATCH"):
        project(opened, switched, switched)
    bad = deepcopy(switched)
    bad["fill"]["reversal_decision_id"] = "foreign"
    with pytest.raises(ValueError, match="B_POSITION_REVERSAL_MISMATCH"):
        project(opened, bad)
    bad = deepcopy(closed)
    bad["cap65_exit_producers"]["time_exit"]["triggered"] = False
    with pytest.raises(ValueError, match="B_EXIT_SIGNAL_MISMATCH"):
        project(opened, switched, bad)
    bad = deepcopy(reopened)
    bad["ranked_shadow_first_purchase"]["entry"]["previous_exit_fill_id"] = opened["fill_id"]
    with pytest.raises(ValueError, match="B_POSITION_ENTRY_MISMATCH"):
        project(opened, switched, closed, bad)
    bad = deepcopy(switched)
    bad["portfolio_snapshot"]["state"]["positions"][opened["instrument_id"]]["quantity"] = "0"
    with pytest.raises(ValueError, match="B_POSITION_BALANCE_MISMATCH"):
        project(opened, bad)
    # A triggered clock on an unfilled exit does not prove a close.
    waiting = dict(
        closed,
        fill=None,
        fill_id=None,
        intended_action=dict(
            closed["intended_action"],
            intended_side="HOLD",
            intended_quantity="0",
            intent_action="NONE",
        ),
        portfolio_snapshot=switched["portfolio_snapshot"],
        ranked_shadow_exit=dict(status="BLOCKED", reason="INSUFFICIENT_DEPTH"),
    )
    action = project(opened, switched, waiting)[-1]
    assert action["requested"] == "EXIT" and action["kind"] == "BLOCKED"
    assert action["time_exit_signal"]["triggered"] and action["exit_cause"] is None
    assert D(action["closed_contracts"]) == 0


def check_prepared_position_cycle(root, path, assigned, row, now):
    from copy import deepcopy
    from src.ops.ranked_shadow_first_purchase_v1 import verify_ranked_first_purchase_v1
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    observe, cycles, state, quotes, move = prepare_ranked_entry(
        root,
        path,
        assigned,
        row,
        short=False,
        start=now,
        price=D("1.83"),
        move=D("0.01"),
    )
    for i in range(8):
        quotes.now = now + i * 0.2
        quotes.mark = D("1.83") + i * move
        observe(i)
        if state.fill_ledger:
            break
    opened_mark = quotes.mark
    for step in range(1, 15):
        quotes.now += 0.2
        quotes.mark = opened_mark - step * move
        quotes.depth = [(1, row["lotSz"])] if step < 5 else [(3, "100000")]
        observe(i + step)
        if len(state.fill_ledger) == 2:
            break
    opened, switched = [c for c in cycles if c.get("fill")]
    reversal = switched["ranked_shadow_reversal"]
    assert reversal["opening_fill_id"] == opened["fill_id"]
    assert D(reversal["position_before_contracts"]) > 0 > D(reversal["position_after_contracts"])
    assert D(reversal["quantity_contracts"]) == D(reversal["position_before_contracts"]) - D(
        reversal["position_after_contracts"]
    )
    assert switched.get("instrument_card_entry_review") is None
    blocked_net = [
        c for c in cycles if (c.get("ranked_shadow_reversal") or {}).get("status") == "BLOCKED"
    ]
    assert blocked_net and all(c["fill"] is None for c in blocked_net)
    # A genuine time exit takes precedence, even on an opposing mark.
    state.exit_policy_binding.time_exit_max_hold_seconds = 0.1
    quotes.now += 0.2
    quotes.mark += move * 4
    observe(i + step + 1)
    state.exit_policy_binding.time_exit_max_hold_seconds = 3600
    for offset in range(2, 10):
        quotes.now += 0.2
        quotes.mark -= move
        observe(i + step + offset)
        if len(state.fill_ledger) == 4:
            break
    _, _, closed, reopened = [c for c in cycles if c.get("fill")]
    assert verify_ranked_first_purchase_v1(opened) and verify_ranked_first_purchase_v1(reopened)
    first, again = [c["ranked_shadow_first_purchase"] for c in (opened, reopened)]
    assert (
        first["entry"]["n5_assignment"] == again["entry"]["n5_assignment"] == assigned.reference()
    )
    assert first["confirmation"]["progress"]["distinct_confirmation_observation_count"] >= 2
    assert again["confirmation"]["progress"]["distinct_confirmation_observation_count"] >= 2
    assert again["entry"]["entry_action"] == "REENTRY"
    assert again["entry"]["previous_exit_fill_id"] == closed["fill_id"]
    assert closed["ranked_shadow_exit"]["opening_fill_id"] == opened["fill_id"]
    assert D(closed["ranked_shadow_exit"]["position_after_contracts"]) == 0
    assert opened["fill"]["side"] == "BUY" and reopened["fill"]["side"] == "SELL"
    assert D(first["capacity"]["entry_limit_usdc"]) == 25
    assert 0 < D(again["capacity"]["entry_limit_usdc"]) < 25
    assert closed["cap65_exit_producers"]["time_exit"]["triggered"]
    from scripts.ops.slot_economics_shadow_actions_v1 import ShadowActions

    reader = ShadowActions(int(assigned.lane_id[-1]), opened["session_id"], opened["instrument_id"])
    actions = [reader.observe(c) for c in cycles]
    assert [a["kind"] for a in actions if a["fill_id"]] == [
        "ENTRY",
        "NET_REVERSAL",
        "CLOSE",
        "REENTRY",
    ]
    blocks = [a for a in actions if a["kind"] == "BLOCKED" and a["requested"] == "REVERSAL"]
    assert len(blocks) == len(blocked_net)
    for action, failed in zip(blocks, blocked_net, strict=True):
        assert action["block_reasons"] == [failed["ranked_shadow_reversal"]["reason"]]
        assert action["before_contracts"] == action["after_contracts"]
        assert action["previous_fill_id"] == opened["fill_id"] and not action["fill_id"]
    close = next(a for a in actions if a["kind"] == "CLOSE")
    assert close["exit_cause"]["reason_code"] == "time_limit"
    assert close["time_exit_clock"]["max_hold_seconds"] == 0.1
    assert close["opening_fill_id"] == opened["fill_id"]
    assert close["previous_fill_id"] == switched["fill_id"]
    _check_b_action_links(assigned, opened, switched, closed, reopened)
    assert reopened["cycle_index"] >= closed["cycle_index"] + 2
    for c in (opened, closed, reopened):
        f = c["fill"]
        mark, qty = D(f["mark_price"]), D(f["quantity"])
        assert (f["quantity_unit"], f["quote_currency"], f["settlement_currency"]) == (
            assigned.instrument.base_currency,
            assigned.instrument.quote_currency,
            assigned.instrument.settlement_currency,
        )
        assert qty == D(f["quantity_contracts"]) * D(row["ctVal"]) * D(row["ctMult"])
        if assigned.lane_id == "LANE_4":
            check_slot4_booking(c)
        else:
            assert D(f["fill_price"]) == mark * (D("1.0001") if f["side"] == "BUY" else D("0.9999"))
            assert D(f["fee"]) == D(f["fill_price"]) * qty * D("0.0002")

    def verify(records):
        return verify_full_economic_reconstruction_v2(
            cycle_ledger=records,
            fill_ledger=state.fill_ledger,
            final_portfolio_snapshot=state.portfolio.snapshot(),
            economic_metrics=state.portfolio.economic_metrics().to_dict(),
        )

    proof = verify(cycles)
    assert proof.ok, proof
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

    # Entry is still flat at evaluation. Reversal evaluates the old side before
    # booking the opposite one. A due close must not be relabelled as a switch.
    for original, reason in (
        (opened, "time_exit_not_applicable"),
        (cycles[opened["cycle_index"]], "time_exit_not_due"),
        (switched, "time_exit_not_due"),
        (closed, "time_limit"),
        (reopened, "time_exit_not_applicable"),
    ):
        index = original["cycle_index"]
        assert original["cap65_exit_producers"]["time_exit"]["reason_code"] == reason
        for field, value in (
            ("reason_code", "time_exit_not_due" if reason != "time_exit_not_due" else "time_limit"),
            ("triggered", reason != "time_limit"),
            ("producer_owner", "foreign"),
            ("inputs_digest", "0" * 64),
            ("evaluation_bound", 1),
        ):
            altered = deepcopy(original)
            bundle = altered["cap65_exit_producers"]
            bundle["time_exit"][field] = value
            # Even a recomputed bundle digest cannot replace the original inputs.
            bundle["producers_digest"] = canonical_digest_v1(dict(bundle, producers_digest=""))
            bad = list(cycles)
            bad[index - 1] = altered
            assert f"RANKED_SHADOW_TIME_EXIT_MISMATCH_{index}" in verify(bad).blockers, field
    for owner in (None, "intended_action"):
        bad = deepcopy(cycles)
        index = closed["cycle_index"]
        row = bad[index - 1]
        reasons = (row[owner] if owner else row)["reason_codes"]
        reasons[reasons.index("time_limit")] = "time_exit_not_due"
        assert f"RANKED_SHADOW_TIME_EXIT_MISMATCH_{index}" in verify(bad).blockers
    for key in ("max_hold_seconds", "evaluated_at_unix"):
        bad = deepcopy(cycles)
        index = switched["cycle_index"]
        bad[index - 1]["ranked_shadow_time_exit_clock"][key] += 1
        assert f"RANKED_SHADOW_TIME_EXIT_MISMATCH_{index}" in verify(bad).blockers
    assert verify(cycles).ok
    for key in ("position_after_contracts", "previous_fill_id", "distance", "liquidity_price"):
        bad = deepcopy(cycles)
        bad[switched["cycle_index"] - 1]["ranked_shadow_reversal"][key] = "0"
        assert not verify(bad).ok, key
    bad = deepcopy(cycles)
    bad[closed["cycle_index"] - 1]["ranked_shadow_exit"]["opening_fill_id"] = "foreign"
    assert not verify(bad).ok
    for field in ("quote_currency", "settlement_currency", "quantity_unit", "quantity_contracts"):
        bad = deepcopy(cycles)
        bad[closed["cycle_index"] - 1]["fill"][field] = "0"
        assert not verify(bad).ok, field
    bad = deepcopy(cycles)
    bad[reopened["cycle_index"] - 1]["ranked_shadow_first_purchase"]["budget"][
        "available_amount"
    ] = "25"
    assert not verify(bad).ok
    return cycles


def test_pieverse_book_uses_grid_from_renewed_admission(tmp_path, monkeypatch):
    from src.ops import ranked_slot_run_source_v1 as slots

    scope = next(s for s in RANKED_SWAP_SCOPES if s.native_id == "PIEVERSE-USDT-SWAP")
    row = dict(_perp(scope.native_id, base=scope.base), tickSz="0.0001", lotSz="1", minSz="1")
    config, original = ranked_config(tmp_path, monkeypatch, row, scope)
    instrument = replace(original.instrument, lot_size="0.1", minimum_order_size="0.1")
    admission = replace(original, instrument=instrument, universe_id="renewed-universe")
    monkeypatch.setattr(slots, "read_ranked_run_slot_v1", lambda config: original)
    monkeypatch.setattr(slots, "read_shadow_entry_admission_v1", lambda config, slot: admission)
    slot = slots.read_ranked_shadow_profile_v1(config, scope, "ranked-test")
    assert slot.reference() == original.reference()
    quotes = RecordedQuotes(instrument, OBSERVED_UNIX)
    quotes.mark = D("3.409")
    quotes.depth = [(1, "1.5")]
    with pytest.raises(ValueError, match="ZKP_PAPER_BOOK_DEPTH_OR_GRID_INVALID"):
        collect_ranked_swap_observation_v1(
            original, tmp_path / "historical-grid", lambda: quotes.now, transport=quotes
        )
    market = collect_ranked_swap_observation_v1(
        slot, tmp_path / "accepted", lambda: quotes.now, transport=quotes
    )
    assert market.book.asks[0][1] == D("1.5")
    quotes.depth = [(1, "1.55")]
    with pytest.raises(ValueError, match="ZKP_PAPER_BOOK_DEPTH_OR_GRID_INVALID"):
        collect_ranked_swap_observation_v1(
            slot, tmp_path / "rejected", lambda: quotes.now, transport=quotes
        )


@pytest.mark.parametrize("short", [False, True], ids=["long", "short"])
@pytest.mark.parametrize(
    "scope,fault",
    [
        pytest.param(scope, fault, id=f"{scope.native_id}-{fault}")
        for scope in RANKED_SWAP_SCOPES
        for fault in (
            None,
            "selection",
            "stale",
            "hold",
            "ten",
            "below_minimum",
            "zero",
            "before_selection",
            "thin",
            "other_book",
        )
        if fault not in {"thin", "other_book"} or scope.native_id == "CSOPSKHYNIX2L-USDT-SWAP"
    ],
)
@historical_slot_scenario()
def test_ranked_analytical_first_purchase(tmp_path, monkeypatch, scope, short, fault):
    row = dict(
        _perp(scope.native_id, base=scope.base, ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    if fault in {"ten", "below_minimum", "zero"}:
        cfg = json.loads(config.read_bytes())
        cfg["shadow_entry_cost_limit_usdc"] = {"ten": "10", "below_minimum": "0.60", "zero": "0"}[
            fault
        ]
        config.write_text(json.dumps(cfg))
    cycles, state, requests = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=OBSERVED_UNIX - 6 if fault == "before_selection" else OBSERVED_UNIX,
        price=D("2.00"),
        fault=fault,
    )
    purchases = [
        c["ranked_shadow_first_purchase"] for c in cycles if c.get("ranked_shadow_first_purchase")
    ]
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    if scope.base in {"UP", "PIEVERSE"} and fault in {"below_minimum", "zero", "before_selection"}:
        # The published card already excludes an unaffordable minimum lot before confirmation.
        assert (
            not cycles
            and not requests
            and state.card_confirmation is None
            and not state.fill_ledger
        )
        assert bool(list(tmp_path.rglob("versions/*/market.json"))) == (fault != "before_selection")
        return
    proof = verify_full_economic_reconstruction_v2(
        cycle_ledger=cycles,
        fill_ledger=state.fill_ledger,
        final_portfolio_snapshot=state.portfolio.snapshot(),
        economic_metrics=state.portfolio.economic_metrics().to_dict(),
    )
    assert proof.ok, proof.blockers
    totals = outcome_totals(cycles)
    assert totals.entry_fill_count == totals.productive_fill_count == len(state.fill_ledger)
    assert totals.terminal_outcome_counts.get("ENTRY_FILL", 0) == len(state.fill_ledger)
    if fault == "hold":
        assert not requests and not state.fill_ledger and not state.ranked_confirmed_entry_budget
        return
    if fault == "before_selection":
        assert len(purchases) == 1
        assert purchases[0]["reason_codes"] == ["SHADOW_ENTRY_SELECTION_NOT_YET_OBSERVED"]
        assert (
            not requests and not state.fill_ledger and state.ranked_confirmed_entry_budget is None
        )
        return
    assert len(purchases) == requests == 1, [(p["status"], p["reason_codes"]) for p in purchases]
    purchase = purchases[0]
    if fault and fault != "ten":
        assert purchase["status"] == "BLOCKED" and purchase["reason_codes"]
        if fault == "thin":
            assert purchase["reason_codes"] == ["SHADOW_FIRST_PURCHASE_MINIMUM_LOT_NOT_ADMITTED"]
        if fault == "other_book":
            assert purchase["reason_codes"] == ["SHADOW_FIRST_PURCHASE_BOOK_SOURCE_MISMATCH"]
        assert not state.fill_ledger and state.ranked_confirmed_entry_budget is None
        return
    assert purchase["status"] == "FILLED", purchase["reason_codes"]
    assert len(state.fill_ledger) == 1
    fill = state.fill_ledger[0]
    entry = purchase["entry"]
    assert entry == state.ranked_confirmed_entry_budget
    assert entry["lane_id"] == scope.lane_id and entry["venue_native_id"] == scope.native_id
    assert entry["direction"] == ("short" if short else "long")
    assert entry["first_purchase_side"] == fill["side"] == ("SELL" if short else "BUY")
    assert D(fill["quantity_contracts"]) * 2 == D(fill["quantity"])
    assert (
        D(entry["nominal_usdc"])
        == D(entry["nominal_usdt"]) * D(purchase["valuation"]["usdc_per_usdt"])
        < 25
    )
    if fault == "ten":
        assert (
            D(entry["nominal_usdc"]) <= 10 and D(purchase["capacity"]["slot_available_usdc"]) == 25
        )
    assert purchase["budget"]["reserved_amount"] is None
    position = selection.observe_ranked_shadow_positions_v1(
        state, assignment, session_id=state.session_id, now=OBSERVED_UNIX + 2
    )
    assert position.positions[0].signed_quantity == (-1 if short else 1) * D(
        entry["quantity_contracts"]
    )
    from copy import deepcopy
    from src.ops.ranked_shadow_first_purchase_v1 import verify_ranked_first_purchase_v1

    cycle = deepcopy(next(c for c in cycles if c.get("fill")))
    assert cycle["intended_action"]["intent_action"] == "FIRST_PURCHASE"
    assert classify_intent_bucket_v1(cycle) == "ENTRY"
    assert project_terminal_outcome_class_v1(cycle) == "ENTRY_FILL"
    assert matching_terminal_outcome_predicates_v1(cycle) == ["ENTRY_FILL"]
    if fault is None:
        _check_invalid_shadow_purchase(cycle)

    if scope.native_id == "CSOPSKHYNIX2L-USDT-SWAP":
        mark = D(fill["mark_price"])
        tick = D(assignment.instrument.tick_size)
        count = D(fill["quantity_contracts"])
        ticks = D(1)
        if fault == "ten":
            assert count > D("0.5")
            ticks = (D("0.5") + (count - D("0.5")) * 4) / count
            assert 1 < ticks < 4
        expected = ((mark / tick) + (-ticks if short else ticks)).to_integral_value(
            rounding=ROUND_FLOOR if short else ROUND_CEILING
        ) * tick
        assert D(fill["fill_price"]) == D(entry["opening_book_usdt_per_base"]) == expected
        assert state.portfolio.model.state.positions[scope.canonical_id].avg_entry_price == expected
        notional = count * 2 * expected
        fee = notional * state.portfolio.model.params.fee_rate_bps / 10000
        assert D(fill["notional"]) == notional and D(fill["fee"]) == fee
        assert (
            (notional + fee) * D(purchase["valuation"]["usdc_per_usdt"])
            <= D(entry["entry_limit_usdc"])
            == 10
        )
        for key in ("fill_price", "fee_amount"):
            changed = deepcopy(cycle)
            changed["fill"][key] = "0"
            assert not verify_ranked_first_purchase_v1(changed)
        changed = deepcopy(cycle)
        changed["ranked_shadow_first_purchase"]["entry"]["fill_book"]["body"] += " "
        assert not verify_ranked_first_purchase_v1(changed)
        changed_ledger = [dict(fill, fee="0")]
        assert not verify_full_economic_reconstruction_v2(
            cycle_ledger=cycles,
            fill_ledger=changed_ledger,
            final_portfolio_snapshot=state.portfolio.snapshot(),
            economic_metrics=state.portfolio.economic_metrics().to_dict(),
        ).ok
    else:
        assert "fill_book" not in entry
        slip = state.portfolio.model.params.slippage_bps / 10000
        assert D(fill["fill_price"]) == D(fill["mark_price"]) * (1 - slip if short else 1 + slip)
    cycle["ranked_shadow_first_purchase"]["entry"]["nominal_usdc"] = "0.01"
    assert not verify_ranked_first_purchase_v1(cycle)


@pytest.mark.parametrize("short", [False, True], ids=["long", "short"])
@pytest.mark.parametrize("thin", [False, True], ids=["executable", "below-minimum"])
def test_slot4_position_anchor_requires_booked_opening(tmp_path, monkeypatch, short, thin):
    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == "CSOPSKHYNIX2L")
    row = dict(
        _perp(scope.native_id, base=scope.base, ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    step, _, state, quotes, move = prepare_ranked_entry(
        tmp_path, config, assignment, row, short=short, start=OBSERVED_UNIX, price=D("2")
    )
    quotes.depth = [(1, "0.1" if thin else "1000")]
    direction = "short" if short else "long"
    for index in range(8):
        quotes.now = OBSERVED_UNIX + index * 0.2
        quotes.mark = D("2") + (-1 if short else 1) * index * move
        cycle = step(index).bridge_cycle
        purchase = (cycle or {}).get("ranked_shadow_first_purchase")
        if purchase:
            break
        assert state.card_position_scope is None and not state.fill_ledger
    else:
        pytest.fail("Slot 4 never reached the opening decision")

    assert cycle["decision_outcome"] == f"enter_{direction}"
    progress = purchase["confirmation"]["progress"]
    assert progress["assessment_state"] == "confirmed"
    assert progress["distinct_confirmation_observation_count"] >= 2
    positions = selection.observe_ranked_shadow_positions_v1(
        state, assignment, session_id=state.session_id, now=quotes.now
    ).positions
    if thin:
        assert purchase["status"] == "BLOCKED"
        assert purchase["reason_codes"] == ["SHADOW_FIRST_PURCHASE_MINIMUM_LOT_NOT_ADMITTED"]
        assert cycle["fill"] is None and not state.fill_ledger
        assert state.card_position_scope is None and not any(p.signed_quantity for p in positions)
    else:
        assert purchase["status"] == "FILLED"
        fill = cycle["fill"]
        assert state.fill_ledger == [fill] and fill["side"] == ("SELL" if short else "BUY")
        assert positions[0].signed_quantity == (-1 if short else 1) * D(fill["quantity_contracts"])
        assert D(fill["fill_price"]) != D(fill["mark_price"])
        assert state.card_position_scope.anchor_price == float(fill["fill_price"])


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize(
    "fault", ["trade-gap", "wrong-mark-minute", "missing-fx", "stale-fx", "foreign-window", None]
)
@historical_slot_scenario()
def test_ranked_card_sources_gate_first_confirmation(tmp_path, monkeypatch, base, fault):
    from hashlib import sha256
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_url_allowed_v1,
    )

    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == base)
    row = dict(
        _perp(scope.native_id, base=base, ct_val="2"), maxMktSz="1000", lotSz="0.1", minSz="0.2"
    )
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)

    class CardQuotes(RecordedQuotes):
        def get_json(self, path, query):
            response = super().get_json(path, query)
            assert not assert_url_allowed_v1(response.url, venue_instrument_id=scope.native_id)
            if path.endswith("/candles") and fault == "trade-gap":
                response.payload["data"].pop(3)
            elif path.endswith("mark-price-candles") and fault == "wrong-mark-minute":
                response.payload["data"].pop(0)
            elif query["instId"] == "USDC-USDT" and fault == "missing-fx":
                response.payload["data"] = []
            elif query["instId"] == "USDC-USDT" and fault == "stale-fx":
                response.payload["data"][0]["ts"] = str(int((self.now - 60) * 1000))
            elif path.endswith("/candles") and fault == "foreign-window":
                response.url = response.url.replace(scope.native_id, "OTHER-USDT-SWAP")
            response.body = json.dumps(response.payload).encode()
            return response

    quotes = CardQuotes(assignment.instrument, OBSERVED_UNIX)
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=False,
        start=OBSERVED_UNIX,
        price=D("2"),
        transport=quotes,
    )
    if fault:
        assert not cycles and state.card_confirmation is None and not state.fill_ledger
        assert not list(tmp_path.rglob("card-inputs.json"))
        return
    assert state.fill_ledger
    assert quotes.card_requests.count("/api/v5/market/candles") == 1
    assert quotes.card_requests.count("/api/v5/market/history-mark-price-candles") == 1
    reviewed = [c["ranked_card_inputs"] for c in cycles if "ranked_card_inputs" in c]
    assert len(reviewed) >= 2
    for proof in reviewed:
        assert proof["assignment"] == assignment.reference()
        assert proof["session_id"] == state.session_id
        assert D(proof["usdc_per_usdt"]) == D(1) / D(quotes.usdt_per_usdc)
        assert proof["finalized_close_count"] == 100
        assert (
            proof["mark_event_unix"] <= proof["fx"]["received_at_unix"] <= proof["reviewed_at_unix"]
        )
        directory = tmp_path / state.session_id / proof["window_directory"]
        for label, receipt in proof["windows"].items():
            assert receipt["query"]["instId"] == scope.native_id
            assert (
                sha256((directory / (label + ".json")).read_bytes()).hexdigest()
                == receipt["sha256"]
            )


def _check_invalid_shadow_purchase(cycle):
    from copy import deepcopy
    from src.ops.phase_9_2_wallclock_outcome_telemetry_and_verifier_completeness_binding_v1.outcome_completeness_verifier_v1 import (
        assert_summary_internal_invariants_v1,
    )

    for owner, key, value in (
        (None, "soph_simulated_first_purchase", {"status": "FILLED"}),
        (None, "ranked_shadow_reversal", {"status": "FILLED"}),
        (None, "ranked_shadow_exit", {"status": "FILLED"}),
        (None, "live_authorized", True),
        (None, "orders_authorized", True),
        (None, "execution_class", "PAPER"),
        (None, "ranked_shadow_first_purchase", None),
        ("ranked_shadow_first_purchase", "status", "BLOCKED"),
        ("ranked_shadow_first_purchase", "lane_id", "LANE_2"),
        ("ranked_shadow_first_purchase", "fill_id", "foreign"),
        ("intended_action", "intent_id", "foreign"),
        ("intended_action", "safety_blocked", True),
        ("intended_action", "intended_quantity_unit", "CONTRACTS"),
        ("intended_action", "quantity_source", "foreign"),
        ("intended_action", "intent_action", "REENTRY"),
        ("fill", "session_id", "foreign"),
        ("fill", "decision_id", "foreign"),
        ("fill", "quantity_contracts", "0"),
        ("fill", "opening_envelope_digest", "foreign"),
    ):
        changed = deepcopy(cycle)
        (changed[owner] if owner else changed)[key] = value
        assert classify_intent_bucket_v1(changed) == "NONE", (owner, key)
        assert matching_terminal_outcome_predicates_v1(changed) == ["SIMULATED_FILL_OTHER"]
        assert project_terminal_outcome_class_v1(changed) == "SIMULATED_FILL_OTHER"
        assert "FILL_COUNT_SUM_MISMATCH" in assert_summary_internal_invariants_v1(
            outcome_totals([changed])
        )
    missing = dict(cycle, fill=None, fill_id=None)
    assert classify_intent_bucket_v1(missing) == "NONE"
    assert outcome_totals([missing]).entry_intent_count == 0


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@historical_slot_scenario()
def test_ranked_card_window_rolls_on_next_closed_minute(tmp_path, monkeypatch, base):
    from src.ops.ranked_swap_shadow_observation_v1 import prepare_ranked_card_inputs_v1

    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == base)
    row = _perp(scope.native_id, base=base)
    _, slot = ranked_config(tmp_path, monkeypatch, row, scope)
    now = int(OBSERVED_UNIX // 60) * 60 + 59
    quotes = RecordedQuotes(slot.instrument, now)
    quotes.mark = D("2.00")
    entry = SimpleNamespace(
        assignment=slot,
        transport=quotes,
        reconciliation_root=tmp_path / "reconciliation",
        clock=lambda: quotes.now,
        card_window=None,
    )
    receipts = []
    # The second receipt rounds UP when rendered as UTC microseconds.
    for step in (0, 0.2000005, 1):
        quotes.now = now + step
        market = collect_ranked_swap_observation_v1(
            slot, tmp_path / "ranked-test" / str(step), entry.clock, transport=quotes
        )
        receipt = prepare_ranked_card_inputs_v1(entry, market, "ranked-test")
        receipts.append(receipt)
    first, same, advanced = receipts
    assert same["windows"] == first["windows"]
    assert advanced["c1_open_unix"] == first["c1_open_unix"] + 60
    assert advanced["window_directory"] != first["window_directory"]
    assert (
        quotes.card_requests.count("/api/v5/market/candles")
        == quotes.card_requests.count("/api/v5/market/history-mark-price-candles")
        == 2
    )
    assert quotes.card_requests.count("fx") == 3

    # A changed raw receipt can have the same UTC text.
    from math import inf, nextafter
    from src.ops.ranked_shadow_first_purchase_v1 import _retained_book

    assert _retained_book(market)["received_at_unix"] == market.book_acquired_unix
    changed = replace(market, book_acquired_unix=nextafter(market.book_acquired_unix, inf))
    assert changed.book_acquired_at_utc == market.book_acquired_at_utc
    with pytest.raises(ValueError, match="SHADOW_FIRST_PURCHASE_BOOK_SOURCE_MISMATCH"):
        _retained_book(changed)

    (market.receipt_path.parent / "mark-candles.json").write_bytes(b"{}")
    quotes.now += 0.2
    following = collect_ranked_swap_observation_v1(
        slot, tmp_path / "ranked-test" / "following", entry.clock, transport=quotes
    )
    with pytest.raises(ValueError, match="SHADOW_CARD_WINDOW_SOURCE_CHANGED"):
        prepare_ranked_card_inputs_v1(entry, following, "ranked-test")
    assert not (following.receipt_path.parent / "card-inputs.json").exists()


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize("short", [False, True], ids=["long-long", "short-short"])
@pytest.mark.parametrize(
    "fault", ["previous-version", "side-withheld", "market-replaced", "missing-review"]
)
@historical_slot_scenario()
def test_ranked_confirmation_requires_this_published_card(
    tmp_path, monkeypatch, base, short, fault
):
    from src.ops import master_v2_card_precheck_v1 as owner
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == base)
    row = dict(_perp(scope.native_id, base=base), maxMktSz="1000")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    original = owner.review_entry_cards_v1
    observations, versions, interrupted = [], [], []
    side = "SELL" if short else "BUY"

    def review(cards, *, now):
        result = original(cards, now=now)
        card = cards[scope.lane_id]
        checked = result[scope.lane_id]
        assert "card_version" in checked, checked
        versions.append(checked["card_version"])
        # Intervene on the mark that would otherwise complete the two hits.
        if observations and observations[-1][1] == 1 and not interrupted:
            interrupted.append(len(observations))
            if fault == "missing-review":
                return {}
            if fault == "previous-version":
                checked["card_version"] = versions[-2]
            elif fault == "side-withheld":
                checked["sides"][side]["eligible"] = False
            else:
                (card.root / "latest.json").write_bytes(
                    (card.root / "versions" / versions[-2] / "market.json").read_bytes()
                )
        return result

    monkeypatch.setattr(owner, "review_entry_cards_v1", review)
    cycles, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=OBSERVED_UNIX,
        price=D("2"),
        observations=observations,
    )
    (index,) = interrupted
    blocked, count = observations[index]
    assert blocked.bridge_cycle is None and blocked.labels["deferred_card"] and count == 0
    assert observations[index + 1][1] == 1
    filled = observations[index + 2][0].bridge_cycle
    assert filled["fill"]["side"] == side and len(state.fill_ledger) == 1
    assert len(set(versions)) == len(versions)
    for index in (index - 1, index + 1, index + 2):
        cycle = observations[index][0].bridge_cycle
        checked = cycle["instrument_card_entry_review"]
        assert checked["card_version"] == versions[index]
        assert checked["opening_order_side"] == side and checked["sides"][side]["eligible"]
        path = (
            tmp_path
            / state.session_id
            / "instrument-cards"
            / scope.lane_id
            / "versions"
            / versions[index]
            / "market.json"
        )
        body = json.loads(path.read_bytes())["body"]
        assert canonical_digest_v1(dict(body, version=None)) == versions[index]
        assert body["market"]["inputs"] == cycle["ranked_card_inputs"]
        assert body["original_n5_assignment"] == assignment.reference()


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize("short", [False, True], ids=["long-long", "short-short"])
@historical_slot_scenario()
def test_ranked_one_sided_card_blocks_only_unaffordable_direction(
    tmp_path, monkeypatch, base, short
):
    scope = next(scope for scope in RANKED_SWAP_SCOPES if scope.base == base)
    row = dict(_perp(scope.native_id, base=base, ct_val="2"), maxMktSz="1000", lotSz="1", minSz="1")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)

    config.write_text(
        json.dumps(dict(json.loads(config.read_bytes()), shadow_entry_cost_limit_usdc="4.12"))
    )

    class AsymmetricFunding(RecordedQuotes):
        def get_json(self, path, query):
            response = super().get_json(path, query)
            if path.endswith("/funding-rate"):
                # The native lot fits the nominal budget. Only the tested side's
                # funding allowance exceeds the original entry cost limit.
                funding = response.payload["data"][0]
                funding["minFundingRate" if short else "maxFundingRate"] = (
                    "-0.1" if short else "0.1"
                )
                response.body = json.dumps(response.payload).encode()
            return response

    observations = []
    _, state, _ = exercise_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=OBSERVED_UNIX,
        price=D("2"),
        transport=AsymmetricFunding(assignment.instrument, OBSERVED_UNIX),
        observations=observations,
    )
    side, other = ("SELL", "BUY") if short else ("BUY", "SELL")
    denials = [
        out.labels["deferred_card"] for out, _ in observations if "deferred_card" in out.labels
    ]
    assert denials
    for denial in denials:
        assert denial["card_version"] and denial["sides"][other]["eligible"]
        assert not denial["sides"][side]["eligible"]
    assert not any(count for _, count in observations) and not state.fill_ledger


class RedeliveredMark(RecordedQuotes):
    repeat_mark = False

    def get_json(self, path, query):
        response = super().get_json(path, query)
        if path.endswith("/mark-price"):
            if self.repeat_mark:
                response.body = self.last_mark_body
                response.payload = json.loads(response.body)
            else:
                self.last_mark_body = response.body
        return response


@pytest.mark.parametrize("short", [False, True], ids=["long-long", "short-short"])
@pytest.mark.parametrize("waiting", ["waiting-card", "invalid-card", "duplicate-mark"])
@historical_slot_scenario()
def test_waiting_up_allows_pieverse_entry_then_resumes(tmp_path, monkeypatch, short, waiting):
    """Interleave real bridge cycles from two ranked Shadow sessions on one event clock."""
    assignments = {}
    lanes = {}
    for base in ("UP", "PIEVERSE"):
        scope = next(s for s in RANKED_SWAP_SCOPES if s.base == base)
        root = tmp_path / base
        root.mkdir()
        row = dict(_perp(scope.native_id, base=base), maxMktSz="1000")
        config, assignment = ranked_config(root, monkeypatch, row, scope)
        config.write_text(json.dumps(dict(json.loads(config.read_bytes()), session_id=base)))
        assignments[scope.lane_id] = assignment
        lanes[base] = prepare_ranked_entry(
            root,
            config,
            assignment,
            row,
            short=short,
            start=OBSERVED_UNIX,
            price=D("2"),
            transport=RedeliveredMark(assignment.instrument, OBSERVED_UNIX)
            if base == "UP"
            else None,
        )
    monkeypatch.setattr(selection, "read_ranked_run_slot_v1", lambda cfg: assignments[cfg["lane"]])
    up_transport = lanes["UP"][3]
    get_quote = up_transport.get_json
    block_fx = waiting == "invalid-card"

    def up_quote(path, query):
        reply = get_quote(path, query)
        if block_fx and query["instId"] == "USDC-USDT":
            reply.payload["data"] = []
            reply.body = json.dumps(reply.payload).encode()
        return reply

    monkeypatch.setattr(up_transport, "get_json", up_quote)
    sequences = {"UP": 0, "PIEVERSE": 0}
    side = "SELL" if short else "BUY"

    def step(base, price_steps):
        observe, _, _, transport, move = lanes[base]
        transport.now = OBSERVED_UNIX + sum(sequences.values()) * 0.2
        transport.mark = D("2") + (-1 if short else 1) * price_steps * move
        index = sequences[base]
        sequences[base] += 1
        return observe(index)

    def hits(base):
        carrier = lanes[base][2].card_confirmation
        if carrier is None:
            return 0
        state = carrier.bear_confirmation_state if short else carrier.bull_confirmation_state
        return state.distinct_confirmation_observation_count

    up_price_steps = 0
    if waiting == "duplicate-mark":
        for up_price_steps in range(8):
            first = step("UP", up_price_steps).bridge_cycle
            if first and first.get("ranked_first_hit"):
                break
        else:
            pytest.fail("UP did not reach its first confirmation")
        up_transport.repeat_mark = True
        first_confirmation = lanes["UP"][2].card_confirmation.to_dict()
        latest = tmp_path / "UP/UP/instrument-cards/LANE_1/latest.json"
        first_card = latest.read_bytes()

    for j in range(8):
        up_out = step("UP", up_price_steps)
        if waiting == "duplicate-mark":
            assert up_out.bridge_cycle is None
            assert "duplicate" in up_out.labels["deferred_card"]["reasons"][0]
            assert hits("UP") == 1
            assert lanes["UP"][2].card_confirmation.to_dict() == first_confirmation
            assert latest.read_bytes() == first_card
        elif block_fx:
            assert hits("UP") == 0
            assert up_out.bridge_cycle is None and up_out.labels["deferred_card"]
        else:
            assert hits("UP") == 0
            review = up_out.bridge_cycle["instrument_card_entry_review"]
            assert review["sides"][side]["eligible"]
        assert not lanes["UP"][2].fill_ledger
        previous_hits = hits("PIEVERSE")
        pieverse_out = step("PIEVERSE", j)
        if lanes["PIEVERSE"][2].fill_ledger:
            assert previous_hits == 1
            break
    else:
        pytest.fail("PIEVERSE did not open while UP waited")

    assert sequences["UP"] >= 3
    assert pieverse_out.bridge_cycle["fill"]["side"] == side
    pieverse_state = lanes["PIEVERSE"][2]
    pieverse_before = json.dumps(
        [pieverse_state.fill_ledger, pieverse_state.portfolio.snapshot()], sort_keys=True
    )
    block_fx = False
    up_transport.repeat_mark = False
    for j in range(1, 8):
        previous_hits = hits("UP")
        up_out = step("UP", up_price_steps + j)
        if waiting == "duplicate-mark":
            assert j == 1 and up_out.bridge_cycle["fill"]["side"] == side
        if lanes["UP"][2].fill_ledger:
            assert previous_hits == 1
            break
    else:
        pytest.fail("UP did not resume after PIEVERSE opened")

    assert up_out.bridge_cycle["fill"]["side"] == side
    assert (
        json.dumps(
            [pieverse_state.fill_ledger, pieverse_state.portfolio.snapshot()], sort_keys=True
        )
        == pieverse_before
    )
    for base, out in (("UP", up_out), ("PIEVERSE", pieverse_out)):
        state = lanes[base][2]
        assert len(state.fill_ledger) == 1
        cycle = out.bridge_cycle
        inputs = cycle["ranked_card_inputs"]
        lane = cycle["instrument_card_entry_review"]["lane_id"]
        assert inputs["session_id"] == base
        assert inputs["assignment"] == assignments[lane].reference()
        version = cycle["instrument_card_entry_review"]["card_version"]
        record = (
            tmp_path
            / base
            / base
            / "instrument-cards"
            / lane
            / "versions"
            / version
            / "market.json"
        )
        body = json.loads(record.read_bytes())["body"]
        assert body["session_id"] == base and body["market"]["inputs"] == inputs


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize("short", [False, True], ids=["long-long", "short-short"])
@historical_slot_scenario()
def test_redelivered_ranked_mark_preserves_first_hit(tmp_path, monkeypatch, base, short):
    scope = next(s for s in RANKED_SWAP_SCOPES if s.base == base)
    row = dict(_perp(scope.native_id, base=base), maxMktSz="1000")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)

    quotes = RedeliveredMark(assignment.instrument, OBSERVED_UNIX)
    observations = []
    step, _, state, _, move = prepare_ranked_entry(
        tmp_path,
        config,
        assignment,
        row,
        short=short,
        start=OBSERVED_UNIX,
        price=D("2"),
        transport=quotes,
        observations=observations,
    )
    direction = -1 if short else 1
    for j in range(8):
        quotes.now = OBSERVED_UNIX + j * 0.2
        quotes.mark = D("2") + direction * j * move
        step(j)
        if observations[-1][1] == 1:
            break
    else:
        pytest.fail("first hit missing")

    assert not state.fill_ledger
    first = state.card_confirmation
    accepted = state.card_observations
    latest = tmp_path / state.session_id / "instrument-cards" / scope.lane_id / "latest.json"
    first_card = latest.read_bytes()
    quotes.repeat_mark = True
    quotes.now += 0.2
    duplicate = step(j + 1)
    assert duplicate.bridge_cycle is None
    assert "duplicate" in duplicate.labels["deferred_card"]["reasons"][0]
    assert state.card_confirmation is first and state.card_observations is accepted
    assert observations[-1][1] == 1 and not state.fill_ledger
    assert latest.read_bytes() == first_card

    quotes.repeat_mark = False
    quotes.now += 0.2
    quotes.mark += direction * move
    confirmed = step(j + 2).bridge_cycle
    assert len(state.fill_ledger) == 1
    assert confirmed["fill"]["side"] == ("SELL" if short else "BUY")
    review = confirmed["instrument_card_entry_review"]
    assert review["card_version"] == json.loads(latest.read_bytes())["body"]["version"]
    assert review["card_version"] != json.loads(first_card)["body"]["version"]


@pytest.mark.parametrize("base", ["UP", "PIEVERSE"])
@pytest.mark.parametrize("short", [False, True])
@historical_slot_scenario()
def test_offline_ranked_shadow_restart(tmp_path, monkeypatch, base, short):
    import os
    import shutil

    from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowOfflineReplayV1

    scope = next(s for s in RANKED_SWAP_SCOPES if s.base == base)
    row = dict(_perp(scope.native_id, base=base), maxMktSz="1000")
    config, assignment = ranked_config(tmp_path, monkeypatch, row, scope)
    journal = tmp_path / "journal"
    receipt = tmp_path / "receipt.json"

    def prepare(root, log, *, slot=assignment, **options):
        observed = []
        step, _, state, quotes, move = prepare_ranked_entry(
            root,
            config,
            slot,
            row,
            start=OBSERVED_UNIX,
            price=D("2"),
            short=short,
            observations=observed,
            journal=log,
            **options,
        )

        def tick(index, event=None):
            event = index if event is None else event
            quotes.now = OBSERVED_UNIX + event * 0.2
            quotes.mark = D("2") + (-1 if short else 1) * event * move
            return step(index)

        return tick, state, observed, quotes

    pid = os.fork()
    if pid == 0:
        try:
            log = RankedShadowOfflineReplayV1(journal)
            tick, state, observed, _ = prepare(tmp_path / "capture", log)
            for i in range(8):
                tick(i)
                if observed[-1][1] == 1:
                    assert not state.fill_ledger
                    receipt.write_text(json.dumps(log.receipt))
                    os._exit(73)
        except BaseException:
            import traceback

            traceback.print_exc()
        os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 73
    pin = json.loads(receipt.read_bytes())
    wrong = RankedShadowOfflineReplayV1(journal, resume=pin)
    changed, _, _, _ = prepare(tmp_path / "wrong-budget", wrong, initial_equity=D("123"))
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        changed(0)
    other = RankedShadowOfflineReplayV1(journal, resume=pin)
    rotated, _, _, _ = prepare(
        tmp_path / "rotation", other, slot=replace(assignment, transition_id="new")
    )
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        rotated(0)

    for fault in ("card", "budget", "pending"):
        clone = tmp_path / ("journal-" + fault)
        shutil.copytree(journal, clone)
        if fault == "pending":
            (clone / f"{pin[0] + 1}.json").write_text('{"pending": true}')
            with pytest.raises(ValueError, match="FIRST_HIT_UNAVAILABLE"):
                RankedShadowOfflineReplayV1(clone, resume=pin)
            continue
        recovery = RankedShadowOfflineReplayV1(clone, resume=pin)
        scratch = tmp_path / fault
        replay_tick, restored, _, transport = prepare(scratch, recovery)
        for i in range(pin[0]):
            replay_tick(i)
        if fault == "card":
            latest = (
                scratch / restored.session_id / "instrument-cards" / scope.lane_id / "latest.json"
            )
            record = json.loads(latest.read_bytes())
            record["body"]["version"] = "changed"
            latest.write_text(json.dumps(record))
        else:
            transport.usdt_per_usdc = "1.03"
        refused = replay_tick(pin[0])
        assert refused.bridge_cycle is None and not restored.fill_ledger
        assert refused.labels["deferred_card"]["reasons"] == [
            "CARD_STREAM_DURABLE_DIGEST_MISMATCH"
            if fault == "card"
            else "SHADOW_REPLAY_BUDGET_CHANGED"
        ]
    log = RankedShadowOfflineReplayV1(journal, resume=pin)
    tick, state, observed, _ = prepare(tmp_path / "replay", log)
    for i in range(pin[0]):
        tick(i)
    assert list(log.receipt) == pin and observed[-1][1] == 1 and not state.fill_ledger
    with pytest.raises(ValueError, match="SEQUENCE_INVALID"):
        tick(pin[0] + 7)
    duplicate = tick(pin[0], event=pin[0] - 1)
    assert "duplicate" in duplicate.labels["deferred_card"]["reasons"][0]
    assert observed[-1][1] == 1 and not state.fill_ledger
    confirmed = tick(pin[0] + 1, event=pin[0]).bridge_cycle
    assert len(state.fill_ledger) == 1
    assert confirmed["fill"]["side"] == ("SELL" if short else "BUY")
    uninterrupted, control, _, _ = prepare(tmp_path / "uninterrupted", None)
    for i in range(pin[0]):
        uninterrupted(i)
    uninterrupted(pin[0], event=pin[0] - 1)
    reference = uninterrupted(pin[0] + 1, event=pin[0]).bridge_cycle
    assert reference["decision_id"] == confirmed["decision_id"]
    assert control.fill_ledger == state.fill_ledger
    with pytest.raises(ValueError, match="FIRST_HIT_UNAVAILABLE"):
        RankedShadowOfflineReplayV1(journal, resume=pin)


@pytest.mark.parametrize("short", [False, True], ids=["long", "short"])
@pytest.mark.parametrize(
    ("supervised", "redeliver"),
    [(False, False), (True, False), (True, True)],
    ids=["readback", "supervised", "supervised-redelivery"],
)
@pytest.mark.parametrize("seconds_into_minute", [0, 59.8])
@pytest.mark.parametrize("pending_mark", [False, True], ids=["after-first-hit", "after-next-mark"])
@historical_slot_scenario()
def test_ranked_host_first_hit_survives_process_loss(
    tmp_path,
    monkeypatch,
    capsys,
    seconds_into_minute,
    pending_mark,
    n1_path_reservation,
    supervised,
    redeliver,
    short,
):
    import os
    from scripts.ops.verify_shadow_restart_replay_v1 import read_archived_poll
    from urllib.parse import parse_qsl, urlsplit
    from scripts.ops import run_i17_shadow_learning_companion_v1 as cli
    from tests.ops import (
        test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
    )
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        FakeClock,
    )
    from tests.ops.test_ranked_shadow_slot4_successor_v1 import _fixed_shadow_sources
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
        WallclockEvidenceWriterV1,
    )
    from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1

    start = int(OBSERVED_UNIX // 60) * 60 + seconds_into_minute
    monkeypatch.setattr(auth, "NOW", int(start))
    scope = next(s for s in RANKED_SWAP_SCOPES if s.base == "PIEVERSE")
    successor_root = tmp_path / "successor"
    successor_root.mkdir()
    post, _, successor_grant, successor_token, grant_path = auth._issue_bundle(
        successor_root,
        venue_instrument_id=scope.native_id,
        session_id="pso_wallclock_prod_successor_01",
    )
    prereg, go, _, material, _ = auth._issue_bundle(
        tmp_path,
        venue_instrument_id=scope.native_id,
        restart_authorization_digest=successor_grant.integrity_digest
        if supervised or not pending_mark
        else None,
    )
    artifact = auth._write_v2_for_prereg(tmp_path, prereg=prereg, token=material)
    _, _, _, make_config = _fixed_shadow_sources(tmp_path / "sources")
    config = dict(make_config("LANE_4"), session_id=go.session_id)
    slot = read_ranked_run_slot_v1(config)
    profile = tmp_path / "slot.json"
    profile.write_text(json.dumps(config))
    root = Path(prereg.evidence_root)
    clock = FakeClock(wall=start)
    quotes = RecordedQuotes(slot.instrument, start)
    row = dict(
        _perp(scope.native_id, base=scope.base), maxMktSz="1000", instFamily=f"{scope.base}-USDT"
    )

    move = -quotes.tick if short else quotes.tick
    expected_side = "SELL" if short else "BUY"

    # Both processes and the uninterrupted control receive the same exchange reply.
    hit_mark = tmp_path / "exchange-redelivery.json"

    def fetch(url, method, headers, timeout):
        parts = urlsplit(url)
        assert method == "GET"
        if parts.path.endswith("/instruments"):
            return 200, json.dumps(dict(code="0", data=[row])).encode(), {}
        quotes.now = clock.time()
        quotes.mark = D("2") + round((quotes.now - start) / 0.2) * move
        if redeliver and parts.path.endswith("/mark-price") and hit_mark.exists():
            body = hit_mark.read_bytes()
            event_time = int(json.loads(body)["data"][0]["ts"]) / 1000
            if round((quotes.now - event_time) / 0.2) == 1:
                return 200, body, {}
        response = quotes.get_json(parts.path, dict(parse_qsl(parts.query)))
        return 200, response.body, {}

    def run_host(prereg, go, material, artifact, root, fetch):
        return auth.run_productive_wallclock_session_v1(
            prereg=prereg,
            go=go,
            confirm_token=material,
            artifact_path=artifact,
            evidence_root=root,
            expected_repository_sha=auth.REPO_SHA,
            fingerprint_ledger_path=root.parent / "ledger",
            transport=auth.EeaPublicMdTransportV1(
                fetcher=fetch,
                sleep=clock.sleep,
                environ={},
                venue_instrument_id=scope.native_id,
            ),
            instrument_card_selection_root=profile,
            runtime_config=auth.WallclockRuntimeConfigV1(
                max_cycles=18, max_session_duration_seconds=6, min_quality_window_seconds=0
            ),
            clock_wall=clock.time,
            clock_mono=clock.monotonic,
            sleep=clock.sleep,
            repo_root=REPO,
        )

    restart_args = [
        "prepare-ranked-restart",
        "--ranked-slot-config",
        str(profile),
        "--evidence-root",
        str(root),
    ]
    append = WallclockEvidenceWriterV1.append_event

    seen_hit = False

    def crash_after_append(writer, name, payload):
        nonlocal seen_hit
        append(writer, name, payload)
        if name == "bridge_cycle_ledger.jsonl" and payload.get("ranked_first_hit"):
            with pytest.raises(SystemExit) as stopped:
                cli.main(restart_args)
            assert stopped.value.code == 2 and "SESSION_WRITER_ACTIVE" in capsys.readouterr().err
            if redeliver:
                tick = json.loads(
                    (root / "market_data_sequence.jsonl").read_bytes().splitlines()[-1]
                )
                receipt = root.parent / tick["swap_public_facts"]["relative_receipt"]
                hit_mark.write_bytes(receipt.with_name("mark.json").read_bytes())
            seen_hit = True
            if not pending_mark:
                os._exit(73)
        if seen_hit and name == "market_data_sequence.jsonl":
            os._exit(73)

    if supervised:
        import traceback
        from scripts.ops.shadow_restart_process_v1 import run_worker, supervise

        stages = []

        def launch(recovering):
            pid = os.fork()
            if pid == 0:
                try:
                    if not recovering:
                        monkeypatch.setattr(
                            WallclockEvidenceWriterV1, "append_event", crash_after_append
                        )
                    else:
                        # Advance the independent fixture clock exactly as the original did.
                        for line in (
                            (root / "shadow_restart_inputs.jsonl").read_bytes().splitlines()
                        ):
                            key, _ = json.loads(line)
                            if isinstance(key, list) and key[0] == "sleep":
                                clock.sleep(key[1])

                    def feeds(*args):
                        if recovering:
                            assert json.loads(grant_path.read_bytes())["state"] == "CONSUMED"
                            assert (root / "shadow_restart_successor.json").is_file()
                        return fetch(*args)

                    result = run_worker(
                        root=root,
                        profile=profile,
                        grant=grant_path,
                        recovering=recovering,
                        original_prereg=prereg,
                        original_go=go,
                        original_artifact=artifact,
                        token_loader=lambda: successor_token if recovering else material,
                        ledger=tmp_path / "ledger",
                        revision=auth.REPO_SHA,
                        transport=auth.EeaPublicMdTransportV1(
                            fetcher=feeds,
                            environ={},
                            sleep=clock.sleep,
                            venue_instrument_id=scope.native_id,
                        ),
                        now=clock.time,
                        real_network=False,
                        runtime_options=dict(
                            runtime_config=auth.WallclockRuntimeConfigV1(
                                max_cycles=18,
                                max_session_duration_seconds=6,
                                min_quality_window_seconds=0,
                            ),
                            clock_wall=clock.time,
                            clock_mono=clock.monotonic,
                            sleep=clock.sleep,
                            repo_root=REPO,
                        ),
                    )
                    assert result.ok
                except BaseException:
                    (tmp_path / "worker-error").write_text(traceback.format_exc())
                    os._exit(1)
                os._exit(0)
            code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            stages.append((recovering, pid, code))
            if code == 1:
                pytest.fail((tmp_path / "worker-error").read_text())
            return code

        from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
            exclusive_v1,
            OutcomeRetentionError,
        )

        with exclusive_v1(root.with_name(root.name + ".shadow-restart.lock")):
            with pytest.raises(OutcomeRetentionError, match="RETENTION_WRITER_BUSY"):
                run_worker(root=root)
        assert not root.exists()
        assert supervise(root, launch) == 0
        assert [code for _, _, code in stages] == [73, 0]
        link = json.loads((root / "shadow_restart_successor.json").read_bytes())
        segment = Path(link["observation_root"])
        cycles = [
            json.loads(row)
            for row in (segment / "bridge_cycle_ledger.jsonl").read_bytes().splitlines()
        ]
        fills = [
            json.loads(row)
            for row in (segment / "bridge_fill_ledger.jsonl").read_bytes().splitlines()
        ]
        assert len(fills) == 1 and fills[0]["side"] == expected_side
        assert all(c["session_id"] == go.session_id for c in cycles)
        assert (
            len(list((Path(post.evidence_root) / "authorization_consumptions_v1").glob("*.json")))
            == 1
        )
        control = tmp_path / "uninterrupted"
        control.mkdir()
        control_pre, control_go, _, control_token, _ = auth._issue_bundle(
            control,
            venue_instrument_id=scope.native_id,
            restart_authorization_digest=successor_grant.integrity_digest,
        )
        control_artifact = auth._write_v2_for_prereg(
            control, prereg=control_pre, token=control_token
        )
        control_root = Path(control_pre.evidence_root)
        assert run_host(
            control_pre, control_go, control_token, control_artifact, control_root, fetch
        ).ok

        (hit,) = [c for c in cycles if c.get("ranked_first_hit")]
        first = hit["ranked_first_hit"]["body"]
        side_state = "bear_confirmation_state" if short else "bull_confirmation_state"
        assert first["confirmation"][side_state]["distinct_confirmation_observation_count"] == 1
        assert hit.get("fill") is None
        (opening,) = [c for c in cycles if c.get("fill")]
        next_sequence = first["market_sequence"] + 1
        if redeliver:
            ticks = list(
                map(json.loads, (segment / "market_data_sequence.jsonl").read_bytes().splitlines())
            )
            original, duplicate, fresh = ticks[next_sequence - 2 : next_sequence + 1]
            stopped_at = json.loads(
                (root / "market_data_sequence.jsonl").read_bytes().splitlines()[-1]
            )
            assert stopped_at["sequence"] == (duplicate if pending_mark else original)["sequence"]
            assert original["event_ts_unix"] == duplicate["event_ts_unix"] < fresh["event_ts_unix"]
            assert original["receive_ts_unix"] < duplicate["receive_ts_unix"]
            assert (
                original["swap_public_facts"]["source_sha256"]["mark"]
                == duplicate["swap_public_facts"]["source_sha256"]["mark"]
            )
            assert all(
                c["shadow_decision_timing"]["market_sequence"] != duplicate["sequence"]
                for c in cycles
            )
            next_sequence = fresh["sequence"]
        assert opening["shadow_decision_timing"]["market_sequence"] == next_sequence
        assert opening["fill"] == fills[0]
        assert fills == [
            json.loads(line)
            for line in (control_root / "bridge_fill_ledger.jsonl").read_bytes().splitlines()
        ]

        def market_sequence(folder):
            rows = (folder / "market_data_sequence.jsonl").read_bytes().splitlines()
            return [(row["sequence"], row["event_ts_unix"]) for row in map(json.loads, rows)]

        assert market_sequence(segment) == market_sequence(control_root)
        with pytest.raises(ValueError, match="NO_INTERRUPTED_SESSION"):
            supervise(root, launch)
        return

    pid = os.fork()
    if pid == 0:
        try:
            monkeypatch.setattr(WallclockEvidenceWriterV1, "append_event", crash_after_append)
            result = run_host(prereg, go, material, artifact, root, fetch)
            (tmp_path / "failure").write_text(repr(result.blockers))
        except Exception as exc:
            (tmp_path / "failure").write_text(repr(exc))
        os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 73, (
        tmp_path / "failure"
    ).read_text()
    assert not (root / "evidence_manifest.sha256").exists()
    cycles = [
        json.loads(line) for line in (root / "bridge_cycle_ledger.jsonl").read_bytes().splitlines()
    ]
    assert cycles[0]["required_window_complete"] is False
    assert cycles[0]["canonical_market_context_typed_estimate_present"] is False
    cycle = cycles[-1]
    assert cycle["required_window_complete"] is True
    if seconds_into_minute:
        assert cycle["price_basis"]["event_ts_unix"] // 60 == start // 60 + 1
    assert cycle["canonical_market_context_typed_estimate_present"] is True
    seq = cycle["shadow_decision_timing"]["market_sequence"]
    args = [
        "inspect-ranked-first-hit",
        "--ranked-slot-config",
        str(profile),
        "--evidence-root",
        str(root),
        "--market-sequence",
        str(seq),
    ]
    assert cli.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["side"] == ("short" if short else "long")
    assert report["status"] == "HISTORICAL_FIRST_HIT"
    assert report["receipt"] == cycle["ranked_first_hit"]
    assert report["runtime_authorization_effect"] == "NONE"

    preparation_file = root / "ranked_shadow_restart_preparation_v1.json"
    assert not preparation_file.exists()
    assert cli.main(restart_args) == 0
    prepared = json.loads(capsys.readouterr().out)
    assert prepared["first_hit"] == report["receipt"]
    assert prepared["original_evidence_root"] == str(root.resolve())
    assert prepared["pending_market_sequence"] == (seq + 1 if pending_mark else None)
    assert prepared["runtime_authorization_effect"] == "NONE"
    initial = preparation_file.stat()
    preparation_bytes = preparation_file.read_bytes()
    assert cli.main(restart_args) == 0
    assert (
        json.loads(capsys.readouterr().out) == prepared == json.loads(preparation_file.read_bytes())
    )
    assert preparation_file.stat().st_ino == initial.st_ino
    # A previous protocol cannot prove writer death. A killstate also fences retries.
    lock_path = root / "session.lock"
    lock_bytes = lock_path.read_bytes()
    legacy = json.loads(lock_bytes)
    del legacy["locking_protocol"]
    lock_path.write_text(json.dumps(legacy))
    with pytest.raises(SystemExit) as stopped:
        cli.main(restart_args)
    assert stopped.value.code == 2 and "LOCK_UNPROVEN" in capsys.readouterr().err
    lock_path.write_bytes(lock_bytes)
    kills = root / "killstate_events.jsonl"
    assert kills.read_bytes() == b""
    kills.write_bytes(b'{"active":true}\n')
    with pytest.raises(SystemExit) as stopped:
        cli.main(restart_args)
    assert stopped.value.code == 2 and "SESSION_TERMINAL_OR_FILLED" in capsys.readouterr().err
    kills.write_bytes(b"")
    assert json.loads(preparation_file.read_bytes()) == prepared

    auto_args = args[:-2]
    if pending_mark:
        with pytest.raises(SystemExit) as stopped:
            cli.main(auto_args)
        assert stopped.value.code == 2 and "PREFIX_INCOMPLETE" in capsys.readouterr().err
    else:
        assert cli.main(auto_args) == 0
        assert json.loads(capsys.readouterr().out) == report
        market_log = root / "market_data_sequence.jsonl"
        original_log = market_log.read_bytes()
        pending = dict(json.loads(original_log.splitlines()[-1]), sequence=seq + 1)
        with market_log.open("a") as log:
            log.write(json.dumps(pending) + "\n")
        with pytest.raises(SystemExit) as stopped:
            cli.main(auto_args)
        assert stopped.value.code == 2 and "PREFIX_INCOMPLETE" in capsys.readouterr().err
        market_log.write_bytes(original_log)

    # Rebuild the stopped host from the originally captured GET bodies in a separate
    # fixture session directory. The regular entrypoint still consumes its own test token.
    from src.ops import ranked_swap_shadow_observation_v1 as swaps

    def rows(path):
        return [json.loads(line) for line in path.read_bytes().splitlines()]

    archived = rows(root / "market_data_sequence.jsonl")
    first_inputs = (root.parent / archived[0]["swap_public_facts"]["relative_receipt"]).with_name(
        "card-inputs.json"
    )
    original_inputs = first_inputs.read_bytes()
    altered = json.loads(original_inputs)
    altered["fx"]["query"] = {"instId": scope.native_id}
    first_inputs.write_text(json.dumps(altered))
    try:
        with pytest.raises(ValueError, match="ARCHIVED_REQUEST_CHANGED"):
            read_archived_poll(
                root, slot, go.session_id, archived[0], dict(cycles[0], ranked_card_inputs=altered)
            )
    finally:
        first_inputs.write_bytes(original_inputs)

    collect = swaps.collect_ranked_swap_observation_v1

    def replay_or_control(directory, replay):
        nonlocal clock, quotes
        clock = FakeClock(wall=start)
        quotes = RecordedQuotes(slot.instrument, start)
        directory.mkdir()
        reg, grant, _, token, _ = auth._issue_bundle(directory, venue_instrument_id=scope.native_id)
        attestation = auth._write_v2_for_prereg(directory, prereg=reg, token=token)
        dest = Path(reg.evidence_root)
        poll = 0
        sources = {}
        verified = False

        def collect_poll(assignment, output, clock, *, transport):
            nonlocal poll
            poll += 1
            sources.clear()
            if poll <= len(archived):
                original = root.parent / archived[poll - 1]["swap_public_facts"]["relative_receipt"]
                folder = original.parent
                name = folder.name
                if replay:
                    tick = archived[poll - 1]
                    cycle_at_poll = cycles[poll - 1] if poll <= seq else None
                    sources.update(
                        read_archived_poll(root, assignment, go.session_id, tick, cycle_at_poll)
                    )
            else:
                name = f"follow-{poll}"
                if replay:
                    assert verified
            return collect(assignment, output.with_name(name), clock, transport=transport)

        def fetch_follow(url, method, headers, timeout):
            parts = urlsplit(url)
            if replay and pending_mark and poll == seq + 1 and not verified:
                return 200, sources[parts.path, tuple(sorted(parse_qsl(parts.query)))], {}
            if replay and 0 < poll <= seq:
                return 200, sources[parts.path, tuple(sorted(parse_qsl(parts.query)))], {}
            if not pending_mark and poll == seq + 1:
                # The exchange redelivers the hit while the receipt clock advances.
                saved = clock.wall
                clock.wall = archived[-1]["event_ts_unix"]
                try:
                    return fetch(url, method, headers, timeout)
                finally:
                    clock.wall = saved
            return fetch(url, method, headers, timeout)

        def verify_boundary(writer, name, payload):
            nonlocal verified
            append(writer, name, payload)
            at_boundary = (
                name == "market_data_sequence.jsonl" and payload["sequence"] == seq + 1
                if pending_mark
                else name == "bridge_cycle_ledger.jsonl" and payload.get("ranked_first_hit")
            )
            if replay and at_boundary:
                compare = [*auto_args, "--replay-evidence-root", str(dest)]
                if pending_mark:
                    compare.append("--compare-pending-mark")
                    partial = (
                        dest.parent / archived[-1]["swap_public_facts"]["relative_receipt"]
                    ).with_name("card-inputs.json")
                    partial.write_text("{}")
                    with pytest.raises(SystemExit) as stopped:
                        cli.main(compare)
                    assert (
                        stopped.value.code == 2 and "DECISION_PROGRESS" in capsys.readouterr().err
                    )
                    partial.unlink()
                earlier_mark = (
                    dest.parent
                    / archived[-1 if pending_mark else 0]["swap_public_facts"]["relative_receipt"]
                ).with_name("mark.json")
                raw = earlier_mark.read_bytes()
                earlier_mark.write_bytes(raw + b" ")
                with pytest.raises(SystemExit) as stopped:
                    cli.main(compare)
                assert stopped.value.code == 2 and "SOURCE_CHANGED" in capsys.readouterr().err
                from scripts.ops.verify_shadow_restart_replay_v1 import main as verify_restart

                restart_compare = [*restart_args[1:], "--replay-evidence-root", str(dest)]
                with pytest.raises(SystemExit) as stopped:
                    verify_restart(restart_compare)
                assert stopped.value.code == 2 and "SOURCE_CHANGED" in capsys.readouterr().err
                earlier_mark.write_bytes(raw)
                assert cli.main(compare) == 0
                expected = dict(report, replay_verified_through=seq)
                if pending_mark:
                    expected["pending_market_sequence"] = seq + 1
                assert json.loads(capsys.readouterr().out) == expected
                for field, foreign in (("origin", {}), ("consumption_id", "foreign")):
                    preparation_file.write_text(json.dumps(dict(prepared, **{field: foreign})))
                    with pytest.raises(SystemExit) as stopped:
                        verify_restart(restart_compare)
                    assert "PREPARATION_CHANGED" in capsys.readouterr().err
                preparation_file.write_bytes(preparation_bytes)
                for name in (
                    "killstate_events.jsonl",
                    "simulated_fills.jsonl",
                    "shutdown_reason.json",
                ):
                    stale = root / name
                    existing = stale.read_bytes() if stale.exists() else None
                    stale.write_bytes(b"{}\n")
                    with pytest.raises(SystemExit) as stopped:
                        verify_restart(restart_compare)
                    assert "SESSION_TERMINAL_OR_FILLED" in capsys.readouterr().err
                    if existing is None:
                        stale.unlink()
                    else:
                        stale.write_bytes(existing)
                from scripts.ops.verify_shadow_restart_replay_v1 import missing_cycle_evidence
                from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.evidence_streams_v2 import (
                    append_productive_cycle_evidence_streams_v2,
                )

                last_records = {}
                append_productive_cycle_evidence_streams_v2(
                    append_event=last_records.__setitem__,
                    session_id=go.session_id,
                    cycle=cycles[-1],
                )
                missing = [] if pending_mark else list(last_records)
                assert verify_restart(restart_compare) == 0
                assert json.loads(capsys.readouterr().out) == dict(
                    expected, missing_cycle_evidence=missing
                )
                # The writer fsyncs each row separately. Reproduce a valid partial
                # suffix and a hole using only the isolated process-loss fixture.
                first, second = list(last_records)[:2]
                first_path, second_path = root / first, root / second
                original_rows = first_path.read_bytes(), second_path.read_bytes()
                if not pending_mark:

                    def append_row(path, name):
                        with path.open("ab") as stream:
                            stream.write(
                                json.dumps(
                                    last_records[name], sort_keys=True, separators=(",", ":")
                                ).encode()
                                + b"\n"
                            )

                    try:
                        append_row(second_path, second)
                        with pytest.raises(ValueError, match="OUT_OF_ORDER"):
                            missing_cycle_evidence(root, go.session_id, cycles, pending_mark=False)
                        append_row(first_path, first)
                        assert (
                            missing_cycle_evidence(root, go.session_id, cycles, pending_mark=False)
                            == missing[2:]
                        )
                    finally:
                        first_path.write_bytes(original_rows[0])
                        second_path.write_bytes(original_rows[1])
                else:
                    first_path.write_bytes(original_rows[0].removesuffix(b"\n"))
                    try:
                        with pytest.raises(ValueError, match="PARTIAL_LINE"):
                            missing_cycle_evidence(root, go.session_id, cycles, pending_mark=True)
                    finally:
                        first_path.write_bytes(original_rows[0])
                from scripts.ops import verify_shadow_restart_replay_v1 as restart_tool

                with monkeypatch.context() as simulated:
                    simulated.setattr(restart_tool, "time", lambda: start + 5)
                    check_grant = [
                        *restart_compare,
                        "--shadow-restart-authorization",
                        str(grant_path),
                    ]
                    if pending_mark:
                        with pytest.raises(SystemExit):
                            verify_restart(check_grant)
                        assert "ADVANCE_GRANT_MISMATCH" in capsys.readouterr().err
                    else:
                        assert verify_restart(check_grant) == 0
                        proof = json.loads(capsys.readouterr().out)["advance_restart_grant"]
                        assert proof["successor_session_id"] == post.session_id
                        assert proof["authorization_id"] == successor_grant.authorization_id
                        simulated.setattr(restart_tool, "time", lambda: proof["original_deadline"])
                        with pytest.raises(SystemExit):
                            verify_restart(check_grant)
                        assert "ADVANCE_GRANT_MISMATCH" in capsys.readouterr().err
                complete = [*restart_compare, "--complete-cycle-journals"]
                if missing:
                    risk_file = root / "risk_telemetry.jsonl"
                    before = risk_file.read_bytes()
                    try:
                        risk_file.write_bytes(before + b"{}\n")
                        with pytest.raises(SystemExit) as stopped:
                            verify_restart(complete)
                        assert "PRE_CYCLE_JOURNAL_CHANGED" in capsys.readouterr().err
                        assert first_path.read_bytes() == original_rows[0]
                    finally:
                        risk_file.write_bytes(before)
                    pid = os.fork()
                    if pid == 0:

                        def stop_after_first(writer, name, record):
                            append(writer, name, record)
                            os._exit(74)

                        try:
                            monkeypatch.setattr(
                                WallclockEvidenceWriterV1, "append_event", stop_after_first
                            )
                            verify_restart(complete)
                        finally:
                            os._exit(1)
                    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 74
                assert verify_restart(complete) == 0
                assert json.loads(capsys.readouterr().out) == dict(
                    expected, completed_cycle_evidence=missing[1:], missing_cycle_evidence=[]
                )
                saved = {name: (root / name).read_bytes() for name in last_records}
                assert verify_restart(complete) == 0
                assert json.loads(capsys.readouterr().out)["completed_cycle_evidence"] == []
                assert all((root / name).read_bytes() == raw for name, raw in saved.items())
                assert preparation_file.stat().st_ino == initial.st_ino
                verified = True

        with monkeypatch.context() as local:
            local.setattr(swaps, "collect_ranked_swap_observation_v1", collect_poll)
            local.setattr(WallclockEvidenceWriterV1, "append_event", verify_boundary)
            run_host(reg, grant, token, attestation, dest, fetch_follow)
        assert not replay or verified
        market = rows(dest / "market_data_sequence.jsonl")
        completed = rows(dest / "bridge_cycle_ledger.jsonl")
        if pending_mark:
            assert market[seq] == archived[-1]
            assert market[seq]["event_ts_unix"] > market[seq - 1]["event_ts_unix"]
        else:
            assert market[seq]["event_ts_unix"] == market[seq - 1]["event_ts_unix"]
            assert all(c["shadow_decision_timing"]["market_sequence"] != seq + 1 for c in completed)
        following = next(
            c
            for c in completed
            if c["shadow_decision_timing"]["market_sequence"] == seq + (1 if pending_mark else 2)
        )
        assert following["fill"]["side"] == expected_side
        assert rows(dest / "bridge_fill_ledger.jsonl").count(following["fill"]) == 1
        return following["decision_id"], following["fill"]

    assert replay_or_control(tmp_path / "replay", True) == replay_or_control(
        tmp_path / "control", False
    )

    with pytest.raises(SystemExit) as stopped:
        compare = [*args, "--replay-evidence-root", str(tmp_path / "replay/evidence")]
        if pending_mark:
            compare.append("--compare-pending-mark")
        cli.main(compare)
    assert stopped.value.code == 2 and "ALREADY_FILLED" in capsys.readouterr().err

    # Tampering with the archived mark or duplicating the completed cycle invalidates readback.
    tick = archived[seq - 1]
    mark = (root.parent / tick["swap_public_facts"]["relative_receipt"]).with_name("mark.json")
    original = mark.read_bytes()
    mark.write_bytes(original + b" ")
    with pytest.raises(SystemExit) as stopped:
        cli.main(args)
    assert stopped.value.code == 2 and "SOURCE_CHANGED" in capsys.readouterr().err
    mark.write_bytes(original)
    with (root / "bridge_cycle_ledger.jsonl").open("a") as ledger:
        ledger.write(json.dumps(cycle) + "\n")
    with pytest.raises(SystemExit) as stopped:
        cli.main(args)
    assert stopped.value.code == 2 and "AMBIGUOUS_SEQUENCE" in capsys.readouterr().err


@pytest.mark.parametrize(
    "cut",
    [
        11,
        26,
        27,
        42,
        "tampered",
        "pending",
        "wrong-booking",
        "ddo-corrupt",
        "ddo-truncated",
        "foreign-prereg",
    ],
)
def test_slot4_occupied_restart(tmp_path, monkeypatch, n1_path_reservation, cut):
    _check_rotated_global_slot(
        tmp_path, monkeypatch, 4, "SWAP", "USDT", "USDT", base="RIVER", restart_cut=cut
    )


def check_slot4_process_restart(tmp_path, profile, slot, row, start, monkeypatch, cut):
    import os
    import signal
    import traceback
    from urllib.parse import urlsplit, parse_qsl
    from unittest.mock import patch

    from scripts.ops.shadow_restart_process_v1 import ShadowRestartProcess, run_worker, supervise
    from src.ops.ranked_shadow_slot4_scope_recovery_v1 import successor_profile
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_observation_scope_v1 as scope,
    )
    from tests.ops import (
        test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
    )
    from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        FakeClock,
    )

    config = json.loads(profile.read_bytes())
    native = slot.instrument.venue_native_inst_id
    session_root = tmp_path / config["session_id"]
    source_root = session_root / "sources/shadow" / session_root.name
    source_root.mkdir(parents=True)
    (session_root / "slot-gebunden.json").write_bytes(profile.read_bytes())
    successor = session_root / "successor"
    successor.mkdir()
    post_profile = successor / "slot-gebunden.json"
    post_config = successor_profile(config, "post-slot4")
    post_profile.write_text(json.dumps(post_config))
    with scope(post_profile):
        post, _, grant, post_material, grant_path = auth._issue_bundle(
            successor,
            session_id=post_config["session_id"],
            venue_instrument_id=native,
            duration=7200,
        )
    with scope(profile):
        pre, go, _, material, artifact = auth._issue_bundle(
            source_root,
            session_id=config["session_id"],
            venue_instrument_id=native,
            duration=7200,
            restart_authorization_digest=grant.integrity_digest,
        )
    root = Path(pre.evidence_root)
    clock = FakeClock(wall=start)
    quotes = RecordedQuotes(slot.instrument, start)

    def fetch(url, method, headers, timeout):
        assert method == "GET"
        request = urlsplit(url)
        if request.path.endswith("/instruments"):
            return (
                200,
                json.dumps(
                    dict(code="0", data=[dict(row, instFamily=native.rsplit("-", 1)[0])])
                ).encode(),
                {},
            )
        quotes.now = clock.time()
        phase = round((quotes.now - start) / 0.2) % 32
        offset = phase if phase <= 8 else 16 - phase if phase <= 24 else phase - 32
        quotes.mark = D("2") + offset * D("0.01")
        with patch.object(quotes, "tick", D("0.01") if "candles" in request.path else quotes.tick):
            reply = quotes.get_json(request.path, dict(parse_qsl(request.query)))
        return 200, reply.body, {}

    original = ShadowRestartProcess.completed_cycle

    def interrupt(ctx, runtime, cycle):
        original(ctx, runtime, cycle)
        if cycle["cycle_index"] == (26 if isinstance(cut, str) else cut):
            assert len(runtime.bridge_state.fill_ledger) >= 2
            os.kill(os.getpid(), signal.SIGKILL)

    # Exercise both final checks independently on the isolated restarted session.
    verify_result = ShadowRestartProcess.verify_position_result

    def check_sealed_result(ctx):
        if cut == 11:
            for path, error in (
                (ctx.segment / "prereg.json", "SLOT4_RESTART_DDO_READBACK_FAILED"),
                (ctx.root / "shadow_restart_successor.json", "SLOT4_RESTART_DDO_LINK_CHANGED"),
            ):
                original_bytes = path.read_bytes()
                try:
                    path.write_bytes(b"{}")
                    with pytest.raises(ValueError, match=error):
                        verify_result(ctx)
                finally:
                    path.write_bytes(original_bytes)
        verify_result(ctx)

    monkeypatch.setattr(ShadowRestartProcess, "verify_position_result", check_sealed_result)
    stages = []

    def launch(recovering):
        if recovering and cut == "pending":
            with (root / "shadow_restart_inputs.jsonl").open("ab") as stream:
                stream.write(b'["poll-directory","incomplete"]\n')
        if recovering and cut in ("ddo-corrupt", "ddo-truncated"):
            ledger = root / "ddo_ledger_v0.jsonl"
            lines = ledger.read_bytes().splitlines(keepends=True)
            ledger.write_bytes(b"".join(lines[:10] if cut == "ddo-truncated" else lines[1:]))
        if recovering and cut == "foreign-prereg":
            (root / "prereg.json").write_bytes(
                (grant_path.parent / "preregistration.json").read_bytes()
            )
        if recovering and cut == "wrong-booking":
            path = root / "shadow_booking_reconciliation" / "11" / "booked.json"
            path.write_bytes(
                (root / "shadow_booking_reconciliation" / "4" / "booked.json").read_bytes()
            )
        if recovering and cut == "tampered":
            ledger = root / "bridge_cycle_ledger.jsonl"
            lines = ledger.read_bytes().splitlines()
            last = json.loads(lines[-1])
            last["ranked_shadow_position_scope"]["anchor_after"] = 1.93
            lines[-1] = json.dumps(last).encode()
            ledger.write_bytes(b"\n".join(lines) + b"\n")
        pid = os.fork()
        if pid == 0:
            try:
                if not recovering:
                    monkeypatch.setattr(ShadowRestartProcess, "completed_cycle", interrupt)
                else:
                    for line in (root / "shadow_restart_inputs.jsonl").read_bytes().splitlines():
                        key, _ = json.loads(line)
                        if isinstance(key, list) and key[0] == "sleep":
                            clock.sleep(key[1])

                def feeds(*args):
                    if recovering:
                        assert (root / "shadow_restart_successor.json").is_file()
                        assert json.loads(grant_path.read_bytes())["state"] == "CONSUMED"
                    return fetch(*args)

                with scope(profile):
                    run_worker(
                        root=root,
                        profile=profile,
                        grant=grant_path,
                        recovering=recovering,
                        original_prereg=pre,
                        original_go=go,
                        original_artifact=artifact,
                        token_loader=lambda: post_material if recovering else material,
                        ledger=tmp_path / "ledger",
                        revision=auth.REPO_SHA,
                        transport=auth.EeaPublicMdTransportV1(
                            fetcher=feeds, environ={}, sleep=clock.sleep, venue_instrument_id=native
                        ),
                        now=clock.time,
                        real_network=False,
                        runtime_options=dict(
                            runtime_config=auth.WallclockRuntimeConfigV1(
                                max_cycles=64,
                                max_session_duration_seconds=15,
                                min_quality_window_seconds=0,
                            ),
                            clock_wall=clock.time,
                            clock_mono=clock.monotonic,
                            sleep=clock.sleep,
                            repo_root=REPO,
                        ),
                    )
            except BaseException:
                (tmp_path / "worker-error").write_text(traceback.format_exc())
                os._exit(1)
            os._exit(0)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        stages.append((recovering, code))
        if code == 1:
            pytest.fail((tmp_path / "worker-error").read_text())
        return code

    if isinstance(cut, str):
        expected = {
            "tampered": "SLOT4_SCOPE_HISTORY_MISMATCH_26",
            "pending": "SLOT4_RESTART_INCOMPLETE_STEP",
            "wrong-booking": "SLOT4_RESTART_INVENTORY_CHANGED",
            "ddo-corrupt": "SLOT4_RESTART_DDO_LEDGER_INVALID",
            "ddo-truncated": "SLOT4_RESTART_DDO_CAPTURE_MISSING",
            "foreign-prereg": "SHADOW_RESTART_ORIGINAL_SESSION_UNPROVEN",
        }
        with pytest.raises(pytest.fail.Exception, match=expected[cut]):
            supervise(root, launch)
        assert not (root / "shadow_restart_successor.json").exists()
        assert not Path(post.evidence_root).exists()
        assert json.loads(grant_path.read_bytes())["state"] != "CONSUMED"
        return
    assert supervise(root, launch) == 0
    assert stages == [(False, -signal.SIGKILL), (True, 0)]
    link = json.loads((root / "shadow_restart_successor.json").read_bytes())
    segment = Path(link["observation_root"])

    def read(base, name):
        return [json.loads(line) for line in (base / name).read_bytes().splitlines()]

    before = read(root, "bridge_cycle_ledger.jsonl")
    after = read(segment, "bridge_cycle_ledger.jsonl")
    fills = read(segment, "bridge_fill_ledger.jsonl")
    from src.ops.ranked_shadow_slot4_scope_recovery_v1 import logical_cycle

    assert list(map(logical_cycle, before)) == list(map(logical_cycle, after[: len(before)]))
    earlier = read(root, "bridge_fill_ledger.jsonl")
    assert len(before) == cut and len({f["fill_id"] for f in fills}) == len(fills) > len(earlier)
    assert fills[: len(earlier)] == earlier
    current = before[earlier[-1]["cycle_index"] - 1]["ranked_shadow_reversal"]
    following = after[fills[len(earlier)]["cycle_index"] - 1]["ranked_shadow_reversal"]
    assert current["position_after_contracts"] == following["position_before_contracts"]
    assert following["previous_fill_id"] == link["last_fill"] == earlier[-1]["fill_id"]
    assert [(f["cycle_index"], f["side"], f["quantity_contracts"]) for f in fills] == [
        (4, "BUY", "126"),
        (11, "SELL", "250"),
        (27, "BUY", "256"),
        (43, "SELL", "256"),
        (59, "BUY", "256"),
    ]
    assert (
        after[cut]["ranked_shadow_position_scope"]["anchor_before"]
        == before[-1]["ranked_shadow_position_scope"]["anchor_after"]
    )
    assert after[cut]["direction"] == ("short_active" if cut < 27 else "long_active")
    assert after[25]["ranked_shadow_position_scope"]["anchor_after"] == 1.92
    assert after[41]["ranked_shadow_position_scope"]["anchor_after"] == 2.08
    control = tmp_path / "control"
    control.mkdir()
    with scope(profile):
        cp, cg, _, cm, ca = auth._issue_bundle(
            control, session_id=config["session_id"], venue_instrument_id=native, duration=7200
        )
        check = auth.run_productive_wallclock_session_v1(
            prereg=cp,
            go=cg,
            confirm_token=cm,
            artifact_path=ca,
            evidence_root=Path(cp.evidence_root),
            expected_repository_sha=auth.REPO_SHA,
            fingerprint_ledger_path=control / "ledger",
            transport=auth.EeaPublicMdTransportV1(
                fetcher=fetch, environ={}, sleep=clock.sleep, venue_instrument_id=native
            ),
            instrument_card_selection_root=profile,
            runtime_config=auth.WallclockRuntimeConfigV1(
                max_cycles=64, max_session_duration_seconds=15, min_quality_window_seconds=0
            ),
            clock_wall=clock.time,
            clock_mono=clock.monotonic,
            sleep=clock.sleep,
            repo_root=REPO,
        )
        assert check.ok, check.blockers
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    def selected(folder):
        result = verify_wallclock_evidence_bundle_v1(
            evidence_root=folder, select_first_typed_shadow_decision=True
        )
        assert result.verified and not result.incomplete and result.verdict == "PASS", (
            result.blockers
        )
        assert result.typed_ddo_requirement_met and result.selected_shadow_decision, (
            result.ddo_readback
        )
        return result.selected_shadow_decision

    from hashlib import sha256
    from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
        AppendOnlyDdoLedgerV0,
        LEDGER_FILENAME_DEFAULT,
    )

    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    assert shadow_evidence(session_root, 4) == segment
    decision = selected(segment)
    manifest = json.loads((segment / "integrity_manifest.json").read_bytes())["digests"]
    for name in (
        "repo_sha.txt",
        "prereg.json",
        "authorization_consumption_record.json",
        "authorization_consumption.json",
    ):
        assert (root / name).read_bytes() == (segment / name).read_bytes()
        assert sha256((segment / name).read_bytes()).hexdigest() == manifest[name]
    assert json.loads((segment / "slot4_restart_origin.json").read_bytes()) == link
    assert "slot4_restart_origin.json" in manifest
    assert not (segment / "authorization_artifact.json").exists()
    assert link["successor_session_id"] == post.session_id
    original_bytes = (root / LEDGER_FILENAME_DEFAULT).read_bytes()
    restored = (segment / LEDGER_FILENAME_DEFAULT).read_bytes()
    assert restored.startswith(original_bytes) and len(restored) > len(original_bytes)
    assert link["ddo_prefix_sha256"] == sha256(original_bytes).hexdigest()
    assert restored == (Path(cp.evidence_root) / LEDGER_FILENAME_DEFAULT).read_bytes()
    records = AppendOnlyDdoLedgerV0(segment / LEDGER_FILENAME_DEFAULT).read_all()
    late_ref = next(
        r["decision_event_ref"]
        for r in reversed(records)
        if r["schema_name"] == "double_play_entry_exit_observation"
    )
    later = verify_wallclock_evidence_bundle_v1(
        evidence_root=segment, select_shadow_decision_ref=late_ref
    )
    assert later.typed_ddo_requirement_met
    assert later.selected_shadow_decision["cycle_index"] > cut
    assert later.selected_shadow_decision["session_id"] == pre.session_id
    baseline = selected(Path(cp.evidence_root))
    assert decision["session_id"] == pre.session_id != post.session_id
    assert decision["lane_id"] == "LANE_4"
    assert decision["cycle_index"] <= cut
    for key in baseline.keys() - {"shadow_manifest_sha256"}:
        assert decision[key] == baseline[key], key
    reference = read(Path(cp.evidence_root), "bridge_cycle_ledger.jsonl")
    assert len(reference) == len(after) == 64
    for actual, expected in zip(after, reference, strict=True):
        for key in (
            "decision_id",
            "direction",
            "ranked_shadow_position_scope",
            "portfolio_state_after_hash",
            "fill",
        ):
            assert actual[key] == expected[key], (key, actual["cycle_index"])
    assert all(c["session_id"] == pre.session_id and not c["orders_authorized"] for c in after)
    assert (
        len(list((Path(post.evidence_root) / "authorization_consumptions_v1").glob("*.json"))) == 1
    )
    with pytest.raises(ValueError, match="NO_INTERRUPTED_SESSION"):
        supervise(root, lambda _: pytest.fail("second resume"))
    if cut == 11:
        _check_scheduled_restart(
            session_root, root, segment, config, decision, pre, start, monkeypatch
        )


def _check_scheduled_restart(session, original, segment, config, decision, pre, start, monkeypatch):
    from types import SimpleNamespace
    from scripts.ops import prepare_scheduled_learning_v1 as review
    from scripts.ops import admit_scheduled_learning_v1 as learning
    from scripts.ops import admit_slot_economics_v1 as economics
    from scripts.ops.scheduled_test_slots_v1 import host
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    sha = pre.expected_repository_sha
    assert host.read_completion(4, session, config, sha, None, start) == "SHADOW_BUNDLE_VERIFIED"
    assert (
        shadow_evidence(session, 1)
        == session / "Zustand" / session.name / "sources/shadow" / session.name / "evidence"
    )
    for foreign in (2, 3, 5):
        with pytest.raises(ValueError, match="SHADOW_SLOT_REQUIRED"):
            shadow_evidence(session, foreign)

    run = SimpleNamespace(sha=sha, identity=lambda: "test", session=lambda slot: session.name)
    approval = host.LocalApproval(pre.operator_identity, pre.approval_identity)
    # A recorded test packet can prove readback but must never become scheduled input.
    with pytest.raises(ValueError, match="SHADOW_SOURCE_MISMATCH"):
        review._shadow(session, config, run, 4, start, start + 7200, approval)
    with pytest.raises(ValueError, match="RECORDED_NETWORK_SOURCE_REQUIRED"):
        learning.shadow._original_records(segment, decision)

    row = dict(
        manifest_digest=decision["shadow_manifest_sha256"],
        instrument=decision["canonical_instrument_id"],
        native=decision["venue_instrument_id"],
        mapping_digest=decision["mapping_digest"],
        decision_ref=decision["decision_event_ref"],
        decision_at=decision["decision_event_time_utc"],
        mark_event_ts_unix=decision["mark_event_ts_unix"],
        input_available_ts_unix=decision["decision_input_available_ts_unix"],
        observed_selection=decision["n5_assignment"]["selection_digest"],
        input_digest=decision["decision_input_digest"],
        decision_digest=decision["decision_semantic_digest"],
    )
    capital = economics.Slot4CapitalHistory()
    series = economics._shadow(session, 4, row, start + 7200, capital)
    assert capital.error is None, capital.error
    from decimal import Decimal

    identity = dict(
        branch_id=economics.BRANCH,
        run=run.identity(),
        slot=4,
        session=session.name,
        purpose=economics.ROLES[4],
        surface=economics.SURFACES[4],
        contract_version=5,
    )
    packet = dict(
        identity=identity,
        authority="NONE",
        source=series,
        revision=sha,
        instrument=row["instrument"],
        native=row["native"],
        returned_at=start + 7200,
    )
    parent = dict(
        packet=packet, key=economics.digest(identity), content_digest=economics.digest(packet)
    )
    child = capital.child(parent, run)["packet"]
    checkpoint = child["identity"]["restart"]
    ledger = "bridge_cycle_ledger.jsonl"

    def events(path):
        return [
            json.loads(line)[capital.field] for line in (path / ledger).read_bytes().splitlines()
        ]

    before_restart, resumed = events(original), events(segment)
    assert checkpoint["count"] == len(before_restart) == 11
    assert resumed[:11] == before_restart
    assert checkpoint["active_id"] == before_restart[-1]["active_id"] and checkpoint["active_id"]
    assert checkpoint["held"] == before_restart[-1]["after"]
    assert resumed[11]["previous"] == checkpoint["checkpoint"] == before_restart[-1]["event_digest"]
    assert len(child["events"]) == 5
    amount = sum(
        Decimal(left["after"]) * (Decimal(right["effective_at"]) - Decimal(left["effective_at"]))
        for left, right in zip(resumed, resumed[1:])
    )
    assert Decimal(child["simulated_bound_capital_hours"]) == amount / 3600
    unverified = economics.Slot4CapitalHistory()
    economics._shadow_series(segment, session.name, row, start + 7200, 4, unverified)
    with pytest.raises(ValueError, match="B_SLOT4_PREFIX_UNVERIFIED"):
        unverified.child(parent, run)
    with monkeypatch.context() as mp:
        mp.setitem(capital.link, "last_fill", "foreign")
        with pytest.raises(ValueError, match="B_SLOT4_PREFIX_MISMATCH"):
            capital.child(parent, run)
    assert series["first_decision"] == row["decision_ref"] and series["outcome"] is None
    observations = series["observations"]
    assert len({o["cycle"] for o in observations}) == len(observations)
    assert sum(bool(o["simulated_fill"]) for o in observations) == 5
    assert [o["costs"]["turnover_quote"] for o in observations if o["costs"]] == [
        o["simulated_fill"]["notional"] for o in observations if o["simulated_fill"]
    ]
    actions = [o["position_action"] for o in observations if o["simulated_fill"]]
    assert all(a["lane"] == "LANE_4" for a in actions)
    assert [a["previous_fill_id"] for a in actions] == [None] + [a["fill_id"] for a in actions[:-1]]
    assert len({a["fill_id"] for a in actions}) == 5
    with pytest.raises(ValueError, match="B_SHORT_SHADOW_SESSION"):
        economics._shadow(session, 4, row, start + 7199)
    with pytest.raises(ValueError, match="SLOT4_RESTART_READBACK_FAILED"):
        economics._shadow(session, 4, dict(row, manifest_digest="0" * 64), start + 7200)

    # Use the actual O4 instrument binding, but never collect public marks in this test.
    window = review.shadow_o4_window_start_v1(row["decision_at"])
    row["measurement_start"] = window.isoformat() + "Z"
    row["measurement_end"] = (window + review.timedelta(hours=2)).isoformat() + "Z"
    run.id = 42
    base = session.parent / "schedule"
    inputs = base / "inputs" / str(run.id)
    capture = inputs / ("capture-" + "a" * 32)
    capture.mkdir(parents=True)
    (inputs / "generation.json").write_text(
        json.dumps(dict(identity=run.identity(), folder=capture.name, round=1))
    )
    (capture / "universe-acquisition-1.json").write_text(
        json.dumps(dict(instruments_payload=dict(data=[dict(instId=row["native"])])))
    )
    output = base / "review"
    output.mkdir()

    class ReachedCapture(Exception):
        pass

    def stop_before_fetch(**kw):
        assert kw["start_utc"] == row["measurement_start"] and kw["hours"] == 2
        binding = json.loads(kw["binding_path"].read_bytes())
        assert binding["lane_id"] == "LANE_4"
        assert binding["native_instrument_id"] == row["native"]
        assert binding["mapping_digest"] == decision["mapping_digest"]
        raise ReachedCapture()

    with monkeypatch.context() as mp:
        mp.setattr(learning, "BASE", base)
        mp.setattr(learning, "capture_public_mark_window_v1", stop_before_fetch)
        mp.setattr(learning.time, "time", lambda: learning._stamp(row["measurement_end"]))
        with pytest.raises(ReachedCapture):
            learning._shadow(run, 4, row, session, output)
        mp.setattr(learning.time, "time", lambda: learning._stamp(row["measurement_end"]) + 601)
        with pytest.raises(ValueError, match="O4_OUTSIDE_CAPTURE_WINDOW"):
            learning._shadow(run, 4, row, session, output)

    link = original / "shadow_restart_successor.json"
    process = segment.parent.parent
    for path, key, value in (
        (link, "observation_root", str(session / "foreign")),
        (original / "planned_actual_timestamps.json", "started_wall", start + 1),
        (process / "authorization_consumption.json", "consumed", False),
        (segment / "slot4_restart_origin.json", "original_session", "foreign"),
        (process / "authorization_consumption_record.json", "session_id", session.name),
        (process / "authorization_consumption_record.json", "consumption_id", "../foreign"),
        (session / "successor/slot-gebunden.json", "lane", "LANE_1"),
        (original / "session_manifest.json", "slot4_ws_generation", "foreign"),
        (original / "ranked_shadow_restart_preparation_v1.json", "last_fill", "foreign"),
    ):
        data = path.read_bytes()
        try:
            path.write_text(json.dumps({**json.loads(data), key: value}))
            with pytest.raises(ValueError):
                shadow_evidence(session, 4)
        finally:
            path.write_bytes(data)
    for path in (original / "ddo_ledger_v0.jsonl", original / "shadow_restart_inputs.jsonl"):
        data = path.read_bytes()
        try:
            path.write_bytes(data[:-1])
            with pytest.raises(ValueError):
                shadow_evidence(session, 4)
        finally:
            path.write_bytes(data)
    terminal = original / "terminal_verdict.json"
    terminal.write_bytes((segment / terminal.name).read_bytes())
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        shadow_evidence(session, 4)
    terminal.unlink()
    data = link.read_bytes()
    link.unlink()
    with pytest.raises(ValueError):
        shadow_evidence(session, 4)
    link.symlink_to(segment / "slot4_restart_origin.json")
    with pytest.raises(ValueError, match="UNSAFE"):
        shadow_evidence(session, 4)
    link.unlink()
    link.write_bytes(data)
    assert shadow_evidence(session, 4) == segment
