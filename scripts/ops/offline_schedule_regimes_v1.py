"""08c research measurements from a fixed public prefix. No acquisition or trading."""

from decimal import Decimal
import math
from statistics import correlation, fmean

import pandas as pd

from scripts.ops import offline_schedule_freshness_v1 as fresh
from scripts.ops import offline_schedule_provenance_v1 as trace
from trading.master_v2 import canonical_volatility_estimate_materializer_v1 as volatility

s, ctx, check = trace.s, trace.ctx, trace._check
MS = 1_000_000
SCHEMA = "s4.okx.prefix.v1"
HOST = "eea.okx.com"
ORIGINS = {k: s.dg([SCHEMA, HOST, k]) for k in ("labels", "forecast")}
# All boundaries belong to a prior study, never to the host's runtime policy.
LIMITS = {
    "efficiency",
    "vol",
    "depth_bps",
    "base_size",
    "spread_bps",
    "drawdown",
    "risk_on",
    "risk_off",
    "persistence",
    "imbalance_change",
}


def validate(policy, channels, lead):
    prior = policy["calibration"]
    check(
        set(prior) == {"start", "end", "known", "source"}
        and s.pin(prior["source"])
        and ctx._at(prior["start"])
        < ctx._at(prior["end"])
        <= ctx._at(prior["known"])
        <= trace.roles._clock(),
        "PREFIX_POLICY",
    )
    validate_design({k: v for k, v in policy.items() if k != "calibration"}, channels, lead)


def validate_design(policy, channels, lead):
    """Validate a prospective design before any calibration evidence exists."""
    fresh.validate(policy)
    limits = policy["limits"]
    check(
        set(policy) - {"freshness"}
        == {
            "schema",
            "limits",
            "samples",
            "spacing_ns",
            "max_age_ns",
            "max_gap_ns",
            "config",
        }
        and policy["schema"] == SCHEMA
        and all(channels[k] == v for k, v in ORIGINS.items())
        and s.stamp(policy["samples"])
        and 2 <= policy["samples"] <= 64
        and s.stamp(policy["max_gap_ns"])
        and s.stamp(policy["spacing_ns"])
        and policy["spacing_ns"] < policy["max_gap_ns"]
        and policy["spacing_ns"] * (policy["samples"] - 1) < min(s.MIN, policy["max_age_ns"])
        and s.stamp(policy["max_age_ns"])
        and policy["max_gap_ns"] <= policy["max_age_ns"] <= lead
        and set(limits) == LIMITS
        and all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in limits.values())
        and limits["risk_on"] < limits["risk_off"]
        and max(limits[k] for k in ("efficiency", "drawdown", "persistence")) < 1
        and limits["imbalance_change"] < 2,
        "PREFIX_POLICY",
    )


def number(x, *, signed=False):
    check(isinstance(x, str) and x.strip() == x and x, "PREFIX_NUMBER")
    n = Decimal(x)
    check(n.is_finite() and math.isfinite(float(n)) and (signed or float(n) > 0), "PREFIX_NUMBER")
    return n


def candles(rows, close, count, width):
    check(len(rows) == count, "PREFIX_LENGTH")
    for i, row in enumerate(rows, 1):
        check(
            isinstance(row, list)
            and len(row) == width
            and row[-1] == "1"
            and row[0] == str((close - i * s.MIN) // MS),
            "PREFIX_FINAL_GRID",
        )
        op, high, low, last = map(number, row[1:5])
        check(
            low <= min(op, last) <= max(op, last) <= high
            and all(number(v, signed=True) >= 0 for v in row[5:-1]),
            "PREFIX_CANDLE",
        )
    return dict(code="0", data=rows)


def book(snapshot, venue, band):
    tick, lot, size, multiplier = (number(venue[k]) for k in ("tickSz", "lotSz", "ctVal", "ctMult"))
    sides = []
    for side, sign in (("bids", -1), ("asks", 1)):
        rows = snapshot[side]
        check(0 < len(rows) <= 50, "PREFIX_DEPTH")
        levels = []
        for p, q, _, orders in rows:
            price, qty = number(p), number(q)
            check(
                price % tick == qty % lot == 0
                and int(orders) > 0
                and (not levels or sign * (price - levels[-1][0]) > 0),
                "PREFIX_LEVEL",
            )
            levels.append((price, qty))
        best = levels[0][0]
        distance = best * Decimal(str(band)) / 10000
        # A truncated book cannot prove how much is inside the band.
        check(abs(levels[-1][0] - best) >= distance, "PREFIX_COVERAGE")
        sides.append(
            (best, sum(q for p, q in levels if abs(p - best) <= distance) * size * multiplier)
        )
    (bid, b), (ask, a) = sides
    check(ask > bid, "PREFIX_CROSS")
    return dict(
        bid=float(bid),
        ask=float(ask),
        bid_base=float(b),
        ask_base=float(a),
        spread=float(20000 * (ask - bid) / (ask + bid)),
        imbalance=float((b - a) / (b + a)),
    )


def classify(policy, marks, close, books, funding, period):
    """Fixed 60-return horizon. Books are snapshots, not a reconstruction of order flow."""
    l = policy["limits"]
    prices = [float(r[4]) for r in reversed(marks["data"])]
    series = pd.Series(prices, index=pd.date_range(end=ctx._iso(close), periods=61, freq="min"))
    vol = float(
        volatility.compute_canonical_volatility_estimate_from_mark_prices_v1(series).iloc[-1]
    )
    moves = [math.log(v / u) for u, v in zip(prices, prices[1:])]
    absolute = list(map(abs, moves))
    net = math.log(prices[-1] / prices[0])
    rate = float(number(funding["fundingRate"], signed=True))
    check(net != 0 and rate != 0 and (vol < l["risk_on"] or vol > l["risk_off"]), "PREFIX_NEUTRAL")
    check(len(set(absolute[:-1])) > 1 and len(set(absolute[1:])) > 1, "PREFIX_CONSTANT")
    persistence = correlation(absolute[:-1], absolute[1:])
    peak = max(prices)
    depth = min(min(b["bid_base"], b["ask_base"]) for b in books)
    spread = fmean(b["spread"] for b in books)
    change = max(abs(a["imbalance"] - b["imbalance"]) for a, b in zip(books, books[1:]))
    start = close - 60 * s.MIN
    detail = {}

    def add(family, x, unit, limit, low, high, *, begin=start, end=close, raw=("marks",)):
        check(math.isfinite(x) and x != limit, "PREFIX_UNDECIDED")
        value = ctx.regimes._require_family_label(family, low if x < limit else high)
        detail[family] = dict(
            value=value,
            metric=x,
            unit=unit,
            threshold=limit,
            begin=ctx._iso(begin),
            event=ctx._iso(end),
            inputs=list(raw),
        )

    add(
        "TREND_RANGE",
        abs(net) / sum(absolute),
        "absolute_net_over_path_log",
        l["efficiency"],
        "range",
        "trend",
    )
    add("VOLATILITY", vol, "pt1m_log_sigma_ddof0", l["vol"], "low", "high")
    add("BULL_BEAR", net, "log_return", 0, "bear", "bull")
    add("CRASH_STATE", 1 - prices[-1] / peak, "drawdown_fraction", l["drawdown"], "normal", "crash")
    detail["CRASH_STATE"]["minutes_since_high"] = prices[::-1].index(peak)
    add(
        "RISK_ON_OFF",
        vol,
        "local_pt1m_vol_proxy",
        l["risk_on"] if vol < l["risk_on"] else l["risk_off"],
        "risk-on",
        "risk-off",
    )
    add(
        "VOLATILITY_CLUSTERING",
        persistence,
        "abs_log_pearson_lag1",
        l["persistence"],
        "weak",
        "persistent",
    )
    span = dict(begin=books[0]["event"], end=books[-1]["event"], raw=("venue", "book"))
    add("LIQUIDITY_STATE", depth, "minimum_two_sided_base", l["base_size"], "thin", "deep", **span)
    add("SPREAD_REGIME", spread, "mean_mid_bps", l["spread_bps"], "tight", "wide", **span)
    add(
        "VENUE_MICROSTRUCTURE_STATE",
        change,
        "max_abs_imbalance_step",
        l["imbalance_change"],
        "stable",
        "shifting",
        **span,
    )
    event = int(funding["ts"]) * MS
    add(
        "FUNDING_REGIME",
        rate * 3600 * ctx.NS / period,
        "expected_fraction_per_hour",
        0,
        "short-pays",
        "long-pays",
        begin=event,
        end=event,
        raw=("funding", "settled"),
    )
    detail["FUNDING_REGIME"].update(
        interval_ns=period, due=ctx._iso(int(funding["fundingTime"]) * MS)
    )
    check(set(detail) == set(ctx.regimes.REQUIRED_REGIME_FAMILIES), "PREFIX_FAMILIES")
    return detail
