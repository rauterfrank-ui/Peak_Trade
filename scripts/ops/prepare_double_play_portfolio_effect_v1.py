"""Read the three historical runs without starting a slot or search."""

from collections import Counter
from decimal import Decimal as D
from pathlib import Path
import json
import sys
import time
from scripts.ops.prepare_double_play_selection_evidence_v1 import pinned
from scripts.ops.prepare_double_play_strategy_evidence_v1 import LEDGERS, SESSION, prior
from src.experiments import double_play_portfolio_v1 as owner
from src.experiments.double_play_portfolio_effect_v1 import (
    describe,
    overlaps,
    feedback_report,
    digest,
    sealed,
    require,
)

PINS = {
    19: "4562df8ff1fbde5df009b645f941162752d69d66d08420bde1df6388c5292533",
    20: "ee20bf4e7a135cd13f8ad5184efdd23acb990fa3703ccba27093e7e4da48f87f",
    25: "8e67308e058f50b614a2284d3576ef7165f0c120756d9b50952f4f4dce5226c3",
    26: "2c0f80c91c950a5581a9b7280cd811c80de73a2267cda1f0f0dad64cabc9a01f",
    27: "b8cff5c684044c6f4fbebaa650e490518a40fbd209b7ca5cc521d1c32a02a93f",
    29: "422d517d9da3ae7670dbbdb564155879509d9868cbc8a1bcfa9e6910c8fd9802",
    36: "555e164b059a5bd65b54beb907693bac05e816965ae130b94b51206ed4ddbcf0",
    37: "d2803e4420646abc2718d2a36a3474c3c218418d4a2070d4b4ed35ba75704cb8",
}
SHADOW = {
    "scheduled-49335646858-s1": "a8a432d5d6f35945004251ca4a20bbb1877aef80f7e52d875ba7f06531bf5c45",
    "scheduled-49335646858-s4": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "scheduled-49590594194-s4": "48eaeb2e4042a9e6805dcadf114cbfbe0d66b9d5dd2d83229804b42bd8656885",
    **{SESSION + str(k): v for k, v in LEDGERS.items()},
}
PAPER = {
    "scheduled-49590594194-s5": (
        "ae497d6e2ff0a2c985219360696f4aea08d2e8897fc169c444e5e842950aef50",
        "6b655209f03455f59d7e0d2e7d4439a864d78ec49ea05f8ceb9c13dcd498408a",
    ),
    SESSION + "2": (
        "d0d1b4bad23035b409ba7ed1b227a6c710d6b0cd3ba3dc22dfca29d3cd0d46dd",
        "a87ea3bfb95d98428e4da82a7c3d39b1a08b203d4a9daa73d86d7cf367a046c2",
    ),
    SESSION + "5": (
        "56728204b8ddd5ed1eeae87901724cee2d9068313c33447b9c714a2631aa780b",
        "4091421eef9d63b04e63dd9c02fcf9ab10be494843eec3a9d5c52aa52060a435",
    ),
}


def unpack(x):
    require(digest(x["body"]) == x["sha256"], "SEAL")
    return x["body"]


def paper(account, regime, policy, close):
    name = account["session"]
    contract = account["contract"]
    unit = D(contract["contract_size"])
    start = D(account["initial"])
    prev = None
    turnover = fees = impact = D(0)
    fills = []
    books = []
    for item in account["bookings"]:
        row = unpack(item)
        e, b = row["event"], row["booking"]
        margin = owner.margin(e, b, contract, name, prev)
        require(
            all(row[k] == v for k, v in margin.items())
            and owner.liquidity(
                row["liquidity"]["evidence"],
                b,
                unit,
                account["currency"],
                policy,
                D(contract["tick_size"]),
            )
            == row["liquidity"],
            "RESOURCE",
        )
        fees += D(b["fee"])
        turnover += D(b["notional"])
        impact += D(b["change"]) * unit * (D(b["price"]) - D(b["mark"]))
        require(
            fees == D(b["fees_total"])
            and start + D(b["gross_total"]) + D(b["floating"]) - fees + D(b["funding"])
            == D(b["equity"]),
            "CASH",
        )
        prev = e
        fills.append(b["fill"])
        books.append(row)
    require(
        fills == close["last_booking"]["accounting"]["applied_fill_ids"]
        and account["tail"] == "OPEN_LAST_OBSERVATION"
        and name == regime["session"],
        "CLOSE",
    )
    attempts = Counter()
    idx = 0
    for sample, packet in zip(account["samples"], regime["rows"], strict=True):
        r = unpack(packet)
        c = r["context"]
        b = books[idx]["booking"]
        equity = (
            start
            + D(b["gross_total"])
            - D(b["fees_total"])
            + D(b["funding"])
            + (D(str(c["mark"])) - D(b["price"])) * unit * D(b["target"])
        )
        held = D(books[idx]["event"]["after"])
        require(
            sample["source"] == packet["sha256"]
            and sample["decision"] == c["decision"]
            and sample["market"] == c["market_regime"]
            and sample["booking"] == idx
            and c["episode"] == b["episode_after"]
            and b["time"] <= sample["mark_time"] == c["mark_time"]
            and D(sample["equity"]) == equity
            and D(sample["held"]) == held
            and equity - held == D(sample["excess"])
            and equity - start == D(sample["net_since_open"])
            and held / equity == D(sample["utilization"]),
            "SAMPLE",
        )
        if r["execution"]:
            idx += 1
            require(
                books[idx]["booking"]["decision"] == sample["decision"]
                and sample["known"] <= books[idx]["booking"]["time"],
                "TURN",
            )
            attempts.update(v["status"] for v in r["execution"]["attempts"])
    samples = account["samples"]
    require(
        max(D(s["held"]) for s in samples) == D(account["peak_held"])
        and max(D(s["utilization"]) for s in samples) == D(account["peak_utilization"]),
        "PEAK",
    )
    stats = describe(samples, start)
    require(
        idx + 1 == len(books) and D(stats["drawdown"]) == D(account["max_sample_drawdown"]), "TAIL"
    )
    return dict(
        currency=account["currency"],
        instrument=account["instrument"],
        initial=str(start),
        samples=samples,
        stats=stats,
        fees=str(fees),
        turnover=str(turnover),
        mark_to_fill_signed=str(impact),
        funding=books[-1]["booking"]["funding"],
        fills=len(fills),
        peak_held=account["peak_held"],
        peak_utilization=account["peak_utilization"],
        attempts=dict(attempts),
        peak_depth=str(max(D(b["liquidity"]["depth_fraction"]) for b in books)),
        minimum_loss_left=str(min(D(b["risk"]["remaining_loss"]) for b in books[1:])),
        tail=account["tail"],
    )


def shadow(root, report, window):
    name = report["session"]
    folder = root / name
    if report["slot"] == 1:
        folder = folder / "Zustand" / name
    path = folder / "sources/shadow" / name / "evidence/bridge_cycle_ledger.jsonl"
    samples = []
    params = None
    currency = None
    fees = D(0)
    fills = set()
    for i, line in enumerate(prior.pinned(path, SHADOW[name]).splitlines(), 1):
        r = json.loads(line)
        s = r["portfolio_snapshot"]
        metrics = s["economic_metrics"]
        timing = r["shadow_decision_timing"]
        known = timing["bridge_return_ts_unix"]
        params = params or s["params"]
        require(
            r["session_id"] == name
            and r["cycle_index"] == i
            and params == s["params"]
            and window[0] <= known <= window[1]
            and timing["mark_event_ts_unix"] <= timing["mark_receive_ts_unix"] <= known,
            "SHADOW",
        )
        if r["fill_id"]:
            f = r["fill"]
            currency = currency or f["quote_currency"]
            require(
                f["fill_id"] == r["fill_id"] not in fills
                and f["decision_id"] == r["decision_id"]
                and f["quote_currency"] == currency
                and f["session_id"] == name,
                "SHADOW_FILL",
            )
            fills.add(f["fill_id"])
            fees += D(f["fee"])
        equity = (
            D(params["initial_equity"])
            + D(metrics["realized_pnl"])
            + D(metrics["unrealized_pnl"])
            - fees
        )
        require(
            D(metrics["funding"]) == 0
            and fees == D(metrics["fees"])
            and equity == D(metrics["equity"]) == D(s["state"]["equity"])
            and len(fills) == metrics["fill_count"],
            "SHADOW_EQUITY",
        )
        samples.append(
            dict(
                decision=r["decision_id"],
                market=r["regime_id"],
                known=known,
                mark_time=timing["mark_event_ts_unix"],
                equity=str(equity),
                exposure=str(metrics["exposure"]),
                fill=r["fill_id"],
            )
        )
    return dict(
        samples=samples,
        source=SHADOW[name],
        instrument=report["instrument"],
        currency=currency,
        params=params,
        stats=describe(samples, D(params["initial_equity"])) if samples else None,
        fees=str(fees) if samples else None,
        fills=len(fills) if samples else None,
        tail="ABORTED",
    )


def prepare(archive, known):
    src = {}
    for step, pin in PINS.items():
        pattern = "Tagesbericht*" if step == 29 else "*"
        (path,) = archive.glob(f"Schritt-{step}-{pattern}.json*")
        src[step] = unpack(pinned(path, pin))
    root = prior.ROOT / "receiver"
    accounts = src[20]["accounts"]
    require(owner.boundaries(accounts) == src[20]["portfolio"], "PORTFOLIO")
    shadow_reports = {s["session"]: s for s in src[25]["sessions"]}
    data = src[29]["sources"]
    rows = []
    for name, job in data["jobs"].items():
        identity = json.loads(job["source"])
        run = str(identity[5])
        slot = int(name[-1])
        require(name == f"scheduled-{run}-s{slot}", "IDENTITY")
        terminal = job["events"][-1]
        result = job["result"]
        info = dict(samples=[])
        window = None
        if name in shadow_reports:
            s = shadow_reports[name]
            require(
                result["proof"] == s.get("manifest", s.get("source"))
                and s["reason"] == result["kind"]
                and s["measurement"] is None,
                "ABORT",
            )
            if name in SHADOW:
                window = [s["started_wall"], s["events"][-1]["wall_ts"]]
                require(window[0] == result["start"] and s["incomplete"], "WINDOW")
                info = shadow(root, s, window)
        elif name in PAPER:
            w, c = PAPER[name]
            period = pinned(root / name / "window.json", w)
            close = pinned(root / name / "closeout.json", c)
            require(
                period["duration_seconds"] == data["duration"]
                and period["started_at"] == result["start"]
                and result["kind"] == close["status"]
                and terminal["state"] == "RETURNED",
                "WINDOW",
            )
            window = [period["started_at"], period["started_at"] + period["duration_seconds"]]
            if result["positions"]:
                (account,) = [t for t in accounts if t["session"] == name]
                (regime,) = [t for t in src[19]["sessions"] if t["session"] == name]
                info = paper(account, regime, src[20]["liquidity_policy"], close)
                require(window[0] <= account["start"] < account["end"] <= window[1], "TIME")
            else:
                require(close["last_booking"] is None and name == SESSION + "5", "NO_FILL")
                cards = [
                    v
                    for v in src[36]["verified_cards"]
                    if v["native"] == src[36]["openings"]["USD"]["native_id"]
                ]
                require(
                    cards and all(v["status"] == "WAITING_FOR_LIQUID_MARKET" for v in cards),
                    "CARDS",
                )
                info.update(fills=0, waiting_cards=len(cards), tail=close["status"])
        else:
            require(result is None and terminal["state"] != "RETURNED", "JOB")
        rows.append(
            dict(
                session=name,
                run=run,
                slot=slot,
                surface="SHADOW" if slot in (1, 4) else "PAPER",
                terminal=terminal["at"],
                status=terminal["state"],
                reason=result["kind"] if result else terminal["reason"],
                window=window,
                **info,
            )
        )
    require({s["session"] for s in rows if s["window"]} == set(PAPER) | set(SHADOW), "COVERAGE")
    mechanisms = []
    for a, b in zip(src[26]["sessions"], src[27]["sessions"], strict=True):
        require(
            a["session"] == b["session"] and a["effect"] == b["economic"] and not a["registered"],
            "FOLLOWUP",
        )
        mechanisms.append(dict(session=b["session"], effect=a["effect"], **b["mechanism"]))
    earlier = src[37]["review"]
    require(
        earlier["source"] == src[37]["evidence"]["sha256"]
        and not earlier["apply"]
        and not earlier["independent_test_allowed"],
        "STRATEGY",
    )
    evidence = sealed(
        dict(
            sessions=rows,
            overlaps=overlaps(rows),
            portfolio=src[20]["portfolio"],
            registered_pairs=src[26]["registered_pairs"],
            mechanisms=mechanisms,
            strategy=earlier,
            pins={str(k): v for k, v in PINS.items()},
        )
    )
    return sealed(
        dict(
            schema="double_play_portfolio_effect.v1",
            authority="NONE",
            evidence=evidence,
            feedback=feedback_report(evidence, trusted=evidence["sha256"], known=known),
        )
    )


if __name__ == "__main__":
    at = int(sys.argv[2])
    require(at <= time.time(), "FUTURE")
    print(
        json.dumps(
            prepare(Path(sys.argv[1]), at), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )
