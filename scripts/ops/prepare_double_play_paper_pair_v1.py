"""Step 26. Reconcile historical accounts without promoting them to prospective evidence."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_challenger_v1 as review
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, require


def reconcile(pair, comparison, forecast, session, result, feedback, frozen):
    claim = result["claim"]
    paths = session["paths"]
    require(
        frozen["pair"]["body"]["source17"] == digest(result)
        and claim["session"] == comparison["session"] == forecast["session"] == frozen["session"]
        and claim["measurements"] == digest(comparison)
        and claim["forecast"] == digest(forecast)
        and pair["review_ref"] == claim["review"]
        and review.learning_input(result, digest(result)) == feedback,
        "HISTORY",
    )
    decisions = review.choices(comparison, forecast, claim["horizon"]["forecast_seconds"])
    accounts = {}
    summary = {}
    for role, expected in claim["paths"].items():
        path = paths[role]
        require(digest(path) == expected, "PATH")
        a = review.ledger(path, comparison, pair, decisions)
        accounts[role] = a
        summary[role] = dict(
            path=expected,
            actions=dict(Counter(e["action"] for e in path["events"])),
            terminal=path["terminal"],
            last_account=path["events"][-1]["account"],
            **{
                k: a[k]
                for k in (
                    "booked",
                    "packets",
                    "waits",
                    "fees",
                    "gross",
                    "funding",
                    "net",
                    "status",
                    "remaining",
                    "turnover",
                )
            },
        )
    effect = review.net_effect(accounts, session)
    require(
        accounts == result["accounts"] and effect == result["judgements"]["net_effect"], "REPLAY"
    )
    return dict(
        session=claim["session"],
        instrument=comparison["instrument"],
        currency=claim["currency"],
        unit=comparison["unit"],
        fee_rate=comparison["fee_rate"],
        accounts=summary,
        effect=effect,
        role="HISTORICAL_ONLY",
        registered=False,
    )


def prepare(args):
    shadow = read(json.loads(args.shadow.read_bytes()), args.trusted_shadow)
    gate = read(json.loads(args.lock.read_bytes()), shadow["source"])
    require(
        shadow["status"] == "WAIT_FOR_REGISTERED_SHADOW_1"
        and shadow["training_allowed"] is False
        and gate["order"] is None
        and gate["independent_test_allowed"] is False,
        "HISTORICAL_ONLY",
    )
    judgment = report(args.review, gate["review"])
    record = json.loads(args.plan.read_bytes())
    plan = record["prepared"]["plan"]
    require(
        review.plans.digest(plan) == gate["plan"] == judgment["source"]["plan"]
        and review.plans.digest(
            dict(prepared=record["prepared"], sealed_at_ns=record["sealed_at_ns"])
        )
        == gate["seal"],
        "PLAN",
    )
    pins = dict(
        comparison="ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024",
        forecast="f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616",
        paths="c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34",
    )
    inputs = [report(getattr(args, name), anchor)["sessions"] for name, anchor in pins.items()]
    rows = [
        reconcile(*parts)
        for parts in zip(
            plan["pairs"],
            *inputs,
            judgment["sessions"],
            judgment["learning"],
            gate["sessions"],
            strict=True,
        )
    ]
    return sealed(
        dict(
            schema="double_play_paper_history.v1",
            source=args.trusted_shadow,
            lock=shadow["source"],
            review=gate["review"],
            plan=gate["plan"],
            archives=pins,
            sessions=rows,
            registered_pairs=0,
            status="WAIT_FOR_REGISTERED_SHADOW_1",
            training_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("plan", "comparison", "forecast", "paths", "review", "lock", "shadow"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trusted-shadow", required=True)
    print(
        json.dumps(
            prepare(parser.parse_args()), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    )
