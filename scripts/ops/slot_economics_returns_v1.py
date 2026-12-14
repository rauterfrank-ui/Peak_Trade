"""Branch B only. Account diagnostics from verified isolated, self-financing simulations."""

from datetime import datetime, timezone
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


def _utc_seconds(stamp):
    dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    require(dt.tzinfo is not None and dt.utcoffset().total_seconds() == 0, "B_RETURN_UTC")
    return (
        Decimal((dt - datetime(1970, 1, 1, tzinfo=timezone.utc)) // datetime.resolution) / 1000000
    )


def _summary(lane, currency, initial, closed, marked, flat, started_at):
    # The observed session stops at the last verified mark, never at the planned end.
    start = _d(started_at)
    first, end = [
        (_utc_seconds(t) if lane in (2, 5) else _d(t)) for t in (marked["start"], marked["end"])
    ]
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
        capital_basis="PAPER_ISOLATED_INITIAL_EQUITY"
        if lane in (2, 5)
        else "SHADOW_MODEL_INITIAL_EQUITY",
        initial_equity_quote=str(initial),
        external_flows_quote="0",
        session_to_last_mark=session,
        closed_prefix=closed,
        marked=marked,
        executable=marked if flat else unavailable("NO_VERIFIED_FULL_CLOSE_PRICE_AND_FEE"),
        bound_capital_hours=unavailable("NO_RESERVATION_HISTORY"),
        authority="NONE",
    )


def paper_returns(slot, episodes, started_at):
    """Closed PnL excludes the successor. The separate account mark includes it."""
    require(slot in (2, 5) and episodes, "B_RETURN_PAPER_SCOPE")
    if any("account_after" not in e["execution"] for e in episodes):
        return unavailable("NO_ACCOUNT_CHECKPOINT")
    currency = episodes[0]["currency"]
    first = episodes[0]["fills"][0]["fill_event_at_utc"]
    previous = None
    net = Decimal(0)
    initial = _d(episodes[0]["execution"]["account_after"]["initial"])
    realized = funding = Decimal(0)
    entry_fee = fees = _d(episodes[0]["fills"][0]["fee"])
    for episode in episodes:
        entry, close = episode["fills"]
        checkpoint = episode["execution"]["account_after"]
        require(
            checkpoint["lane"] == f"LANE_{slot}"
            and episode["currency"] == currency
            and _d(checkpoint["initial"]) == initial
            and checkpoint["last_fill"] == close["fill_id"]
            and (
                previous is None
                or (
                    previous["fill_id"] == entry["fill_id"]
                    and previous["fill_event_at_utc"] == entry["fill_event_at_utc"]
                )
            ),
            "B_RETURN_PAPER_CHAIN",
        )
        require(
            _utc_seconds(close["fill_event_at_utc"]) >= _utc_seconds(entry["fill_event_at_utc"]),
            "B_RETURN_PAPER_TIME",
        )
        require(
            _d(checkpoint["equity"])
            == initial
            + _d(checkpoint["realized"])
            + _d(checkpoint["unrealized"])
            + _d(checkpoint["funding_signed"])
            - _d(checkpoint["fees"]),
            "B_RETURN_PAPER_EQUITY",
        )
        # Check each allocation in the same Decimal order as the owner. Summing
        # rounded episode shares can leave a residual even for a correct ledger.
        reversal_fee = _d(checkpoint["reversal_fee"])
        successor_fee = _d(checkpoint["successor_fee"])
        episode_fee = entry_fee + (reversal_fee - successor_fee)
        fees += reversal_fee
        require(
            _d(checkpoint["realized"]) - realized == _d(episode["realized"])
            and _d(checkpoint["funding_signed"]) - funding == _d(episode["funding_signed"])
            and fees == _d(checkpoint["fees"])
            and 0 <= successor_fee <= reversal_fee
            and episode_fee == _d(episode["fees"])
            and _d(episode["net"])
            == _d(episode["realized"]) + _d(episode["funding_signed"]) - episode_fee,
            "B_RETURN_PAPER_ALLOCATION",
        )
        realized, funding = _d(checkpoint["realized"]), _d(checkpoint["funding_signed"])
        entry_fee = successor_fee
        previous = close
        net += _d(episode["net"])
        mark_net = _d(checkpoint["equity"]) - initial
        # The reversal books one fee for both positions. Attribute only the
        # successor's fee and floating PnL to the difference from closed PnL.
        remainder = mark_net - (
            net + _d(checkpoint["unrealized"]) - _d(checkpoint["successor_fee"])
        )
        last = close["fill_event_at_utc"]
    seconds = _utc_seconds(last) - _utc_seconds(first)
    closed = _window(initial, net, seconds, first, last, "FILL_UTC")
    marked = _window(initial, mark_net, seconds, first, last, "FILL_UTC")
    marked["reconciliation_residual_quote"] = str(remainder)
    return _summary(slot, currency, initial, closed, marked, False, started_at)


class ShadowReturns:
    """One reader per verified lane. Preserve the last flat boundary across re-entry."""

    def __init__(self, slot, started_at):
        require(slot in (1, 4), "B_RETURN_SHADOW_SCOPE")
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
