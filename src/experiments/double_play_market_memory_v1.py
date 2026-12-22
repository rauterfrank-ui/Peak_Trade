"""Finite causal market windows. No labels, account returns or fills in feature vectors."""

from decimal import Decimal as D
from math import isfinite, log, tanh

from src.experiments.double_play_comparison_lock_v1 import digest, stamp
from src.experiments.double_play_shadow_signal_v1 import ns

NS = 10**9
LIMIT = 32
SPANS = {"PAPER": (8, 30, 120), "MARK": (480, 1800, 7200)}
FEATURES = (
    "change",
    "amplitude",
    "volatility",
    "range_position",
    "elapsed",
    "age",
    "spacing",
    "spread",
    "mid_vs_mark",
    "imbalance",
    "depth",
    "book_age",
    "held_side",
    "retracement",
    "bias",
)


def check(ok, code):
    if not ok:
        raise ValueError("MEMORY_" + code)


def quote(key, known, book_time, mark, bids, asks, held):
    """Same calculation for the archived development book and witnessed test prefix."""
    m = D(mark)
    position = D(held)
    sides = []
    for levels, direction in ((bids, -1), (asks, 1)):
        prices = [D(v[0]) for v in levels[:3]]
        quantities = [D(v[1]) for v in levels[:3]]
        check(
            prices
            and all(x.is_finite() and x > 0 for x in prices + quantities)
            and all(direction * (y - x) > 0 for x, y in zip(prices, prices[1:])),
            "LEVELS",
        )
        sides.append((prices[0], sum(quantities)))
    (bid, b), (ask, a) = sides
    check(
        m.is_finite()
        and m > 0
        and position.is_finite()
        and position
        and bid < ask
        and stamp(known)
        and stamp(book_time)
        and book_time <= known,
        "QUOTE",
    )
    return dict(
        key=key,
        time=known,
        known=known,
        book_time=book_time,
        mark=str(m),
        bid=str(bid),
        ask=str(ask),
        bids=str(b),
        asks=str(a),
        held=str(position),
    )


def development(points):
    return [
        quote(p.decision, ns(p.observed), ns(p.book_time), p.mark, p.book.bids, p.book.asks, p.old)
        for p in points
    ]


def prospective(prefix, event):
    """Cut explicitly at EXIT even during later independent replay of a full tape."""
    check(prefix and prefix[0]["kind"] == "OPEN", "OPEN")
    end = next((i for i, e in enumerate(prefix) if e["decision"] == event["decision"]), None)
    check(end and prefix[end] == event and event["kind"] == "EXIT", "EXIT")
    # Only observations of the current held position. The opening quote is not
    # a post-entry observation. Earlier positions cannot cross this boundary.
    start = max(i for i in range(end) if prefix[i]["kind"] in ("OPEN", "EXIT"))
    held = prefix[start]["target"]
    values = []
    for e in prefix[max(start + 1, end - LIMIT + 1) : end + 1]:
        t = ns(e["known"])
        check(ns(e["mark_time"]) <= t and e["kind"] in ("HOLD", "EXIT"), "SOURCE")
        values.append(
            quote(
                e["decision"],
                t,
                ns(e["book_time"]),
                e["mark"],
                e["book"]["bids"],
                e["book"]["asks"],
                held,
            )
        )
    return values


def bars(minutes, at):
    """Four-minute blocks of already validated, finalized O4 source minutes.
    Opening time is never substituted for the time a response became known.
    """
    check(len(minutes) == 120, "MINUTES")
    result = []
    previous = None
    for i in range(0, len(minutes), 4):
        rows = minutes[i : i + 4]
        for item in rows:
            row = item["original_row"]
            opened = int(row[0]) * 10**6
            check(
                (previous is None or opened == previous + 60 * NS)
                and row[5] == "1"
                and opened + 60 * NS <= ns(item["received"]) <= at,
                "FINALITY",
            )
            previous = opened
        result.append(
            dict(
                key=digest(rows),
                time=opened + 60 * NS,
                known=max(ns(v["received"]) for v in rows),
                mark=str(rows[-1]["original_row"][4]),
            )
        )
    return result


def validate(kind, rows, cut):
    check(kind in SPANS and rows and stamp(cut), "DOMAIN")
    fields = {"key", "time", "known", "mark"}
    if kind == "PAPER":
        fields.update(("book_time", "bid", "ask", "bids", "asks", "held"))
    seen = set()
    last = book = 0
    for r in rows:
        check(set(r) == fields, "SHAPE")
        t = r["time"]
        check(
            stamp(t)
            and last < t <= r["known"] <= cut
            and stamp(r["known"])
            and r["key"]
            and r["key"] not in seen
            and isfinite(float(r["mark"]))
            and float(r["mark"]) > 0,
            "ORDER",
        )
        if kind == "PAPER":
            check(
                t == r["known"]
                and stamp(r["book_time"])
                and book < r["book_time"] <= t
                and D(r["held"]) == D(rows[0]["held"]),
                "POSITION",
            )
            bid, ask, b, a, pos = map(float, (r["bid"], r["ask"], r["bids"], r["asks"], r["held"]))
            check(
                all(map(isfinite, (bid, ask, b, a, pos, b + a)))
                and 0 < bid < ask
                and min(b, a) > 0
                and pos,
                "BOOK",
            )
            book = r["book_time"]
        seen.add(r["key"])
        last = t


def features(kind, rows, cut):
    """Variable-length prefixes, with real elapsed time and no padded observations."""
    span = SPANS[kind][-1]
    rows = rows[-LIMIT:]
    validate(kind, rows, cut)
    end = rows[-1]["time"]
    rows = [r for r in rows if end - r["time"] <= span * NS]
    prices = []
    changes = []
    vectors = []
    for i, r in enumerate(rows):
        m = float(r["mark"])
        t = r["time"]
        delta = log(m / prices[-1]) if i else 0.0
        prices.append(m)
        if i:
            changes.append(delta)
        mu = sum(changes) / max(1, i)
        volatility = (sum((x - mu) ** 2 for x in changes) / max(1, i)) ** 0.5
        low, high = min(prices), max(prices)
        elapsed = (t - rows[0]["time"]) / NS
        spacing = (t - rows[i - 1]["time"]) / NS if i else 0.0
        scale = 0.001 if kind == "PAPER" else 0.01
        extra = [0.0] * 7
        if kind == "PAPER":
            bid, ask, b, a, pos = map(float, (r["bid"], r["ask"], r["bids"], r["asks"], r["held"]))
            extra = [
                tanh((ask - bid) / m / scale),
                tanh(((ask + bid) * 0.5 / m - 1) / scale),
                (b - a) / (b + a),
                tanh(log((b + a) / abs(pos)) / 5),
                tanh((t - r["book_time"]) / NS),
                1.0 if pos > 0 else -1.0,
                tanh(log(high / m if pos > 0 else m / low) / scale),
            ]
        x = [
            tanh(delta / scale),
            tanh(log(high / low) / scale),
            tanh(volatility / scale),
            (2 * m - high - low) / (high - low) if high > low else 0.0,
            elapsed / span,
            (end - t) / NS / span,
            tanh(spacing / SPANS[kind][0]),
            *extra,
            1.0,
        ]
        check(len(x) == len(FEATURES) and all(map(isfinite, x)), "FINITE")
        vectors.append(x)
    return dict(
        input=digest(rows),
        vectors=vectors,
        counts=[sum(end - r["time"] <= s * NS for r in rows) for s in SPANS[kind]],
    )
