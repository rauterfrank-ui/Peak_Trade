"""One isolated collateral simulation per independent ranked Shadow 1 session.

Only the evidence writer consumes this account. No sizing, policy, portfolio,
reservation owner or execution consumer reads its balances.
"""

from decimal import Decimal

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import (
    ReservationSizingBindingV1,
)
from src.ops.ranked_swap_shadow_observation_v1 import ranked_quote_key_v1

FIELD = "shadow_slot1_capital_v1"
MODEL = "LANE_1_SIMULATED_SIZING_HOLD_V1"
ZERO = Decimal(0)


def _check(ok):
    if not ok:
        raise ValueError("SLOT1_CAPITAL_UNRECONCILED")


def _funding(record, cycle, position, currency):
    """Debit a new quote-denominated envelope at the canonical reservation amount."""
    budget = record["budget"]
    snapshot = budget["original_snapshot"]
    valuation = record["valuation"]
    fx = Decimal(valuation[ranked_quote_key_v1("usdc_per_usdt", currency)])
    sizing = ReservationSizingBindingV1.from_dict_v1(record["sizing"])
    amount = sizing.decision.canonical_position_sizing.resulting_notional
    sizing.validate_v1(amount=amount, decision_id=record["decision_id"])
    applied = sizing.applied_input
    funds = applied.total_capital_limit
    _check(
        budget["status"] == "BOUND"
        and budget["lane_id"] == valuation["lane_id"] == "LANE_1"
        and budget["currency"] == "USDC"
        and budget["reserved_amount"] is None
        and budget["source_digest"] == digest(snapshot)
        and snapshot["session_id"] == record["session_id"] == cycle["session_id"]
        and record["cycle_id"] == cycle["cycle_id"]
        and snapshot["portfolio_currency"] == currency
        and snapshot["valuation"] == valuation
        and budget["instrument_id"] == applied.instrument_id == cycle["instrument_id"]
        and sizing.decision.final_quantity * applied.instrument.contract_multiplier == abs(position)
        and (position > 0) == (sizing.decision.selected_side.upper() == "LONG")
        and fx.is_finite()
        and fx > 0
        and ZERO < amount <= funds <= applied.account_equity
        and funds <= Decimal(budget["available_amount"]) / fx
    )
    return funds, amount


class ShadowSlot1Capital:
    """Emit one chained checkpoint with each original cycle, including no-fill cycles."""

    def __init__(self, assignment):
        self.assignment = assignment
        self.sequence = 0
        self.previous = None
        self.time = ZERO
        self.position = self.held = self.funds = ZERO
        self.active = self.currency = self.opening = None
        self.fills = set()
        self.failed = False

    def for_writer(self, cycle):
        # A failed observation must never change the bridge or suppress its original evidence.
        if not self.failed:
            try:
                return self.advance(cycle)
            except Exception:
                self.failed = True
        return dict(model=MODEL, status="UNAVAILABLE", reason="SLOT1_CAPITAL_UNRECONCILED")

    def advance(self, cycle):
        ref = self.assignment
        clock = cycle["shadow_decision_timing"]
        now = Decimal(str(clock["bridge_return_ts_unix"]))
        portfolio = cycle["portfolio_snapshot"]
        positions = portfolio["state"]["positions"]
        instrument = cycle["instrument_id"]
        position = Decimal(positions.get(instrument, {}).get("quantity", "0"))
        fill = cycle.get("fill")
        _check(
            ref["lane_id"] == "LANE_1"
            and ref["independent_shadow_session"] == cycle["session_id"]
            and ref["canonical_instrument_id"] == instrument
            and cycle["cycle_index"] == self.sequence + 1
            and now.is_finite()
            and now >= self.time
            and now >= Decimal(str(clock["decision_cycle_ts_unix"]))
            and portfolio["params"]["linear_futures_collateral"] is True
            and portfolio["orders_submitted"] is portfolio["broker_writes"] is False
            and position.is_finite()
            and set(positions) <= {instrument}
        )
        before, prior = self.held, self.active
        reason = "CHECKPOINT"
        if fill is None:
            _check(cycle.get("fill_id") is None and position == self.position)
        else:
            fid = fill["fill_id"]
            _check(
                fid
                and fid == cycle["fill_id"]
                and fid not in self.fills
                and fill["cycle_id"] == cycle["cycle_id"]
                and fill["instrument_id"] == instrument
                and cycle["canonical_market_context_typed_estimate_present"] is True
                and fill["side"] in ("BUY", "SELL")
                and position - self.position
                == Decimal(fill["quantity"]) * (1 if fill["side"] == "BUY" else -1)
            )
            self.currency = self.currency or fill["quote_currency"]
            _check(self.currency and self.currency == fill["quote_currency"])
            self.fills.add(fid)
            if not prior or position * self.position < 0:
                if not prior:
                    record = cycle["ranked_shadow_first_purchase"]
                    _check(record["entry"]["n5_assignment"] == ref)
                    self.opening = fid
                    reason = "RESERVE"
                else:
                    record = cycle["ranked_shadow_reversal"]
                    _check(record["opening_fill_id"] == self.opening)
                    reason = "REPLACE"
                self.funds, self.held = _funding(record, cycle, position, self.currency)
                self.active = digest(dict(assignment=ref, fill=fid, model=MODEL))
            else:
                record = cycle["ranked_shadow_exit"]
                _check(
                    record["opening_fill_id"] == self.opening and abs(position) < abs(self.position)
                )
                if position == 0:
                    _check(Decimal(record["position_after_contracts"]) == 0)
                    self.held, self.active, self.opening = ZERO, None, None
                    reason = "RELEASE_CONFIRMED_EXIT"
                else:
                    # No partial monetary authorization. Keep the existing hold intact.
                    reason = "REDUCE_KEEP_HOLD"
            _check(
                record["status"] == "FILLED"
                and record["fill_id"] == fid
                and Decimal(str(record["checked_at_unix"])) <= now
            )
        _check(
            set(portfolio["applied_fill_ids"]) == self.fills
            and portfolio["state"]["fill_count"] == len(self.fills)
        )
        self.sequence += 1
        self.time, self.position = now, position
        event = dict(
            model=MODEL,
            authority="NONE",
            lane="LANE_1",
            session=cycle["session_id"],
            selection=ref["selection_digest"],
            instrument=instrument,
            native=ref["venue_native_id"],
            sequence=self.sequence,
            previous=self.previous,
            cycle=cycle["cycle_id"],
            decision=cycle["decision_id"],
            fill=cycle.get("fill_id"),
            booking_digest=digest(record) if fill else None,
            portfolio=digest(portfolio),
            effective_at=str(now),
            reason=reason,
            currency=self.currency,
            prior_id=prior,
            active_id=self.active,
            before=str(before),
            after=str(self.held),
            envelope=str(self.funds),
            free=str(self.funds - self.held),
        )
        self.previous = digest(event)
        return dict(**event, event_digest=self.previous)
