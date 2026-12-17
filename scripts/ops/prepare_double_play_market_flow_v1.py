"""Read-only reconstruction of Step 32 on bound original Paper packets."""

import argparse
from decimal import Decimal as D, Context, localcontext
from hashlib import sha256
import json
from pathlib import Path

from scripts.ops import prepare_double_play_scope_probe_v1 as prior
from src.experiments import double_play_market_flow_v1 as flow
from src.experiments.double_play_market_flow_v1 import check, number, MINUTE
from src.experiments.double_play_comparison_lock_v1 import sealed
from trading.master_v2.canonical_market_context_v1 import (
    compute_canonical_market_context_input_digest,
)


def convert(obj):
    return json.loads(json.dumps(obj, default=str, allow_nan=False))


def snapshot(root, r, s, case):
    i, src = prior.read_card(case, r, False)
    receipt = (
        root / "instrument-cards" / s["lane"] / "versions" / r["card"] / "source-receipts.json"
    )
    raw = receipt.read_bytes()
    check(
        receipt.resolve() == receipt
        and sha256(raw).hexdigest() == r["receipt_sha256"]
        and json.loads(raw) == src
        and len(src) == r["sources"],
        "RECEIPTS",
    )
    contract = s["contract"]
    symbol = contract["symbol"]
    unit = number(contract["contract_size"])
    now = prior.stamp(r["decision_time"])
    ms = int(D(str(now)) * 1000)
    book = prior.inputs(root, src, r, i, contract)
    check(not any("trades" in v["endpoint"] for v in src.values()), "UNHANDLED_TAPE")
    clocks = {}

    def one(name):
        item = src[name]
        session, folder, key = item["pretrade_decision_id"].split(":")
        acquired = prior.stamp(item["acquired_at_utc"])
        known = item.get("known", acquired)
        check(
            session == root.name
            and key == name
            and acquired <= known <= now
            and prior.source(root, folder, key, item["body_sha256"]) == item["payload"],
            "SOURCE_" + name,
        )
        (row,) = item["payload"]["data"]
        if "ts" in row:
            t = int(row["ts"])
            check(0 < t <= acquired * 1000, "EVENT")
            clocks[name] = dict(event_ms=t, received=item["acquired_at_utc"], known=known)
        if name not in ("book", "index"):
            check(row["instId"] == symbol, "SYMBOL")
        return row

    inst = one("instrument")
    ticker, oi, index, mark, fund = [
        one(k) for k in ("ticker", "open-interest", "index", "mark", "funding")
    ]
    one("book")
    check(
        set(clocks) >= set(("ticker", "open-interest", "book", "index", "mark", "funding"))
        and "instId=" + symbol in src["book"]["endpoint"].split("?")[1].split("&"),
        "CLOCK_SCOPE",
    )
    check(
        inst["ctType"] == "linear"
        and number(inst["ctMult"]) == 1
        and number(inst["ctVal"]) == unit
        and index["instId"] == inst["uly"]
        and inst["ctValCcy"] == symbol.split("-")[0],
        "SPEC",
    )
    daily = number(ticker["vol24h"])
    interest = number(oi["oi"])
    m, idx, last = number(mark["markPx"]), number(index["idxPx"]), number(ticker["last"])
    old = D(r["contracts"])
    target = D(r["target"]) if r["target"] is not None else None
    depth = flow.depth(book, old, target, unit)
    funding = flow.funding(fund, ms, old, unit, m)
    context = i.canonical_market_context
    check(
        compute_canonical_market_context_input_digest(context)
        == context.input_digest
        == r["market_context"]
        and i.input_digest == r["input_digest"]
        and daily * unit == number(ticker["volCcy24h"])
        and interest * unit == number(oi["oiCcy"])
        and min(m, idx, last, daily, interest) > 0
        and tuple(
            map(float, (daily, interest, m, idx, depth["bid"], depth["ask"], funding["rate"]))
        )
        == (
            context.volume,
            context.open_interest,
            context.mark_price,
            context.index_price,
            context.best_bid,
            context.best_ask,
            context.funding_rate,
        ),
        "CONSUMER",
    )
    end = int(r["c1_open"]) * 1000 + MINUTE
    bars = src["trade-candles"]
    check(
        bars["endpoint"].split("?")[0].endswith("/market/candles")
        and "bar=1m" in bars["endpoint"].split("&")
        and "instId=" + symbol in bars["endpoint"].split("?")[1].split("&")
        and end <= prior.stamp(bars["acquired_at_utc"]) * 1000
        and end <= ms,
        "FINAL",
    )
    counter = D(str(r["L9_counter"]))
    distance = D(str(r["distance"]))
    check(counter >= 0 and distance > 0, "DISTANCE")
    return (
        dict(
            decision=r["decision"],
            known=r["decision_time"],
            receipt=r["receipt_sha256"],
            consumer=r["market_context"],
            clocks=clocks,
            contracts_24h=daily,
            base_24h=daily * unit,
            interest=interest,
            interest_base=interest * unit,
            mark=m,
            index=idx,
            last=last,
            mark_minus_last=m - last,
            basis_bp=(m - idx) * 10000 / idx,
            depth=depth,
            funding=funding,
            position=old,
            counter_d=counter / distance,
            end=end,
            trade_hash=bars["body_sha256"],
            trade_known=bars["acquired_at_utc"],
            funding_transport=src["funding"].get("method", src["funding"].get("schema")),
        ),
        bars["payload"]["data"],
        src["mark-candles"]["payload"]["data"],
    )


def session(s, case, patterns):
    root = Path(s["root"])
    symbol = s["contract"]["symbol"]
    unit = number(s["contract"]["contract_size"])
    check(
        root == Path(case["root"])
        and root.name == s["session"] == patterns["binding"]["session"]
        and patterns["binding"]["contract"] == s["contract"],
        "SESSION",
    )
    rows = []
    history = {}
    oi = {}
    examples = []
    for r in s["rows"]:
        snap, bars, marks = snapshot(root, r, s, case)
        end = snap["end"]
        if rows:
            check(
                prior.stamp(rows[-1]["known"]) < prior.stamp(snap["known"])
                and rows[-1]["end"] <= end,
                "ORDER",
            )
        current = flow.minute_rows(bars, end, unit)
        for t, values in current.items():
            check(history.setdefault(t, values) == values, "REVISION")
            if values[4:] == (D(2983), D(29830), D("2243.489")):
                (mark,) = [v for v in marks if int(v[0]) == t and v[-1] == "1"]
                check(len(mark) == 6 and unit == 10 and symbol == "UP-USDT-SWAP", "EXAMPLE")
                examples.append(dict(decision=r["decision"], minute=t, trade=values, mark=mark))
        windows = flow.windows(symbol, bars, end, int(prior.stamp(snap["known"]) * 1000), unit)
        event = snap["clocks"]["open-interest"]["event_ms"]
        check(oi.setdefault(event, snap["interest"]) == snap["interest"], "OI")
        for key, w in windows.items():
            n = int(key)
            prev = max((t for t in oi if t <= event - n * MINUTE), default=None)
            w.update(oi_reference_ms=prev, oi_change=snap["interest"] - oi[prev] if prev else None)
            if w["status"] == "FINAL" and w["prior_quote"] is None:
                before = [
                    history.get(t) for t in range(end - 2 * n * MINUTE, end - n * MINUTE, MINUTE)
                ]
                if all(before):
                    ref = sum(v[6] for v in before)
                    w.update(prior_quote=ref, relative_quote=w["quote"] / ref if ref else None)
        snap["windows"] = windows
        rows.append(snap)
    check(
        len(rows) == patterns["checked"] and len({v["decision"] for v in rows}) == len(rows),
        "POPULATION",
    )
    return dict(
        contract=s["contract"],
        session=s["session"],
        rows=rows,
        unique_minutes=len(history),
        examples=examples,
        measurement=flow.compare(rows, patterns["rows"]),
    )


def prepare(root, anchor):
    def report(key, pin):
        (p,) = root.glob(f"Schritt-{key}-*.json.gz")
        return prior.report(p, pin)

    models = report("31b", anchor)
    guard = report("31a", models["source"])
    scope = report("31", guard["source"])
    cycle = report("30", scope["source"])

    def load(n, pin):
        (p,) = root.glob(f"Schritt-{n:02}-*.json*")
        return prior.load(p, pin, plain=n == 6)

    nine = load(9, cycle["archive"])
    seven = load(7, nine["sources"][0])
    six = load(6, seven["evidence06"])
    check(
        models["schema"] == "double_play_profit_patterns.v1"
        and models["independent_test_allowed"] is False,
        "ANCESTOR",
    )
    sessions = []
    with localcontext(Context()):
        for s, patterns in zip(seven["sessions"], models["sessions"], strict=True):
            (case,) = [c for c in six["cases"] if c["root"] == s["root"]]
            sessions.append(session(s, case, patterns))
    return sealed(
        convert(
            dict(
                schema="double_play_market_flow.v1",
                source=anchor,
                sessions=sessions,
                authority="NONE",
                independent_test_allowed=False,
                productive_apply_authorized=False,
            )
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-patterns", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.archive, args.trusted_patterns),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
