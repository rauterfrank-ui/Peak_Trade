"""Reconstruct the archived arms. No independent mandate can be issued by this CLI."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import prepare_double_play_measurement_plan_v1 as registration
from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_challenger_v1 as review
from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments.double_play_comparison_lock_v1 import digest, require, sealed


def recover(args, record, judgment):
    prepared = record["prepared"]
    plan = prepared["plan"]
    require(
        review.plans.digest(dict(prepared=prepared, sealed_at_ns=record["sealed_at_ns"]))
        == args.trusted_seal
        == record["seal_sha256"]
        and review.plans.digest(plan) == prepared["plan_id"] == judgment["source"]["plan"],
        "PLAN",
    )
    archive = plan["pairs"][0]["dataset"]["archive"]
    nine = registration.step10._read(args.step09, archive, "schritt09.paper.1")
    seven = registration.step10._read(args.step07, nine["sources"][0], "peaktrade.step07.v1")
    assignment = registration.step10.prepare(args.step07, args.step08, args.step09, archive)
    sessions = assignment["body"]["sessions"]
    bindings = [
        registration._bindings(s, h, n)
        for s, h, n in zip(sessions, seven["sessions"], nine["sessions"], strict=True)
    ]
    original = SimpleNamespace(
        git_sha=plan["git_sha"], working_tree_status="CLEAN", dirty_paths_digest=None
    )
    rebuilt = review.plans.assemble(
        assignment, nine["sessions"], bindings, original, plan["environment"]
    )
    view = review.plans.read_plan(
        record,
        expected=rebuilt,
        trusted_seal=args.trusted_seal,
        reader="GVEF",
        created_at_ns=judgment["created_ns"],
    )
    require(
        view["input_view"] == [p["review"] for p in plan["pairs"]]
        and view["independent_test_allowed"] is False,
        "HISTORICAL_ONLY",
    )
    return plan, review.plans.reopening.read_assignment(
        assignment, verified_sessions=sessions, archive_sha256=archive
    )


def snapshot(plan, pair, result, trace):
    claim = result["claim"]
    review.validate_receipt(result["gvef"], claim, trace)
    split = pair["split"]
    sources = pair["bindings"]
    market = sources["market_context_contract"]
    spec = market["contract"]
    require(
        claim["review"] == pair["review_ref"] == review.plans.digest(pair["review"])
        and claim["dataset"] == review.plans.digest(pair["dataset"])
        and claim["split"] == review.plans.digest(split)
        and claim["horizon"]["forecast_seconds"] == plan["rules"]["timing"]["primary_seconds"]
        and claim["session"] == split["session"]
        and split["instrument"] == spec["symbol"]
        and claim["currency"] == split["currency"] == spec["quote_currency"],
        "CLAIM",
    )
    arms = {}
    for role in review.ROLES:
        a = pair["arms"][role]
        params = a["parameters"]
        identity = a["identity"]
        require(
            a["experiment_id"] == claim[role]
            and params["question"] == claim["question"]
            and lock.encode(params["policy"]) == lock.policy_bytes(role)
            and identity["git_sha"] == plan["git_sha"]
            and all(identity[k + "_digest"] == v for k, v in claim["costs"].items()),
            "IDENTITY",
        )
        arms[role] = dict(
            experiment=claim[role],
            parameters=digest(params),
            sha256=sha256(lock.encode(params["policy"])).hexdigest(),
        )
    files = {
        path: value
        for source in sources.values()
        for path, value in source["current_sha256"].items()
    }
    require(files["src/experiments/double_play_reopening_v1.py"] == lock.engine(), "ENGINE")
    comparison = dict(
        source17=digest(result),
        question=claim["question"],
        revision=plan["git_sha"],
        engine=lock.engine(),
        arms=arms,
        compatibility=dict(
            instrument=split["instrument"],
            spec=digest(spec),
            profile=market["profile"],
            costs=digest(claim["costs"]),
            currency=split["currency"],
            horizon_seconds=claim["horizon"]["forecast_seconds"],
            version=digest(files),
        ),
    )
    lock.validate_pair(comparison)
    return dict(
        pair=sealed(comparison),
        session=split["session"],
        source_revision=split["revision"],
        system=result["gvef"]["system_id"],
        judgment=result["match"]["status"],
        economic=result["judgements"]["mechanism"]["economic_status"],
        returned_seconds=split["returned"],
        spec=spec,
        parameters={k: v["parameters"] for k, v in pair["arms"].items()},
        costs=claim["costs"],
        models={k: sources[k] for k in claim["costs"]},
        files=files,
    )


def prepare(args):
    record = json.loads(args.plan.read_bytes())
    judgment = report(args.review, args.trusted_review)
    require(judgment["schema"] == "double_play_challenger.v1", "REVIEW")
    plan, trace = recover(args, record, judgment)
    rows = []
    for pair, result, feedback in zip(
        plan["pairs"], judgment["sessions"], judgment["learning"], strict=True
    ):
        require(
            review.learning_input(result, digest(result)) == feedback
            and result["claim"]["source"] == judgment["source"],
            "RETURN",
        )
        rows.append(snapshot(plan, pair, result, trace))
    return sealed(
        dict(
            schema="double_play_comparison_preflight.v1",
            review=args.trusted_review,
            plan=judgment["source"]["plan"],
            seal=args.trusted_seal,
            sealed_ns=record["sealed_at_ns"],
            reviewed_ns=judgment["created_ns"],
            sessions=rows,
            unresolved=plan["rules"]["unresolved"],
            timing=plan["rules"]["timing"],
            status="WAIT_NEW_INDEPENDENT_REGISTRATION",
            independent_test_allowed=False,
            order=None,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "review"):
        parser.add_argument(name, type=Path)
    for name in ("seal", "review"):
        parser.add_argument("--trusted-" + name, required=True)
    print(
        json.dumps(
            prepare(parser.parse_args()), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )


if __name__ == "__main__":
    main()
