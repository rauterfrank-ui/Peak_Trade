"""I23. Read the original quote and replay its actual SL07, SL03, Meta and search effects."""

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path

from scripts.ops import prepare_double_play_meta_loops_v1 as meta
from scripts.ops import verify_double_play_failures_i19_v1 as prior
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments import canonical_meta_learning_v1 as owner
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments import scheduled_spread_gap_v1 as scheduled
from src.experiments import double_play_reality_gap_v1 as paired
from src.experiments.canonical_meta_learning_v1 import MetaLearningPolicyV1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    build_meta_learning_from_research_results_v1,
)
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("I23_" + reason)


def archived_binding(rebuilt):
    """Project a verified neutral I27 analysis onto the original one/two-trial wire format."""
    packet = cycle.canonical_record_payload_v1(rebuilt)
    report = packet["meta_learning_record"]
    owner.validate_canonical_meta_learning_v1(report)
    inputs = report.pop("analysis_inputs")
    n = len(inputs["units"])
    gaps = inputs["reality_gap_records"]
    require(
        n in (1, 2)
        and not report["research_proposals"]
        and not any(q["findings"] for q in report["questions"])
        and all(g["observed_surface"] == "RESEARCH_PUBLIC_QUOTE" for g in gaps)
        and all(u["parameter_stability"] is None for u in inputs["units"])
        and inputs["offline_pair_receipt"] is None,
        "LEGACY_META_SCOPE",
    )
    for q in report["questions"]:
        # The old denominator included missing units except for stability.
        if q["question_id"] != owner.QUESTION_PARAMETER_INSTABILITY:
            q["sample_size"] = n
        if q["question_id"] == owner.QUESTION_COST_MODEL_REALITY_UNDERESTIMATION:
            q["missing_evidence_count"] = n - len({g["experiment_id"] for g in gaps})
        if q["question_id"] == owner.QUESTION_HYPOTHESIS_KIND_POOR_RESULTS:
            q["evidence_status"] = owner.EVIDENCE_INSUFFICIENT_SAMPLE
    report.pop("integrity")
    report["meta_learning_identity"] = owner.derive_meta_learning_identity_v1(report)
    report["integrity"] = dict(content_sha256=owner.compute_content_sha256(report))
    owner.validate_canonical_meta_learning_v1(report)
    packet.pop("content_digest")
    packet["content_digest"] = owner.compute_content_sha256(packet)
    return packet


def replay(key, case, failures):
    session = case["session"]
    root = Path.home() / ".local/state/peak_trade"
    folder = {
        "regular": "scheduled-learning-v1",
        "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
    }[case["origin"]]
    run = root / folder / session / case["case"] / "research/offline-ddo-research" / key
    require(run.resolve() == run and run.is_relative_to(root), "PATH")
    ws = EvaluationReceiptArchiveV1(run)
    bound = cycle.read_v1(ws.safe_path_v1("request.json"))
    result = meta.s23.read_result(session, key, case)
    follow = result["follow_up"]
    decision = follow["decision"]
    ids = [row["artifact_id"] for row in case["measurements"]]
    require(
        digest(bound) == case["request"]
        and cycle.digest_v1(bound) == result["request_digest"]
        and result["learning_evidence_digest"] == key
        and [result["first_artifact_id"], result["next_artifact_id"], follow["artifact_id"]] == ids
        and decision["prior_artifact_ids"] == ids[:2]
        and result["evaluation"] == decision["evaluation"]
        and decision["authority"] == "NONE"
        and decision
        == cycle.read_v1(
            ws.safe_path_v1("follow-up-decisions/" + result["evaluation"]["receipt_id"] + ".json")
        ),
        "SOURCE",
    )
    archive = cycle.NativeResearchExecutionArchiveV1(ws.safe_path_v1("native-archive"))
    inputs, receipt = scheduled.return_v1(
        ws, archive, bound["scheduled_spread"], decision, verify=True
    )
    require(receipt == follow["spread_return"] == case["follow_up"]["spread"], "RECEIPT")
    (gap,) = inputs[1].late_gaps
    proof = paired.spread(
        cycle.canonical_record_payload_v1(gap), case, failures, receipt["contract"]["native"]
    )
    eid = gap["experiment_id"]
    rejected = bool(receipt["failure_ids"])
    binding = follow["meta_feedback"]["meta_input_binding"]
    original = binding["meta_learning_record"]
    rebuilt = build_meta_learning_from_research_results_v1(
        inputs,
        created_at=receipt["times"]["meta"],
        policy=MetaLearningPolicyV1(**original["evaluation_policy"]),
    )
    search = follow["search"]
    require(
        archived_binding(rebuilt) == binding
        and not original["research_proposals"]
        and search == follow["meta_feedback"]["next_search_record"]
        and all(
            r["input_lineage"]["reality_gap_record_ids"] == [receipt["gap_id"]]
            and r["input_lineage"]["failure_record_ids"] == receipt["failure_ids"]
            for r in (original, search)
        ),
        "META",
    )
    (trial,) = [r for r in search["candidates"] if r["experiment_id"] == eid]
    require(
        trial["failure_signals"]["matching_reality_gap_record_ids"]
        == ([receipt["gap_id"]] if rejected else []),
        "SIGNAL",
    )
    req = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = cycle.decode_request_value_v1(bound["identity"], ())
    _, _, template = cycle._searches(
        req, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    spec = replace(
        template,
        created_at=receipt["times"]["search"],
        failure_records=inputs[1].late_failures,
        reality_gap_records=(gap,),
    )
    contrasts = prior.compare(
        spec, search["input_lineage"]["archived_experiment_artifacts"], search
    )
    third = archive.get(ids[2]).next_meta_input
    require(
        cycle.canonical_record_payload_v1(third.search_record) == search
        and contrasts["actual"]["selected"]
        == [third.research_loop_record["selected_experiment_id"]]
        and third.research_loop_record["created_at"] == receipt["times"]["measurement"],
        "MEASUREMENT",
    )
    return dict(
        gap_id=receipt["gap_id"],
        measurement=eid,
        surface=gap["observed_surface"],
        expected_bps=receipt["expected_bps"],
        observed_bps=receipt["observed_bps"],
        delta_bps=proof["dimension"]["delta"],
        threshold_bps=proof["dimension"]["threshold"],
        disposition=receipt["disposition"],
        failures=receipt["failure_ids"],
        meta=original["meta_learning_identity"],
        search=search["search_identity"],
        trial=ids[2],
        contrasts=contrasts,
    )


def replay_paper(root, history, rows):
    """Check the separate Paper diagnostic against its original, independently pinned report."""
    from scripts.ops import prepare_double_play_forecast_loop_v1 as archive_reader
    from scripts.ops import prepare_double_play_reality_gap_v1 as paper
    from scripts.ops import prepare_double_play_robustness_review_v1 as review

    args = review.paths(root)
    prior = review.robust
    old = prior.pinned(args.gaps, args.trusted_gaps)
    judged = prior.pinned(args.review, args.trusted_review)
    forecast = prior.pinned(args.forecast, args.trusted_forecast)
    comparison = prior.pinned(args.comparison, args.trusted_comparison)
    require(
        args.trusted_seal == archive_reader.PLAN == forecast["seal"]
        and comparison["report"] == meta.PINS["12"]
        and forecast["comparison"] == args.trusted_comparison,
        "PAPER_LINEAGE",
    )
    # Verify the I29 replay of Step 12 but keep the original Step 13 for attribution.
    plan = archive_reader.verified_plan(root, comparison, args.trusted_comparison)
    nine = prior.prior._read(args.step09, comparison["archive"], "schritt09.paper.1")
    counts = Counter()
    observed = set()
    for archive, trial, measure, prediction, saved in zip(
        nine["sessions"],
        judged["sessions"],
        comparison["sessions"],
        forecast["sessions"],
        old["sessions"],
        strict=True,
    ):
        symbol, points = paper.previous.registration.step10.archive._capture(archive)
        actual = paired.historical(
            trial,
            measure,
            prediction,
            archive,
            points,
            history,
            paper.quote_reader(archive["session"]),
            plan["rules"]["timing"],
        )
        require(symbol == measure["instrument"] and digest(actual) == digest(saved), "PAPER")
        for item in actual["cases"]:
            body = item["body"]
            parent = body["parent"]
            require(
                parent not in observed
                and rows[parent]["gap_id"] == body["public_quote"]["source"]["gap_id"],
                "PAPER_LINK",
            )
            observed.add(parent)
            counts[body["paper"]["status"]] += 1
    require(observed == rows.keys(), "PAPER_COVERAGE")
    return dict(source=args.trusted_gaps, counts=dict(counts))


def audit(archive):
    history = meta.load(archive.resolve(), "12")
    rows = {key: replay(key, case, history["failures"]) for key, case in history["cases"].items()}
    ids = [f for row in rows.values() for f in row["failures"]]
    require(
        len(rows) == len({r["gap_id"] for r in rows.values()}) == 57
        and len(ids) == len(set(ids))
        and set(ids) == set(history["failures"]),
        "INVENTORY",
    )
    summary = {}
    for mode in ("actual", "without_failure", "without_gap", "archive_only"):
        statuses = Counter()
        changes = 0
        for row in rows.values():
            view = row["contrasts"][mode]
            statuses[view["statuses"][row["measurement"]]] += 1
            changes += view["selected"] != row["contrasts"]["actual"]["selected"]
        summary[mode] = dict(statuses=dict(statuses), changed_selection=changes)
    return sealed(
        dict(
            source=meta.PINS["12"],
            paper=replay_paper(archive.resolve(), history, rows),
            cases=rows,
            summary=summary,
            authority="NONE",
            count=len(rows),
            above=sum(r["delta_bps"] > 0 for r in rows.values()),
            below=sum(r["delta_bps"] < 0 for r in rows.values()),
            dispositions=dict(Counter(r["disposition"] for r in rows.values())),
            model_updated=False,
            independent_improvement=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive), sort_keys=True, allow_nan=False))
