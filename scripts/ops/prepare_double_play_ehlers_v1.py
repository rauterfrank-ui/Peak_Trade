"""Reproduce the three historical Paper re-entry comparisons. Read local archives only."""

import argparse
from collections import defaultdict, Counter
from decimal import Decimal as D, Context, localcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path

from scripts.ops import prepare_double_play_path_efficiency_v1 as ranking
from scripts.ops.prepare_double_play_scope_probe_v1 import PaperBookV1, stamp
from src.experiments import double_play_ehlers_v1 as study
from src.experiments.double_play_ehlers_v1 import check, sealed, MINUTE
from src.experiments.double_play_market_flow_v1 import minute_rows

STATE = Path.home() / ".local/state/peak_trade"
ROOT = STATE / "scheduled-test-slots-v1"
PINS = {
    "scheduled-8372691855028772-s2": "c23618775966feef5272fbb5af2b51cceee51b6a9cb1444b08df278b80259075",
    "scheduled-49590594194-s5": "539421888fcc91e5fbe4f43b313c6111f5844d8bbe816d121cf63a107fc9e99f",
    "paper-retry-3": "60370af27637b31876fe1fb260ce22afdb63e5f2067360c0773dbe997bceb921",
}
EIGHT = "93844834e255161981e47fa53c1c9971217305a32d815fc079ec911e5c6fbd5a"
KEYS = ("mark", "book", "trade-candles")


def pinned(path, pin):
    check(path.resolve() == path, "PATH")
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == pin, "HASH")
    return raw


def inventory(root):
    data = {}
    for line in pinned(root / "MANIFEST.sha256", PINS[root.name]).decode().splitlines():
        pin, name = line.split("  ")
        check(name not in data and (root / name).is_relative_to(root), "FILE")
        raw = pinned(root / name, pin)
        if name.startswith(("reversals/", "funding/")) or "/" not in name:
            data[name] = json.loads(raw)
    return data


def packet(folder, expected, symbol, known, terms, target, lot):
    check(folder.resolve() == folder, "FOLDER")
    receipts = json.loads((folder / "receipts.json").read_bytes())
    payload = {}
    clocks = {}
    for key in KEYS:
        r = receipts[key]
        check(
            r["body_sha256"] == expected[key]
            and r["http_status"] == 200
            and "instId=" + symbol in r["endpoint"].split("?")[1].split("&"),
            "ORIGIN",
        )
        payload[key] = json.loads(pinned(folder / (key + ".json"), expected[key]))["data"]
        clocks[key] = stamp(r["acquired_at_utc"])
        check(clocks[key] <= known, "FUTURE")
    (mark,) = payload["mark"]
    (book,) = payload["book"]
    check(
        mark["instId"] == symbol
        and int(mark["ts"]) <= clocks["mark"] * 1000
        and int(book["ts"]) <= clocks["book"] * 1000
        and "bar=1m" in receipts["trade-candles"]["endpoint"].split("&"),
        "EVENT",
    )
    raw = payload["trade-candles"]
    end = max(int(v[0]) for v in raw if v[-1] == "1") + MINUTE
    check(end <= clocks["trade-candles"] * 1000, "FINAL")
    bars = {t: v[3] for t, v in minute_rows(raw, end, terms["unit"]).items()}
    origin = dict(folder=folder.name, hashes={k: expected[k] for k in KEYS}, received=clocks)
    signal = study.freeze(bars, int(D(str(known)) * 1000), target, origin)
    return signal, bars, PaperBookV1.from_okx_v1(book, tick=terms["tick"], lot=lot), mark


def funding_events(root, files, terms, symbol):
    out = []
    for name, item in files.items():
        if not name.startswith("funding/"):
            continue
        v = item["terms"]
        matches = []
        for path in (root / "public").glob("*/receipts.json"):
            check(path.resolve() == path, "FUNDING_PATH")
            receipts = json.loads(path.read_bytes())
            if all(
                receipts.get(k, {}).get("body_sha256") == h for k, h in v["source_hashes"].items()
            ):
                matches.append((path.parent, receipts))
        ((folder, receipts),) = matches
        raw = {}
        for k, h in v["source_hashes"].items():
            check(stamp(receipts[k]["acquired_at_utc"]) <= v["observed_unix"], "FUNDING_CLOCK")
            raw[k] = json.loads(pinned(folder / (k + ".json"), h))["data"]
        when = int(v["event_time_unix"] * 1000)
        (history,) = [r for r in raw["funding-history"] if int(r["fundingTime"]) == when]
        (bar,) = [r for r in raw["mark-candles"] if int(r[0]) + MINUTE == when and r[-1] == "1"]
        check(
            history["instId"] == symbol
            and D(history["realizedRate"]) == D(v["realized_rate"])
            and D(bar[4]) == D(v["preceding_mark_close_usdt"]),
            "SETTLEMENT",
        )
        per = -D(v["preceding_mark_close_usdt"]) * terms["unit"] * D(v["realized_rate"])
        qty = D(v["position_contracts"]) * (1 if v["position_side"] == "long" else -1)
        check(
            v["instrument_id"] == symbol
            and D(v["contract_size"]) == terms["unit"]
            and v["position_side"] in ("long", "short")
            and qty * per == D(item["amount_usdt"])
            and v["event_time_unix"] <= v["observed_unix"],
            "FUNDING",
        )
        out.append(
            dict(time=v["event_time_unix"], per_contract=per, event=item["event_id"], terms=v)
        )
    return out


def session(root, history):
    files = inventory(root)
    profile = files["paper-profile.json"]
    contract = profile["contract"]
    symbol = contract["symbol"]
    legacy = root.name == "paper-retry-3"
    terms = dict(
        unit=D(contract["contract_size"]),
        tick=D(contract["tick_size"]),
        fee=D(profile["fee_rate"]),
        legacy=legacy,
    )
    check(
        profile["binding"]["venue_native_id"] == symbol
        and terms["fee"] == D(profile["binding"]["fee_rate"])
        and contract["contract_type"] == "linear"
        and legacy == (history is None),
        "SPEC",
    )
    funding = funding_events(root, files, terms, symbol)
    opening = files["opening-fill.json"]
    records = [dict(fill=opening["fill"], plan=files["opening-plan.json"])] + sorted(
        [v for k, v in files.items() if k.startswith("reversals/")],
        key=lambda v: v["fill"]["event_time_unix"],
    )
    close = files["closeout.json"]["last_booking"]
    ledger = close["accounting"]
    ids = [v["fill"]["fill_id"] for v in records]
    check(
        ids == ledger["applied_fill_ids"]
        and len(set(ids)) == len(ids)
        and close["fill"] == records[-1]["fill"]
        and records[0]["plan"]["fill"] == opening["fill"],
        "LEDGER",
    )
    if history:
        check(
            history["root"] == str(root)
            and history["revision"] == profile["repository_sha"]
            and history["symbol"] == symbol
            and len(history["turns"]) == len(records) - 1,
            "SESSION",
        )
    folders = defaultdict(list)
    for path in (root / "public").glob("*/receipts.json"):
        check(path.resolve() == path, "INDEX")
        receipts = json.loads(path.read_bytes())
        if all(k in receipts for k in KEYS):
            folders[tuple(receipts[k]["body_sha256"] for k in KEYS)].append(path.parent)
    events = []
    merged = {}
    old = 0
    for i, rec in enumerate(records):
        fill, plan = rec["fill"], rec["plan"]
        hashes = plan["source_hashes"]
        (folder,) = folders[tuple(hashes[k] for k in KEYS)]
        at = fill["event_time_unix"]
        change = D(fill["quantity"]) * (1 if fill["side"] == "BUY" else -1)
        target = int(old + change)
        check(
            target
            and target == old + change
            and (
                not i
                or (
                    target * old < 0
                    and D(plan["current_contracts"]) == old
                    and D(plan["target_contracts"]) == target
                )
            )
            and plan["liquidity"]["risk_admitted"] is True
            and fill["instrument_id"] == symbol,
            "POSITION",
        )
        known = at if i else plan["observed_unix"]
        execution, bars, book, mark = packet(
            folder, hashes, symbol, known, terms, target, D(contract["min_qty"])
        )
        check(known <= at and D(mark["markPx"]) == D(fill["mark_price"]), "MARK")
        if not i:
            start = max(bars)
            check(start == plan["c1_open_unix"] * 1000, "OPEN")
        for t, price in bars.items():
            check(merged.setdefault(t, price) == price, "OVERLAP")
        trigger = None
        impulse = None
        if i and history:
            turn = history["turns"][i - 1]
            impulse = turn["trigger_time"]
            first = turn["attempts"][0]
            last = turn["attempts"][-1]
            check(
                turn["decision"] == plan["decision_id"]
                and turn["fill"] == fill
                and last["folder"] == folder.name
                and last["stamp"] == at
                and first["stamp"] <= at
                and first["event"] == turn["trigger_time"],
                "TRIGGER",
            )
            prior = root / "public" / first["folder"]
            pinned(prior / "receipts.json", first["receipt"])
            trigger, _, _, m = packet(
                prior,
                first["inputs"],
                symbol,
                first["stamp"],
                terms,
                target,
                D(contract["min_qty"]),
            )
            check(
                int(m["ts"]) / 1000 == turn["trigger_time"]
                and D(m["markPx"]) == D(str(turn["trigger_mark"]))
                and trigger["body"]["source"]["received"]["trade-candles"] <= turn["trigger_time"],
                "IMPULSE",
            )
        events.append(
            dict(
                n=i,
                decision=plan["decision_id"],
                time=at,
                mark=D(fill["mark_price"]),
                target=target,
                book=book,
                impulse=impulse,
                trigger=trigger,
                execution=execution,
                fill_id=fill["fill_id"],
            )
        )
        old = target
    result = study.compare(events, terms, funding)
    original = result["original"]
    for row, rec in zip(original["rows"], records, strict=True):
        f = row["fill"]
        booked = rec["fill"]
        check(
            f["side"] == booked["side"]
            and f["price"] == D(booked["fill_price"])
            and f["turnover"] == D(booked["notional"])
            and f["fee"] == D(booked["fee"]),
            "REPRICE",
        )
    check(
        sum(v["funding"] for v in original["rows"]) == D(ledger["funding_pnl"])
        and sum(v["fill"]["fee"] for v in original["rows"]) == D(ledger["cumulative_fees"])
        and D(ledger["initial_equity"]) + original["net"] == D(ledger["equity"]),
        "EQUITY",
    )
    return dict(
        session=root.name,
        manifest=PINS[root.name],
        revision=profile["repository_sha"],
        contract=contract,
        terms=terms,
        funding=funding,
        equity=ledger["equity"],
        shape=study.shape(merged, start),
        events=[{k: v for k, v in e.items() if k != "book"} for e in events],
        comparison=result,
    )


def warmup():
    counts = Counter()
    for key, pin in ranking.PINS.items():
        root = ROOT / "inputs" / key
        gen = json.loads(pinned(root / "generation.json", pin))
        folder = root / gen["folder"]
        cap = json.loads((folder / "market-capture.json").read_bytes())
        with gzip.open(folder / "public-get-receipts.jsonl.gz") as stream:
            seen = set()
            for line in stream:
                row = json.loads(line)
                if (
                    row["kind"] != "economic"
                    or row["route"] != "/api/v5/market/history-mark-price-candles"
                ):
                    continue
                _, marks = ranking.decode(
                    row, stamp(cap["started_at_utc"]), cap["final_observed_unix"]
                )
                check(row["native_id"] not in seen, "DUPLICATE")
                seen.add(row["native_id"])
                n = len(ranking.study.series(marks, stamp(row["received"]) * 1000))
                counts[str(n)] += 1
            check(seen == set(cap["final_cap21_native_ids"]), "UNIVERSE")
    return counts


def prepare(archive):
    (path,) = archive.glob("Schritt-08-*.json.gz")
    eight = json.loads(gzip.decompress(pinned(path, EIGHT)))
    with localcontext(Context()):
        sessions = [session(ROOT / "receiver" / s["session"], s) for s in eight["sessions"]]
        sessions.append(
            session(STATE / "slot1-shadow-slot2-paper-2h-DHrZokya" / "paper-retry-3", None)
        )
        return sealed(
            json.loads(
                json.dumps(
                    dict(
                        schema="double_play_ehlers.v1",
                        source=EIGHT,
                        selection_marks=warmup(),
                        sessions=sessions,
                        authority="NONE",
                        independent_test_allowed=False,
                        productive_apply_authorized=False,
                    ),
                    default=str,
                    allow_nan=False,
                )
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
