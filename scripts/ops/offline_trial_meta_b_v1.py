"""One precommitted SL11 → OPT comparison after an isolated candidate Shadow reply.

The caller supplies the original qualification/order, then independently retains the
plan and reply digests. Call freeze after dispatch and before supply. After all
minutes arrive pass the VERIFIED answer to compare, including on cold replay.
The same native measurements, reference, costs and budget apply to every arm.
Only the search is compared. No experiment is launched.
"""

import fcntl
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from scripts.ops import offline_trial_cycle_v1 as trial
from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest, read_v1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    run_research_result_meta_search_feedback_v1,
)
from src.experiments.double_play_offline_cycle_v1 import plain
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc
from src.experiments.scheduled_learning_feedback_v1 import research_choice
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    offline_test_intake_v1,
)


def _implementation():
    return sha256(Path(__file__).read_bytes()).hexdigest()


def freeze(root, original, request, *, trusted_order, meta_at):
    """Register one extension of the measured grid before the first archived minute."""
    work = trial._root(root)
    order = read_v1(_safe(work, "order.json"))
    plan = trial.dispatch(root, order, trusted=trusted_order)
    job = read_v1(_safe(work, "job.json"))
    package = read_v1(_safe(work, "qualification.json"))
    chain = package["chain"]
    expected = replace(
        original, search_space=request.search_space, budget=1, created_at=request.created_at
    )
    _require(
        digest(package) == order["qualification"]
        and digest(job) == chain["job"]
        and digest(plain(build_canonical_advanced_search_v1(original))) == digest(job["search"])
        and not (original.meta_learning_signals or original.meta_learning_identity)
        and digest(plain(request)) == digest(plain(expected))
        and request.search_space.search_space_id == original.search_space.search_space_id
        and _utc(plan["first_close"]) + (plan["count"] - 1) * trial.shadow.MINUTE
        < _utc(meta_at)
        < _utc(request.created_at),
        "META_B_PLAN",
    )
    family = chain["measurements"]
    archived = {m["experiment_id"]: m["artifact"] for m in family}
    control = plain(
        build_canonical_advanced_search_v1(request, archived_experiment_artifacts=archived)
    )
    measured = {
        r["experiment_id"] for r in control["candidates"] if r["status"] == "ALREADY_MEASURED"
    }
    failures = {
        t["experiment_id"]: t["failures"]
        for t in chain["research_panel"]["trials"]
        if t["failures"]
    }
    _require(
        failures
        and measured == set(archived)
        and len(archived) == len(family)
        and any(c["status"] == "PROPOSED" for c in control["candidates"]),
        "META_B_FAMILY",
    )
    frozen = dict(
        schema="offline_trial_meta_b.v1",
        lane="B",
        source=trial.SOURCE,
        implementation=_implementation(),
        order=trusted_order,
        shadow=plan,
        job=chain["job"],
        reference=family[chain["reference"]],
        archived=archived,
        hypothesis=dict(
            question=meta.QUESTION_HYPOTHESIS_KIND_POOR_RESULTS,
            kind=request.hypothesis_kind,
            failures=failures,
        ),
        request=plain(request),
        control=digest(control),
        meta_at=meta_at,
        policy=plain(meta.canonical_meta_learning_policy_v1()),
        **trial.returns.LIMITS,
    )
    base = _safe(work, "candidate-shadow")
    path = _safe(work, "meta-b/plan.json")
    with _safe(base, "delivery.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not path.exists():
            _require(
                not any(
                    _safe(base, name).exists()
                    for name in ("observations", "expired.json", "measurement.json", "ready.json")
                ),
                "META_B_ALREADY_STARTED",
            )
        trial.store.save(path, frozen)
    return digest(frozen)


def _history(work, frozen, ready):
    archive = trial.NativeResearchExecutionArchiveV1(_safe(work, "native"))
    units = []
    for eid, artifact in frozen["archived"].items():
        unit = archive.get(artifact).next_meta_input
        _require(
            unit.research_loop_record["selected_experiment_id"] == eid
            and sorted(f["failure_record_id"] for f in unit.research_loop_record["failure_records"])
            == sorted(frozen["hypothesis"]["failures"].get(eid, []))
            and not unit.late_gaps
            and not unit.late_failures,
            "META_B_HISTORY",
        )
        units.append(unit)
    base = _safe(work, "candidate-shadow")
    gap = CanonicalRealityGapStoreV1(_safe(base, "gaps")).get(ready["gap"])
    failures = ()
    if ready["failure"]:
        failures = (CanonicalFailureMemoryStoreV1(_safe(base, "failures")).get(ready["failure"]),)
    # SL11 re-derives the failure from its original experiment and the late gap.
    i = list(frozen["archived"]).index(ready["experiment"])
    updated = list(units)
    updated[i] = replace(units[i], late_gaps=(gap,), late_failures=failures)
    return units, updated


def _guided(units, request, frozen):
    feedback = dict(
        run_research_result_meta_search_feedback_v1(
            units,
            created_at=frozen["meta_at"],
            policy=meta.canonical_meta_learning_policy_v1(),
            next_search_request=request,
            archived_experiment_artifacts=frozen["archived"],
        )
    )
    route = research_choice(feedback["meta_input_binding"], request)
    record = feedback["meta_input_binding"]["meta_learning_record"]
    (question,) = (
        q for q in record["questions"] if q["question_id"] == frozen["hypothesis"]["question"]
    )
    return dict(
        feedback=feedback,
        route=route["cycle"]["routing_result"],
        hypothesis_evidence=question["evidence_status"],
        findings=[
            row
            for row in question["findings"]
            if row["hypothesis_kind"] == frozen["hypothesis"]["kind"]
        ],
    )


def _choice(search):
    (winner,) = (c for c in search["candidates"] if c["status"] == "PROPOSED")
    return winner["experiment_id"]


def _priorities(search):
    return {
        c["experiment_id"]: c["search_priority_score"]
        for c in search["candidates"]
        if c["status"] in ("PROPOSED", "BUDGET_EXCLUDED")
    }


def compare(root, request, answer, *, trusted_plan, trusted_answer, trusted_rows):
    """Reopen the delivered reply and compare no hint, pre-reply Meta and updated Meta."""
    work = trial._root(root)
    frozen = read_v1(_safe(work, "meta-b/plan.json"))
    _require(
        digest(frozen) == trusted_plan
        and frozen["implementation"] == _implementation()
        and digest(plain(request)) == digest(frozen["request"])
        and plain(meta.canonical_meta_learning_policy_v1()) == frozen["policy"]
        and digest(answer) == trusted_answer
        and answer["status"] == "VERIFIED"
        and answer["task"]["issued_ns"] < _utc(frozen["meta_at"]).value,
        "META_B_INPUT",
    )
    ready = answer["ready"]
    shadow = frozen["shadow"]
    observation = trial.candidate_return.observation(
        work, dict(status="VERIFIED", result=ready, plan=digest(shadow))
    )
    state = trial.returns.reopen(work, answer["pointer"])
    _require(
        list(state["questions"].values()) == [answer["task"]]
        and ready["experiment"] == shadow["question"]["experiment_id"]
        and len(trusted_rows) == shadow["count"],
        "META_B_PARENT",
    )
    replay = trial.supply(
        root, [], trusted_order=frozen["order"], trusted_rows=trusted_rows, as_of=ready["known"]
    )
    _require(digest(replay) == trusted_answer, "META_B_REPLAY")
    before, after = _history(work, frozen, ready)
    control = plain(
        build_canonical_advanced_search_v1(
            request, archived_experiment_artifacts=frozen["archived"]
        )
    )
    _require(digest(control) == frozen["control"], "META_B_CONTROL")
    with offline_test_intake_v1("SHADOW"):
        prior = _guided(before, request, frozen)
        current = _guided(after, request, frozen)
    record = current["feedback"]["meta_input_binding"]["meta_learning_record"]
    lineage = record["input_lineage"]
    prior_lineage = prior["feedback"]["meta_input_binding"]["meta_learning_record"]["input_lineage"]
    expected_failures = sorted(
        prior_lineage["failure_record_ids"] + ([ready["failure"]] if ready["failure"] else [])
    )
    _require(
        lineage["reality_gap_record_ids"]
        == sorted(prior_lineage["reality_gap_record_ids"] + [ready["gap"]])
        and lineage["failure_record_ids"] == expected_failures,
        "META_B_NOT_CONSUMED",
    )
    guided = current["feedback"]["next_search_record"]
    old = prior["feedback"]["next_search_record"]
    selected = _choice(guided)
    priorities = _priorities(guided)
    _require(
        priorities.keys() == _priorities(control).keys() == _priorities(old).keys(),
        "META_B_ELIGIBILITY",
    )
    result = dict(
        plan=trusted_plan,
        lane="B",
        source=trial.SOURCE,
        priorities_changed_by_reply=priorities != _priorities(old),
        tied_at_top=sorted(k for k, v in priorities.items() if v == priorities[selected]),
        answer=trusted_answer,
        task=answer["task"],
        ready=ready,
        measurement=observation["measurement"],
        control=control,
        without_reply=prior,
        with_reply=current,
        selected=selected,
        changed_by_meta=selected != _choice(control),
        changed_by_reply=selected != _choice(old),
        additional_benefit=None,
        **trial.returns.LIMITS,
    )
    trial.store.save(_safe(work, "meta-b/result.json"), result)
    return result
