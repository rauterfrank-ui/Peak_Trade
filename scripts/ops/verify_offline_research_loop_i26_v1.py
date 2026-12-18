"""I26. Read-only SL10 replay over pinned originals, including both subsequent searches."""

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import prepare_double_play_memory_report_v1 as memory
from scripts.ops import prepare_double_play_meta_loops_v1 as meta
from scripts.ops import prepare_double_play_offline_cycle_v1 as intake
from scripts.ops.verify_reality_gap_i23_v1 import archived_binding
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_research_prepared_execution_v1 as journal
from src.experiments import learning_research_chain_readback_v1 as chain
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments import scheduled_spread_gap_v1 as spread
from src.experiments.scheduled_research_evaluation_v1 import _returns
from src.experiments.canonical_meta_learning_v1 import MetaLearningPolicyV1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    build_meta_learning_from_research_results_v1,
)
from src.experiments.canonical_search_candidate_research_execution_v1 import validate_feedback_v1
from src.experiments.double_play_meta_loops_v1 import archived_search_view_v1
from src.experiments.double_play_comparison_lock_v1 import digest, sealed

plain = loop.canonical_record_payload_v1


def require(ok, reason):
    if not ok:
        raise ValueError("I26_" + reason)


def replay_trial(owners, archive, baseline, row, key, search, feedback):
    artifact, eid = row["artifact_id"], row["experiment_id"]
    executed, receipt = archive._read_packet(artifact)
    unit = executed.next_meta_input
    old = plain(unit.research_loop_record)
    path = journal.journal_root_v1(owners) / eid
    require(path.resolve() == path, "JOURNAL_PATH")
    start, prepared, ack = [
        journal.read_v1(path / (stage + ".json")) for stage in ("started", "prepared", "ack")
    ]
    request = journal.decode_request_value_v1(prepared["request"], list(vars(owners).values()))
    require(
        start["schema_version"] == "research_started.v1"
        and prepared["schema_version"] == "research_prepared_execution.v1"
        and prepared["started_digest"] == journal.digest_v1(start)
        and prepared["archive_root"] == str(archive.root)
        and digest(prepared["request"]) == digest(journal.encode_request_value_v1(request))
        and digest(prepared["receipt"]) == digest(receipt)
        and ack == dict(artifact_id=artifact, prepared_digest=journal.digest_v1(prepared))
        and start["provider_ref"] == executed.evidence["provider_ref"]
        and start["source_class"] == executed.evidence["declared_evidence_source_class"]
        and start["experiment_id"]
        == eid
        == receipt["experiment_id"]
        == old["selected_experiment_id"]
        and start["search"] == search == plain(unit.search_record)
        and start["feedback"] == feedback
        and receipt["parameters"] == row["parameters"]
        and old["overall_status"] == row["research_loop_status"]
        and old["experiment_record"]["experiment_identity"]["parent_lineage"]["parent_lineage_ref"]
        == "ddo-learning-evidence:sha256:" + key,
        "TRIAL",
    )
    journal.verify_owner_records_v1(executed, owners)
    comparison = chain.verify_champion_comparison_v1(baseline, unit)
    # No append and no engine. Older SL04/05/06 records predate the retained inputs.
    current = loop._prepare_trial(request)
    loop.validate_canonical_automated_offline_research_loop_v1(current)
    revisions = {
        "robustness_evidence": {
            "robustness_policy",
            "test_results",
            "evaluation_revision",
            "observations",
            "robustness_suite_identity",
            "integrity",
        },
        "comparison_result": {"comparison_inputs", "comparison_revision", "integrity"},
        "challenger_report": {
            "ranking",
            "evidence_refs",
            "preferred_challenger_experiment_id",
            "evaluation_inputs_digest",
            "comparison_inputs",
            "integrity",
            "evaluation_identity",
        },
    }

    def stable(left, right, changed):
        def retained(obj):
            return {k: v for k, v in obj.items() if k not in changed}

        require(digest(retained(left)) == digest(retained(right)), "REPLAY")

    stable(old, current, set(revisions) | {"integrity", "loop_identity", "step_results"})
    for field, changes in revisions.items():
        stable(old[field], current[field], changes)
    require(digest(plain(comparison)) == digest(current["challenger_report"]), "CHAMPION")
    for before, after in zip(old["step_results"], current["step_results"], strict=True):
        if before != after:
            require(
                before["step_id"] == loop.STEP_ROBUSTNESS
                and before["detail"] == "BLOCKED"
                and before["status"] == "COMPLETE"
                and after == dict(before, status="INCOMPLETE"),
                "STEP",
            )
    # Keep the original trial untouched. Supply just the independently reset
    # holdout already present in its native receipt to the current evaluator.
    observed = request.experiment_observations
    holdout = next(r for r in receipt["runs"] if r["split"] == "holdout")
    require(
        "rolling_holdout_returns" not in observed.robustness_observations
        and old["reality_gap_record"] is None,
        "LEGACY_INPUT",
    )
    supplemented = replace(
        observed,
        robustness_observations=dict(
            observed.robustness_observations, rolling_holdout_returns=_returns(holdout).tolist()
        ),
    )
    enriched = loop._prepare_trial(replace(request, experiment_observations=supplemented))
    loop.validate_canonical_automated_offline_research_loop_v1(enriched)

    def gates(trial):
        return {r["test_id"]: r for r in trial["robustness_evidence"]["test_results"]}

    historic, original, amended = map(gates, (old, current, enriched))
    require(
        historic.keys() == original.keys() == amended.keys()
        and all(original[k] == amended[k] for k in original if k != "ROLLING_OOS"),
        "GATES",
    )
    changes = {
        k: [historic[k]["status"], original[k]["status"], amended[k]["status"]]
        for k in original
        if len({historic[k]["status"], original[k]["status"], amended[k]["status"]}) > 1
    }
    return unit, dict(
        identity=current["loop_identity"],
        with_holdout=enriched["loop_identity"],
        status=enriched["overall_status"],
        changes=changes,
        train_reason=original["TRAIN_VALIDATION_HOLDOUT"]["reason"],
    )


def replay_search(spec, coverage, search, eid, inputs, feedback):
    if feedback is not None:
        validate_feedback_v1(feedback, search)
        binding = feedback["meta_input_binding"]
        record = binding["meta_learning_record"]
        rebuilt = build_meta_learning_from_research_results_v1(
            inputs,
            created_at=record["created_at"],
            policy=MetaLearningPolicyV1(**record["evaluation_policy"]),
        )
        require(
            digest(archived_binding(rebuilt)) == digest(binding)
            and not record["research_proposals"],
            "META",
        )
    actual = cycle.build_canonical_advanced_search_v1(
        spec, archived_experiment_artifacts=coverage or None
    )

    def selected(result):
        return [r["experiment_id"] for r in result["candidates"] if r["status"] == "PROPOSED"]

    require(
        digest(archived_search_view_v1(actual, search)) == digest(search)
        and selected(actual) == [eid],
        "SEARCH",
    )
    if coverage:
        alternative = selected(cycle.build_canonical_advanced_search_v1(spec))
        require(len(alternative) == 1 and alternative[0] in coverage, "ARCHIVE_COUNTERFACTUAL")
        return alternative != [eid]
    return False


def replay(key, case):
    state = Path.home() / ".local/state/peak_trade"
    session = case["session"]
    folder = {
        "regular": "scheduled-learning-v1",
        "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
    }[case["origin"]]
    work = state / folder / session / case["case"] / "research"
    run = work / "offline-ddo-research" / key
    require(run.resolve() == run and run.is_relative_to(state), "PATH")
    trace = journal.read_v1(work / "chain.json")
    done = journal.read_v1(work / "completed" / (key + ".json"))
    bound = journal.read_v1(run / "request.json")
    result = journal.read_v1(run / "result.json")
    follow = result["follow_up"]
    decision = follow["decision"]
    ids = [row["artifact_id"] for row in case["measurements"]]
    require(
        digest(trace) == case["chain"]
        and trace["decision_event_ref"] == case["entry"]
        and trace["learning_digest"]
        == key
        == done["learning_digest"]
        == result["learning_evidence_digest"]
        == bound["request"]["learning_evidence_digest"]
        and digest(bound)
        == case["request"]
        == result["request_digest"]
        == decision["request_digest"]
        and digest(result) == case["result"] == done["result_digest"]
        and trace["measurements"] == case["measurements"]
        and len(set(ids)) == 3
        and ids
        == done["artifacts"]
        == [result["first_artifact_id"], result["next_artifact_id"], follow["artifact_id"]]
        and result["authority"]
        == trace["authority"]
        == done["authority"]
        == decision["authority"]
        == "NONE"
        and decision["action"] == "SEARCH_ONCE"
        and decision["prior_artifact_ids"] == ids[:2]
        and trace["evaluation"] == result["evaluation"] == decision["evaluation"]
        and decision
        == journal.read_v1(
            run / "follow-up-decisions" / (result["evaluation"]["receipt_id"] + ".json")
        ),
        "SOURCE",
    )
    verdict = memory._archived_verdict(run, bound, trace, ids)
    require(verdict == {k: v for k, v in case["verdict"].items() if k != "opt"}, "ARCHIVED_GVEF")
    archive = cycle.NativeResearchExecutionArchiveV1(run / "native-archive")
    owners = SimpleNamespace(
        experiment_memory_store=loop.CanonicalExperimentMemoryStoreV1(run / "experiments"),
        failure_memory_store=loop.CanonicalFailureMemoryStoreV1(run / "failures"),
        reality_gap_store=loop.CanonicalRealityGapStoreV1(run / "gaps"),
    )
    baseline = cycle.read_research_baseline_v1(run, bound, result)
    request = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = cycle.decode_request_value_v1(bound["identity"], ())
    _, first, second = cycle._searches(
        request, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    inputs, receipt = spread.return_v1(
        EvaluationReceiptArchiveV1(run), archive, bound["scheduled_spread"], decision, verify=True
    )
    require(receipt == follow["spread_return"], "SPREAD")
    third = replace(
        second,
        created_at=receipt["times"]["search"],
        failure_records=inputs[1].late_failures,
        reality_gap_records=inputs[1].late_gaps,
    )
    coverage, trials, units = {}, [], []
    for spec, search, feedback, row in zip(
        (first, second, third),
        (result["first_search"], result["next_search"], follow["search"]),
        (None, result["meta_feedback"], follow["meta_feedback"]),
        case["measurements"],
        strict=True,
    ):
        unit, replayed = replay_trial(owners, archive, baseline, row, key, search, feedback)
        eid = row["experiment_id"]
        changed = replay_search(
            spec, coverage, search, eid, inputs if len(units) == 2 else units, feedback
        )
        coverage[eid] = row["artifact_id"]
        units.append(unit)
        trials.append(
            dict(
                artifact=row["artifact_id"],
                offline_status=row["research_loop_status"],
                replay=replayed,
                archive_changes_selection=changed,
                parameters=row["parameters"],
            )
        )
    return trials


def audit(root):
    history = meta.load(root, "12")
    intake_report = meta.load(root, "22")
    require(
        intake.preflight(meta.load(root, "21"), meta.PINS["21"])["sha256"] == meta.PINS["22"]
        and intake_report["originals"] == 57
        and intake_report["jobs_started"] == 0,
        "PREFLIGHT",
    )
    cases = {key: replay(key, case) for key, case in history["cases"].items()}
    rows = [trial for trials in cases.values() for trial in trials]
    require(len(cases) == 57 and len({r["artifact"] for r in rows}) == 171, "COUNT")
    return sealed(
        dict(
            authority="NONE",
            source=meta.PINS["12"],
            preflight=meta.PINS["22"],
            jobs_started=0,
            archived_gvef_only=True,
            cases_sha256=digest(cases),
            chains=len(cases),
            trials=len(rows),
            origins=dict(Counter(c["origin"] for c in history["cases"].values())),
            revisions=sorted({c["verdict"]["revision"] for c in history["cases"].values()}),
            steps=len(rows) * len(loop.CANONICAL_LOOP_STEPS),
            feedbacks=len(cases) * 2,
            proposals=0,
            statuses=dict(Counter(r["offline_status"] for r in rows)),
            with_holdout=dict(Counter(r["replay"]["status"] for r in rows)),
            gate_changes=dict(
                Counter(json.dumps(r["replay"]["changes"], sort_keys=True) for r in rows)
            ),
            training=dict(Counter(r["replay"]["train_reason"] for r in rows)),
            changed_by_archive=sum(r["archive_changes_selection"] for r in rows),
            sequences=dict(
                Counter(
                    str(
                        [
                            (r["parameters"]["fast_window"], r["parameters"]["slow_window"])
                            for r in trials
                        ]
                    )
                    for trials in cases.values()
                )
            ),
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive.resolve()), sort_keys=True))
