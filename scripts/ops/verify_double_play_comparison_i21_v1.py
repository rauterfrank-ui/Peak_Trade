"""Reproduce the two pinned Paper decisions. No scores, trades or archive writes."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops import prepare_double_play_robustness_review_v1 as prior
from src.experiments import canonical_comparison_ssot_v1 as pairs
from src.experiments import double_play_robustness_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def review(context, account, proof, audit):
    if not (
        context["session"] == account["binding"]["session"] == proof["session"] == audit["session"]
    ):
        raise ValueError("I21_SESSION")
    previous = proof["comparison"]
    archived = previous["sl05"]
    decision = audit["decision"]
    candidates = [
        paper.candidate(proof["arms"][role], context, account) for role in ("baseline", "candidate")
    ]
    fresh = pairs.canonical_record_payload(
        pairs.build_canonical_comparison_result_v1(
            pairs.CanonicalComparisonRequestV1(*candidates, archived["created_at"])
        )
    )
    pairs.validate_canonical_comparison_result_v1(fresh)
    pairs.validate_canonical_comparison_result_v1(archived)
    if not (
        {
            k: v
            for k, v in fresh.items()
            if k not in {"comparison_revision", "comparison_inputs", "integrity"}
        }
        == {k: v for k, v in archived.items() if k != "integrity"}
        and fresh["overall_comparability"] == decision["comparability"]
        and previous["decision"] == "COMPARISON_REJECTED"
        and previous["ranking"] is decision["ranking"] is None
        and decision["swapped"] is False
        and decision["reasons"] == previous["reasons"]
        and decision["status"]
        == (
            "INSUFFICIENT_EVIDENCE"
            if decision["comparability"] == pairs.OVERALL_COMPARABLE
            else "REJECTED_COMPARABILITY"
        )
    ):
        raise ValueError("I21_DECISION")
    return dict(
        session=proof["session"],
        instrument=account["binding"]["native"],
        source=digest(archived),
        comparison=fresh["comparison_identity"],
        candidates=[c.experiment_id for c in candidates],
        horizons=[c.time_horizon for c in candidates],
        dimensions=fresh["dimension_results"],
        comparability=decision["comparability"],
        status=decision["status"],
        reasons=decision["reasons"],
        ranking=None,
        swapped=False,
    )


def verify(root):
    args = prior.paths(root.resolve())
    drift, audits = prior.rebuild(args)
    paths = prior.robust.pinned(args.paths, args.trusted_paths)
    proof = prior.robust.pinned(args.verify, args.trusted_robustness)
    sessions = [
        review(*rows)
        for rows in zip(
            paths["spec"]["sessions"], paths["sessions"], proof["sessions"], audits, strict=True
        )
    ]
    if not sessions or len({s["session"] for s in sessions}) != len(sessions):
        raise ValueError("I21_COVERAGE")
    return sealed(
        dict(
            schema="double_play_comparison_i21.v1",
            paths=args.trusted_paths,
            robustness=args.trusted_robustness,
            review=args.trusted_review,
            source_changes=drift,
            sessions=sessions,
            counts=dict(Counter(row["status"] for s in sessions for row in s["dimensions"])),
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            independent_improvement=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
