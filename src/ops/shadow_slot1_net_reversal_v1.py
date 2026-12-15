"""Simulated net reversal of an occupied, independently prepared Shadow slot."""

import json
from decimal import Decimal
from hashlib import sha256

from src.governance.capital_risk_sizing_v1 import evaluate_capital_risk_sizing_v1
from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
    _DoublePlaySizingDecisionV1,
    bind_double_play_sizing_input_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import (
    ReservationSizingBindingV1,
    _cost_limit,
    _entry_limit_usdc,
    _executable_book_price,
    _independent_entry,
    _prepared_slot4_entry,
    _native_constraints,
    _require_fresh_execution,
    _require_new_book,
    _retained_book,
    _slot4_execution,
    _slot4_check_fill,
    canonical_digest_v1,
    default_offline_replay_capital_context_v0,
    observe_ranked_entry_fx_v1,
    ranked_quote_key_v1,
    ranked_shadow_slot_budget_v1,
    request_digest_v1,
    verify_ranked_first_purchase_v1,
)
from src.ops.ranked_shadow_entry_selection_v1 import (
    _selection_context,
    observe_ranked_shadow_positions_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.contracts_v1 import (
    BullBearSwitchInputV1,
    CounterMoveInputV1,
    RunningReferenceStepInputV1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l8_running_reference_v1 import (
    apply_l8_running_reference_step_v1,
    initial_running_reference_state_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l9_counter_move_v1 import (
    apply_l9_counter_move_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l10_bull_bear_switch_v1 import (
    apply_l10_bull_bear_switch_v1,
)
from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1


def occupied_switch(instrument, quantity, anchor, mark, distance):
    regime = NakedRegimeV1.BULL if quantity > 0 else NakedRegimeV1.BEAR
    reference = initial_running_reference_state_v1(
        instrument_id=instrument, reference_price_r_t=anchor
    )
    updated = apply_l8_running_reference_step_v1(
        RunningReferenceStepInputV1(regime, mark, reference)
    )
    cm = apply_l9_counter_move_v1(CounterMoveInputV1(regime, mark, updated.state)).counter_move.cm_t
    return apply_l10_bull_bear_switch_v1(
        BullBearSwitchInputV1(regime, cm, distance, mark, updated.state)
    )


def replacement_capital_quote(snapshot, instrument, mark, limit_usdc, fx, *, close_price=None):
    """Charge the old leg's modeled closing shortfall before sizing its replacement."""
    position = snapshot["state"]["positions"][instrument]
    base = Decimal(position["quantity"])
    slip = Decimal(snapshot["params"]["slippage_bps"]) / 10000
    fee = Decimal(snapshot["params"]["fee_rate_bps"]) / 10000
    price = mark * (1 - slip if base > 0 else 1 + slip)
    if close_price is not None:
        price = close_price
    closing_net = base * (price - Decimal(position["avg_entry_price"])) - abs(base) * price * fee
    return limit_usdc / fx + min(Decimal(0), closing_net)


def affordable_book_target(snapshot, instrument, mark, limit, fx, price, target_base):
    capital = replacement_capital_quote(snapshot, instrument, mark, limit, fx, close_price=price)
    fee = Decimal(snapshot["params"]["fee_rate_bps"]) / 10000
    return target_base * price * (1 + fee) <= capital


def eligible_exit_policy(bundle):
    return not any(
        signal.triggered
        for signal in (
            bundle.profit_protection,
            bundle.time_exit,
            bundle.strategy_invalidation,
            bundle.hard_risk_reduction,
            bundle.safety_exit,
            bundle.scope_adverse_exit,
        )
    )


def prepare_reversal(owner, state, market, distance, cycle_id):
    config = json.loads(owner.config.read_bytes())
    selection, admission = _selection_context(config, state.session_id, owner.assignment)
    (position,) = observe_ranked_shadow_positions_v1(
        state, admission, session_id=state.session_id, now=owner.clock()
    ).positions
    signed = position.signed_quantity
    last = state.fill_ledger[-1]
    previous = state.cycle_ledger[last["cycle_index"] - 1]
    prior = previous.get("ranked_shadow_reversal") or previous.get("ranked_shadow_exit")
    opening = state.cycle_ledger[prior["opening_cycle_index"] - 1] if prior else previous
    purchase = opening["ranked_shadow_first_purchase"]
    entry = purchase["entry"]
    lane = selection.lane_id
    slot_label = "SLOT4" if lane == "LANE_4" else "SLOT1"
    book_fill = "fill_book" in entry
    if (
        not selection.supports_net_reversal(state.session_id)
        or not signed
        or not (
            _independent_entry(entry, state.session_id)
            or _prepared_slot4_entry(entry, state.session_id)
        )
        or previous["fill"] != last
        or last["fill_id"] not in state.portfolio.applied_fill_ids
        or entry != state.ranked_confirmed_entry_budget
        or entry["n5_assignment"] != selection.reference()
        or not verify_ranked_first_purchase_v1(opening)
        or (market.canonical_id, market.native_id)
        != (entry["instrument_id"], entry["venue_native_id"])
    ):
        raise ValueError(f"{slot_label}_REVERSAL_OPENING_MISMATCH")
    native = _native_constraints(owner.inventory, admission.instrument, global_assignment=True)
    if (
        native
        != ReservationSizingBindingV1.from_dict_v1(purchase["sizing"]).applied_input.instrument
    ):
        raise ValueError(f"{slot_label}_REVERSAL_NATIVE_CONTRACT_CHANGED")
    direction = "short" if signed > 0 else "long"
    side = "SELL" if signed > 0 else "BUY"
    parent = dict(
        session_id=state.session_id,
        cycle_id=cycle_id,
        instrument_id=market.canonical_id,
        mark_sha256=market.source_hashes["mark"],
        distance=str(distance),
        anchor_before=state.card_position_scope.anchor_price,
        previous_fill_id=last["fill_id"],
        opening_fill_id=opening["fill_id"],
        opening_cycle_index=opening["cycle_index"],
    )
    decision_id = "l10-reversal:" + canonical_digest_v1(parent)
    valuation = observe_ranked_entry_fx_v1(
        selection,
        market,
        dict(session_id=state.session_id, decision_id=decision_id, decision_outcome="net_reversal"),
        admission=admission,
        base_per_contract=native.contract_multiplier,
        transport=owner.transport,
        clock=owner.clock,
    )
    if valuation["status"] != "OBSERVED":
        raise ValueError(valuation["reason"])
    budget = ranked_shadow_slot_budget_v1(
        state, lane, owner.policy, valuation, assignment=selection
    )
    fx = Decimal(valuation[ranked_quote_key_v1("usdc_per_usdt", market.quote_currency)])
    mark = Decimal(str(market.mark))
    distance = Decimal(str(distance))
    _, limit = _entry_limit_usdc(
        config, Decimal(budget["available_amount"]), owner.policy, book_fill
    )
    available = replacement_capital_quote(
        state.portfolio.snapshot(), market.canonical_id, mark, limit, fx
    )
    if available <= 0:
        raise ValueError(f"{slot_label}_REVERSAL_BUDGET_EXHAUSTED")
    cap, _ = _cost_limit(
        state, market, native, mark, side, distance, available, available, lane=lane
    )
    stop = mark + distance if signed > 0 else mark - distance
    context = default_offline_replay_capital_context_v0(
        instrument_id=market.canonical_id,
        reference_price=mark,
        protective_stop_price=stop,
        account_equity=available,
        scope_capital_limit=cap * native.contract_multiplier * mark,
        total_capital_limit=available,
        per_trade_risk_limit=available,
        daily_loss_remaining_budget=available,
        instrument=native,
        config_digest=budget["source_digest"],
    )
    decision = _DoublePlaySizingDecisionV1(
        decision_id,
        canonical_digest_v1(parent),
        market.canonical_id,
        direction,
        "enter_" + direction,
    )
    request = bind_double_play_sizing_input_v1(decision=decision, capital_context=context)
    size = evaluate_capital_risk_sizing_v1(request)
    if size.outcome.value != "PASS" or not size.final_quantity:
        raise ValueError(f"{slot_label}_REVERSAL_SIZING_DENIED")
    target = -size.final_quantity if signed > 0 else size.final_quantity
    delta = abs(target - signed)
    if not native.minimum_quantity <= delta <= native.maximum_quantity or delta % native.lot_size:
        raise ValueError(f"{slot_label}_REVERSAL_NET_QUANTITY_INVALID")
    book = _retained_book(market)
    _require_new_book(
        prior["fill_book"] if prior else (entry.get("fill_book") or entry["liquidity_book"]), book
    )
    current, renewed = _selection_context(
        json.loads(owner.config.read_bytes()), state.session_id, owner.assignment
    )
    if current.reference() != selection.reference() or renewed.reference() != admission.reference():
        raise ValueError(f"{slot_label}_REVERSAL_GENERATION_CHANGED")
    now = owner.clock()
    renewed.require_current_v1(now)
    _require_fresh_execution(market, valuation, now, retained_book=book)
    liquidity_price = _executable_book_price(
        book,
        lane,
        market.native_id,
        native,
        side,
        delta,
        now,
        assignment=selection.reference(),
        position_session=selection.prepared_slot4_session,
    )
    execution = {}
    if "slot4_execution" in entry:
        execution["slot4_execution"] = _slot4_execution(
            entry, book, native, side, delta, now, state.portfolio.model.params.fee_rate_bps
        )
    fill_price = execution["slot4_execution"]["price"] if execution else str(liquidity_price)
    if (book_fill or execution) and not affordable_book_target(
        state.portfolio.snapshot(),
        market.canonical_id,
        mark,
        limit,
        fx,
        liquidity_price,
        abs(target) * native.contract_multiplier,
    ):
        raise ValueError("SLOT4_REVERSAL_BOOK_BUDGET_EXCEEDED")
    return dict(
        **parent,
        status="PRICED",
        **execution,
        **({"price": fill_price} if book_fill or execution else {}),
        decision_id=decision_id,
        side=side,
        position_before_contracts=str(signed),
        position_after_contracts=str(target),
        quantity_contracts=str(delta),
        quantity_base=str(delta * native.contract_multiplier),
        fx_body=(market.receipt_path.parent / "entry-fx.json").read_text(),
        checked_at_unix=now,
        fill_book=book,
        liquidity_price=str(liquidity_price),
        budget=budget,
        valuation=valuation,
        sizing=ReservationSizingBindingV1(request_digest_v1(request), request, size).to_dict_v1(),
    )


def verify_reversal(cycle, opening, first, previous_book, before, previous_cycle):
    """Cold readback against the original card, mark, capital and signed position."""
    from src.ops.ranked_swap_shadow_observation_v1 import _quote_fx_v1

    r = cycle["ranked_shadow_reversal"]
    action = cycle["intended_action"]
    if r["status"] == "BLOCKED":
        return bool(
            r.get("reason")
            and not cycle.get("fill_id")
            and not cycle.get("fill")
            and action["intended_side"] == "HOLD"
            and Decimal(action["intended_quantity"]) == 0
        )
    fill = cycle["fill"]
    parent = {
        key: r[key]
        for key in (
            "session_id",
            "cycle_id",
            "instrument_id",
            "mark_sha256",
            "distance",
            "anchor_before",
            "previous_fill_id",
            "opening_fill_id",
            "opening_cycle_index",
        )
    }
    purchase = opening["ranked_shadow_first_purchase"]
    entry = purchase["entry"]
    budget, valuation = r["budget"], r["valuation"]
    snap = budget["original_snapshot"]
    cash = Decimal(before["state"]["cash"])
    instrument = cycle["instrument_id"]
    native = ReservationSizingBindingV1.from_dict_v1(purchase["sizing"]).applied_input.instrument
    size = ReservationSizingBindingV1.from_dict_v1(r["sizing"])
    mark = Decimal(str(cycle["feature_regime"]["mark_price"]))
    distance = Decimal(str(cycle["ranked_shadow_position_scope"]["distance"]))
    pos = before["state"]["positions"][instrument]
    signed = Decimal(pos["quantity"]) / native.contract_multiplier
    target = Decimal(r["position_after_contracts"])
    side = "SELL" if signed > 0 else "BUY"
    contracts = abs(target - signed)
    qty = contracts * native.contract_multiplier
    scope = cycle["ranked_shadow_position_scope"]
    switch = occupied_switch(
        instrument, signed, scope["anchor_before"], float(mark), float(distance)
    )
    origin = first["ranked_shadow_first_purchase"]["budget"]
    cash_change = cash - Decimal(origin["original_snapshot"]["original_portfolio"]["state"]["cash"])
    quote = opening["fill"]["quote_currency"]
    fx_digest = sha256(r["fx_body"].encode()).hexdigest()
    fx, edge = _quote_fx_v1(
        json.loads(r["fx_body"]),
        valuation["valuation_epoch"],
        fx_digest,
        fill["quantity_unit"],
        quote,
    )
    available = min(
        Decimal(origin["available_amount"]) + cash_change * fx,
        Decimal(snap["test_allocation_usdc"]),
        Decimal(snap["policy"]["per_slot_reserved_notional_limit"]),
        cash * fx,
        Decimal(before["state"]["equity"]) * fx,
    )
    last_id = previous_book["fill_id"] if previous_book else opening["fill_id"]
    _require_new_book(
        previous_book["fill_book"]
        if previous_book
        else (entry.get("fill_book") or entry["liquidity_book"]),
        r["fill_book"],
    )
    price = _executable_book_price(
        r["fill_book"],
        entry["lane_id"],
        entry["venue_native_id"],
        native,
        side,
        contracts,
        r["checked_at_unix"],
        assignment=entry["n5_assignment"],
        position_session=entry.get("slot4_position_session"),
    )
    size.validate_v1(
        amount=abs(target) * native.contract_multiplier * mark, decision_id=r["decision_id"]
    )
    source_valid = (
        cycle.get("orders_authorized") is False
        and cycle.get("live_authorized") is False
        and not any(
            signal.get("triggered")
            for signal in cycle["cap65_exit_producers"].values()
            if isinstance(signal, dict)
        )
        and cycle["price_basis"]["price_field"] == "markPx"
        and float(mark) == cycle["price_basis"]["mid_price"]
        and valuation["market_event_unix"] == cycle["price_basis"]["event_ts_unix"]
        and valuation["instrument_id"] == instrument
        and valuation["venue_native_id"] == entry["venue_native_id"]
        and valuation["decision_outcome"] == "net_reversal"
        and (
            _independent_entry(entry, cycle["session_id"])
            or _prepared_slot4_entry(entry, cycle["session_id"])
        )
        and budget["lane_id"] == valuation["lane_id"] == entry["lane_id"]
    )
    parent_valid = (
        r["status"] == "FILLED"
        and (r["session_id"], r["instrument_id"], r["cycle_id"])
        == (cycle["session_id"], instrument, cycle["cycle_id"])
        and r["decision_id"]
        == "l10-reversal:" + canonical_digest_v1(parent)
        == fill["reversal_decision_id"]
        and r["opening_fill_id"] == opening["fill_id"]
        and r["opening_cycle_index"] == opening["cycle_index"]
        and r["previous_fill_id"] == last_id
        and r["fill_id"] == fill["fill_id"] == cycle["fill_id"]
    )
    signal_valid = (
        switch.switch_condition_met
        and scope["anchor_before"] == previous_cycle["ranked_shadow_position_scope"]["anchor_after"]
        and r["anchor_before"] == scope["anchor_before"]
        and float(mark) == scope["anchor_after"]
        and distance == Decimal(r["distance"])
        and cycle["safety_result"] == "PASS"
        and action["position_management_decision_id"] == r["decision_id"]
        and action["decision_outcome"] == "net_reversal"
        and action["intent_action"] == "NET_REVERSAL"
        and action["quantity_source"] == "occupied_l10_net_delta"
    )
    sizing_valid = (
        signed == Decimal(r["position_before_contracts"])
        and signed * target < 0
        and size.applied_input.instrument == native
        and size.decision == evaluate_capital_risk_sizing_v1(size.applied_input)
        and size.request_digest == request_digest_v1(size.applied_input)
        and size.applied_input.reference_price == mark
        and size.applied_input.protective_stop_price
        == (mark + distance if signed > 0 else mark - distance)
        and size.applied_input.selected_side.lower() == ("short" if signed > 0 else "long")
        and size.decision.final_quantity == abs(target)
    )
    booking_valid = (
        Decimal(fill["mark_price"]) == mark
        and fill["side"] == action["intended_side"] == r["side"] == side
        and contracts == Decimal(fill["quantity_contracts"]) == Decimal(r["quantity_contracts"])
        and qty
        == Decimal(action["intended_quantity"])
        == Decimal(r["quantity_base"])
        == Decimal(fill["quantity"])
        and target * native.contract_multiplier
        == Decimal(cycle["portfolio_snapshot"]["state"]["positions"][instrument]["quantity"])
        and native.minimum_quantity <= contracts <= native.maximum_quantity
        and not contracts % native.lot_size
        and price == Decimal(r["liquidity_price"])
        and all(
            fill[k] == opening["fill"][k]
            for k in ("quantity_unit", "quote_currency", "settlement_currency")
        )
    )
    limit = min(
        available,
        Decimal(
            purchase["capacity"]["configured_entry_limit_usdc"]
            or snap["policy"]["per_entry_notional_limit"]
        ),
        Decimal(snap["policy"]["per_entry_notional_limit"]),
    )
    fill_price = price
    if "slot4_execution" in entry:
        fill_price = _slot4_check_fill(
            cycle, r, entry, r["fill_book"], native, side, contracts, r["checked_at_unix"]
        )
    elif "slot4_execution" in r or "slot4_execution_digest" in fill:
        return False
    if "fill_book" in entry:
        limit = min(limit, Decimal("10"))
    if "fill_book" in entry or "slot4_execution" in entry:
        if (
            r.get("price") != str(fill_price)
            or Decimal(fill["fill_price"]) != fill_price
            or not affordable_book_target(
                before, instrument, mark, limit, fx, price, abs(target) * native.contract_multiplier
            )
        ):
            return False
    elif "price" in r:
        return False
    budget_valid = (
        budget["source_digest"] == canonical_digest_v1(snap) == size.applied_input.config_digest
        and size.applied_input.account_equity
        == replacement_capital_quote(
            before,
            instrument,
            mark,
            limit,
            fx,
        )
        and before == snap["original_portfolio"]
        and snap["valuation"] == valuation
        and snap["slot_opening_fill_id"] == first["fill_id"]
        and snap["slot_opening_budget_digest"] == origin["source_digest"]
        and snap["policy"] == origin["original_snapshot"]["policy"]
        and snap["test_allocation_usdc"] == origin["original_snapshot"]["test_allocation_usdc"]
        and fx_digest == valuation["original_fx_sha256"]
        and edge == valuation["edge_digest"]
        and valuation["mark_sha256"] == r["mark_sha256"]
        and valuation["decision_id"] == r["decision_id"]
        and valuation["n5_selection_digest"] == entry["n5_assignment"]["selection_digest"]
        and fx == Decimal(valuation[ranked_quote_key_v1("usdc_per_usdt", quote)])
        and cash_change == Decimal(snap["cash_change_quote"])
        and available == Decimal(budget["available_amount"])
        and abs(target) * native.contract_multiplier * mark
        <= size.applied_input.account_equity
        <= available / fx
    )
    return all(
        (source_valid, parent_valid, signal_valid, sizing_valid, booking_valid, budget_valid)
    )
