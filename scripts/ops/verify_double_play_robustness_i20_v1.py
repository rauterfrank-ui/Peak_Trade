"""I20. Read the original Paper diagnostics, reproduce I10, then rerun SL04 in memory."""

import argparse
from collections import Counter
from dataclasses import fields
import json
from pathlib import Path

from scripts.ops import prepare_double_play_robustness_review_v1 as prior
from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def review_arm(arm, source, policy):
    original = arm["sl04"]
    observations = arm["observations"]
    if (
        digest(original) != source["evidence"]
        or observations["measurement"] != digest(arm["details"])
        or original["robustness_policy_digest"] != suite.derive_robustness_policy_digest_v1(policy)
    ):
        raise ValueError("I20_SOURCE")
    request = suite.CanonicalRobustnessSuiteRequestV1(
        **{
            f.name: original[f.name]
            for f in fields(suite.CanonicalRobustnessSuiteRequestV1)
            if f.name not in {"observations", "robustness_policy"}
        },
        observations=observations,
        robustness_policy=policy,
    )
    current = suite.canonical_record_payload(suite.build_canonical_robustness_evidence_v1(request))
    suite.validate_canonical_robustness_evidence_v1(current)
    if (
        original["observations_digest"] != current["observations_digest"]
        or original["experiment_id"] != current["experiment_id"]
        or original["evidence_dimensions"] != current["evidence_dimensions"]
    ):
        raise ValueError("I20_BINDING")
    checks = []
    for old, new in zip(original["test_results"], current["test_results"], strict=True):
        if old["test_id"] != new["test_id"]:
            raise ValueError("I20_CATALOG")
        checks.append(
            dict(
                test_id=old["test_id"],
                before=old["status"],
                after=new["status"],
                reason=new["reason"],
                details=new.get("details"),
            )
        )
    return dict(
        experiment=current["experiment_id"],
        original=source["evidence"],
        current=current["integrity"]["content_sha256"],
        status=current["aggregate_status"],
        observations=current["observations_digest"],
        dimensions=current["evidence_dimensions"],
        regime=source["regime"],
        checks=checks,
        failures=current["failed_gates"],
    )


def verify(root):
    args = prior.paths(root.resolve())
    changes, reproduced = prior.rebuild(args)
    proof = prior.robust.pinned(args.verify, args.trusted_robustness)
    sessions = []
    counts = Counter()
    transitions = Counter()
    historical = Counter()
    for old, audit in zip(proof["sessions"], reproduced, strict=True):
        if (
            old["session"] != audit["session"]
            or audit["decision"]["ranking"] is not None
            or audit["decision"]["swapped"] is not False
        ):
            raise ValueError("I20_COMPARISON")
        arms = {}
        for role in ("baseline", "candidate"):
            source = audit["arms"][role]
            arm = review_arm(old["arms"][role], source, proof["spec"]["rules"]["policy"])
            historical.update(row["assessment"] for row in source["checks"])
            for row in arm["checks"]:
                if row["test_id"] in suite.REQUIRED_ROBUSTNESS_TESTS[:-1]:
                    counts[row["after"]] += 1
                    if row["before"] != row["after"]:
                        transitions[row["test_id"]] += 1
            arms[role] = arm
        sessions.append(
            dict(
                session=old["session"],
                instrument=audit["instrument"],
                walk_windows=audit["walk"]["windows"],
                arms=arms,
                original_comparison=audit["decision"]["status"],
            )
        )
    return sealed(
        dict(
            schema="double_play_robustness_i20.v1",
            source=args.trusted_robustness,
            protocol=args.trusted_protocol,
            source_changes=changes,
            sessions=sessions,
            historical_assessments=dict(historical),
            current_raw_statuses=dict(counts),
            changed_statuses=dict(transitions),
            authority="NONE",
            ranking=None,
            training_allowed=False,
            productive_apply_authorized=False,
            independent_improvement=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
