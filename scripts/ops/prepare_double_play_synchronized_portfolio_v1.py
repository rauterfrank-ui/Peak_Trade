"""I13. Reproduce the pinned historical sample, or check a separately supplied offline trial."""

import argparse
from decimal import Decimal as D
import gzip
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import prepare_double_play_portfolio_v1 as capital
from scripts.ops import prepare_double_play_portfolio_effect_v1 as effects
from src.experiments import double_play_synchronized_portfolio_v1 as study
from src.experiments.double_play_portfolio_v1 import digest, sealed

PINS = {
    "18": "bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f",
    "19": "a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca",
    "20": "c68d21ebd68dfc1db45082f95b1e46f1794bfe436bb60a3e6ca02537192bb475",
    "38": "7fa94915de7ec3649bdf9353f91e14996ffd0b0a9a12769a892d758a7734a79d",
    "I12": "40bdc75293680e726d41d49b533f81db51b0c83039b13028665e8077c177e31a",
}
RECEIVER = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"


def _read(path):
    study.require(path.resolve() == path and path.is_file(), "PATH")
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def _paper(account, rows, session, profile):
    name = account["session"]
    unit = D(account["contract"]["contract_size"])
    margin_rate = D(account["contract"]["initial_margin_rate"])
    rate = D(profile["fee_rate"])
    study.require(
        profile["contract"] == account["contract"]
        and session["session"] == name
        and session["samples"] == account["samples"]
        and account["budget"] == profile["entry_budget"]
        and D(profile["opening_allocation_usdc"]) * D(profile["allocation_fx"])
        == D(account["initial"]),
        "PROFILE",
    )
    position = D(0)
    fees = turnover = impact = historical = D(0)
    bookings = []
    for i, packet in enumerate(account["bookings"]):
        r = effects.unpack(packet)
        b = r["booking"]
        risk = r["risk"]
        costs = risk["costs"]
        evidence = r["liquidity"]["evidence"]
        change = D(b["change"])
        qty = abs(change)
        depth = D(evidence["ask_contracts" if change > 0 else "bid_contracts"])
        total = D(b["notional"])
        fee = rate * total
        signed = (total - qty * unit * D(b["mark"])) * (1 if change > 0 else -1)
        position += change
        fees += fee
        turnover += total
        impact += signed
        vwap_impact = change * unit * (D(b["price"]) - D(b["mark"]))
        historical += vwap_impact
        study.require(
            b["n"] == i
            and qty == D(b["qty"]) <= depth
            and position == D(b["target"])
            and qty * unit * D(b["price"]) == total
            and fee == D(b["fee"]) == D(costs["net_fee" if i else "entry_fee"])
            and D(b["fees_total"]) == fees
            and costs["currency"] == account["currency"]
            and D(str(b["time"])) < D(str(costs["next_funding_unix"]))
            and D(b["funding"]) == 0,
            "BOOKING",
        )
        bookings.append(
            dict(
                source=packet["sha256"],
                fill=b["fill"],
                change=str(change),
                native_after=str(position),
                verified_depth=str(depth),
                remaining_depth=str(depth - qty),
                turnover=str(total),
                signed_impact=str(signed),
                vwap_impact=str(vwap_impact),
                rounding=str(vwap_impact - signed),
                fee=str(fee),
                held=r["event"]["after"],
                funding=b["funding"],
                fx=risk["fx"],
                costs=costs,
            )
        )
    study.require(
        fees == D(session["fees"])
        and turnover == D(session["turnover"])
        and historical == D(session["mark_to_fill_signed"]),
        "TOTAL",
    )
    points = []
    for sample, row in zip(account["samples"], rows, strict=True):
        c = effects.unpack(row)["context"]
        entry = account["bookings"][sample["booking"]]["body"]
        b = entry["booking"]
        held = D(entry["event"]["after"])
        mark = D(str(c["mark"]))
        qty = D(c["contracts"])
        current = abs(qty) * unit * mark * margin_rate
        equity = (
            D(account["initial"])
            + D(b["gross_total"])
            - D(b["fees_total"])
            + D(b["funding"])
            + qty * unit * (mark - D(b["price"]))
        )
        study.require(
            qty == D(b["target"])
            and sample["source"] == row["sha256"]
            and equity == D(sample["equity"])
            and held == D(sample["held"])
            and equity - held == D(sample["excess"])
            and D(str(sample["known"])) < D(str(entry["risk"]["costs"]["next_funding_unix"])),
            "SAMPLE",
        )
        points.append(
            dict(
                **sample,
                mark=str(mark),
                contracts=str(qty),
                current_margin=str(current),
                margin_difference=str(current - held),
            )
        )
    return dict(
        currency=account["currency"],
        initial=account["initial"],
        budget=account["budget"],
        contract=account["contract"],
        opening_usdc=profile["opening_allocation_usdc"],
        opening_fx=profile["allocation_fx"],
        rate=str(rate),
        bookings=bookings,
        points=points,
        fees=str(fees),
        turnover=str(turnover),
        signed_impact=str(impact),
        vwap_impact=str(historical),
        rounding=str(historical - impact),
        tail=account["tail"],
    )


def _shadow(s):
    name = s["session"]
    folder = RECEIVER / name
    if s["slot"] == 1:
        folder = folder / "Zustand" / name
    path = folder / "sources/shadow" / name / "evidence/bridge_cycle_ledger.jsonl"
    raw = effects.prior.pinned(path, effects.SHADOW[name])
    fills = []
    points = []
    fees = slip = turnover = D(0)
    for line, sample in zip(raw.splitlines(), s["samples"], strict=True):
        r = json.loads(line)
        snap = r["portfolio_snapshot"]
        metrics = snap["economic_metrics"]
        if r["fill_id"]:
            f = r["fill"]
            qty = D(f["quantity"])
            native = D(f["quantity_contracts"])
            total = D(f["notional"])
            fee = total * D(snap["params"]["fee_rate_bps"]) / 10000
            signed = (total - qty * D(f["mark_price"])) * (1 if f["side"] == "BUY" else -1)
            study.require(
                f["side"] in ("BUY", "SELL")
                and qty > 0
                and native > 0
                and f["quote_currency"] == f["settlement_currency"] == s["currency"]
                and total == qty * D(f["fill_price"])
                and fee == D(f["fee"]) == D(f["fee_amount"])
                and max(D(0), signed) == D(f["slippage_amount"]) == D(f["slippage_cost"]),
                "SHADOW_FILL",
            )
            turnover += total
            fees += fee
            slip += max(D(0), signed)
            fills.append(
                dict(
                    source=digest(f),
                    fill=f["fill_id"],
                    side=f["side"],
                    native=str(native),
                    unit=str(qty / native),
                    base=str(qty),
                    turnover=str(total),
                    fee=str(fee),
                    signed_impact=str(signed),
                    adverse=f["slippage_amount"],
                )
            )
        study.require(
            D(metrics["fees"]) == fees
            and D(metrics["slippage"]) == slip
            and D(metrics["turnover"]) == turnover
            and D(metrics["equity"]) == D(sample["equity"])
            and sample["decision"] == r["decision_id"],
            "SHADOW_POINT",
        )
        points.append(dict(**sample, source=sha256(line).hexdigest(), metrics=metrics))
    return dict(
        currency=s["currency"], params=s["params"], bookings=fills, points=points, tail=s["tail"]
    )


def prepare(root):
    def path(n):
        (p,) = root.glob(f"Schritt-{n:02d}-*.json*")
        study.require(p.resolve() == p and p.is_file(), "PATH")
        return p

    (prior,) = root.glob("I12-Vorpruefung-*.json")
    i12 = effects.unpack(_read(prior))
    study.require(
        digest(i12) == PINS["I12"]
        and i12["scope"] == "HISTORICAL_INVENTORY_ONLY"
        and i12["registered_pairs"] == 0
        and i12["started"] == 0,
        "I12",
    )
    args = SimpleNamespace(
        step06=path(6),
        step07=path(7),
        step08=path(8),
        step09=path(9),
        comparison=path(13),
        gaps=path(18),
        regime=path(19),
        trusted_gaps=PINS["18"],
        trusted_regime=PINS["19"],
        verify=path(20),
        trusted_portfolio=PINS["20"],
    )
    study.require(capital.prepare(args)["status"] == "PORTFOLIO_VERIFIED", "REPLAY")
    archive = effects.unpack(_read(path(38)))
    study.require(digest(archive) == PINS["38"], "ARCHIVE")
    known = archive["feedback"]["readbacks"][0]["event"]["known"]
    study.require(effects.prepare(root, known)["sha256"] == PINS["38"], "REPLAY")
    evidence = effects.unpack(archive["evidence"])
    accounts = capital.previous.report(path(20), PINS["20"])
    regimes = capital.previous.report(path(19), PINS["19"])["sessions"]
    originals = _read(path(7))["sessions"]
    sessions = {s["session"]: s for s in evidence["sessions"]}
    details = {}
    for account, regime, original in zip(accounts["accounts"], regimes, originals, strict=True):
        name = account["session"]
        profile = capital.sources(original)[0]
        details[name] = _paper(account, regime["rows"], sessions[name], profile)
    for name in effects.SHADOW:
        details[name] = _shadow(sessions[name])
    pairs = study.effect.overlaps(list(sessions.values()))
    study.require(
        pairs == evidence["overlaps"]
        and all(not p["equal_read_times"] for p in pairs)
        and accounts["portfolio"] == evidence["portfolio"]
        and evidence["portfolio"]["combined"] is None
        and evidence["registered_pairs"] == 0,
        "PAIR",
    )
    summary = {name: {k: v for k, v in s.items() if k != "samples"} for name, s in sessions.items()}
    return sealed(
        dict(
            schema=study.VERSION,
            inputs=PINS,
            analysis=sha256(Path(study.__file__).read_bytes()).hexdigest(),
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
            scope="HISTORICAL_ONLY",
            sessions=summary,
            details=details,
            liquidity_policy=accounts["liquidity_policy"],
            pairs=pairs,
            portfolio=evidence["portfolio"],
            feedback=archive["feedback"],
            inventory_only=sorted(
                set(s["run"] for s in i12["inventory"]) - set(s["run"] for s in sessions.values())
            ),
            status="WAITING_FOR_SHARED_LEDGER",
            canonical_record=None,
            **study.LIMITS,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--archive", type=Path)
    source.add_argument(
        "--study", type=Path, nargs=3, metavar=("PROTOCOL", "OBSERVATIONS", "STATEMENTS")
    )
    parser.add_argument("--pins", nargs=3)
    parser.add_argument("--known", type=int)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.archive:
        study.require(args.pins is args.known is None, "MODE")
        report = prepare(args.archive.resolve(strict=True))
    else:
        study.require(args.pins and args.known, "MODE")
        report = study.evaluate(
            *(_read(p.absolute()) for p in args.study),
            trusted_spec=args.pins[0],
            trusted_observations=args.pins[1],
            trusted_statements=args.pins[2],
            known=args.known,
        )
    if args.verify:
        study.require(
            digest(effects.unpack(_read(args.verify.absolute()))) == report["sha256"], "VERIFY"
        )
        print(json.dumps(dict(verified=report["sha256"])))
    else:
        print(json.dumps(report, sort_keys=True, allow_nan=False, separators=(",", ":")))
