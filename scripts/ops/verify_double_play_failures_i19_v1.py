"""I19. Isolate historical OPT responses to failures, gap reports and prior measurements."""

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path

from scripts.ops import verify_double_play_lineage_i18_v1 as lineage
from src.experiments import double_play_memory_report_v1 as memory
from src.experiments import double_play_meta_loops_v1 as replay
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("I19_" + reason)


def compare(request, archived, original):
    """Hold the search space, timestamp, budget, seed and measurement archive fixed."""

    def run(spec):
        result = cycle.build_canonical_advanced_search_v1(
            spec, archived_experiment_artifacts=archived
        )
        return replay.archived_search_view_v1(result, original)

    def view(search):
        rows = search["candidates"]
        return dict(
            statuses={c["experiment_id"]: c["status"] for c in rows},
            selected=[c["experiment_id"] for c in rows if c["status"] == "PROPOSED"],
            digest=digest(search),
        )

    actual = run(request)
    require(digest(actual) == digest(original), "REPLAY")
    return dict(
        actual=view(actual),
        without_failure=view(run(replace(request, failure_records=()))),
        without_gap=view(run(replace(request, reality_gap_records=()))),
        archive_only=view(run(replace(request, failure_records=(), reality_gap_records=()))),
    )


def follow_up(history, key, trace):
    case = history["cases"][key]
    source = case["follow_up"]
    spread = source["spread"]
    session = case["session"]
    root = Path.home() / ".local/state/peak_trade"
    folder = {
        "regular": "scheduled-learning-v1",
        "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
    }[case["origin"]]
    path = root / folder / session / case["case"] / "research/offline-ddo-research" / key
    require(path.resolve() == path and path.is_relative_to(root), "PATH")
    bound = replay.read_v1(path / "request.json")
    result = lineage.meta.s23.read_result(session, key, case)
    original = result["follow_up"]["search"]
    step = trace["steps"][-1]
    require(
        digest(bound) == case["request"]
        and original["integrity"]["content_sha256"] == source["search"]
        and digest(original) == step["search"]
        and step["meta"] == source["meta"]
        and step["proposals"] == [],
        "SOURCE",
    )
    request = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = replay.decode_request_value_v1(bound["identity"], ())
    _, _, template = cycle._searches(
        request, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    stored = cycle.CanonicalFailureMemoryStoreV1(path / "failures").list_records()
    failed = {f["failure_record_id"]: memory.failures.canonical_record_payload(f) for f in stored}
    require(
        sorted(failed) == sorted(trace["failures"]) == sorted(spread["failure_ids"])
        and all(row == history["failures"][fid] for fid, row in failed.items()),
        "FAILURES",
    )
    gap = cycle.CanonicalRealityGapStoreV1(path / "gaps").get(spread["gap_id"])
    spec = replace(
        template,
        created_at=spread["times"]["search"],
        failure_records=tuple(stored),
        reality_gap_records=(gap,),
    )
    contrasts = compare(spec, step["archive"], original)
    prior = {eid: history["historical_trials"][eid] for eid in step["archive"]}
    choices = {}
    for c in source["choices"]:
        eid = c["experiment_id"]
        trial = history["historical_trials"][eid]
        review = memory.prior_review(
            prior,
            failed,
            known_at=spec.created_at,
            fingerprint=trial["hypothesis_fingerprint"],
            region=trial["region"],
            family=trial["strategy_family"],
            search_space=trial["search_space"],
        )
        require(
            review["exact_failure"] == c["duplicate"]
            and review["exact_trials"] == ([eid] if eid in prior else [])
            and contrasts["actual"]["statuses"][eid] == c["status"]
            and eid not in choices,
            "CHOICE",
        )
        choices[eid] = review
    require(
        choices.keys() == contrasts["actual"]["statuses"].keys()
        and contrasts["actual"]["selected"] == [step["actual"]],
        "COVERAGE",
    )
    return dict(
        session=session,
        measurement=case["measurements"][1]["experiment_id"],
        source=source["search"],
        failure_ids=sorted(failed),
        choices=choices,
        contrasts=contrasts,
    )


def review(history, cases):
    require(cases and cases.keys() == history["cases"].keys(), "CASES")
    reports = {key: follow_up(history, key, trace) for key, trace in cases.items()}
    ids = [fid for r in reports.values() for fid in r["failure_ids"]]
    require(len(ids) == len(set(ids)) and set(ids) == history["failures"].keys(), "INVENTORY")
    planned = {}
    for eid, plan in history["registrations"].items():
        record = plan["record"]
        require(
            plan["status"] == "PLANNED_ONLY" and eid not in history["historical_trials"], "PLAN"
        )
        planned[eid] = memory.prior_review(
            history["historical_trials"],
            history["failures"],
            known_at=record["created_at"],
            fingerprint=record["hypothesis_fingerprint"],
            region=plan["region"],
            family=record["strategy_family"],
            search_space=plan["search_space"],
        )
        require(planned[eid]["exact_failure"] == plan["prior"]["failure"], "PLAN_HISTORY")
    summaries = {}
    for name in ("actual", "without_failure", "without_gap", "archive_only"):
        counts = Counter()
        changes = 0
        for r in reports.values():
            column = r["contrasts"][name]
            counts[column["statuses"][r["measurement"]]] += 1
            changes += column["selected"] != r["contrasts"]["actual"]["selected"]
        summaries[name] = dict(previous_status=dict(counts), changed_selection=changes)
    return dict(
        cases=reports,
        planned_only=planned,
        summary=summaries,
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
        independent_improvement=None,
    )


def verify(root):
    trace = lineage.verify(root)
    history = lineage.meta.load(root, "12")
    return sealed(dict(review(history, trace["body"]["cases"]), lineage=trace["sha256"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
