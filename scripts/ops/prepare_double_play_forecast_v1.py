"""Reconstruct Step 10 packets and consume the sealed Step 11 and verified Step 13 evidence."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_reopening_v1 as original
from src.experiments import double_play_forecast_v1 as forecast
from src.experiments import double_play_measurement_plan_v1 as plans
from src.experiments.double_play_forecast_v1 import digest, require

ROOT = Path(__file__).resolve().parents[2]


def verify_inputs(sealed, comparison, seal_id, comparison_id, started):
    prepared = sealed["prepared"]
    plans.read_plan(
        sealed, expected=prepared, trusted_seal=seal_id, reader="OPT", created_at_ns=started
    )
    plan = prepared["plan"]
    data = comparison["body"]
    require(
        comparison_id == comparison["sha256"] == digest(data)
        and data["schema"] == "double_play_comparison.v1"
        and data["authority"] == "NONE"
        and not data["productive_apply_authorized"]
        and not data["independent_test_allowed"]
        and plan["rules"] == plans._rules()
        and data["plan"] == prepared["plan_id"] == plans.digest(plan)
        and data["assignment"] == plan["parent_assignment"]
        and all(p["dataset"]["archive"] == data["archive"] for p in plan["pairs"]),
        "LINEAGE",
    )
    for rel, expected in data["sources"].items():
        path = ROOT / rel
        require(
            path.resolve() == path
            and path.is_relative_to(ROOT)
            and sha256(path.read_bytes()).hexdigest() == expected,
            "SOURCE",
        )
    return plan, data


def prepare(args, started):
    with gzip.open(args.comparison, "rb") as stream:
        comparison = json.load(stream)
    plan, data = verify_inputs(
        json.loads(args.plan.read_bytes()),
        comparison,
        args.trusted_seal,
        args.trusted_comparison,
        started,
    )
    intake = original.prepare(args.step07, args.step08, args.step09, data["archive"])
    require(intake["sha256"] == data["assignment"] == plans.digest(intake["body"]), "ASSIGNMENT")
    sessions = [
        forecast.evaluate(o, s, p)
        for o, s, p in zip(intake["body"]["sessions"], data["sessions"], plan["pairs"], strict=True)
    ]
    files = [
        Path(m.__file__).resolve()
        for m in (forecast, forecast.signal, forecast.reopening, plans, original)
    ]
    files.append(Path(__file__).resolve())
    body = dict(
        schema="double_play_forecast.v1",
        plan=data["plan"],
        seal=args.trusted_seal,
        assignment=data["assignment"],
        comparison=args.trusted_comparison,
        report=data["report"],
        sources={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files},
        rules=plan["rules"],
        registered_estimate="base",
        diagnostic_only=["spread", "scope", "both"],
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
        independent_test_allowed=False,
        disposition="INSUFFICIENT_EVIDENCE",
    )
    return dict(body=body, sha256=digest(body))


def main():
    started = time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "comparison"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trusted-seal", required=True)
    parser.add_argument("--trusted-comparison", required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-forecast")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_forecast is None):
        parser.error("--verify and --trusted-forecast must be supplied together")
    expected = prepare(args, started)
    if args.verify:
        with gzip.open(args.verify, "rb") as stream:
            expected = forecast.read_report(json.load(stream), expected, args.trusted_forecast)
    print(json.dumps(expected, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
