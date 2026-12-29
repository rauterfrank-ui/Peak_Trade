"""05a. Offline readback only, with distinct Paper margin and execution hold histories."""

import json
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

from scripts.ops import paper_capital_history_v1 as capital
from scripts.ops import scheduled_double_play_source_v1 as turns
from scripts.ops.slot2_capital_history_v1 import Slot2CapitalHistory
from scripts.ops.slot5_capital_history_v1 import Slot5CapitalHistory
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.governance.capital_risk_sizing_v1 import evaluate_capital_risk_sizing_v1
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_v1 as start
from src.ops.bounded_peaktrade_system_composition_v1 import (
    xperp_paper_episode_outcome_v1 as archive,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
    current_paper_slot_capital_v1,
)
from src.ops.full_core_live_path_composition_root_v1 import (
    full_core_exchange_reconciliation_v1 as reconciliation,
)
from src.ops.full_core_live_path_composition_root_v1 import (
    external_effect_permit_durable_consume_v1 as consume,
)
from src.ops.portfolio_capital_reservation_budget_v1 import (
    durable_store_v1 as store,
    execution_v1 as execution,
)
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import (
    ReservationSizingBindingV1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)

VERSION = "stunde_null_capital.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("CAPITAL_" + reason)


def _file(path):
    _check(path.is_absolute() and path.resolve() == path and path.is_file(), "PATH")
    return path.read_bytes()


def _positive(value):
    n = D(value)
    _check(n.is_finite() and n > 0, "POSITIVE")
    return n


def _costs(costs, fields):
    values = [D(costs[key]) for key in fields]
    _check(all(v.is_finite() and v >= 0 for v in values), "COST")
    return sum(values)


def _opening(book, plan, metadata, budget):
    profile = book.profile
    opening = book.opening
    intent = plan["intent"]
    fill = opening["fill"]
    a = plan["budget_assessment"]
    size = plan["opening_sizing_contracts"]
    cost = plan["costs"]
    quote = book.slot.quote_currency
    ccy = quote.lower()
    allocation = _positive(profile["opening_allocation_usdc"])
    cash = allocation * _positive(profile["allocation_fx"])
    fx = _positive(a[ccy + "_per_usdc"])
    limit = (
        min(allocation, budget.per_entry_notional_limit, budget.per_slot_reserved_notional_limit)
        * fx
    )
    _check(
        profile["authority"]
        == opening["authority"]
        == plan["authority"]
        == intent["authority_effect"]
        == "NONE"
        and opening["execution_environment"] == "INTERNAL_SIMULATED_EXECUTION"
        and opening["status"] == "FIRST_FILL_BOOKED"
        and plan["status"] == "SIMULATED_FILL_ADMITTED"
        and plan["decision_id"] == intent["decision_id"] == opening["decision_id"]
        and plan["fill"] == fill
        and opening["opening_plan_digest"] == capital.digest(plan)
        and a == opening["budget_assessment"]
        and a["productive_entry_admitted"] is False
        and a["final_quantity_owner"] == "capital_risk_sizing_v1"
        and intent["execution_eligible"] is intent["submission_authorized"] is False
        and intent["quantity_unit"] == "CONTRACTS"
        and intent["instrument_id"] == a["instrument_id"] == book.slot.instrument_id
        and a["venue_native_id"] == book.slot.native_id
        and a["lane_id"] == book.slot.lane_id
        and fill["side"] == a["side"]
        and (intent["intent_action"], fill["side"])
        in {("ENTER_SHORT", "SELL"), ("ENTER_LONG", "BUY")}
        and cash == D(profile["initial_equity_" + ccy])
        and D(cost["notional_limit"]) == limit
        and D(a["available_budget_" + ccy]) == min(cash, limit)
        and cost["currency"] == quote,
        "PAPER_ORIGIN",
    )
    _check(sha256(metadata).hexdigest() == plan["source_hashes"]["instrument"], "METADATA")
    (meta,) = [m for m in json.loads(metadata)["data"] if m["instId"] == book.slot.native_id]
    lot, minimum, unit = map(_positive, (meta["lotSz"], meta["minSz"], meta["ctVal"]))
    qty = _positive(fill["quantity"])
    base = qty * unit
    nominal = base * _positive(fill["fill_price"])
    reserve = _costs(
        cost,
        (
            "entry_fee",
            "entry_slippage",
            "closing_slippage_allowance",
            "closing_fee_allowance",
            "funding_allowance",
        ),
    )
    _check(
        unit == book.contract_size
        and qty >= minimum
        and qty % lot == 0
        and qty
        == D(intent["quantity"])
        == D(a["quantity_contracts"])
        == D(size["cost_covered_cap"])
        <= D(size["before_cost_reserve"])
        and nominal == D(fill["notional"]) == D(cost["entry_notional"])
        and 0 <= D(cost["loss_with_costs"]) <= D(cost["loss_limit"])
        and max(nominal, base * _positive(fill["mark_price"])) + reserve <= min(cash, limit),
        "PAPER_SIZE",
    )
    return dict(
        allocation_usdc=str(allocation),
        initial_quote=str(cash),
        start_fx=profile["allocation_fx"],
        fill_fx=str(fx),
        limit=str(limit),
        lot=str(lot),
        minimum=str(minimum),
        multiplier=str(unit),
        before_costs=size["before_cost_reserve"],
        contracts=str(qty),
        notional=str(nominal),
        reserve=str(reserve),
        intent=intent["intent_action"],
        decision=plan["decision_id"],
        loss=cost["loss_with_costs"],
        loss_limit=cost["loss_limit"],
    )


def _turn(book, original, successor, record, policy, budget, bound):
    plan, fill = record["plan"], record["fill"]
    episode, _ = book.episode(original)
    raw = episode.binding.current_cursor_publication["outgoing_payload"]
    frame = raw["entry_assessment_frame"]
    _check(
        plan["episode_id"] == original.episode_id
        and plan["binding_digest"] == bound.selection_integrity_digest
        and plan["cursor_digest"] == archive.current_productive_cursor_digest_v1(raw)
        and fill["fill_id"] == "direct-reversal:" + capital.digest(plan),
        "TURN_PARENT",
    )
    account, old = turns._position(book, original)
    stamp = fill["event_time_unix"]
    market = turns.pc.read_slot2_reversal_market_v1(
        plan, slot=book.slot, session=book.root.name, policy=policy, stamp=stamp
    )
    distance = _positive(plan["scope_distance"])
    proposed = turns.pc.PaperReversalPlannerV1(
        account, budget, bound, market.trade_deadline
    ).prepare(
        market,
        lambda: stamp,
        original.position_side,
        distance,
        decision_id=plan["decision_id"],
        assessment_digest=frame["digest"],
    )
    _check("fill_terms" in proposed, "SIZING")
    priced = turns.pc.price_slot2_reversal_v1(proposed, market, account, budget)
    _check(
        all(
            priced[key] == plan[key]
            for key in ("current_contracts", "target_contracts", "costs", "protective_stop")
        )
        and all(
            D(priced["fill_terms"][key]) == D(fill[key])
            for key in ("quantity", "fill_price", "notional", "fee", "slippage_cost")
        ),
        "TERMS",
    )
    target = D(plan["target_contracts"])
    _, after = turns._position(book, successor)
    _check(
        old == D(plan["current_contracts"])
        and target == after
        and old * target < 0
        and abs(target - old) == D(fill["quantity"]) <= market.maximum_contracts
        and abs(target) >= market.minimum_order_quantity
        and target % market.lot_size == 0,
        "NATIVE",
    )
    costs = plan["costs"]
    reserve = _costs(
        costs,
        (
            "net_fee",
            "net_slippage",
            "exit_fee_allowance",
            "exit_slippage_allowance",
            "funding_allowance",
        ),
    )
    _, portfolio, limit = current_paper_slot_capital_v1(account, budget, market)
    base = abs(target) * book.contract_size
    room = min(limit, portfolio.equity) - base * max(market.mark, D(fill["fill_price"])) - reserve
    risk = D(costs["loss_limit"]) - base * distance - reserve
    _check(limit == D(costs["target_notional_limit"]) and min(room, risk) >= 0, "LIMIT")
    return dict(
        old=str(old),
        target=str(target),
        net=fill["quantity"],
        lot=str(market.lot_size),
        limit=str(limit),
        turnover=fill["notional"],
        room=str(room),
        risk_room=str(risk),
        reserve=str(reserve),
        margin=str(base * market.mark * market.native_contract.initial_margin_rate),
    )


def _event(book, reader, identity, plan, booking, prior):
    event = capital._verify_event(reader, book, identity, plan, booking, prior)
    _check(
        event["session"] == book.root.name
        and event["lane"] == book.slot.lane_id
        and event["currency"] == book.slot.quote_currency
        and event["authority"] == "NONE"
        and event["fill"] == booking["fill"]["fill_id"]
        and event["decision"] == plan["decision_id"]
        and event["reason"] == ("REPLACE" if prior else "RESERVE")
        and event["previous"] == (prior["event_digest"] if prior else None)
        and event["prior_id"] == (prior["active_id"] if prior else None)
        and event["sequence"] == (prior["sequence"] + 1 if prior else 1)
        and D(event["before"]) == (D(prior["after"]) if prior else 0)
        and (not prior or D(event["effective_at"]) >= D(prior["effective_at"]))
        and D(event["free_at_fill"]) + _positive(event["after"]) == D(event["equity"]),
        "MARGIN",
    )
    return event


def paper(root: Path, slot: int, *, manifest_pin, metadata: bytes):
    """Read pinned original simulated accounting only. Never regenerate a price clock."""
    attribution._offline()
    _check(type(slot) is int and slot in (2, 5), "SLOT")
    manifest = root / archive.MANIFEST_FILENAME
    _check(sha256(_file(manifest)).hexdigest() == manifest_pin, "ARCHIVE")
    book = archive._Archive(root, f"LANE_{slot}")
    reader = Slot2CapitalHistory() if slot == 2 else Slot5CapitalHistory()
    profile = capital._read(
        Path(__file__).resolve().parents[2] / f"docs/ops/specs/B_CAPITAL_LANE_{slot}_V1.json"
    )
    profile.pop("example")
    reader._verify_scope(profile, book, root.name)
    policy = turns.pc.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
    budget = turns.pc.load_slot_entry_budget_v1(Path(turns.pc._BUDGET_POLICY))
    bound = turns.pc.BoundInstrumentV1(**book.profile["instrument_binding"])
    end = book.read("closeout.json")
    _check(
        all(x[k] == 0 for x in (end, book.opening) for k in ("orders_sent", "permits_created")),
        "EXTERNAL",
    )
    plan = book.read("opening-plan.json")
    chain = book.closed()
    first = next(iter(chain.values()))[0]
    with accounting_decimal_context_v1():
        opening = _opening(book, plan, metadata, budget)
        prior = _event(book, reader, first, plan, book.opening, None)
        events = [dict(event=prior, episode=first.episode_id)]
        for original, successor, record in chain.values():
            terms = _turn(book, original, successor, record, policy, budget, bound)
            prior = _event(book, reader, successor, record["plan"], record, prior)
            _check(D(terms["margin"]) == D(prior["after"]), "MARGIN_RATE")
            events.append(dict(event=prior, episode=successor.episode_id, terms=terms))
    for name in ("active_id", "fill", "decision"):
        _check(len({r["event"][name] for r in events}) == len(events), "DUPLICATE")
    _check(
        prior["fill"] == end["last_booking"]["fill"]["fill_id"]
        and events[-1]["episode"] == end["last_booking"]["episode_id"]
        and _file(manifest) == book.manifest_raw
        and sha256(book.manifest_raw).hexdigest() == manifest_pin,
        "END",
    )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            slot=slot,
            session=root.name,
            manifest=manifest_pin,
            revision=book.profile["repository_sha"],
            instrument=book.slot.instrument_id,
            native=book.slot.native_id,
            quote=book.slot.quote_currency,
            opening=opening,
            events=events,
            permits=0,
            orders=0,
            successor_open=True,
        )
    )


def _history(root, account, head):
    _check(pin(head), "HEAD")
    rev = store.read_latest_budget_revision_read_only_v1(
        root, account_identity=account, expected_digest=head
    )
    items = [rev]
    while rev["sequence"] > 1:
        rev = store.read_budget_revision_read_only_v1(
            root,
            account_identity=account,
            sequence=rev["sequence"] - 1,
            expected_digest=rev["previous"],
        )
        items.append(rev)
    _check(rev["previous"] == "", "GENESIS")
    return reversed(items)


def _sizing(state, row, binding):
    source = ReservationSizingBindingV1.from_dict_v1(binding)
    amount = _positive(row["amount"])
    source.validate_v1(amount=amount, decision_id=row["decision_id"])
    applied = source.applied_input
    result = source.decision
    sized = result.canonical_position_sizing
    native = source.monetary_source
    scope = state["capital_scope"]
    bound = row["binding"]["bound"]
    _check(
        native is not None
        and scope["settlement_currency"] == "USDC"
        and scope["output_unit"] == "USDC_ACCOUNT_EQUITY"
        and pin(row["observation_id"])
        and row["observation_id"] == state["observation_id"]
        and row["binding"] == state["lane_bindings"][row["slot_id"]]
        and applied.instrument_id == native.canonical_instrument_id == bound["instrument_id"]
        and native.venue_native_id == bound["venue_native_id"]
        and applied.account_equity == D(native.account_equity_usdc)
        and amount <= applied.scope_capital_limit
        and evaluate_capital_risk_sizing_v1(applied) == result
        and sized.lot_size == applied.instrument.lot_size
        and result.final_quantity % sized.lot_size == 0,
        "SIZING",
    )
    return dict(
        observation=row["observation_id"],
        capital_scope=digest(scope),
        normalization=native.normalization_digest,
        decision=row["decision_id"],
        time=native.decision_epoch,
        observed=native.observed_at,
        native=native.venue_native_id,
        instrument=applied.instrument_id,
        currency="USDC",
        equity=str(applied.account_equity),
        ceiling=str(applied.scope_capital_limit),
        mark_native=str(native.native_reference_price),
        reference_usdc=str(applied.reference_price),
        multiplier=str(applied.instrument.contract_multiplier),
        lot=str(sized.lot_size),
        minimum=str(applied.instrument.minimum_quantity),
        raw=str(sized.raw_quantity),
        bounded=str(sized.bounded_quantity_before_rounding),
        rounding=sized.quantity_status.value,
        contracts=str(result.final_quantity),
        side=result.selected_side,
        amount=row["amount"],
    )


def _attempt(link, scope, risk, account):
    env = execution.FinalOrderEnvelopeV1(**link["envelope"])
    execution.assert_envelope_unmodified_v1(env)
    _check(
        env.quantity_unit == "CONTRACTS"
        and D(env.quantity) == D(risk["contracts"])
        and env.instrument_id == risk["native"]
        and env.td_mode == scope["bound_td_mode"]
        and env.side
        == execution.opening_order_side_v1(risk["side"].upper().removeprefix("ENTER_")).lower()
        and env.reduce_only is False,
        "ENVELOPE",
    )
    if link["phase"] == "PLAN_BOUND":
        _check(
            link["identity"] is link["reconciliation"] is None
            and "external_effect_permit" not in link,
            "PLAN",
        )
        return None
    _check(
        link["phase"] == "SUBMIT_MAY_HAVE_OCCURRED" and "external_effect_permit" in link, "PERMIT"
    )
    identity = execution.parse_exchange_reconciliation_identity_v1(link["identity"])
    permit = execution.ExternalEffectPermitV1(**link["external_effect_permit"])
    execution.assert_permit_matches_envelope_v1(permit, env)
    _check(
        type(identity) is execution.FullCoreExchangeReconciliationIdentityV1
        and identity.account_identity == account
        and identity.canonical_decision_id == risk["decision"]
        and identity.instrument_id == risk["instrument"]
        and identity.native_id == env.instrument_id
        and identity.selected_side.upper() == risk["side"].upper()
        and identity.venue.lower() == scope["bound_venue_identity"].lower()
        and identity.envelope_identity == env.envelope_id
        and identity.envelope_digest == env.envelope_digest
        and identity.clordid == env.client_order_id
        and identity.order_type == env.order_type
        and identity.order_price == env.price
        and identity.quantity_unit == env.quantity_unit
        and D(identity.final_quantity) == D(env.quantity),
        "IDENTITY",
    )
    return identity.identity_digest()


def _receipt(send_root, anchor, link):
    path = consume.durable_consume_path_v1(send_root)
    _check(path.is_absolute() and path.resolve() == path and not path.is_symlink(), "PATH")
    proof = consume.load_external_effect_durable_consume_v1(store_root=send_root)
    if anchor is None:
        _check(not proof["present"], "UNPINNED")
        return None
    _check(
        link
        and proof["present"]
        and proof["durable_consumed"]
        and proof["consumed"]
        and pin(anchor)
        and sha256(_file(path)).hexdigest() == anchor,
        "CONSUME",
    )
    record = proof["record"]
    env, permit = link["envelope"], link["external_effect_permit"]
    _check(
        record == json.loads(_file(path))
        and record["permit_id"] == permit["permit_id"]
        and record["authority_ref"] == permit["authority_ref"]
        and record["envelope_id"] == env["envelope_id"]
        and record["envelope_digest"] == env["envelope_digest"]
        and record["durable_state"] in ("SENT_INITIATED", "COMPLETED")
        and record["post_count"] == record["max_post_count"] == 1
        and all(
            record[k] is False
            for k in ("resubmit_allowed", "retry_allowed", "second_submit_allowed")
        ),
        "RECEIPT",
    )
    return record["durable_state"]


def _evidence(proof, identity, floor, qty):
    d = proof["decision"]
    _check(
        proof["identity_digest"] == identity
        and pin(proof["snapshot_digest"])
        and pin(proof["portfolio_digest"])
        and d["execution_authority_effect"] == "NONE"
        and type(d["reconciliation_complete"]) is bool
        and type(proof["matched"]) is bool
        and type(proof["reservation_released"]) is bool,
        "PROOF",
    )
    matched = proof["matched"] and d["outcome"] != execution.OUTCOME_HALTED_UNRESOLVED
    saved = D(proof.get("confirmed_filled_qty_floor", "0"))
    _check(floor <= saved <= qty, "FLOOR")
    if matched:
        _check(
            saved == D(d["cumulative_filled_qty"]) and qty - saved == D(d["remaining_qty"]),
            "QUANTITY",
        )
        _check(
            (
                d["outcome"] == reconciliation.OUTCOME_CONFIRMED_FILLED
                and saved == qty
                and d["reconciliation_complete"]
            )
            or (
                d["outcome"] == reconciliation.OUTCOME_CONFIRMED_OPEN
                and saved == 0
                and not d["reconciliation_complete"]
            )
            or (
                d["outcome"] == reconciliation.OUTCOME_CONFIRMED_PARTIALLY_FILLED
                and 0 < saved < qty
            )
            or (
                d["outcome"]
                in {execution.OUTCOME_CONFIRMED_CANCELED, execution.OUTCOME_CONFIRMED_REJECTED}
                and saved == 0
                and d["reconciliation_complete"]
            ),
            "OUTCOME",
        )
    else:
        _check(saved == floor, "UNMATCHED")
    if proof["reservation_released"]:
        _check(
            matched
            and saved == 0
            and d["reconciliation_complete"] is True
            and d["outcome"]
            in {execution.OUTCOME_CONFIRMED_CANCELED, execution.OUTCOME_CONFIRMED_REJECTED},
            "RELEASE",
        )
    return saved


def budget(root: Path, *, account, reservation, head, send_root: Path, receipt_pin):
    """Cold inspection of an isolated original V1 entry attempt. No writer or transport."""
    attribution._offline()
    with accounting_decimal_context_v1():
        return _budget(root, account, reservation, head, send_root, receipt_pin)


def _budget(root, account, reservation, head, send_root, receipt_pin):
    risk = attempt = plan = prior_proof = None
    floor = D(0)
    history = []
    phases = []
    base = None
    for rev in _history(root, account, head):
        state = rev["state"]
        rows = [r for r in state["reservations"] if r["reservation_id"] == reservation]
        if not rows:
            _check(not history and reservation not in state["execution_links"], "DISAPPEARED")
            continue
        (row,) = rows
        binding = state["sizing_bindings"][reservation]
        frozen = digest(
            dict(
                hold={
                    k: v
                    for k, v in row.items()
                    if k not in ("state", "transition_trace", "terminal_reason")
                },
                scope=state["capital_scope"],
                sizing=binding,
            )
        )
        if base is None:
            base = frozen
            risk = _sizing(state, row, binding)
        _check(frozen == base and row["binding"] == state["lane_bindings"][row["slot_id"]], "HOLD")
        link = state["execution_links"].get(reservation)
        stage = row["state"]
        released = stage == "RELEASED"
        trace = (
            ["REQUESTED", "RESERVED"]
            + ([] if stage == "RESERVED" else ["COMMITTED"])
            + (["RELEASED"] if released else [])
        )
        _check(
            row["transition_trace"] == trace
            and stage == trace[-1]
            and row["terminal_reason"] == ("RECONCILED_ENTRY_NO_FILL" if released else ""),
            "TRACE",
        )
        phase = stage
        proof = None
        if link is not None:
            _check(stage != "RESERVED", "ORDER")
            identity = _attempt(link, state["capital_scope"], risk, account)
            if plan is None:
                plan = link["envelope"]
            _check(plan == link["envelope"], "PLAN_CHANGED")
            phase = link["phase"]
            if identity is not None:
                unchanging = {k: v for k, v in link.items() if k != "reconciliation"}
                if attempt is None:
                    attempt = unchanging
                _check(attempt == unchanging, "ATTEMPT_CHANGED")
                proof = link["reconciliation"]
                if proof is not None:
                    floor = _evidence(proof, identity, floor, D(risk["contracts"]))
                    phase = "RECONCILED" if released else "OBSERVED"
                    prior_proof = proof

        _check(released == bool(proof and proof["reservation_released"]), "RELEASE")
        if not phases or phase != phases[-1]:
            phases.append(phase)
        total = sum(
            (
                D(r["amount"])
                for r in state["reservations"]
                if r["state"] in {"RESERVED", "COMMITTED"}
            ),
            D(0),
        )
        free = D(state["budget"]) - total
        history.append(
            dict(
                sequence=rev["sequence"],
                digest=rev["digest"],
                phase=phase,
                held="0" if released else row["amount"],
                total_reserved=str(total),
                unreserved_notional=str(free),
                floor=str(floor),
                proof=digest(proof) if proof else None,
                snapshot=proof["snapshot_digest"] if proof else None,
                portfolio=proof["portfolio_digest"] if proof else None,
                matched=proof["matched"] if proof else None,
            )
        )
    allowed = ["RESERVED", "COMMITTED", "PLAN_BOUND", "SUBMIT_MAY_HAVE_OCCURRED"]
    _check(
        risk
        and (
            phases == allowed[: len(phases)]
            or phases == allowed + ["OBSERVED"]
            or phases == allowed + ["RECONCILED"]
            or phases == allowed + ["OBSERVED", "RECONCILED"]
        ),
        "ORDER",
    )
    receipt = _receipt(send_root, receipt_pin, attempt)
    store.require_budget_head_read_only_v1(root, account_identity=account, expected_digest=head)
    outcome = prior_proof["decision"] if prior_proof else None
    complete = bool(
        outcome and prior_proof["matched"] and outcome["reconciliation_complete"] is True
    )
    released = phases[-1] == "RECONCILED"
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            account_digest=digest(account),
            slot=row["slot_id"],
            reservation=reservation,
            head=head,
            risk=risk,
            history=history,
            phases=phases,
            envelope=plan["envelope_digest"] if plan else None,
            permit=attempt["external_effect_permit"]["permit_id"] if attempt else None,
            attempt=digest(attempt) if attempt else None,
            consume=receipt,
            receipt=receipt_pin,
            matched=prior_proof["matched"] if prior_proof else None,
            observed_outcome=outcome["outcome"] if outcome else None,
            outcome=outcome["outcome"] if outcome and prior_proof["matched"] else None,
            reasons=prior_proof["reason_codes"] if prior_proof else [],
            order_reconciled=complete,
            confirmed_floor=str(floor),
            canceled_unfilled=str(D(risk["contracts"]) - floor)
            if complete and outcome["order_state"] == "canceled"
            else None,
            unconfirmed_contracts=str(D(risk["contracts"]) - floor)
            if attempt and not complete
            else None,
            remaining_order=outcome["remaining_qty"]
            if outcome and prior_proof["matched"] and not complete
            else None,
            held=history[-1]["held"],
            owner_released=released,
            resend_authorized=False,
            slot_change_authorized=False,
            release_authorized=False,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("paper2", "paper5", "execution", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and body["paper2"] != body["paper5"],
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "05a" else None)
        for k, v in start.routes(raw).items()
    }
