"""Branch B only. Compare execution costs descriptively, never pool slot results."""

from datetime import datetime
from decimal import Decimal
from itertools import combinations

from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.scheduled_test_slots_v1.host import canonical_digest_v1


def _amount(raw):
    value = Decimal(raw)
    require(value.is_finite(), "B_NONFINITE_COST")
    return value


def _costs(turnover, fees, slippage, funding, basis):
    require(turnover > 0 and min(fees, slippage) >= 0, "B_COST_SIGN")
    if any(v is None or v == "" for v in basis.values()):
        return dict(status="UNAVAILABLE", reason="INCOMPLETE_COST_BASIS")
    # Same denominator as paper_episode_fee_observation_v1. Neither a return
    # nor a second deduction of the adverse move already in the execution price.
    return dict(
        status="OBSERVED",
        basis=basis,
        basis_digest=canonical_digest_v1(basis),
        turnover_quote=str(turnover),
        fees_quote=str(fees),
        fee_bps_on_turnover=str(fees * 10000 / turnover),
        slippage_in_fill_quote=str(slippage),
        slippage_bps_on_turnover=str(slippage * 10000 / turnover),
        funding_signed_quote=str(funding),
    )


class ShadowCosts:
    """One local portfolio, including across restart. A reversal is one booking."""

    def __init__(self):
        self.count = 0
        self.totals = dict.fromkeys(
            ("turnover_notional", "cumulative_fees", "cumulative_slippage"), Decimal(0)
        )
        self.funding = Decimal(0)

    def observe(self, cycle, action, execution):
        if execution is None:
            return None
        fill = cycle["fill"]
        snapshot = cycle["portfolio_snapshot"]
        state = snapshot["state"]
        turnover, fee, slippage = (
            _amount(fill[key]) for key in ("notional", "fee", "slippage_cost")
        )
        require(state["fill_count"] == self.count + 1, "B_SHADOW_COST_GAP")
        for key, delta in zip(self.totals, (turnover, fee, slippage)):
            self.totals[key] += delta
            require(self.totals[key] == _amount(state[key]), "B_SHADOW_COST_MISMATCH")
        # Shadow accumulates funding as a charge, unlike Paper's signed PnL.
        cumulative = _amount(state["cumulative_funding"])
        rate = snapshot["params"]["funding_rate_per_interval"]
        position = _amount(action["after_contracts"])
        charge = _amount(execution["position_after_at_mark_quote"]) * _amount(rate)
        require(
            self.funding + (charge if position >= 0 else -charge) == cumulative,
            "B_SHADOW_FUNDING_MISMATCH",
        )
        # Classify the selected producer, never an incidental time-exit signal.
        terms = {}
        if action["kind"] in ("CLOSE", "REDUCE"):
            cause = action["exit_cause"]
            terms["exit_class"] = cause["exit_class"]
            if cause["reason_code"]:
                terms["exit_reason"] = cause["reason_code"]
        elif action["kind"] in ("ENTRY", "REENTRY"):
            terms["entry_limit_usdc"] = execution["entry_limit_usdc"]
        result = _costs(
            turnover,
            fee,
            slippage,
            self.funding - cumulative,
            dict(
                family="SHADOW_SINGLE_FILL",
                **terms,
                currency=execution["currency"],
                settlement=execution["settlement_currency"],
                pricing=execution["price_source"],
                model=execution["model_digest"],
                fee_bps=execution["fee_bps"],
                rounding=execution["fee_rounding"] or "UNQUANTIZED",
                funding="POST_FILL_MODEL_CHARGE",
                rate=rate,
                action=action["kind"],
                side=fill["side"],
                contracts=fill["quantity_contracts"],
                opened_contracts=action["opened_contracts"],
                closed_contracts=action["closed_contracts"],
                base_quantity=fill["quantity"],
                clock="BOOKING"
                if fill.get("booked_at_unix") is not None
                else "DECISION_CYCLE_ONLY",
            ),
        )
        self.funding = cumulative
        self.count += 1
        return result


def paper_costs(episode):
    entry, close = episode["fills"]
    execution = episode["execution"]
    fees, slippage, realized, funding, net = (
        _amount(episode[k])
        for k in ("fees", "slippage_in_fill", "realized", "funding_signed", "net")
    )
    require(realized + funding - fees == net, "B_PAPER_NET_MISMATCH")
    require(
        entry["episode_fill_role"] == "OPEN"
        and close["episode_fill_role"] == "CLOSE"
        and entry["fill_id"] != close["fill_id"],
        "B_PAPER_COST_ROLES",
    )
    # Preserve a verified episode even when the archive has no cost allocation.
    if any(f.get(k) is None for f in (entry, close) for k in ("fee", "notional", "slippage")):
        return dict(status="UNAVAILABLE", reason="MISSING_LEG_ALLOCATION")
    turnover = Decimal(0)
    for leg, amount in ((entry, "opened_notional_quote"), (close, "closed_notional_quote")):
        value = _amount(leg["notional"])
        require(
            value == _amount(execution[amount]) > 0
            and min(_amount(leg["fee"]), _amount(leg["slippage"])) >= 0,
            "B_PAPER_COST_LEG",
        )
        turnover += value
    require(
        fees == _amount(entry["fee"]) + _amount(close["fee"])
        and slippage == _amount(entry["slippage"]) + _amount(close["slippage"])
        and episode["currency"] == execution["currency"],
        "B_PAPER_COST_MISMATCH",
    )
    start, end = (
        datetime.fromisoformat(f["fill_event_at_utc"].replace("Z", "+00:00"))
        for f in (entry, close)
    )
    elapsed = (end - start) // datetime.resolution
    require(elapsed >= 0, "B_PAPER_FILL_ORDER")
    return _costs(
        turnover,
        fees,
        slippage,
        funding,
        dict(
            family="PAPER_CLOSED_EPISODE",
            currency=execution["currency"],
            settlement=execution["settlement_currency"],
            entry_pricing=execution["entry"]["price_source"],
            close_pricing=execution["close"]["price_source"],
            entry_book_contracts=execution["entry"]["book_contracts"],
            close_book_contracts=execution["close"]["book_contracts"],
            side=execution["entry"]["book_side"],
            contracts=entry["episode_contracts"],
            base_per_contract=execution["base_per_contract"],
            tick_size=execution["tick_size"],
            entry_limit_quote=execution["entry_limit_quote"],
            fee_model=execution["fee_model"],
            fee_rate=execution["fee_rate"],
            funding=execution["funding_model"],
            clock="FILL_TO_FILL",
            duration_us=str(elapsed),
        ),
    )


def comparison_scope(packet):
    """Only non-financial grouping metadata leaves the isolated slot reader."""
    source = packet["source"]
    rows = source["observations"] if "observations" in source else source["episodes"]
    bases = {
        row["costs"]["basis_digest"]
        for row in rows
        if row.get("costs") and row["costs"]["status"] == "OBSERVED"
    }
    return dict(
        instrument=packet["instrument"],
        native=packet["native"],
        revision=packet["revision"],
        family=source["kind"],
        bases=bases,
        start=source["started_at"],
        end=packet["returned_at"],
    )


def screen_series(slots, scopes):
    """No sibling data enters a receipt. A shared selection run cannot prove independence."""
    pairs = []
    for left, right in combinations(slots, 2):
        a, b = scopes.get(left), scopes.get(right)
        reasons = []
        dependencies = ["SHARED_SCHEDULER_RUN"]
        if not a or not b:
            reasons.append("MISSING_VERIFIED_SOURCE")
        else:
            if a["instrument"] == b["instrument"] or a["native"] == b["native"]:
                if max(a["start"], b["start"]) <= min(a["end"], b["end"]):
                    dependencies.append("POSSIBLE_SHARED_MARKET_INTERVAL")
            if a["instrument"] != b["instrument"] or a["native"] != b["native"]:
                reasons.append("DIFFERENT_CONTRACT")
            if a["revision"] != b["revision"]:
                reasons.append("DIFFERENT_REVISION")
            if a["family"] != b["family"]:
                reasons.append("DIFFERENT_MEASURE")
            if not a["bases"] or not b["bases"]:
                reasons.append("NO_OBSERVED_COSTS")
            elif a["bases"].isdisjoint(b["bases"]):
                reasons.append("NO_COMMON_COST_BASIS")
        pairs.append(
            dict(
                slots=[left, right],
                exclusions=reasons,
                dependencies=dependencies,
                shared_cost_bases=sorted(a["bases"] & b["bases"]) if not reasons else [],
            )
        )
    return dict(
        scope="DESCRIPTIVE_COSTS_ONLY",
        metrics=["fee_bps_on_turnover", "slippage_bps_on_turnover"],
        independent_validation=False,
        capital_return=dict(status="UNAVAILABLE", reason="NO_FLOW_ADJUSTED_CAPITAL_SERIES"),
        pairs=pairs,
    )
