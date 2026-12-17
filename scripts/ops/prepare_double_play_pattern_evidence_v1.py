"""Step 35. Point-in-time observations from the pinned Step 34 Paper archive."""

import argparse
from decimal import Decimal as D, Context, localcontext
import gzip
import json
from pathlib import Path

from scripts.ops import prepare_double_play_ehlers_v1 as prior
from src.experiments import double_play_pattern_evidence_v1 as model
from src.experiments.double_play_pattern_evidence_v1 import check, read, sealed

PIN = "a468834a25d9424b04975b9179d789fc5b37f55feae02259915419aa95b581cd"


def packets(s):
    name = s["session"]
    root = (
        prior.STATE / "slot1-shadow-slot2-paper-2h-DHrZokya"
        if name == "paper-retry-3"
        else prior.ROOT / "receiver"
    ) / name
    contract = s["contract"]
    terms = {k: D(v) if k != "legacy" else v for k, v in s["terms"].items()}
    bars = {}
    available = {}
    events = []
    for event in s["events"]:
        info = event["execution"]["body"]
        src = info["source"]
        folder = root / "public" / src["folder"]
        raw = json.loads(
            prior.pinned(folder / "trade-candles.json", src["hashes"]["trade-candles"])
        )["data"]
        points = prior.minute_rows(raw, info["open_ms"] + prior.MINUTE, terms["unit"])
        stamp = src["received"]["trade-candles"]
        check(
            max(points) == info["open_ms"]
            and stamp <= event["time"]
            and (not bars or max(points) >= max(bars)),
            "ORDER",
        )
        for t, bar in points.items():
            check(bars.setdefault(t, bar) == bar, "REVISION")
            available.setdefault(t, event["n"])
        raw = json.loads(prior.pinned(folder / "book.json", src["hashes"]["book"]))["data"]
        book = prior.PaperBookV1.from_okx_v1(raw[0], tick=terms["tick"], lot=D(contract["min_qty"]))
        events.append(dict(event, book=book, cut=info["open_ms"]))
    times = sorted(bars)
    check(all(b - a == prior.MINUTE for a, b in zip(times, times[1:])), "GAP")
    for e in events:
        e["i"] = times.index(e["cut"])
        check(all(available[t] <= e["n"] for t in times[: e["i"] + 1]), "BACKFILL")
    return events, terms, [bars[t] for t in times], times, available


def settlement(entry, exit, terms, funding):
    qty = entry["target"]
    check(entry["time"] < exit["time"] and entry["n"] + 1 == exit["n"], "INTERVAL")
    a = prior.study.trade(entry["book"], qty, **terms)
    b = prior.study.trade(exit["book"], -qty, **terms)
    payments = [v for v in funding if entry["time"] < v["time"] <= exit["time"]]
    paid = sum((D(v["per_contract"]) * qty for v in payments), D(0))
    net = a["cash"] + b["cash"] + paid
    gross = qty * terms["unit"] * (D(exit["mark"]) - D(entry["mark"]))
    notional = abs(qty) * terms["unit"] * D(entry["mark"])
    resolved = max([exit["time"]] + [v["terms"]["observed_unix"] for v in payments])
    return dict(
        resolved=resolved,
        end=exit["i"],
        next_id=exit["decision"],
        net=str(net),
        fees=str(a["fee"] + b["fee"]),
        funding=str(paid),
        gross_mark=str(gross),
        net_bp=float(net * 10000 / notional),
        cost_bp=float((gross - net) * 10000 / notional),
    )


def walk(events, terms, bars, times, available, ind, s, n):
    features = [model.feature(bars, ind, i, n) for i in range(n - 1, len(bars))]
    weights = {k: 0.0 for k in ("frequency", *model.ARMS, "profile_volume")}
    rows = []
    history = []
    profile = model.left_profile(features)
    used = set()
    pending = None
    for event in events:
        i = event["i"]
        check(event["n"] == len(rows), "SEQUENCE")
        if pending is not None and pending["index"] < i:
            j = pending["index"]
            check(available[times[j + 1]] <= event["n"], "LABEL_CLOCK")
            scored = model.score(
                pending["forecast"], pending["anchor"], bars[j + 1][3] - bars[j][3]
            )
            scored.update(
                known_at=event["time"],
                open_ms=times[j + 1],
                from_close=str(bars[j][3]),
                to_close=str(bars[j + 1][3]),
                signed_bp=float((bars[j + 1][3] / bars[j][3] - 1) * 10000)
                * pending["forecast"]["body"]["query"]["side"],
            )
            pending["outcome"] = scored
            for key, increment in scored["log_likelihood"].items():
                weights[key] += increment
            pending = None
        if rows:
            prev = rows[-1]
            receipt = prev["economic"]
            source = read(receipt, receipt["sha256"])["query"]
            label = settlement(events[event["n"] - 1], event, terms, s["funding"])
            prev["cash"] = label
            history.append(dict(source, **label))
        f = model.forecast(
            bars[: i + 1],
            features[: i - n + 2],
            n,
            weights,
            profile[i - n + 1],
            source=dict(
                session=s["session"],
                decision=event["decision"],
                packet=event["execution"]["sha256"],
                time=event["time"],
            ),
        )
        body = f["body"]
        query = body["query"]
        book = event["book"]
        ask, bid = book.asks[0][0], book.bids[0][0]
        current = dict(
            symbol=s["contract"]["symbol"],
            id=event["decision"],
            side=model.sign(event["target"]),
            regime=query["regime"],
            shape=query["shape"],
            start=query["start"],
            time=event["time"],
            spread=float((ask - bid) * 20000 / (ask + bid)),
        )
        duplicate = i in used
        row = dict(
            index=i,
            decision=event["decision"],
            open_ms=times[i],
            known=event["time"],
            source=event["execution"]["sha256"],
            regime=query["regime"],
            duplicate=duplicate,
            anchor=f["sha256"],
            forecast=f,
            outcome=None,
            economic=model.economics(current, history),
            cash=None,
        )
        if not duplicate:
            used.add(i)
            if query["side"] and times[i] + 2 * prior.MINUTE > event["time"] * 1000:
                pending = row
        rows.append(row)
    return dict(rows=rows, summary=model.summarize(rows), left_profile=[None] * (n - 1) + profile)


def session(s):
    events, terms, bars, times, available = packets(s)
    ind = model.indicators(bars, terms["tick"])
    record = None
    for level in ind[0]:
        amplitude = abs(level["innovation"])
        level["record_high"] = None if record is None else amplitude > record
        record = max(record or 0, amplitude)
    results = {
        str(n): walk(events, terms, bars, times, available, ind, s, n) for n in model.LENGTHS
    }
    return dict(
        session=s["session"],
        contract=s["contract"],
        terms=s["terms"],
        minutes=times,
        available=[available[t] for t in times],
        kalman=ind[0],
        blocks=ind[1],
        change=ind[2],
        windows=results,
    )


def prepare(root):
    (path,) = root.glob("Schritt-34-*.json.gz")
    packet = json.loads(gzip.decompress(prior.pinned(path, PIN)))
    body = read(packet, packet["sha256"])
    check(body["schema"] == "double_play_ehlers.v1" and prior.prepare(root) == packet, "REPLAY")
    with localcontext(Context()):
        return sealed(
            dict(
                schema="double_play_pattern_evidence.v1",
                source=packet["sha256"],
                sessions=[session(s) for s in body["sessions"]],
                authority="NONE",
                recipient="LOOP_C_REVIEW",
                independent_test_allowed=False,
                productive_apply_authorized=False,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(
        json.dumps(
            prepare(parser.parse_args().archive),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
