"""Slot 2 only. Freeze a simulated initial margin hold at each Paper booking.

The original accounting, order and budget paths never consume these amounts.
"""

from decimal import Decimal

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest

FIELD = "paper_slot2_capital_v1"
MODEL = "LANE_2_SIMULATED_INITIAL_MARGIN_AT_FILL_V1"


def booking_event(config, account, plan, booking, previous):
    """Build from the actual post-fill account. Reproducible from its sealed checkpoint."""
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
        config["lane"] == "LANE_2"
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
        raise ValueError("SLOT2_CAPITAL_ACCOUNT_MISMATCH")
    if len(fills) == 1:
        if not (
            previous is None
            and plan["fill"] == fill
            and booking["lane_id"] == plan["budget_assessment"]["lane_id"] == "LANE_2"
            and position.qty == Decimal(fill["quantity"])
        ):
            raise ValueError("SLOT2_CAPITAL_OPENING_MISMATCH")
    elif not (
        previous
        and previous["model"] == MODEL
        and previous["sequence"] == len(fills) - 1
        and previous["session"] == session
        and previous["lane"] == "LANE_2"
        and previous["selection"] == selection == plan["binding_digest"]
        and previous["instrument"] == instrument
        and previous["native"] == native
        and previous["currency"] == currency
        and previous["fill"] == fills[-2] != fid
        and Decimal(previous["effective_at"]) <= stamp
        and previous["side"] != fill["side"]
        and "slot2_book" in plan
        and "slot5_book" not in plan
        and Decimal(plan["slot2_book"]["quantity"]) == Decimal(fill["quantity"])
        and abs(Decimal(plan["target_contracts"])) == position.qty
        and abs(Decimal(plan["current_contracts"])) + position.qty == Decimal(fill["quantity"])
    ):
        raise ValueError("SLOT2_CAPITAL_REVERSAL_MISMATCH")
    event = dict(
        model=MODEL,
        authority="NONE",
        lane="LANE_2",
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
        active_id=digest(dict(model=MODEL, session=session, selection=selection, fill=fid)),
        before=previous["after"] if previous else "0",
        after=str(held),
        equity=str(equity),
        free_at_fill=str(equity - held),
        plan_digest=digest(plan),
        accounting_digest=booking["accounting_output_digest"],
    )
    return dict(**event, event_digest=digest(event))


def record_booking(config, account, plan, booking, previous=None):
    """Attach the observation to the same immutable write. Never veto an original fill."""
    try:
        booking[FIELD] = booking_event(config, account, plan, booking, previous)
    except Exception:
        booking[FIELD] = dict(
            model=MODEL, status="UNAVAILABLE", reason="SLOT2_CAPITAL_UNRECONCILED"
        )
