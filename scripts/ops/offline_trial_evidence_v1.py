"""SL04 observations for fixed, predeclared minute MA trials, linear base quantities.

Stress is incremental on the measured path, with no resizing or inference of booked
funding. The sign test concerns disjoint blocks of marked exposure, not account PnL.
"""

import math
from collections import Counter
from copy import deepcopy
from decimal import Decimal

import pandas as pd

from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments import scheduled_research_evaluation_v1 as panel
from src.experiments.scheduled_core_learning_v1 import _require, _utc


def _trade_intervals(run, index):
    """Bind signed base quantities to non-overlapping intervals on this split's clock."""
    intervals = run["closed_trade_intervals"]
    quantities = run["closed_trade_quantities"]
    _require(len(intervals) == len(quantities), "SIZE")
    trades = []
    last = -1
    for row, recorded in zip(intervals, quantities, strict=True):
        q = row["quantity"]
        _require(
            type(q) in (float, int)
            and type(recorded) in (float, int)
            and math.isfinite(q)
            and q != 0
            and q == recorded,
            "SIZE",
        )
        entry, exit_time = (_utc(row[k]) for k in ("entry_time", "exit_time"))
        _require(entry in index and exit_time in index, "TRADE")
        a, b = index.get_loc(entry), index.get_loc(exit_time)
        _require(last <= a <= b, "TRADE")
        trades.append((a, b, q))
        last = b
    return trades


def _positions(run, bars):
    index = panel._returns(run).index
    close = bars.close.loc[index]
    gross = pd.Series(0.0, index=index)
    size = gross.copy()
    delay = gross.copy()
    for a, b, q in _trade_intervals(run, index):
        # Post-trade inventory is signed. Both legs of a reversal incur costs.
        size.iloc[a:b] = q
        for i in (a, b):
            gross.iloc[i] += abs(q) * close.iloc[i]
            # One-minute adverse move. At the terminal liquidation use the
            # observed range as an envelope, never a price from a later split.
            move = (
                abs(close.iloc[i + 1] - close.iloc[i])
                if i + 1 < len(index)
                else (bars.high.loc[index[i]] - bars.low.loc[index[i]])
            )
            delay.iloc[i] += abs(q) * move
    return gross, size, delay


def _sign_test(run, bars, block, cost):
    gross, size, _ = _positions(run, bars)
    mark = bars.mark_price.loc[size.index]
    changes = size.shift(1, fill_value=0) * mark.diff().fillna(0) - gross * cost
    # Fixed disjoint blocks. Discard only an incomplete trailing block and ties.
    sample = [
        math.fsum(changes.iloc[i : i + block]) for i in range(0, len(size) - block + 1, block)
    ]
    n = sum(x != 0 for x in sample)
    wins = sum(x > 0 for x in sample)
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / (2**n)


def _quality(fields, expected, limit):
    missing = fields.reindex(expected).isna().any(axis=1)
    movement = (
        fields[["close", "mark_price", "index_price"]]
        .pct_change(fill_method=None)
        .abs()
        .max(axis=1)
    )
    invalid = (
        (fields.low > fields[["open", "close"]].min(axis=1))
        | (fields.high < fields[["open", "close"]].max(axis=1))
        | (movement > limit)
    )
    return int(missing.sum()), int(invalid.sum()), float(movement.max())


def _challenge(fields, limit):
    """Both detectors must also report an injected fault on disposable copies."""
    pos = len(fields) // 2
    tick = fields.copy()
    tick.iloc[pos, tick.columns.get_loc("high")] = 0.0
    missing, bad, move = _quality(fields, fields.index, limit)
    _require(
        _quality(fields.drop(fields.index[pos]), fields.index, limit)[0] == 1
        and _quality(tick, fields.index, limit)[1] > 0,
        "INJECTION",
    )
    return dict(missing_fraction=missing / len(fields)), dict(
        bad_tick_count=bad, max_abs_return=move
    )


def _volume(bars):
    _require("volume" in bars and not bars.volume.isna().any(), "VOLUME_MISSING")
    _require(
        all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in bars.volume.tolist()),
        "VOLUME_INVALID",
    )
    return bars.volume


def check_execution_volume(receipt, bars):
    """Check the actual split clocks, including split-only liquidations and both reversal legs."""
    runs, _ = panel._splits(receipt)
    _require(panel._returns(runs["full"]).index.equals(bars.index), "MINUTE_GRID")
    _check_endpoints(runs, _volume(bars))


class ZeroExecution(ValueError):
    def __init__(self, split, close_ns):
        super().__init__("SCHEDULED_CORE_ZERO_VOLUME_EXECUTION_" + split.upper())
        self.close_ns = close_ns


def _check_endpoints(runs, volume):
    for name, run in runs.items():
        index = panel._returns(run).index
        _require(index.isin(volume.index).all(), "MINUTE_GRID")
        for start, end, _ in _trade_intervals(run, index):
            for i in (start, end):
                if not volume.at[index[i]] > 0:
                    raise ZeroExecution(name, index[i].value)


def funding_status(calendar):
    """Do not allow a matching label to override unequal records in a replay."""
    if "model" not in calendar and "reconciliation" not in calendar:
        # Unbound mechanical calculations do not supply a scheduled source contract.
        return None
    comparison = calendar["reconciliation"]
    status = comparison["status"]
    if status == "MATCHED":
        _require(
            calendar["includes_end"]
            and not any(comparison[k] for k in ("missing_ns", "unexpected_ns", "conflicting_ns")),
            "FUNDING_CALENDAR",
        )
        observed = comparison["observations"]
        events = calendar["events"]
        _require(len(observed) == len(events) > 0, "FUNDING_CALENDAR")
        for a, b in zip(observed, events, strict=True):
            _require(
                a["at_ns"] == b["at_ns"]
                and Decimal(a["rate"]) == Decimal(b["rate"])
                and (
                    (a["realized"] is None and b["realized"] is None)
                    or (
                        a["realized"] is not None
                        and b["realized"] is not None
                        and Decimal(a["realized"]) == Decimal(b["realized"])
                    )
                ),
                "FUNDING_CALENDAR",
            )
    else:
        _require(status in ("CALENDAR_MISMATCH", "CALENDAR_UNVERIFIED"), "FUNDING_CALENDAR")
    return status


def _funding(size, bars, policy, calendar):
    """Build adverse debits. History is ex post, never an input to a trading decision."""
    minute = 60_000_000_000
    period = policy["funding_minutes"] * minute
    shock = policy["funding_shock"]
    prior = size.shift(1, fill_value=0)
    grid = bars.index.as_unit("ns").asi8 % period == 0
    if calendar is None:
        # Standalone offline studies have only their explicitly hypothetical UTC grid.
        charges = prior.abs() * bars.mark_price * (bars.funding_rate.abs() + shock) * grid
        return charges, dict(
            status="SCENARIO_ONLY"
            if charges.any()
            else "NO_EXPOSURE"
            if grid.any()
            else "NO_EVENT",
            model="HYPOTHETICAL_UTC_GRID",
            minutes=policy["funding_minutes"],
        )
    charges = pd.Series(0.0, index=bars.index)
    events = calendar["events"]
    _require(events and events[0]["at_ns"] == bars.index[0].value - minute, "FUNDING_ANCHOR")
    rows = []
    reconciliation = funding_status(calendar)
    if reconciliation not in (None, "MATCHED"):
        return charges, dict(
            status=reconciliation,
            calendar=deepcopy(calendar),
            reference_minutes=policy["funding_minutes"],
            reference_count=int(grid.sum()),
            shock=shock,
            events=[],
            basis="RETROSPECTIVE_SCENARIO",
            account_booking=False,
        )
    for previous, event in zip(events, events[1:]):
        at = event["at_ns"]
        delta = at - previous["at_ns"]
        t = pd.Timestamp(at, unit="ns", tz="UTC")
        _require(
            delta > 0
            and delta % minute == 0
            and t in bars.index
            and float(previous["rate"]) == bars.funding_rate.at[t]
            and at <= calendar["known_ns"],
            "FUNDING_EVENT",
        )
        q = float(prior.at[t])
        mark = float(bars.mark_price.at[t])
        scenario = abs(float(previous["rate"])) + shock
        debit = abs(q) * mark * scenario
        _require(math.isfinite(debit) and (q == 0 or debit > 0), "FUNDING_DEBIT")
        charges.at[t] = debit
        rate = event["realized"]
        signed = None if rate is None else -q * mark * float(rate)
        _require(signed is None or math.isfinite(signed), "FUNDING_COMPARISON")
        rows.append(
            dict(
                at_ns=at,
                previous_ns=previous["at_ns"],
                interval_minutes=delta // minute,
                matches_grid=at % period == 0,
                previous_rate=previous["rate"],
                previous_known_before=None
                if previous["received_ns"] is None
                else previous["received_ns"] < at,
                quantity_before=q,
                mark=mark,
                scenario_rate=scenario,
                adverse_debit=debit,
                comparison=signed,
                confirmation="UNCONFIRMED"
                if rate is None
                else "ZERO_RATE"
                if float(rate) == 0
                else "CONFIRMED",
            )
        )
    status = "MEASURED" if charges.any() else "NO_EXPOSURE" if rows else "NO_EVENT"
    if status == "MEASURED" and any(r["confirmation"] == "UNCONFIRMED" for r in rows):
        status = "UNCONFIRMED"
    return charges, dict(
        status=status,
        calendar=deepcopy(calendar),
        reference_minutes=policy["funding_minutes"],
        reference_count=int(grid.sum()),
        shock=shock,
        events=rows,
        basis="RETROSPECTIVE_SCENARIO",
        account_booking=False,
    )


def observations(measured, grid, bars, cfg, policy, *, calendar=None):
    runs, metrics = panel._splits(measured)
    full = runs["full"]
    r = panel._returns(full)
    _require(
        bars.index.equals(r.index)
        and bars.index.equals(pd.date_range(bars.index[0], periods=len(bars), freq="min"))
        and all(x is True for x in bars.is_final.tolist()),
        "MINUTE_GRID",
    )
    _require(
        set(policy)
        == {
            "block_minutes",
            "alpha",
            "risk_multiplier",
            "depth_fraction",
            "max_move",
            "funding_minutes",
            "funding_shock",
            "impact_bps",
        }
        and all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in policy.values())
        and type(policy["block_minutes"]) is type(policy["funding_minutes"]) is int
        and policy["risk_multiplier"] > 1
        and policy["depth_fraction"] <= 1
        and policy["alpha"] < 1,
        "POLICY",
    )
    volume = _volume(bars)
    _check_endpoints(runs, volume)
    fields = bars[
        ["open", "high", "low", "close", "mark_price", "index_price", "volume", "funding_rate"]
    ]
    _require(
        all(math.isfinite(x) for x in fields.to_numpy().flat)
        and (fields.drop(columns=["funding_rate", "volume"]) > 0).all().all(),
        "MARKET_INPUT",
    )
    close = bars.close
    change = close.pct_change(fill_method=None).fillna(0)
    missing, bad = _challenge(fields, policy["max_move"])
    regimes = Counter("up" if x > 0 else "other" for x in change.shift(1, fill_value=0))
    points = []
    for receipt in grid:
        _require(
            all(
                measured[k] == receipt[k]
                for k in ("instrument_id", "strategy_id", "strategy_version")
            )
            and measured["source_hashes"]["dataset_sha256"]
            == receipt["source_hashes"]["dataset_sha256"]
            and measured["parameters"]["slow_window"] == receipt["parameters"]["slow_window"],
            "GRID",
        )
        other = runs
        if receipt is not measured:
            other, _ = panel._splits(receipt)
            _require(panel._returns(other["full"]).index.equals(volume.index), "MINUTE_GRID")
            _check_endpoints(other, volume)
        points.append(
            dict(
                fast_window=receipt["parameters"]["fast_window"],
                sharpe=other["full"]["statistics"]["sharpe"]["value"],
            )
        )
    _require(len({p["fast_window"] for p in points}) == len(points) >= 2, "FAMILY")
    (center,) = (p for p in points if p["fast_window"] == measured["parameters"]["fast_window"])
    score = center["sharpe"]
    _require(score == full["statistics"]["sharpe"]["value"], "CENTER")
    values = r.tolist()
    equity = pd.Series([v["value"] for v in full["equity"][1:]], index=r.index)
    cash = full["equity"][0]["value"]
    cost = cfg["backtest"]["economic_research_execution_cost"]
    fee, slip, spread = (
        cost[k] / 10000 for k in ("fee_bps", "slippage_bps", "conservative_half_spread_bps")
    )
    _require(min(fee, slip, spread) > 0 and cash == cfg["backtest"]["initial_cash"], "COST")
    gross, size, delay = _positions(full, bars)
    funding, funding_evidence = _funding(size, bars, policy, calendar)
    _require(gross.sum() > 0 and delay.sum() > 0, "UNEXERCISED_STRESS")
    # No turnover means no impact, even while holding a position. Never compute 0/0.
    traded = gross > 0
    participation = pd.Series(0.0, index=gross.index)
    depth = bars.volume.loc[traded] * close.loc[traded] * policy["depth_fraction"]
    _require((depth > 0).all() and depth.map(math.isfinite).all(), "LIQUIDITY_DEPTH")
    participation.loc[traded] = gross.loc[traded] / depth
    impact = gross * participation.pow(0.5) * policy["impact_bps"] / 10000

    def stressed(debit):
        path = equity - debit.cumsum()
        _require((path > 0).all() and all(math.isfinite(v) for v in path), "STRESS_EQUITY")
        returns = path / path.shift(1, fill_value=cash) - 1
        std = returns.std(ddof=1)
        return dict(sharpe=float(returns.mean() / std) if std else 0.0)

    base = dict(sharpe=score)
    costs = dict(
        baseline=base,
        fee=stressed(gross * fee),
        slippage=stressed(gross * slip),
    )
    if funding.any():
        costs["funding"] = stressed(funding)
    dims = {
        k: full["statistics"][k]["value"]
        for k in ("sharpe", "sortino", "profit_factor")
        if full["statistics"][k]["status"] == "COMPUTED"
    }
    train, test = metrics["train"], metrics["holdout"]
    dims.update(
        max_dd=suite._max_dd(values),
        sample_size=len(values),
        turnover=float(gross.sum() / cash),
        fee_drag=float(gross.sum() * fee / cash),
        slippage_sensitivity=score - costs["slippage"]["sharpe"],
        **(
            dict(funding_sensitivity=score - costs["funding"]["sharpe"])
            if "funding" in costs
            else {}
        ),
        tail_risk=max(0.0, -float(r.nsmallest(math.ceil(0.05 * len(r))).mean())),
        exposure=float((size.abs() * bars.mark_price / equity).mean()),
        parameter_stability=max(abs(score - p["sharpe"]) for p in points),
        oos_stability=abs(train["sharpe"] - test["sharpe"]),
        regime_concentration=max(regimes.values()) / len(r),
    )
    separated = dict(
        train_sharpe=train["sharpe"],
        test_sharpe=test["sharpe"],
        sample_size=min(train["sample_size"], test["sample_size"]),
    )
    windows = [
        dict(
            train_sharpe=metrics[a]["sharpe"],
            test_sharpe=metrics[b]["sharpe"],
            sample_size=metrics[b]["sample_size"],
            selected_before=runs[a]["period_end"],
            test_start=runs[b]["period_start"],
        )
        for a, b in (("train", "validation"), ("validation", "holdout"))
    ]
    risk = r * policy["risk_multiplier"]
    _require((risk > -1).all(), "RISK_STRESS")
    return dict(
        returns=values,
        metrics=dims,
        split_metrics=metrics,
        walk_forward_windows=windows,
        purged_split=dict(separated, purge_bars=0, disjoint_runs=True),
        embargo=dict(separated, embargo_bars=metrics["validation"]["sample_size"]),
        parameter_sensitivity=dict(center=center, points=points),
        cost_stress=costs,
        funding_evidence=funding_evidence,
        latency_stress=dict(baseline=base, stressed=stressed(delay)),
        spread_stress=dict(baseline=base, stressed=stressed(gross * spread)),
        liquidity_stress=dict(baseline=base, stressed=stressed(impact)),
        risk_stress=dict(
            baseline=dict(max_dd=dims["max_dd"]), stressed=dict(max_dd=suite._max_dd(risk.tolist()))
        ),
        regime_stress=dict(regimes={name: dict(sample_size=n) for name, n in regimes.items()}),
        missing_data_stress=missing,
        bad_tick_stress=bad,
        multiple_testing=dict(
            family_size=len(grid),
            alpha=policy["alpha"],
            correction="BONFERRONI",
            p_value=_sign_test(runs["holdout"], bars, policy["block_minutes"], fee + slip + spread),
        ),
    )
