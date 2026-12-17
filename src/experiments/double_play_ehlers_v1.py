"""Step 34. Causal shape and separate Paper re-entry paths on verified booking clocks."""

from decimal import Decimal as D
import math
import pandas as pd
from src.strategies.ehlers.ehlers_cycle_filter_strategy import EhlersCycleFilterStrategy
from src.experiments.double_play_comparison_lock_v1 import sealed, read

PERIODS = (6, 4, 8)
MINUTE = 60000


def check(ok, reason):
    if not ok:
        raise ValueError("EHLERS_" + reason)


def smoother(prices, period):
    check(period in PERIODS, "PERIOD")
    owner = EhlersCycleFilterStrategy(min_cycle_length=period)
    x = pd.Series(prices, dtype=float)
    check(
        len(x) >= owner.cfg.lookback == 100 and all(math.isfinite(v) and v > 0 for v in x),
        "HISTORY",
    )
    line = owner._super_smoother(x, period=period)
    actual = owner.generate_signals(x.to_frame("close"))
    check(
        actual.attrs.get("smoother_period") == period and actual.equals((x > line).astype(int)),
        "STRATEGY",
    )
    return line.tolist(), int(actual.iloc[-1])


def freeze(bars, known, target, source):
    times = sorted(bars)
    check(
        target
        and source
        and times
        and times[-1] + MINUTE <= known
        and all(b - a == MINUTE for a, b in zip(times, times[1:])),
        "CLOCK",
    )
    prices = [float(bars[t]) for t in times]
    close = prices[-1]
    modes = {}
    for period in PERIODS:
        line, native = smoother(prices, period)
        last = line[-1]
        modes[str(period)] = dict(
            line=last,
            slope=last - line[-2],
            gap_bp=(close / last - 1) * 10000,
            native_long=native,
            confirm=(close - last) * target > 0,
        )
    return sealed(
        dict(
            source=source,
            known_ms=known,
            open_ms=times[-1],
            age_ms=known - times[-1] - MINUTE,
            count=len(times),
            close=close,
            target=target,
            modes=modes,
        )
    )


def turns(values):
    direction = 0
    events = []
    for i, (a, b) in enumerate(zip(values, values[1:]), 1):
        sign = int(b > a) - int(b < a)
        if sign:
            if direction and direction != sign:
                events.append((i, sign))
            direction = sign
    return events


def timing(raw, filtered):
    check(len(raw) == len(filtered), "LENGTH")
    before, after = turns(raw), turns(filtered)
    matches = []
    used = set()
    for i, (start, side) in enumerate(before):
        end = before[i + 1][0] if i + 1 < len(before) else len(raw)
        hit = next((k for k, d in after if start <= k < end and d == side), None)
        if hit is not None:
            used.add(hit)
        matches.append(dict(start=start, side=side, delay=None if hit is None else hit - start))
    return dict(
        raw=len(before),
        smooth=len(after),
        matches=matches,
        missed=len(before) - len(used),
        unpaired=[k for k, d in after if k not in used],
    )


def shape(bars, opening):
    times = sorted(bars)
    check(all(b - a == MINUTE for a, b in zip(times, times[1:])), "SERIES_GAP")
    offset = times.index(opening)
    check(offset >= 99, "WARMUP")
    prices = [float(bars[t]) for t in times]
    return dict(
        opening=opening,
        changes=len(times) - offset - 1,
        periods={str(k): timing(prices[offset:], smoother(prices, k)[0][offset:]) for k in PERIODS},
    )


def trade(book, change, unit, tick, fee, legacy):
    check(unit > 0 and tick > 0 and 0 <= fee < 1, "TERMS")
    if not change:
        return dict(change=0, cash=D(0), fee=D(0), rounded=False)
    side = "BUY" if change > 0 else "SELL"
    qty = D(abs(change))
    quote = book.execution_v1(side, qty)
    check(quote is not None, "DEPTH")
    avg, amount = quote
    price = book.executable_price_v1(side, qty, tick) if legacy else avg
    turnover = (qty * price if legacy else amount) * unit
    cost = turnover * fee
    return dict(
        change=change,
        side=side,
        price=price,
        rounded=price != avg,
        turnover=turnover,
        fee=cost,
        cash=(turnover if change < 0 else -turnover) - cost,
    )


def path(events, targets, terms, funding):
    check(
        len(events) == len(targets)
        and all(a["time"] < b["time"] for a, b in zip(events, events[1:])),
        "ORDER",
    )
    check(
        len({v["time"] for v in funding}) == len(funding)
        and all(events[0]["time"] < v["time"] < events[-1]["time"] for v in funding),
        "PAYMENT",
    )
    old = 0
    net = D(0)
    rows = []
    for i, (event, target) in enumerate(zip(events, targets, strict=True)):
        check(target in (0, event["target"]), "TARGET")
        fill = trade(event["book"], target - old, **terms)
        flows = [
            v
            for v in funding
            if (i == 0 or events[i - 1]["time"] < v["time"]) and v["time"] <= event["time"]
        ]
        check(all(v["time"] != event["time"] for v in flows), "SIMULTANEOUS")
        paid = sum((old * v["per_contract"] for v in flows), D(0))
        net += fill["cash"] + paid
        rows.append(dict(target=target, fill=fill, funding=paid))
        old = target
    mark_value = old * terms["unit"] * events[-1]["mark"]
    return dict(rows=rows, mark_value=mark_value, net=net + mark_value)


def compare(events, terms, funding):
    check(len(events) > 1, "EMPTY")
    targets = [e["target"] for e in events]
    base = path(events, targets, terms, funding)
    end = len(events) - 1
    all_closed = path(events, targets[:-1] + [0], terms, funding)
    pause = path(events, [targets[0]] + [0] * end, terms, funding)
    variants = {}
    for mode in ("execution", "trigger"):
        if any(e[mode] is None for e in events[1:]):
            variants[mode] = None
            continue
        forecasts = []
        for e in events[1:]:
            b = read(e[mode], e[mode]["sha256"])
            check(b["target"] == e["target"] and b["known_ms"] <= e["time"] * 1000, "SIGNAL")
            forecasts.append(b)
        variants[mode] = {}
        for period in PERIODS:
            chosen = [i for i in range(1, end) if forecasts[i - 1]["modes"][str(period)]["confirm"]]
            selected = [q if i == 0 or i in chosen else 0 for i, q in enumerate(targets)]
            result = path(events, selected, terms, funding)
            effects = []
            for i in range(1, end):
                # Toggle one interval. Both neighboring transactions must be repriced.
                other = selected.copy()
                other[i] = 0 if i in chosen else targets[i]
                alt = path(events, other, terms, funding)
                delta = (result["net"] - alt["net"]) * (1 if i in chosen else -1)
                effects.append(
                    dict(
                        n=i,
                        accepted=i in chosen,
                        marginal=delta,
                        false_alarm=i in chosen and delta < 0,
                        missed=i not in chosen and delta > 0,
                    )
                )
            variants[mode][str(period)] = dict(
                chosen=chosen,
                path=result,
                effects=effects,
                vs_pause=result["net"] - pause["net"],
                vs_all=result["net"] - all_closed["net"],
            )
    return dict(original=base, all_closed=all_closed, pause=pause, variants=variants)
