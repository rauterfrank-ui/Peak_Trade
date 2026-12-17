"""I24. Replay Step 19 and link each exit to the original SL08 intake and next search."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops import prepare_double_play_meta_loops_v1 as meta
from scripts.ops import prepare_double_play_regime_v1 as paper
from scripts.ops import prepare_double_play_robustness_review_v1 as review
from src.experiments import scheduled_research_evaluation_v1 as evaluation
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_regime_v1 import digest, sealed, regimes
from src.experiments.high_vol_research_followup_v1 import recurring_high_vol

# The old external digest includes the analysis and contract files as they were on I23.
ORIGINAL = {
    "analysis": "2a649598e44d7bfc1814c6a22e3acbed845745cb8fdfbb5955cde8af75d1db3b",
    "contract": "d11f78be013a8041dc5c8dc3577a1b742cbbffee95bdfd7949ea88e19a57b818",
}


def require(ok, name):
    if not ok:
        raise ValueError("I24_" + name)


def same_results(old, current):
    for field, sha in ORIGINAL.items():
        require(old["source"][field] == sha, "ORIGINAL")

    def evidence(body):
        return dict(body, source={k: v for k, v in body["source"].items() if k not in ORIGINAL})

    require(digest(evidence(old)) == digest(evidence(current)), "REPLAY")


def verify_case(session, row, history):
    context = row["context"]
    turn = row["execution"]
    key = turn["parent"]
    case = history["cases"][key]
    name = case["session"]
    root = Path.home() / ".local/state/peak_trade"
    regular = root / "scheduled-learning-v1" / name / case["case"]
    recovered = root / "scheduled-paper5-recovery-v1" / name.split("-")[1] / name / case["case"]
    work = {"regular": regular, "historical-recovery": recovered}[case["origin"]] / "research"
    core = (recovered if name.endswith("-s5") else regular) / "research"
    require(all(p.resolve() == p and p.is_relative_to(root) for p in (work, core, regular)), "PATH")
    admitted = read_v1(regular / "admitted.json")
    chain = read_v1(work / "chain.json")
    binding = admitted["binding"]
    measurement = binding["measurement"]
    ref = case["core"]
    require(
        name == session["session"] == binding["session"]
        and binding["native"] == session["instrument"]
        and measurement["currency"] == session["currency"]
        and measurement["episode"] == case["episode"] == context["episode"]
        and measurement["closing_decision"] == case["closing_decision"] == context["decision"]
        and measurement["opening_decision"]
        == binding["decision"]
        == case["entry"]
        == chain["decision_event_ref"]
        and digest_v1(chain) == case["chain"]
        and chain["learning_digest"] == key
        and chain["source"]["admission"] == digest_v1(admitted)
        and admitted == read_v1(core.parent / "admitted.json")
        and row["action"]["control"]["result"]["outcome"] == "hold",
        "LINK",
    )
    if core.parent == recovered:
        receipt = read_v1(recovered / "receipt.json")
        require(
            receipt["case"] == case["case"]
            and receipt["learning_digest"] == key
            and receipt["core"] == ref,
            "RECOVERY",
        )
    intake = evaluation.core.read_core_observation(
        core, ref, admitted["learning_evidence"], digest_v1(admitted)
    )
    trial = history["historical_trials"][ref["experiment_id"]]
    record = evaluation.core.CanonicalExperimentMemoryStoreV1(core / "core").get(
        ref["experiment_id"]
    )
    require(
        evaluation.core.sl02.canonical_record_payload(record) == trial["record"]
        and intake["decision"] == case["entry"]
        and intake["learning_digest"] == key
        and intake["authority"] == "NONE"
        and intake["productive_apply_authorized"] is False
        and intake["mapping_contract"]["mapping_mode"] == regimes.MAPPING_MODE_SEPARATION
        and tuple(s["stage"] for s in intake["core_logic_attribution"])
        == regimes.REQUIRED_ATTRIBUTION_STAGES,
        "CORE",
    )
    supplemental = work != core
    verdict = evaluation.regime_review(core, record["created_at"])
    require(
        verdict["status"] == "INSUFFICIENT_EVIDENCE"
        and verdict["independent_direction_required"]
        and verdict["missing_families"] == sorted(regimes.REQUIRED_REGIME_FAMILIES)
        and (
            ("regime_review" not in chain and "core_observation" not in chain)
            if supplemental
            else chain["regime_review"] == verdict and chain["core_observation"] == ref
        ),
        "REVIEW",
    )
    result = meta.s23.read_result(name, key, case)
    follow = result["follow_up"]
    report = follow["meta_feedback"]["meta_input_binding"]["meta_learning_record"]
    (question,) = [
        q for q in report["questions"] if q["question_id"] == "REGIME_RECURRING_FAILURE_MODES"
    ]
    (selected,) = [c for c in follow["search"]["candidates"] if c["status"] == "PROPOSED"]
    require(
        digest_v1(result) == case["result"]
        and selected["experiment_id"] == case["measurements"][2]["experiment_id"]
        and follow["search"] == follow["meta_feedback"]["next_search_record"]
        and ref["experiment_id"] not in report["input_lineage"]["experiment_ids"]
        and not question["research_proposals"]
        and recurring_high_vol(report) is None,
        "SEARCH",
    )
    return key, dict(
        opening=case["entry"],
        closing=context["decision"],
        experiment=ref["experiment_id"],
        location="supplemental" if supplemental else case["origin"],
        direction=intake["direction_status"],
        status=verdict["status"],
        causes=[s["attribution_class"] for s in intake["core_logic_attribution"]],
        intake=ref["intake_digest"],
        group=[context["market_regime"], context["regime_pre"]],
        question=question["evidence_status"],
        selected=selected["experiment_id"],
        search_regime=selected["offline_experiment_request"]["regime"],
    )


def audit(archive):
    args = review.paths(archive)
    history = meta.load(archive, "12")
    old = paper.report(args.regimes, args.trusted_regime)
    args.verify = None
    current = paper.prepare(args)
    same_results(old, current["body"])
    cases = {}
    sessions = []
    for session in current["body"]["sessions"]:
        for item in session["rows"]:
            row = item["body"]
            if row["execution"] is not None:
                key, case = verify_case(session, row, history)
                require(key not in cases, "DUPLICATE")
                cases[key] = case
        sessions.append(
            dict(
                instrument=session["instrument"],
                currency=session["currency"],
                groups=session["groups"],
            )
        )
    require(cases.keys() == history["cases"].keys() and len(cases) == 57, "COVERAGE")
    return sealed(
        dict(
            archive=args.trusted_regime,
            memory=meta.PINS["12"],
            replay=current["sha256"],
            readers=current["body"]["source"],
            sessions=sessions,
            cases=cases,
            summary={
                k: dict(Counter(c[k] for c in cases.values()))
                for k in ("status", "location", "direction", "question", "search_regime")
            },
            authority="NONE",
            productive_apply_authorized=False,
            training_allowed=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive.resolve()), allow_nan=False, sort_keys=True))
