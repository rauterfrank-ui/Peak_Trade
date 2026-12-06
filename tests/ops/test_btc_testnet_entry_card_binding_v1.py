"""BTC flat-entry contract on the isolated Demo venue, before reservation."""

from copy import deepcopy
from decimal import Decimal
import json

import pytest

from src.ops import master_v2_card_precheck_v1 as precheck
from src.ops.instrument_card_stream_v1 import read_instrument_card_v1, SCHEMA
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    load_current_productive_sidestate_confirmation_cursor_v1,
)
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    no_network as no_network,
    runtime_case as runtime_case,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from trading.master_v2.double_play_entry_exit_policy_v0 import ENTRY_EXIT_POLICY_VERSION


def test_second_btc_hit_requires_its_own_card_review(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    lane = "LANE_3"
    side = "BUY" if venue.direction == 1 else "SELL"
    carrier = "bull_confirmation_state" if venue.direction == 1 else "bear_confirmation_state"

    def hits():
        cursor = load_current_productive_sidestate_confirmation_cursor_v1(runtime.cursor)
        return cursor["cap61_confirmation_state"]["confirmation_side_carrier"][carrier][
            "distinct_confirmation_observation_count"
        ]

    def advance_mark():
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)

    original_review = precheck.review_entry_cards_v1
    reviews = []
    replay_first = False
    replayed = []

    def review(cards, *, now):
        result = original_review(cards, now=now)
        if replay_first:
            first = reviews[-1][lane]
            assert first["sides"][side]["eligible"] and result[lane]["sides"][side]["eligible"]
            assert first["card_version"] != result[lane]["card_version"]
            assert first["mark_digest"] != result[lane]["mark_digest"]
            replayed.append(first["card_version"])
            return deepcopy(reviews[-1])
        reviews.append(deepcopy(result))
        return result

    monkeypatch.setattr(precheck, "review_entry_cards_v1", review)

    class ReservationReached(Exception):
        pass

    def stop_before_reservation(*, entry, **kwargs):
        frame = entry.cycle.outgoing_cursor.entry_assessment_frame
        decision = json.loads(frame["components"]["entry"]["canonical"])
        assert decision["policy_version"] == ENTRY_EXIT_POLICY_VERSION
        raise ReservationReached(entry.cycle.decision_outcome)

    monkeypatch.setattr(runtime.first, "reserve_testnet_entry_v1", stop_before_reservation)
    for _ in range(8):
        runtime.step_v1()
        if hits() == 1:
            break
        advance_mark()
    else:
        pytest.fail("BTC fixture did not persist the first directional hit")

    advance_mark()
    replay_first = True
    try:
        runtime.step_v1()
    except ReservationReached as exc:
        pytest.fail(
            f"BTC reached {exc} before reservation with {hits()} persisted hits, "
            f"{len(reviews)} preceding card reviews and {len(replayed)} stale reviews replayed"
        )

    assert replayed == [reviews[-1][lane]["card_version"]]
    assert hits() == 0
    assert runtime.owner.active_sum_v1() == 0 and venue.post_count == 0
    replay_first = False
    advance_mark()
    runtime.step_v1()
    assert hits() == 1
    advance_mark()
    expected = "enter_long" if side == "BUY" else "enter_short"
    from src.ops.instrument_card_input_observation_v1 import observe_instrument_card_input_v1

    captured = []
    with observe_instrument_card_input_v1(captured.append):
        with pytest.raises(ReservationReached, match=f"^{expected}$"):
            runtime.step_v1()
    card = read_instrument_card_v1(runtime.root, bound=runtime.bound, lane_id=lane, now=venue.clock)
    assert card["schema"] == SCHEMA and card["status"] == "EVALUATED"
    assert card["source_mode"] == "TESTNET" and card["runtime_authorization_effect"] == "NONE"
    assert card["master_v2"]["decision"]["outcome"] == expected
    expected_arm = "long_armed_neutral_start" if side == "BUY" else "short_armed_neutral_start"
    assert card["master_v2"]["prepared_input"]["side_state"] == expected_arm
    assert card["master_v2"]["input_digest"] == captured[-1].input_digest
    assert card["entry_review"]["card_version"] == card["version"]
    assert card["budget"]["currency"] == "USDC" and Decimal(card["market"]["usd_per_usdc"]) > 0
    assert card["budget"]["source_digest"] == card["entry_review"]["budget_digest"]
    assert card["market"]["contract"]["initial_margin_rate"] == "0.1"
    for which in ("BUY", "SELL"):
        check = card["liquidity"][which]
        assert check["adv_days"] == 30 and Decimal(check["spread_limit_bps"]) == 25
        assert Decimal(check["slippage_limit_bps"]) == 50 and Decimal(
            check["adv_participation_limit"]
        ) == Decimal("0.1")
        assert check["adv_sha256"] == card["sources"]["adv"]["body_sha256"]
        assert (
            card["budget_assessment"][which]["quantity_source"]
            == "BUDGET_NOTIONAL_CAPACITY_BEFORE_FEES_AND_RISK"
        )
    stale = read_instrument_card_v1(
        runtime.root, bound=runtime.bound, lane_id=lane, now=card["valid_until_unix"]
    )
    assert stale["status"] == "BLOCKED" and stale["master_v2"] is None
    assert venue.post_count == 0


def test_confirmed_direction_requires_matching_slot3_side_state(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    candles = venue.candles

    def opposite_mark_history(mark=False):
        rows = candles(mark=mark)
        if mark:
            # Seed the flat SideState against the trade trend; keep times and live Marks intact.
            for row in rows:
                price = str(2 * venue.initial_mark - Decimal(row[4]))
                row[1:5] = [price] * 4
        return rows

    def reject_reservation(*, entry, **kwargs):
        pytest.fail(
            f"{entry.cycle.decision_outcome} reached reservation with the opposite SideState"
        )

    monkeypatch.setattr(venue, "candles", opposite_mark_history)
    runtime.start_or_recover_v1(operator_start=start)
    monkeypatch.setattr(runtime.first, "reserve_testnet_entry_v1", reject_reservation)
    side = "long" if venue.direction == 1 else "short"
    opposite = "short" if side == "long" else "long"
    carrier = "bull_confirmation_state" if side == "long" else "bear_confirmation_state"

    for _ in range(8):
        result = runtime.step_v1()
        cursor = load_current_productive_sidestate_confirmation_cursor_v1(runtime.cursor)
        state = cursor["cap61_confirmation_state"]["confirmation_side_carrier"][carrier]
        if state["assessment_state"] == "confirmed":
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    else:
        pytest.fail(f"{side} did not reach confirmation")

    assert state["distinct_confirmation_observation_count"] == 2
    card = read_instrument_card_v1(
        runtime.root, bound=runtime.bound, lane_id="LANE_3", now=venue.clock
    )
    review_side = "BUY" if side == "long" else "SELL"
    assert card["entry_review"]["sides"][review_side]["eligible"]
    assert card["master_v2"]["prepared_input"]["side_state"] == f"{opposite}_armed_neutral_start"
    components = cursor["entry_assessment_frame"]["components"]
    assert json.loads(components["composition"]["canonical"])["selected_side"] == side
    assert json.loads(components["entry"]["canonical"])["decision_outcome"] == "no_action"
    assert result["status"] == "WAITING_FOR_VALID_ENTRY"
    assert runtime.owner.active_sum_v1() == 0 and venue.post_count == 0


def test_recovered_btc_first_hit_requires_retained_card(runtime_case, monkeypatch):
    from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    state_name = "bull_confirmation_state" if venue.direction == 1 else "bear_confirmation_state"
    for _ in range(8):
        runtime.step_v1()
        cursor = load_current_productive_sidestate_confirmation_cursor_v1(runtime.cursor)
        state = cursor["cap61_confirmation_state"]["confirmation_side_carrier"][state_name]
        if state["distinct_confirmation_observation_count"] == 1:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    else:
        pytest.fail("first hit missing")

    runtime.close()
    cold = BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        assert cold.start_or_recover_v1(operator_start=start) == registration
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
        receipt = (
            cold.root
            / "instrument-cards/LANE_3/decisions"
            / (canonical_digest_v1(cursor) + ".json")
        )
        original = receipt.read_bytes()
        receipt.unlink()
        with pytest.raises(ValueError, match="BTC_CARD_PRIOR_CURSOR_RELEASE_MISSING"):
            cold.step_v1()
        assert load_current_productive_sidestate_confirmation_cursor_v1(cold.cursor) == cursor
        assert venue.post_count == 0
        receipt.write_bytes(original)

        reached = []

        class ReservationReached(Exception):
            pass

        def stop(*, entry, **kwargs):
            reached.append(entry.cycle.decision_outcome)
            raise ReservationReached

        monkeypatch.setattr(cold.first, "reserve_testnet_entry_v1", stop)
        with pytest.raises(ReservationReached):
            cold.step_v1()
        assert reached == ["enter_long" if venue.direction == 1 else "enter_short"]
        assert venue.post_count == 0
    finally:
        cold.close()


@pytest.mark.parametrize(
    "fault",
    [
        "empty_budget",
        "foreign_book",
        "missing_fx",
        "wide_book",
        "side_slippage",
        "adv_participation",
        "missing_day",
    ],
)
def test_btc_missing_card_inputs_clear_first_hit(runtime_case, monkeypatch, fault):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    carrier = "bull_confirmation_state" if venue.direction == 1 else "bear_confirmation_state"

    def hits():
        cursor = load_current_productive_sidestate_confirmation_cursor_v1(runtime.cursor)
        return cursor["cap61_confirmation_state"]["confirmation_side_carrier"][carrier][
            "distinct_confirmation_observation_count"
        ]

    def advance():
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)

    for _ in range(8):
        runtime.step_v1()
        if hits() == 1:
            break
        advance()
    else:
        pytest.fail("first hit missing")

    original = runtime.reads.read_original_v1

    def read(path, **query):
        import json

        if fault == "missing_fx" and query.get("instId") == "USDC-USD":
            raise ValueError("fixture FX unavailable")
        payload, received, raw = original(path, **query)
        if fault == "foreign_book" and path.endswith("/books"):
            payload["data"][0]["instId"] = "FOREIGN"
        elif fault in ("wide_book", "side_slippage") and path.endswith("/books"):
            # Shift valid levels by one percent of Mark, preserving the venue tick.
            fraction = 500 if fault == "wide_book" else 100
            shift = (venue.mark / fraction // venue.tick) * venue.tick
            for key, sign in (("asks", 1), ("bids", -1)):
                for level in payload["data"][0][key]:
                    level[0] = str(
                        Decimal(level[0])
                        + shift * (sign if fault == "wide_book" else venue.direction)
                    )
        elif fault in ("adv_participation", "missing_day") and query.get("bar") == "1Dutc":
            if fault == "missing_day":
                payload["data"].pop()
            else:
                for day in payload["data"]:
                    day[7] = "0.001"
        elif fault == "empty_budget" and path.endswith("/balance"):
            for detail in payload["data"][0]["details"]:
                if detail["ccy"] == "USDC":
                    detail["availEq"] = "0"
        else:
            return payload, received, raw
        return payload, received, json.dumps(payload).encode()

    with monkeypatch.context() as patch:
        patch.setattr(runtime.reads, "read_original_v1", read)
        advance()
        result = runtime.step_v1()
        assert result["core_status"] == "CARD_MARKET_SIDE_NOT_RELEASED"
        assert hits() == 0
        card = json.loads((runtime.root / "instrument-cards/LANE_3/latest.json").read_bytes())[
            "body"
        ]
        side = "BUY" if venue.direction == 1 else "SELL"
        reasons = {
            "wide_book": "ZKP_PAPER_SPREAD_LIMIT",
            "side_slippage": "ZKP_PAPER_SLIPPAGE_LIMIT",
            "adv_participation": "ZKP_PAPER_ADV_PARTICIPATION_LIMIT",
        }
        if fault in reasons:
            assert card["status"] == "WAITING_ENTRY_CONDITIONS"
            assert card["entry_review"]["observed_side"] == side
            assert reasons[fault] in card["entry_review"]["sides"][side]["reasons"]
            if fault == "wide_book":
                assert card["entry_review"]["sides"][side]["reasons"] == ["ZKP_PAPER_SPREAD_LIMIT"]
            opposite = "SELL" if side == "BUY" else "BUY"
            assert card["entry_review"]["sides"][opposite]["eligible"] is (fault == "side_slippage")
        elif fault == "missing_day":
            assert card["entry_review"]["reasons"] == ["ZKP_PAPER_ADV_FINALIZED_DAYS_MISSING"]
    advance()
    runtime.step_v1()
    assert hits() == 1
    assert runtime.owner.active_sum_v1() == 0 and venue.post_count == 0


def test_btc_card_first_tick_accepts_open_trade_minute(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    response = venue.response

    def with_open_minute(path, query):
        rows = response(path, query)
        if path == "/api/v5/market/candles":
            open_bar = list(rows[0])
            open_bar[0] = str(int(open_bar[0]) + 60_000)
            open_bar[-1] = "0"
            return [open_bar, *rows][: int(query["limit"][0])]
        return rows

    monkeypatch.setattr(venue, "response", with_open_minute)
    runtime.start_or_recover_v1(operator_start=start)
    assert runtime.step_v1()["core_status"] == "EVALUATED"
    assert load_current_productive_sidestate_confirmation_cursor_v1(runtime.cursor) is not None
    assert venue.post_count == 0


@pytest.mark.parametrize("stale_source", [None, "index", "ticker", "book"])
def test_entry_inventory_precedes_parallel_market_snapshot(runtime_case, monkeypatch, stale_source):
    import json
    from threading import Barrier, Event
    from src.ops import btc_demo_runtime_v1 as module

    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    inventory_done = Event()
    concurrent_reads = Barrier(3, timeout=5)
    collect = module.collect_host_account_observation_v1
    response = venue.response
    prepare = runtime.first.prepare_entry_v1
    labels = []

    def inventory(**kwargs):
        observation = collect(**kwargs)
        venue.clock += 4.246
        inventory_done.set()
        return observation

    def market(path, query):
        rows = response(path, query)
        label = {
            "/api/v5/market/ticker": "ticker",
            "/api/v5/market/books": "book",
            "/api/v5/market/index-tickers": "index",
        }.get(path)
        if label and query.get("instId") != ["USDC-USD"]:
            assert inventory_done.is_set()
            concurrent_reads.wait()
            labels.append(label)
            if label == "book":
                rows[0]["bids"][0][0] = str(venue.mark - Decimal("0.3"))
                rows[0]["bids"][1][0] = str(venue.mark - Decimal("0.4"))
            age_ms = 5001 if label == stale_source else 4800
            rows[0]["ts"] = str(int(venue.clock * 1000) - age_ms)
        return rows

    def core(**kwargs):
        observation = kwargs["observation"]
        sources = kwargs["review_testnet_card"].snapshot["sources"]

        def original(label):
            return json.loads(bytes.fromhex(sources[label]["original_hex"]))["data"][0]

        assert observation.bid_px == float(original("book")["bids"][0][0])
        assert observation.ask_px == float(original("book")["asks"][0][0])
        assert observation.index_tickers_payload["data"][0] == original("index")
        assert observation.volume == float(original("ticker")["vol24h"])
        return prepare(**kwargs)

    monkeypatch.setattr(module, "collect_host_account_observation_v1", inventory)
    monkeypatch.setattr(venue, "response", market)
    monkeypatch.setattr(runtime.first, "prepare_entry_v1", core)
    runtime.step_v1()
    assert sorted(labels) == ["book", "index", "ticker"]
    (review_path,) = runtime.root.glob("instrument-cards/LANE_3/versions/*/review.json")
    review = json.loads(review_path.read_bytes())
    if stale_source:
        assert review["sides"] == {}
        assert review["reasons"] == ["ZKP_PAPER_SOURCE_STALE_OR_FUTURE"]
    else:
        assert all(review["sides"][side]["eligible"] for side in ("BUY", "SELL"))


@pytest.mark.parametrize(
    "case",
    [
        "fresh_depth",
        "card_depth",
        "cost_reduced",
        "no_cost_cover",
        "expired_before_hold",
        "bad_fees",
    ],
)
def test_reviewed_entry_sizes_before_single_hold_and_submit(runtime_case, monkeypatch, case):
    from src.ops import btc_demo_testnet_entry_reservation_v1 as writer

    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    get = venue.response
    # Limit the exit side independently of the depth used for the opening order.
    exit_side = "bids" if venue.direction == 1 else "asks"

    def response(path, query):
        rows = get(path, query)
        bound_book = "50" if case == "card_depth" else "20"
        if path.endswith("/books") and query.get("sz") == [bound_book]:
            levels = rows[0][exit_side]
            if case == "cost_reduced":
                levels[0][1] = str(venue.lot)
                levels[1] = [
                    str(venue.mark * (Decimal("0.5") if exit_side == "bids" else Decimal("1.5"))),
                    str(2 * venue.lot),
                ]
            else:
                rows[0][exit_side] = levels[:1]
        if path.endswith("/trade-fee") and case == "no_cost_cover":
            rows[0]["feeGroup"][0]["taker"] = "-0.5"
        if path.endswith("/trade-fee") and case == "bad_fees":
            rows[0]["feeGroup"] = []
        return rows

    monkeypatch.setattr(venue, "response", response)
    assess = writer._costed_sizing_locked_v1
    quantities = []

    def observe(owner, applied, decision, **kwargs):
        assert owner.stored_reservation_count_v1() == 0
        quantities.append(decision.final_quantity)
        result = assess(owner, applied, decision, **kwargs)
        if case == "expired_before_hold":
            venue.clock += 5.01
        return result

    monkeypatch.setattr(writer, "_costed_sizing_locked_v1", observe)

    def advance_to_entry():
        for _ in range(8):
            runtime.step_v1()
            if venue.post_count:
                return
            venue.clock += 2
            venue.mark += venue.direction * Decimal(600)
        pytest.fail("original ENTER did not reach the reservation owner")

    if case in {"fresh_depth", "card_depth", "cost_reduced"}:
        advance_to_entry()
        (order,) = venue.orders
        (held,) = runtime.owner.local_commitment_readback_v1().commitments
        assert order["side"] == ("buy" if venue.direction == 1 else "sell")
        lots = [3, 2, 1] if case == "cost_reduced" else [2]
        assert quantities == [n * venue.lot for n in lots]
        assert Decimal(held.canonical_quantity) == Decimal(order["sz"]) == quantities[-1]
    else:
        reason = {
            "no_cost_cover": "MOVEMENT_OBSERVED_AMPLITUDE_DOES_NOT_EXCEED_ROUNDTRIP_COSTS",
            "expired_before_hold": "ACQUISITION_STALE",
            "bad_fees": "ENTRY_COST_SOURCE_ROW_NOT_UNIQUE",
        }[case]
        with pytest.raises(ValueError, match=reason):
            advance_to_entry()
        assert quantities == (
            [2 * venue.lot, venue.lot] if case == "no_cost_cover" else [2 * venue.lot]
        )
        assert runtime.owner.stored_reservation_count_v1() == 0
        assert runtime.owner.active_sum_v1() == 0 and venue.post_count == 0


def test_minute_rollover_requires_same_final_pair_from_prior_market(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    # First capture valid candles, but block both sides so the episode is still cold.
    response = venue.response
    wide = True

    def book(path, query):
        rows = response(path, query)
        if wide and path.endswith("/books"):
            for level in rows[0]["asks"]:
                level[0] = str(Decimal(level[0]) + 500)
        return rows

    monkeypatch.setattr(venue, "response", book)
    original_rows = {mark: venue.candles(mark) for mark in (False, True)}
    for rows in original_rows.values():
        open_row = list(rows[0])
        open_row[0] = str(int(open_row[0]) + 60_000)
        open_row[-1] = "0"
        rows.insert(0, open_row)
    monkeypatch.setattr(venue, "candles", lambda mark=False: deepcopy(original_rows[mark]))
    assert runtime.step_v1()["core_status"] == "WAITING_FOR_LIQUID_MARKET"
    prior = runtime._previous_entry_market
    assert prior is not None
    wide = False
    next_minute = (int(venue.clock) // 60 + 1) * 60
    venue.clock = next_minute
    # Changes in the unconfirmed row do not affect that proof.
    original_rows[True][0][4] = "12345"
    venue.clock += 1
    assert runtime.step_v1()["core_status"] == "EVALUATED"
    latest = json.loads((runtime.root / "instrument-cards/LANE_3/latest.json").read_bytes())
    assert latest["body"]["entry_review"]["rollover_previous_version"] == prior["version"]
    from src.ops.btc_demo_entry_card_v1 import _finalized_pair_open

    current = runtime._previous_entry_market
    for invalid_prior in (
        None,
        dict(prior, session_id="other"),
        dict(prior, instrument_id="other"),
        dict(prior, observed_unix=current["observed_unix"] + 1),
    ):
        with pytest.raises(ValueError, match="BTC_CARD_FINAL_WINDOW_MISMATCH"):
            _finalized_pair_open(current, invalid_prior)
    with pytest.raises(ValueError, match="BTC_CARD_FINAL_WINDOW_MISMATCH"):
        _finalized_pair_open(dict(current, mark_event_unix=next_minute + 60), prior)
    # A revision anywhere in the finalized trade history breaks the carry.
    original_rows[False][-1][5] = "6"
    venue.clock += 1
    runtime.step_v1()
    assert runtime._previous_entry_market is None
    original_rows[False][-1][5] = "5"
    venue.clock += 1
    runtime.step_v1()
    assert runtime._previous_entry_market is None
    venue.clock = next_minute + 60
    runtime.step_v1()
    latest = json.loads((runtime.root / "instrument-cards/LANE_3/latest.json").read_bytes())
    assert "BTC_CARD_FINAL_WINDOW_MISMATCH" in latest["body"]["entry_review"]["reasons"]
    assert venue.post_count == 0
