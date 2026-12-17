"""Step 32. Final trade windows, aggressor evidence and distinct snapshots."""

from decimal import Decimal as D

MINUTE = 60000
WINDOWS = (1, 5, 15, 60)


def check(ok, reason):
    if not ok:
        raise ValueError("MARKET_FLOW_" + reason)


def number(x):
    check(not isinstance(x, (bool, float)), "TYPE")
    n = D(x)
    check(n.is_finite(), "NUMBER")
    return n


def minute_rows(raw, end, unit):
    check(type(end) is int and end > 0 and end % MINUTE == 0 and unit > 0, "GRID")
    result = {}
    for row in raw:
        check(len(row) == 9 and row[-1] in ("0", "1"), "TRADE_BAR")
        if row[-1] == "0":
            continue
        t = int(row[0])
        check(0 < t < end and not t % MINUTE and t not in result, "CLOCK")
        o, h, l, c, q, base, cash = map(number, row[1:8])
        check(
            0 < l <= min(o, c) <= max(o, c) <= h
            and q >= 0
            and q * unit == base
            and l * base <= cash <= h * base,
            "UNITS",
        )
        result[t] = (o, h, l, c, q, base, cash)
    return result


def pressure(symbol, rows, start, end, known, unit, tape=None):
    """Tape is a complete, source-attested interval plus executions, all clocks in ms."""
    if tape is None:
        return dict(status="NO_TAPE", pressure=None)
    if not (
        tape["complete"] is True
        and not tape.get("gaps")
        and tape["symbol"] == symbol
        and tape["start"] <= start < end <= tape["end"] <= tape["known"] <= known
        and tape["receipt"]
    ):
        return dict(status="COVERAGE", pressure=None)
    seen = {}
    totals = {t: [D(0), D(0), D(0)] for t in range(start, end, MINUTE)}
    for trade in tape["trades"]:
        t = int(trade["ts"])
        key = (trade["instId"], trade["tradeId"])
        q, price = number(trade["sz"]), number(trade["px"])
        side = trade["side"]
        check(
            key[0] == symbol
            and isinstance(key[1], str)
            and key[1].strip()
            and side in ("buy", "sell")
            and q > 0
            and price > 0
            and tape["start"] <= t < tape["end"]
            and t <= trade["known"] <= tape["known"],
            "TRADE",
        )
        identity = (t, side, q, price)
        if key in seen:
            check(seen[key] == identity, "CONFLICT")
            continue
        seen[key] = identity
        if start <= t < end:
            minute = t - t % MINUTE
            check(minute in rows and rows[minute][2] <= price <= rows[minute][1], "PRICE")
            totals[minute][int(side == "sell")] += q
            totals[minute][2] += price * q * unit
    for t, (buy, sell, cash) in totals.items():
        if t not in rows or buy + sell != rows[t][4] or cash != rows[t][6]:
            return dict(status="UNRECONCILED", pressure=None)
    buys = sum(v[0] for v in totals.values())
    sells = sum(v[1] for v in totals.values())
    total = buys + sells
    return dict(
        status="MATCHED" if total else "ZERO",
        buy=buys,
        sell=sells,
        buyer_share=buys / total if total else None,
        pressure=(buys - sells) / total if total else None,
        receipt=tape["receipt"],
    )


def windows(symbol, raw, end, known, unit, tape=None):
    check(known >= end, "FUTURE")
    rows = minute_rows(raw, end, unit)
    result = {}
    for n in WINDOWS:
        start = end - MINUTE * n
        w = result[str(n)] = dict(start=start, end=end, status="GAP", pressure=None)
        if any(t not in rows for t in range(start, end, MINUTE)):
            continue
        bars = [rows[t] for t in range(start, end, MINUTE)]
        o = bars[0][0]
        c = bars[-1][3]
        h = max(v[1] for v in bars)
        l = min(v[2] for v in bars)
        qty, base, cash = (sum(v[k] for v in bars) for k in (4, 5, 6))
        # Equally long adjacent past window only. No partial comparison.
        earlier = [rows.get(t) for t in range(start - n * MINUTE, start, MINUTE)]
        ref = sum(v[6] for v in earlier) if all(earlier) else None
        w.update(
            status="FINAL",
            open=o,
            high=h,
            low=l,
            close=c,
            body=c - o,
            span=h - l,
            upper=h - max(o, c),
            lower=min(o, c) - l,
            contracts=qty,
            base=base,
            quote=cash,
            vwap=cash / base if base else None,
            prior_quote=ref,
            relative_quote=cash / ref if ref else None,
        )
        flow = pressure(symbol, rows, start, end, known, unit, tape)
        w.update(pressure=flow["pressure"], flow=flow)
    return result


def depth(book, old, target, unit):
    check(old and unit > 0 and (target is None or old * target < 0), "SIZE")
    bid = book.bids[0][0]
    ask = book.asks[0][0]
    check(0 < bid < ask, "BOOK")

    def leg(q):
        side = "BUY" if q > 0 else "SELL"
        value = book.execution_v1(side, abs(q))
        return dict(
            side=side,
            contracts=abs(q),
            vwap=value[0] if value else None,
            turnover=value[1] * unit if value else None,
        )

    return dict(
        bid=bid,
        ask=ask,
        spread_bp=(ask - bid) * 20000 / (ask + bid),
        bid_contracts=sum(v for _, v in book.bids),
        ask_contracts=sum(v for _, v in book.asks),
        close=leg(-old),
        reverse=leg(target - old) if target else None,
        return_leg=leg(-target) if target else None,
    )


def funding(raw, now, old, unit, mark):
    rate = number(raw["fundingRate"])
    prev, due, nxt = (int(raw[k]) for k in ("prevFundingTime", "fundingTime", "nextFundingTime"))
    check(
        raw["method"] == "current_period"
        and prev <= now < due < nxt
        and number(raw["minFundingRate"]) <= rate <= number(raw["maxFundingRate"]),
        "FUNDING",
    )
    return dict(
        rate=rate,
        period_ms=due - prev,
        due_ms=due,
        remaining_ms=due - now,
        estimated_cost={
            str(n): None
            if now + n * MINUTE >= nxt
            else old * unit * mark * rate
            if now + n * MINUTE >= due
            else D(0)
            for n in WINDOWS
        },
    )


def compare(rows, labels):
    """Paired, expanding-prefix Brier diagnostics. Never infer trade side from candles."""
    from src.experiments.slot_signal_horizon_v1 import _fit
    from src.experiments.double_play_comparison_lock_v1 import sealed
    from datetime import datetime

    baseline = ("spread_bp", "counter_d")
    history = []
    pairs = []
    seen = set()
    pending = {x["decision"]: x for x in labels}
    check(len(pending) == len(labels), "LABELS")
    for row in rows:
        key = row["decision"]
        if key not in pending:
            continue
        item = pending.pop(key)
        source = item["forecast"]["body"]["source"]
        check(source["episode"] not in seen and number(source["cash_d"]) > 0, "EPISODE")
        seen.add(source["episode"])
        dt = datetime.fromisoformat(row["known"].replace("Z", "+00:00"))
        check(dt.tzinfo is not None, "UTC")
        now = int(D(str(dt.timestamp())) * 10**9)
        side = "long" if row["position"] > 0 else "short"
        check(
            source["decision"] == key
            and source["side"] == side
            and source["known_ns"] == now
            and D(source["counter_d"]) == row["counter_d"],
            "MATCH",
        )
        f = dict(
            spread_bp=row["depth"]["spread_bp"],
            counter_d=row["counter_d"],
            basis=row["basis_bp"],
            funding=row["funding"]["rate"],
            bid_depth=row["depth"]["bid_contracts"],
            ask_depth=row["depth"]["ask_contracts"],
        )
        for n, w in row["windows"].items():
            for field in (
                "relative_quote",
                "pressure",
                "body",
                "upper",
                "lower",
                "span",
                "oi_change",
            ):
                f[field + n] = w.get(field)
        forecasts = {}
        for extra, val in f.items():
            if extra in baseline:
                continue
            if val is None:
                forecasts[extra] = dict(status="MISSING")
                continue
            train = [
                v
                for v in history
                if v["side"] == side and v["known"] < now and v["features"][extra] is not None
            ]
            pair = {}
            for arm, keys in (("base", baseline), ("plus", baseline + (extra,))):
                fit = _fit(train, f, keys, D(1))
                n = fit.get("n", 0)
                pair[arm] = dict(
                    parents=fit.get("parents", []),
                    cuts=fit.get("boundaries", {}),
                    probability=str(D(1 + fit["positive"]) / (2 + n)) if n else None,
                )
            forecasts[extra] = dict(
                status="PAIRED" if pair["plus"]["probability"] else "NO_MATCH", **pair
            )
        frozen = sealed(dict(decision=key, known=now, forecasts=forecasts))
        label = item["label"]
        if not label:
            pairs.append(dict(frozen=frozen, errors=None))
            continue
        check(
            label["known_ns"] > now
            and label["signal"] == item["guard"]
            and all(v["fill"] != label["confirmation"] for v in history),
            "LABEL",
        )
        delta = number(label["close_advantage"])
        check(delta == -number(label["hold_extra"]), "DELTA")
        errors = {}
        for extra, pair in forecasts.items():
            if pair["status"] == "PAIRED":
                errors[extra] = {
                    k: (D(pair[k]["probability"]) - int(delta > 0)) ** 2 for k in ("base", "plus")
                }
        pairs.append(dict(frozen=frozen, errors=errors, fill=label["confirmation"]))
        history.append(
            dict(
                decision=key,
                features=f,
                known=label["known_ns"],
                fill=label["confirmation"],
                side=side,
                net_fraction=delta / D(source["cash_d"]),
            )
        )
    check(not pending, "MISSING_DECISION")
    return dict(pairs=pairs, independent="NO_UNSEEN_SAMPLE")
