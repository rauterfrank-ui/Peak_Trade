"""Branch B only. Account diagnostics from verified isolated, self-financing simulations."""

from decimal import Decimal

from scripts.ops.scheduled_test_slots_v1.journal import require


def _d(value):
    number = Decimal(str(value))
    require(number.is_finite(), "B_RETURN_NONFINITE")
    return number


def unavailable(reason):
    return dict(status="UNAVAILABLE", reason=reason)


def _window(initial, net, seconds, first, last, clock):
    """First execution to observation, including flat gaps. Rates are not forecasts."""
    require(seconds >= 0 and initial > 0, "B_RETURN_DOMAIN")
    return dict(
        status="OBSERVED",
        start=first,
        end=last,
        clock=clock,
        elapsed_seconds=str(seconds),
        net_quote=str(net),
        return_on_initial_equity=str(net / initial),
        time_adjusted=dict(
            status="OBSERVED",
            initial_equity_hours_quote=str(initial * seconds / 3600),
            net_quote_per_hour=str(net * 3600 / seconds),
            return_per_initial_equity_hour=str(net * 3600 / (initial * seconds)),
        )
        if seconds
        else unavailable("ZERO_ELAPSED_TIME"),
    )


def _summary(lane, currency, initial, closed, marked, flat, started_at):
    # The observed session stops at the last verified mark, never at the planned end.
    start = _d(started_at)
    first, end = [_d(t) for t in (marked["start"], marked["end"])]
    require(start <= first <= end, "B_RETURN_SESSION_CLOCK")
    session = _window(
        initial, _d(marked["net_quote"]), end - start, str(start), str(end), "UNIX_SECONDS"
    )
    session["pre_entry_seconds"] = str(first - start)
    session["end_basis"] = marked["clock"]
    # These accounting owners have fixed opening equity and no deposit/withdrawal
    # posting type. The identity is checked before accepting a zero flow.
    return dict(
        lane=lane,
        currency=currency,
        capital_basis="SHADOW_MODEL_INITIAL_EQUITY",
        initial_equity_quote=str(initial),
        external_flows_quote="0",
        session_to_last_mark=session,
        closed_prefix=closed,
        marked=marked,
        executable=marked if flat else unavailable("NO_VERIFIED_FULL_CLOSE_PRICE_AND_FEE"),
        bound_capital_hours=unavailable("NO_RESERVATION_HISTORY"),
        authority="NONE",
    )


class ShadowReturns:
    """One reader per verified lane. Preserve the last flat boundary across re-entry."""

    def __init__(self, slot, started_at):
        require(slot == 1, "B_RETURN_SHADOW_SCOPE")
        self.started_at = started_at
        self.slot = slot
        self.first = None
        self.closed = unavailable("NO_FLAT_CLOSE")
        self.result = unavailable("NO_FILL")

    def observe(self, cycle, action):
        if self.result.get("reason") in ("UNRECONCILED_CASH", "UNSUPPORTED_ACCOUNT_MODEL"):
            return
        fill = cycle.get("fill")
        if self.first is None and not fill:
            return
        require(action["lane"] == f"LANE_{self.slot}", "B_RETURN_SHADOW_LANE")
        snapshot = cycle["portfolio_snapshot"]
        state = snapshot["state"]
        params = snapshot["params"]
        stamp = _d(cycle["shadow_decision_timing"]["decision_cycle_ts_unix"])
        initial = _d(params["initial_equity"])
        if self.first is None:
            self.first = self.previous = stamp
            self.key = (
                cycle["session_id"],
                cycle["instrument_id"],
                snapshot["model_digest"],
                initial,
            )
            self.currency = fill["quote_currency"]
        require(
            stamp >= self.previous
            and self.key
            == (cycle["session_id"], cycle["instrument_id"], snapshot["model_digest"], initial)
            and (not fill or fill["quote_currency"] == self.currency)
            and set(state["positions"]) <= {cycle["instrument_id"]},
            "B_RETURN_SHADOW_CHAIN",
        )
        self.previous = stamp
        if params.get("linear_futures_collateral") is not True:
            self.result = unavailable("UNSUPPORTED_ACCOUNT_MODEL")
            return
        cash = _d(state["cash"])
        equity = _d(state["equity"])
        floating = _d(state["unrealized_pnl"])
        flat = _d(action["after_contracts"]) == 0
        require(cash + floating == equity and (not flat or not floating), "B_RETURN_SHADOW_EQUITY")
        # No unobserved transfers may be inferred from a balance difference.
        if (
            initial
            + _d(state["realized_pnl"])
            - _d(state["cumulative_fees"])
            - _d(state["cumulative_funding"])
            != cash
        ):
            self.result = unavailable("UNRECONCILED_CASH")
            return
        marked = _window(
            initial,
            equity - initial,
            stamp - self.first,
            str(self.first),
            str(stamp),
            "DECISION_CYCLE_UNIX",
        )
        if action["kind"] == "CLOSE":
            self.closed = marked
        self.result = _summary(
            self.slot, self.currency, initial, self.closed, marked, flat, self.started_at
        )
