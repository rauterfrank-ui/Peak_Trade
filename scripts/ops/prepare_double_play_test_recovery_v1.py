"""Read the pinned historical record. Never create an authorization or a test instance."""

import argparse
from collections import Counter
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

from scripts.ops import prepare_double_play_forecast_loop_v1 as forecast_loop
from scripts.ops import prepare_double_play_test_reference_v1 as original
from src.experiments import double_play_test_recovery_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed
from src.experiments.double_play_test_recovery_v1 import require

PINS = {
    "27": "dcc19f6d521d93df414d0679059d6498f7bb22a87004e9bb58561e9b4843a0f8",
    "28": "f1d98e12a491759ea2abb05b5859145565c6f0ce443dd99efd15032bc51ed824",
    "I10": "3f696968d7a8dab4616c5042fcda053367b3c9fb8a73b3172cd0117ecc6c2a5e",
    "I12": "40bdc75293680e726d41d49b533f81db51b0c83039b13028665e8077c177e31a",
    "I13": "6a64fdf8454e420600d1d95bc3c06a7815e98ea1b5550d6cf0cf78131e11b4b4",
}
ROOT = Path(__file__).resolve().parents[2]
I14_PACKET = "cf7b62cf394b7382efb066e727f6ced7d509029d564e1fc43084e79a5ef14aa0"
PORTFOLIO = "src.experiments.double_play_synchronized_portfolio_v1"
I13_PORTFOLIO = "e9ad6b5e9570f8ef950ab4afd9dc68596feef1dbd2b9c1599cd768840eb2f8c8"
I25_PORTFOLIO = "e413a7eefab0d752ef42ba16f4374b89547e6cfa02895d6836928c8e404376e6"


I14_READER = "e2e949da1529ffa27fa000e9f9c866d7f40fc44d14d7e919872d096efb710e53"
I33_READER = "f6705720391d7d6fd2aac57c6ed1a18e4009db5bf77bc747c377f16eda4c7838"
ECONOMICS = "scripts/ops/scheduled_learning_economics_v1.py"
PLAN_ECONOMICS = "6374bd30eb0679886fd61bf607532bbf4d6305fcacf625dc44abbe7277762053"
I45_ECONOMICS = "ca070f9d04ceb518ce807f799fda3bbbdc3530709cec4ec3dcc2e59cf37439ce"

I62_ECONOMICS = "7e53bc4bc678f4d5f60103421ff5b36dae3dae4b8cb8ad2241eb1eec6d468196"
I64_ECONOMICS = "01e2bd333293bc497a3110dfa403478047fbf3cbed6bb1524d802da950cacc2b"
I66_ECONOMICS = "322b371a4d50e330f7c2299a6d273d5ba0a565903f716d2621d6c2fb65e8032d"

I70_ECONOMICS = "925e701372fccc14e464c47053cef6d4e0f00a6e1aea6c06c31d5caa0afa2ce2"
I78_ECONOMICS = "2d9499b89e2fb30ac3ef6cf6541767ef2d9a0dd79b4527543004c44782f1e2f8"
I85_ECONOMICS = "b3f50860d4cab6acafd9cab17ca1765ba4d628eb068d268c49f61f80d76cd72d"
I87_ECONOMICS = "5083137c3d13cf7c1d6a090db5ed20b4dc64a0e3d0bde04457611e4daa27c82d"
I89_ECONOMICS = "f93f35f02d9d4204dd366f98da00bbbf6df0f410e2b66532ae884ed6159c8fef"
I91_ECONOMICS = "3a14855186ec3e49eff2e7b2875045d2e0de8b0d78b200ff24bd994b86cc4913"
I93_ECONOMICS = "e4a88b26f0d7ed9aae5268bcabe8ef5ec44f3e51fa111b54efe1310e00ae98f7"
# 70be897cc wraps study_compute and study_readback in replay_point.
RESUMABLE_ECONOMICS = "d215af604b35560525c5a449d725264a3c32695223ea6d4c26a589437cea9065"
I87_FUNDING = {
    "src/ops/bounded_peaktrade_system_composition_v1/paper_funding_source_v1.py": {
        "historical": "22ec141789ec043515f2ae9b82e2aecff18ba0cdc0fe47f51bb9619d0e734f0b",
        "current": "a214610fcd42f074bc8f7be1dbff4374f63581bc36dcb462f6b7ba9b4d15ea28",
    },
    "src/ops/bounded_peaktrade_system_composition_v1/slot5_paper_funding_v1.py": {
        "historical": "ea17eff9457fdfe28f84c431ca9f684d1a224a67a9a9bbb7c4ad3dff72c95be5",
        "current": "27119e1513b8c21ecf19165fd17dbe07819ec2f5cb014156bbcf2c063f175ea3",
    },
}
I70_DEV = {
    "pyproject.toml": {
        "historical": "060a5b5751e1b2b6188fcb1c33c879101c11cee03d2b2494d859fa934915c014",
        "current": "fc03bbfeef57e495eff63bd4f2d36da9f489c84579c5a74d9a914b28e72da130",
    },
    "uv.lock": {
        "historical": "3f522959780c4a36ba3cd739cb7b6edd5e96ee0cab3c5c64e5ffba413acba280",
        "current": "5652ceb21a2b59f1b014b69655286c4056a7cfebb66b419cd3d77e2814e417d3",
    },
}


def _plan_sources():
    def current(name):
        path = ROOT / name
        require(path.resolve() == path and path.is_file(), "PLAN_SOURCE")
        return sha256(path.read_bytes()).hexdigest()

    pair = current(forecast_loop.ACCOUNTING), current(ECONOMICS)
    require(
        pair
        in (
            (forecast_loop.PLAN_ACCOUNTING, I45_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I62_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I64_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I66_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I70_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I78_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I85_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I87_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I89_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I91_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, I93_ECONOMICS),
            (forecast_loop.I62_ACCOUNTING, RESUMABLE_ECONOMICS),
        ),
        "PLAN_SOURCE",
    )
    return pair


def sources(record, anchor):
    prepared = record["prepared"]
    v = prepared["plan"]
    require(
        record["seal_sha256"]
        == anchor
        == digest(dict(prepared=prepared, sealed_at_ns=record["sealed_at_ns"]))
        and digest(v) == prepared["plan_id"],
        "PLAN",
    )
    hashes = {}
    changed = {}
    for pair in v["pairs"]:
        for entry in pair["bindings"].values():
            for path, h in entry["current_sha256"].items():
                if path not in hashes:
                    raw = subprocess.check_output(
                        ["git", "show", v["git_sha"] + ":" + path], cwd=ROOT
                    )
                    hashes[path] = sha256(raw).hexdigest()
                    current = sha256((ROOT / path).read_bytes()).hexdigest()
                    if current != h:
                        changed[path] = dict(historical=h, current=current)
                require(hashes[path] == h, "HISTORY")
    return dict(revision=v["git_sha"], seal=anchor, files=len(hashes), changed=changed)


def reconcile(book):
    after = book["after"]
    require(
        book["scope"] == "ISOLATED_PAPER_BOOKS"
        and book["prior_gate"]["block"] is False
        and all(
            book[k]["block"] is True for k in ("entry", "reversal", "cancel", "exit", "reentry")
        )
        and book["exit"]["reduce"] is True
        and book["reduce_fill"]["reduce_only"] is True
        and book["cancellation"] == "NO_PENDING_ORDER"
        and after["fills"] == 2
        and Decimal(after["margin"]) == Decimal(after["position"]) == 0
        and Decimal(after["free"])
        == Decimal(after["equity"])
        == Decimal(book["initial"]["equity"])
        + Decimal(after["realized"])
        - Decimal(after["fees"])
        - Decimal(after["funding"])
        and book["actual_slot_effect"] is None
        and book["quality"] == "UNRESOLVED",
        "RECONCILE",
    )
    return book


def session(s, t, u, receipts):
    signals = [event for event in s["cases"] if event["signal"]]
    require(
        s["session"] == t["session"] == u["session"]
        and s["currency"] == t["currency"] == u["currency"]
        and s["instrument"] == u["instrument"]
        and t["system"] == u["gvef"]
        and u["proposal"] is None
        and u["decision"] == "WAIT"
        and s["signals"] == len(signals) == u["cases"]
        and [book["ledger"] for book in s["isolated"]] == ["PAPER", "SHADOW"],
        "SESSION",
    )
    cases = []
    for event, item in zip(signals, t["cases"], strict=True):
        proof = receipts[digest([s["session"], event["key"]])]
        require(
            event["decision"] == item["decision"]
            and proof["body"]["evidence"] == event
            and (item["A"] is None) == (item["status"] == "INADMISSIBLE"),
            "TRACE",
        )
        b = item["B"]
        cases.append(
            dict(
                decision=item["decision"],
                original=item["original"],
                time=event["at"],
                event=event["key"],
                source=item["source"],
                gvef=item["gvef_case"],
                actions=item["actions"],
                reached=item["reached"],
                status=item["status"],
                risk_and_portfolio=item["risk_and_portfolio"],
                readers=item["readers"],
                loops=dict(
                    A=item["A"], B={k: b[k]["sha256"] for k in ("search", "meta")}, C=item["C"]
                ),
                learning_a=proof["sha256"],
            )
        )
    require(len({x["decision"] for x in cases}) == len(cases), "DUPLICATE")
    return dict(
        reference=u,
        observations=cases,
        outcomes=dict(Counter(x["status"] for x in cases)),
        reached=dict(Counter(x["status"] for x in cases if x["reached"])),
        safety_rehearsals=[reconcile(x) for x in s["isolated"]],
    )


def prepare(root):
    def one(pattern):
        (p,) = root.glob(pattern)
        require(p.is_file() and p.resolve() == p, "PATH")
        return p

    def step(n):
        return one(f"Schritt-{n}-*.json*")

    def load(n):
        p = one("I12-Vorpruefung-*.json" if n == "I12" else f"{n}-*.json.gz")
        raw = p.read_bytes()
        return json.loads(gzip.decompress(raw) if p.suffix == ".gz" else raw)

    cycle = read(json.loads(step(27).read_bytes()), PINS["27"])
    old = read(json.loads(step(28).read_bytes()), PINS["28"])
    args = SimpleNamespace(
        judgment=step(17),
        lock=step(24),
        shadow=step(25),
        paper=step(26),
        cycle=step(27),
        trusted_cycle=PINS["27"],
    )
    require(original.prepare(args) == sealed(old), "REFERENCE")
    lock = read(
        json.loads(args.lock.read_bytes()),
        read(json.loads(args.paper.read_bytes()), cycle["source"])["lock"],
    )
    provenance = sources(json.loads(step(11).read_bytes()), lock["seal"])
    packet = load("I10")
    receipts = study.safety.read_learning(packet, PINS["I10"])
    safety = packet["body"]
    study12 = read(load("I12"), PINS["I12"])
    portfolio = read(load("I13"), PINS["I13"])
    require(
        study12["registered_pairs"] == study12["registered_measurements"] == study12["started"] == 0
        and all(x is None for x in study12["unresolved"].values())
        and portfolio["inputs"]["I12"] == PINS["I12"]
        and portfolio["portfolio"]["combined"] is None
        and portfolio["status"] == "WAITING_FOR_SHARED_LEDGER"
        and all(
            x["equal_read_times"] == 0 and x["combined_net"] is None for x in portfolio["pairs"]
        )
        and all(
            x["body"]["quality"] == "UNRESOLVED" and x["body"]["trainable"] is False
            for x in receipts.values()
        ),
        "ELIGIBILITY",
    )
    shadow = []
    for s, r, m in zip(safety["shadow_history"], study12["shadow"], cycle["missing"], strict=True):
        require(
            s == dict(r, preflight=s["preflight"])
            and m["session"] == s["session"]
            and m["reason"] == s["reason"]
            and m["source"] == (s.get("manifest") or s["source"])
            and m["measurement"] is s["measurement"] is None
            and s["registered_comparison"] is False,
            "SHADOW",
        )
        shadow.append(
            dict(
                event=s, route=m, learning_a=receipts[digest([s["session"], "TERMINAL"])]["sha256"]
            )
        )
    rows = [
        session(*values, receipts)
        for values in zip(safety["sessions"], cycle["sessions"], old["sessions"], strict=True)
    ]
    require(
        sum(len(x["observations"]) for x in rows) == cycle["counts"]["cases"]
        and len(receipts) == len(shadow) + sum(len(s["cases"]) for s in safety["sessions"]),
        "COVERAGE",
    )
    return sealed(
        dict(
            schema=study.VERSION,
            versions=study.versions(),
            inputs=PINS,
            plan=provenance,
            sessions=rows,
            counts=cycle["counts"],
            shadow=shadow,
            learning_receipts=len(receipts),
            required_reviews=old["required_reviews"],
            unresolved=study12["unresolved"],
            portfolio=portfolio["portfolio"],
            pairs_reviewed=len(portfolio["pairs"]),
            status=old["status"],
            registered_pairs=old["registered_pairs"],
            permission=None,
            reference_change=None,
            first_decision=None,
            rollback=None,
            **study.ref.boundary(),
            **study.LIMITS,
        )
    )


def verify_reference(packet, replay):
    """Bind the I25 portfolio, I33 reader and plan sources including the resumable study to their exact revisions."""
    require(set(packet) == {"body", "sha256"}, "PACKET")
    anchor = packet["sha256"]
    body = read(packet, anchor)
    expected = body
    if anchor == I14_PACKET and replay["sha256"] != anchor:
        require(body["versions"][PORTFOLIO] == I13_PORTFOLIO, "PORTFOLIO_SOURCE")
        versions = {**body["versions"], PORTFOLIO: I25_PORTFOLIO}
        if "reader" in versions:
            require(versions["reader"] == I14_READER, "READER_SOURCE")
            versions["reader"] = I33_READER
        expected = dict(body, versions=versions)
        if "plan" in body:
            # sources() re-reads both generations. Preserve the existing Paper entry drift.
            plan = body["plan"]
            require(ECONOMICS not in plan["changed"], "ECONOMICS_SOURCE")
            require(forecast_loop.ACCOUNTING not in plan["changed"], "ACCOUNTING_SOURCE")
            accounting, economics = _plan_sources()
            change = dict(historical=PLAN_ECONOMICS, current=economics)
            changes = {**plan["changed"], ECONOMICS: change}
            # Derive the required delta from the checkout, never from the proposed replay.
            paper = forecast_loop.PAPER_SOURCE
            require(paper not in changes, "PAPER_SOURCE")
            current = forecast_loop.paper_source(ROOT)
            require(
                (current == forecast_loop.I87_PAPER)
                == (
                    economics
                    in (
                        I87_ECONOMICS,
                        I89_ECONOMICS,
                        I91_ECONOMICS,
                        I93_ECONOMICS,
                        RESUMABLE_ECONOMICS,
                    )
                ),
                "PAPER_SOURCE",
            )
            if accounting == forecast_loop.I62_ACCOUNTING:
                require(current != forecast_loop.ORIGINAL_PAPER, "PAPER_SOURCE")
                changes[forecast_loop.ACCOUNTING] = dict(
                    historical=forecast_loop.PLAN_ACCOUNTING, current=accounting
                )
            if current != forecast_loop.ORIGINAL_PAPER:
                changes[paper] = dict(historical=forecast_loop.ORIGINAL_PAPER, current=current)
            if economics in (
                I70_ECONOMICS,
                I78_ECONOMICS,
                I85_ECONOMICS,
                I87_ECONOMICS,
                I89_ECONOMICS,
                I91_ECONOMICS,
                I93_ECONOMICS,
                RESUMABLE_ECONOMICS,
            ):
                inputs = dict(I70_DEV)
                if economics in (
                    I87_ECONOMICS,
                    I89_ECONOMICS,
                    I91_ECONOMICS,
                    I93_ECONOMICS,
                    RESUMABLE_ECONOMICS,
                ):
                    inputs.update(I87_FUNDING)
                for name, pair in inputs.items():
                    path = ROOT / name
                    require(
                        name not in changes
                        and path.resolve() == path
                        and path.is_file()
                        and sha256(path.read_bytes()).hexdigest() == pair["current"],
                        "FUNDING_SOURCE" if name in I87_FUNDING else "DEV_SOURCE",
                    )
                    changes[name] = pair
            expected["plan"] = dict(plan, changed=changes)
    require(digest(sealed(expected)) == digest(replay), "REFERENCE")
    return dict(verified=anchor, replay_sha256=replay["sha256"], authority="NONE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    report = prepare(args.archive.resolve(strict=True))
    if args.verify:
        raw = args.verify.read_bytes()
        saved = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        print(json.dumps(verify_reference(saved, report)))
    else:
        print(json.dumps(report, sort_keys=True, allow_nan=False, separators=(",", ":")))
