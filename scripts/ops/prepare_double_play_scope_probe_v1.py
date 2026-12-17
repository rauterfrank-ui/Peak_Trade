"""Read Step 30 and its verified ancestors. Emit only local Step 31 research JSON."""

import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from scripts.ops.prepare_double_play_regime_v1 import load, report
from src.experiments import double_play_scope_probe_v1 as probe
from src.experiments.double_play_scope_probe_v1 import require, digest
from src.experiments.double_play_comparison_lock_v1 import sealed
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    extract_finalized_candle_closes_v1,
)


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "UTC")
    return dt.timestamp()


def sigma(payload, c1):
    bars = sorted((int(x[0]) / 1000, float(x[4])) for x in payload["data"] if x[-1] == "1")[-61:]
    require(
        len(bars) == 61
        and bars[-1][0] == c1
        and all(b[0] - a[0] == 60 for a, b in zip(bars, bars[1:]))
        and all(math.isfinite(x) and x > 0 for _, x in bars),
        "BARS",
    )
    logs = [math.log(b[1] / a[1]) for a, b in zip(bars, bars[1:])]
    mean = sum(logs) / len(logs)
    return math.sqrt(sum((v - mean) ** 2 for v in logs) / len(logs))


def read_card(case, r, opened):
    root = Path(case["root"])
    require(
        root.resolve() == root
        and root.is_relative_to(Path.home() / ".local/state/peak_trade")
        and case["assignment"]["lane_id"] in ("LANE_2", "LANE_5")
        and re.fullmatch("[0-9a-f]{64}", r["card"]),
        "ROOT",
    )
    folder = root / "instrument-cards" / case["assignment"]["lane_id"] / "versions" / r["card"]

    def read(name):
        p = folder / name
        require(p.resolve() == p, "CARD_PATH")
        return p.read_bytes()

    raw = read("decision.json")
    doc = json.loads(raw)
    body = doc["body"]
    require(
        digest(body) == doc["sha256"]
        and body["version"] == r["card"]
        and body["session_id"] == root.name
        and body["venue_native_id"] == case["paper"]["fill"]["instrument_id"],
        "CARD",
    )
    src = read("source-receipts.json")
    if opened:
        require(
            sha256(raw).hexdigest() == r["card_sha256"]
            and sha256(src).hexdigest() == r["source_index_sha256"],
            "SOURCE",
        )
    else:
        require(doc["sha256"] == r["card_digest"], "CARD_BINDING")
    i = probe.restore(body["master_v2"]["prepared_input"])
    require(i.instrument_id == case["assignment"]["canonical_instrument_id"], "INSTRUMENT")
    return i, json.loads(src)


def source(root, folder, name, expected):
    require(re.fullmatch("[0-9a-f]{32}", folder), "FOLDER")
    p = root / "public" / folder / (name + ".json")
    require(p.resolve() == p, "PATH")
    raw = p.read_bytes()
    require(sha256(raw).hexdigest() == expected, "RAW")
    return json.loads(raw)


def inputs(root, src, r, i, contract):
    for name in ("mark", "mark-candles", "trade-candles", "book"):
        item = src[name]
        session, folder, key = item["pretrade_decision_id"].split(":")
        require(
            session == root.name
            and key == name
            and stamp(item["acquired_at_utc"]) <= stamp(r["decision_time"])
            and source(root, folder, name, item["body_sha256"]) == item["payload"],
            "PACKET",
        )
    closes, c1 = extract_finalized_candle_closes_v1(src["trade-candles"]["payload"])
    require(
        list(closes) == list(i.price_path)
        and c1 == r["c1_open"]
        and r["mark_hash"] == src["mark"]["body_sha256"]
        and r["mark_time"] <= stamp(r["mark_received"]) == stamp(src["mark"]["acquired_at_utc"])
        and float(src["mark"]["payload"]["data"][0]["markPx"]) == r["mark"]
        and c1 + 60 <= stamp(src["mark-candles"]["acquired_at_utc"])
        and math.isclose(
            sigma(src["mark-candles"]["payload"], c1), r["L6_sigma"], rel_tol=1e-10, abs_tol=1e-15
        ),
        "G17",
    )
    (book,) = src["book"]["payload"]["data"]
    require(int(book["ts"]) / 1000 <= stamp(src["book"]["acquired_at_utc"]), "BOOK_TIME")
    return PaperBookV1.from_okx_v1(book, tick=D(contract["tick_size"]), lot=D(contract["min_qty"]))


def execution_book(root, a, contract, fill=None):
    (raw,) = source(root, a["folder"], "book", a["inputs"]["book"])["data"]
    book = PaperBookV1.from_okx_v1(raw, tick=D(contract["tick_size"]), lot=D(contract["min_qty"]))
    info = a["liquidity"]
    if info:
        bid, ask = book.bids[0][0], book.asks[0][0]
        require(
            info["book_sha256"] == a["inputs"]["book"]
            and int(raw["ts"]) / 1000 == info["book_event_unix"] <= a["stamp"]
            and D(info["spread_bps"]) == (ask - bid) / ((bid + ask) / 2) * 10000,
            "SPREAD",
        )
    if fill:
        require(
            info
            and info["risk_admitted"] is True
            and not info["reason_codes"]
            and info["side"] == fill["side"]
            and D(info["quantity_contracts"]) == D(fill["quantity"]),
            "ADMISSION",
        )
        quote = book.execution_v1(fill["side"], D(fill["quantity"]))
        require(
            quote
            and quote[0] == D(fill["fill_price"])
            and quote[1] * D(contract["contract_size"]) == D(fill["notional"]),
            "DEPTH",
        )


def session(case, s, eight, nine, comparison, prior):
    contract = s["contract"]
    root = Path(case["root"])
    require(
        all(x["session"] == s["session"] == root.name for x in (eight, nine, comparison, prior))
        and all(
            x["currency"] == contract["quote_currency"] for x in (eight, nine, comparison, prior)
        )
        and contract["symbol"] == comparison["instrument"] == prior["instrument"]
        and D(contract["contract_size"]) == D(comparison["unit"])
        and s["revision"] == eight["revision"] == nine["revision"] == comparison["revision"],
        "SESSION",
    )
    turns = iter(eight["turns"])
    entries = iter(nine["books"])
    entry = next(entries)
    rows = []
    first = {}
    counts = Counter()
    controls = {}
    for r, w, p in zip(s["rows"], comparison["rows"], prior["rows"], strict=True):
        require(
            r["decision"] == p["decision"]
            and r["episode"] == entry["episode_after"] == p["episode"]
            and D(entry["target"]) == D(r["contracts"])
            and D(entry["price"]) == D(r["entry_price"])
            and D(entry["funding"]) == 0
            and D(entry["fee"]) == D(entry["notional"]) * D(comparison["fee_rate"]),
            "POSITION",
        )
        i, src = read_card(case, r, False)
        book = inputs(root, src, r, i, contract)
        row = probe.occupied(i, r, w, float(contract["tick_size"]))
        if r["side"] not in controls and not r["L10_reset"]:
            controls[r["side"]] = probe.mandatory(
                probe.policy_input(i, probe.replay(i)), i.policies.entry_exit
            )
        row["quote"] = probe.close_quote(
            book,
            D(r["contracts"]),
            D(comparison["unit"]),
            D(r["entry_price"]),
            D(comparison["fee_rate"]),
        )
        row["book"] = src["book"]["body_sha256"]
        require(r["L10_reset"] or row["book"] == w["book_sha256"], "HOLD_BOOK")
        row["changed"] = [
            k for k, v in row["variants"].items() if v["decision"] != row["original"]["decision"]
        ]
        for k in row["changed"]:
            counts[k] += 1
            first.setdefault(k, r["decision"])
        if r["L10_reset"]:
            t = next(turns)
            require(
                t["before"] == r["episode"] and t["attempts"][0]["inputs"]["book"] == row["book"],
                "TURN",
            )
            for n, a in enumerate(t["attempts"]):
                execution_book(
                    root, a, contract, t["fill"] if n == len(t["attempts"]) - 1 else None
                )
                if check := a["review"]:
                    raw_mark = source(root, a["folder"], "mark", a["inputs"]["mark"])
                    require(
                        D(raw_mark["data"][0]["markPx"]) == D(a["mark"])
                        and int(raw_mark["data"][0]["ts"]) / 1000 == a["event"],
                        "RETRY_MARK",
                    )
                    raw = source(root, a["folder"], "mark-candles", a["inputs"]["mark-candles"])
                    require(
                        check["c1"] + 60 <= a["stamp"]
                        and math.isclose(
                            sigma(raw, check["c1"]) * float(a["mark"]),
                            check["distance"],
                            rel_tol=1e-10,
                            abs_tol=1e-15,
                        ),
                        "RETRY_G17",
                    )
            row["timing"] = probe.retry(r, t, w)
            require(
                t["confirmation"]["confirmed_ns"] >= D(str(t["fill"]["event_time_unix"])) * 10**9
                and t["confirmation"]["execution_mark_sha256"]
                == t["attempts"][-1]["inputs"]["mark"],
                "ACK",
            )
            row["timing"]["confirmed_ns"] = t["confirmation"]["confirmed_ns"]
            entry = next(entries)
            require(
                entry["fill"] == t["fill"]["fill_id"] and entry["episode_after"] == t["after"],
                "SUCCESSOR",
            )
            if row["timing"]["comparison"] == "VETO":
                first.setdefault("timing", r["decision"])
                counts["timing"] += 1
        rows.append(row)
    require(
        next(turns, None) is None
        and next(entries, None) is None
        and set(controls) == {"long", "short"},
        "TAIL",
    )
    return dict(
        session=s["session"],
        contract=contract,
        fee_rate=comparison["fee_rate"],
        controls=controls,
        first_hits=probe.first_hits(rows),
        first_difference=first,
        local_differences=counts,
        rows=rows,
    )


def prepare(root, anchor):
    def path(n):
        (p,) = root.glob(f"Schritt-{n:02}-*.json*")
        return p

    prior = report(path(30), anchor)
    cmp = report(path(13), prior["comparison"])
    require(
        prior["schema"] == "double_play_pause.v1" and cmp["archive"] == prior["archive"], "ANCESTRY"
    )
    nine = load(path(9), prior["archive"])
    seven = load(path(7), nine["sources"][0])
    eight = load(path(8), nine["sources"][2])
    six = load(path(6), seven["evidence06"], plain=True)
    require(
        eight["base"] == nine["sources"][0] and six["schema"] == "peaktrade.step06.audit.v1",
        "INPUTS",
    )
    starts = []
    for case in six["cases"]:
        rows = [probe.opening(read_card(case, r, True)[0], r, case) for r in case["decisions"]]
        require(
            [r["epoch"] for r in rows] == list(range(1, len(rows) + 1))
            and rows[-1]["current"] == "blocked",
            "SEQUENCE",
        )
        changes = {
            field: next(
                (
                    r["epoch"]
                    for r in rows
                    if r["probes"][field]["result"]["decision"] != r["base"]["decision"]
                ),
                None,
            )
            for field in rows[0]["probes"]
        }
        starts.append(
            dict(
                session=Path(case["root"]).name,
                revision=case["source_revision"],
                rows=rows,
                first_difference=changes,
            )
        )
    sessions = []
    for group in zip(*(data["sessions"] for data in (seven, eight, nine, cmp, prior)), strict=True):
        (case,) = [c for c in six["cases"] if c["root"] == group[0]["root"]]
        sessions.append(session(case, *group))
    return sealed(
        dict(
            schema="double_play_scope_probe.v1",
            source=anchor,
            starts=starts,
            sessions=sessions,
            scope="LOCAL_INTERVENTIONS_ON_ORIGINAL_PREFIX",
            authority="NONE",
            productive_apply_authorized=False,
            independent_test_allowed=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-cycle", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.archive, args.trusted_cycle),
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
