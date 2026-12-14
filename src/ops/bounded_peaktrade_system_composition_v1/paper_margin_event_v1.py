"""Stateless Paper calculation. Freeze a simulated initial margin hold at each Paper booking.

The original accounting, order and budget paths never consume these amounts.
"""

from decimal import Decimal

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


def build_event(config, account, plan, booking, previous, *, slot, model, rule=None):
    """Build from the actual post-fill account. Reproducible from its sealed checkpoint."""
    lane = f"LANE_{slot}"
    marker = f"slot{slot}_book"
    fill = booking["fill"]
    position = account.position
    session = config["session_id"]
    instrument = config["canonical_instrument_id"]
    native = config["native_instrument_id"]
    selection = config["n5_source"]["selection_digest"]
    stamp = Decimal(str(fill["event_time_unix"]))
    fid = fill["fill_id"]
    risk = account.risk_state()
    equity = account.portfolio_state().equity
    held = risk.initial_margin_required
    currency = account.contract.quote_currency
    fills = account.fill_order
    if not (
        config["lane"] == lane
        and config["surface"] == "PAPER_EXCHANGE"
        and config["authority"] == "NONE"
        and native == fill["instrument_id"] == account.contract.symbol
        and position is not None
        and position.qty > 0
        and risk.mark_price == Decimal(fill["mark_price"]) > 0
        and held.is_finite()
        and equity.is_finite()
        and 0 < held <= equity
        and stamp.is_finite()
        and stamp > 0
        and fills[-1] == fid
        and account.applied_fill_results[fid].accounting_output_digest
        == booking["accounting_output_digest"]
    ):
        raise ValueError(f"SLOT{slot}_CAPITAL_ACCOUNT_MISMATCH")
    if len(fills) == 1:
        if not (
            previous is None
            and plan["fill"] == fill
            and booking["lane_id"] == plan["budget_assessment"]["lane_id"] == lane
            and position.qty == Decimal(fill["quantity"])
        ):
            raise ValueError(f"SLOT{slot}_CAPITAL_OPENING_MISMATCH")
    elif not (
        previous
        and previous["model"] == model
        and previous["sequence"] == len(fills) - 1
        and previous["session"] == session
        and previous["lane"] == lane
        and previous["selection"] == selection == plan["binding_digest"]
        and previous["instrument"] == instrument
        and previous["native"] == native
        and previous["currency"] == currency
        and previous["fill"] == fills[-2] != fid
        and Decimal(previous["effective_at"]) <= stamp
        and previous["side"] != fill["side"]
        and set(plan).intersection({"slot2_book", "slot5_book"}) == {marker}
        and Decimal(plan[marker]["quantity"]) == Decimal(fill["quantity"])
        and abs(Decimal(plan["target_contracts"])) == position.qty
        and abs(Decimal(plan["current_contracts"])) + position.qty == Decimal(fill["quantity"])
    ):
        raise ValueError(f"SLOT{slot}_CAPITAL_REVERSAL_MISMATCH")
    event = dict(
        model=model,
        authority="NONE",
        **({"rule_digest": rule} if rule is not None else {}),
        lane=lane,
        session=session,
        instrument=instrument,
        native=native,
        selection=selection,
        sequence=len(fills),
        previous=previous["event_digest"] if previous else None,
        cycle=plan["cycle_id"],
        decision=plan["decision_id"],
        fill=fid,
        side=fill["side"],
        effective_at=str(stamp),
        currency=currency,
        reason="REPLACE" if previous else "RESERVE",
        prior_id=previous["active_id"] if previous else None,
        active_id=digest(dict(model=model, session=session, selection=selection, fill=fid)),
        before=previous["after"] if previous else "0",
        after=str(held),
        equity=str(equity),
        free_at_fill=str(equity - held),
        plan_digest=digest(plan),
        accounting_digest=booking["accounting_output_digest"],
    )
    return dict(**event, event_digest=digest(event))
