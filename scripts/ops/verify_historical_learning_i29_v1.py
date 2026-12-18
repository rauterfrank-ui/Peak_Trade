"""I29. Read the two additional Shadow sessions in isolation. No engine or store writes."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import verify_advanced_search_i28_v1 as paired
from scripts.ops import verify_offline_research_loop_i26_v1 as prior
from src.experiments import canonical_native_research_session_v1 as native
from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments import canonical_search_candidate_research_execution_v1 as execution
from src.experiments import scheduled_learning_continuation_v1 as continuation
from src.experiments.canonical_research_result_to_meta_input_v1 import ResearchResultMetaInputV1
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, pin

# Case, learning evidence, then a separate pin over chain/request/result/completion
# and all prepared inputs in chronological order. Never derive trust from a file being read.
SHADOW = {
    "scheduled-50100783401-s1": (
        "86b74099d56656ec37ec4f4458b1ec7a0b4590dd244daf7e23d3e2bc6e33663a",
        "72db7cd41aae501abbe9b6724ca98545824e0d2188e195f7caae0f5e9aaa9019",
        "ccef79a9894363c81cd71281996e2058ed34ec286ccbdb628a19f596fe88de5e",
    ),
    "scheduled-50100783401-s4": (
        "23cde37ec8c85026d6e1bcbd00caaadb0b22e3180daf459ecd2415fd6be85673",
        "cad3cd4f6b641fbf44d15b38b0e5aede90b7e2c5054792d91db3c224268814bc",
        "b7537d2007f2b73f30be3b5d9376a90c84c0a4afd89a40b42fa9741a784789cd",
    ),
}
read = prior.journal.read_v1


def require(ok, reason):
    if not ok:
        raise ValueError("I29_" + reason)


def sources(session):
    case, key, anchor = SHADOW[session]
    work = (
        Path.home() / ".local/state/peak_trade/scheduled-learning-v1" / session / case / "research"
    )
    run = work / "offline-ddo-research" / key
    require(run.resolve(strict=True) == run, "PATH")
    trace = read(work / "chain.json")
    bound = read(run / "request.json")
    result = read(run / "result.json")
    done = read(work / "completed" / (key + ".json"))
    rows = trace["measurements"]
    require(len(rows) == 3 and all(pin(row["experiment_id"]) for row in rows), "IDS")
    inputs = []
    for row in rows:
        path = run / "experiments/.research_steps_v1" / row["experiment_id"]
        require(path.resolve(strict=True) == path, "JOURNAL")
        inputs.append((path, read(path / "prepared.json")))
    pins = [digest(p) for _, p in inputs]
    require(
        digest([digest(trace), digest(bound), digest(result), digest(done), pins]) == anchor, "PIN"
    )
    follow = result["follow_up"]
    decision = follow["decision"]
    ids = [row["artifact_id"] for row in rows]
    require(
        trace["source"]["session"] == session
        and trace["source"]["surface"] == "SHADOW"
        and key
        == trace["learning_digest"]
        == result["learning_evidence_digest"]
        == done["learning_digest"]
        and digest(result) == done["result_digest"]
        and digest(bound) == result["request_digest"] == decision["request_digest"]
        and len(set(ids)) == 3
        and ids
        == done["artifacts"]
        == [result["first_artifact_id"], result["next_artifact_id"], follow["artifact_id"]]
        and decision["prior_artifact_ids"] == ids[:2]
        and decision["action"] == "SEARCH_ONCE"
        and decision
        == read(run / "follow-up-decisions" / (result["evaluation"]["receipt_id"] + ".json"))
        and decision["evaluation"] == trace["evaluation"] == result["evaluation"]
        and trace["productive_apply_authorized"] is False
        and trace["authority"]
        == result["authority"]
        == done["authority"]
        == decision["authority"]
        == "NONE",
        "SOURCE",
    )
    verdict = prior.memory._archived_verdict(run, bound, trace, ids)
    original = trace["optimization_review"]["gvef"]
    require(
        verdict["revision"] == "e876eb0ac77b9371223e46152a2f76734e7daa9f"
        and original["plan_id"] == verdict["plan"]
        and original["action"] == decision["action"]
        and original["system_receipt"] == trace["evaluation"]["receipt_id"]
        and original["domain_receipt"] == trace["evaluation"]["domain_receipt_id"],
        "GVEF",
    )
    return run, trace, bound, result, inputs


def packet(run, owners, row, journal, search, feedback):
    path, prepared = journal
    start, ack = read(path / "started.json"), read(path / "ack.json")
    artifact = row["artifact_id"]
    file = run / "native-archive" / (artifact + ".json")
    require(pin(artifact) and file.resolve(strict=True) == file, "PATH")
    raw = file.read_bytes()
    require(sha256(raw).hexdigest() == artifact, "ARTIFACT")
    outer = json.loads(raw)
    evidence = json.loads(outer["execution_utf8"])
    ref, receipt = outer["gvef_reference"], outer["measurement_receipt"]
    old = evidence["research_loop_record"]
    unit = ResearchResultMetaInputV1(
        search, old, evidence["time_horizon"], evidence["market_universe"]
    )
    executed = execution.ExecutedSearchResearchV1(evidence, unit)
    expected = execution._execution_body(
        search,
        old,
        start["provider_ref"],
        start["source_class"],
        unit.time_horizon,
        unit.market_universe,
    )
    request = prior.journal.decode_request_value_v1(
        prepared["request"], list(vars(owners).values())
    )
    require(
        digest(evidence) == digest(expected)
        and ref["payload_sha256"] == sha256(outer["execution_utf8"].encode()).hexdigest()
        and ref["execution_content_digest"] == evidence["content_digest"]
        and start["schema_version"] == "research_started.v1"
        and prepared["schema_version"] == "research_prepared_execution.v1"
        and prepared["archive_root"] == str(file.parent)
        and digest(prepared["request"]) == digest(prior.journal.encode_request_value_v1(request))
        and digest(prepared["receipt"]) == digest(receipt)
        and prepared["started_digest"] == digest(start)
        and ack == dict(artifact_id=artifact, prepared_digest=digest(prepared))
        and start["experiment_id"] == row["experiment_id"] == old["selected_experiment_id"]
        and row["research_loop_status"] == old["overall_status"]
        and digest(start["search"]) == digest(search)
        and digest(start["feedback"]) == digest(feedback),
        "TRIAL",
    )
    prior.journal.verify_owner_records_v1(executed, owners)
    native._validate_measurement(receipt, executed)
    runs, metrics = paired._splits(receipt)
    observations = request.experiment_observations.robustness_observations
    require(
        digest(prior.plain(observations["split_metrics"])) == digest(metrics)
        and list(observations["returns"]) == prior._returns(runs["full"]).tolist(),
        "NATIVE_INPUT",
    )
    return request, (executed, receipt)


def historical_split(metrics, policy):
    """The six archived split panels satisfy the original minimum sample sizes."""
    require(
        all(
            metrics[name]["sample_size"] >= policy["min_split_size"]
            for name in ("train", "validation", "holdout")
        ),
        "SPLIT",
    )
    train = metrics["train"]["sharpe"]
    failed = (
        train > 0 and metrics["holdout"]["sharpe"] < train * policy["oos_sharpe_collapse_ratio"]
    )
    return (
        suite._test_result(
            "TRAIN_VALIDATION_HOLDOUT",
            "FAIL",
            "holdout sharpe collapsed versus train",
            failure_class="REJECTED_OVERFIT",
            details=metrics,
        )
        if failed
        else suite._test_result(
            "TRAIN_VALIDATION_HOLDOUT",
            "PASS",
            "train/validation/holdout remain within OOS collapse policy",
            implementation="ADAPT:src.backtest.parameter_sensitivity_v1",
            details=metrics,
        )
    )


def historical_gates(old, current):
    """Repeat the e876eb0ac holdout-only rule, retaining the entire gate catalog."""
    suite.validate_canonical_robustness_evidence_v1(old)
    policy = current["robustness_policy"]
    require(
        "evaluation_revision" not in old
        and all(
            digest(old[key]) == digest(current[key])
            for key in old
            if key
            not in {
                "test_results",
                "failed_gates",
                "aggregate_status",
                "integrity",
                "robustness_suite_identity",
            }
        ),
        "OBSERVATIONS",
    )
    gates = suite._evaluate_catalog(
        policy=policy,
        observations=current["observations"],
        seed=current["seed"],
        promotion_intent=current["promotion_intent"],
        historical=True,
    )
    require(gates[0]["test_id"] == "TRAIN_VALIDATION_HOLDOUT" and "details" in gates[0], "SPLIT")
    gates[0] = historical_split(gates[0]["details"], policy)
    require(digest(gates) == digest(old["test_results"]), "OLD_GATES")
    return [
        dict(
            test=before["test_id"],
            before=before["status"],
            after=after["status"],
            old_reason=before["reason"],
            new_reason=after["reason"],
        )
        for before, after in zip(gates, current["test_results"], strict=True)
        if before["status"] != after["status"] or before["reason"] != after["reason"]
    ]


def parents(request, proven):
    """Only earlier, byte-equivalent archived failures can obtain a current parent."""
    rows = request.existing_failure_records
    require(
        len(rows) == len(proven) and {r["failure_record_id"] for r in rows} == set(proven),
        "HISTORY",
    )
    replacements = []
    for row in rows:
        old, fresh = proven[row["failure_record_id"]]
        require(digest(prior.plain(row)) == digest(old), "PARENT")
        replacements.append(fresh)
    return replace(request, existing_failure_records=tuple(replacements))


def trial(old, request, proven, champion):
    current = prior.plain(prior.loop._prepare_trial(parents(request, proven)))
    prior.loop.validate_canonical_automated_offline_research_loop_v1(current)

    def comparable(record):
        return {
            k: v
            for k, v in record["comparison_result"].items()
            if k not in {"comparison_inputs", "comparison_revision", "integrity"}
        }

    require(
        digest(current["experiment_record"]) == digest(old["experiment_record"])
        and digest(current["challenger_report"]) == digest(prior.plain(champion))
        and old["reality_gap_record"] is current["reality_gap_record"] is None
        and digest(comparable(old)) == digest(comparable(current)),
        "EXPERIMENT",
    )
    prior.loop.validate_canonical_comparison_result_v1(old["comparison_result"])
    changes = historical_gates(old["robustness_evidence"], current["robustness_evidence"])
    # Slot 1 failed the same gate in both generations. Regenerate both parent
    # forms independently. A newly failed gate in slot 4 has no historical child.
    before, after = old["failure_records"], current["failure_records"]
    if before:
        legacy = suite.build_failure_records_for_failed_gates_v1(current["robustness_evidence"])
        require(
            len(before) == len(legacy) == len(after) == 1
            and digest(prior.plain(legacy[0])) == digest(before[0])
            and old["robustness_evidence"]["failed_gates"]
            == current["robustness_evidence"]["failed_gates"]
            and before[0]["failure_record_id"] not in proven,
            "FAILURE",
        )
        prior.loop.validate_failure_parent_v1(current["experiment_record"], after[0])
        proven[before[0]["failure_record_id"]] = (before[0], after[0])
    else:
        require(not old["robustness_evidence"]["failed_gates"], "MISSING_FAILURE")
    return dict(
        original=old["loop_identity"],
        current=current["loop_identity"],
        then=old["overall_status"],
        now=current["overall_status"],
        gates=changes,
        historical_failures=[r["failure_record_id"] for r in before],
        current_failures=[r["failure_record_id"] for r in after],
    )


def replay(session):
    run, trace, bound, result, inputs = sources(session)
    follow = result["follow_up"]
    owners = SimpleNamespace(
        experiment_memory_store=prior.loop.CanonicalExperimentMemoryStoreV1(run / "experiments"),
        failure_memory_store=prior.loop.CanonicalFailureMemoryStoreV1(run / "failures"),
        reality_gap_store=prior.loop.CanonicalRealityGapStoreV1(run / "gaps"),
    )
    baseline = prior.cycle.read_research_baseline_v1(run, bound, result)
    packets, trials, panels, proven, measured = [], [], [], {}, {}
    for row, journal, search, feedback in zip(
        trace["measurements"],
        inputs,
        (result["first_search"], result["next_search"], follow["search"]),
        (None, result["meta_feedback"], follow["meta_feedback"]),
        strict=True,
    ):
        request, pair = packet(run, owners, row, journal, search, feedback)
        unit = pair[0].next_meta_input
        if feedback:
            prior.validate_feedback_v1(feedback, search)
            meta = feedback["meta_input_binding"]["meta_learning_record"]
            lineage = meta["input_lineage"]
            require(
                not meta["research_proposals"]
                and sorted(lineage["experiment_ids"]) == sorted(measured)
                and sorted(lineage["failure_record_ids"]) == sorted(proven)
                and lineage["reality_gap_record_ids"]
                == ([follow["spread_return"]["gap_id"]] if len(packets) == 2 else []),
                "META",
            )
        champion = prior.chain.verify_champion_comparison_v1(baseline, unit)
        report = trial(unit.research_loop_record, request, proven, champion)
        (candidate,) = (r for r in search["candidates"] if r["status"] == "PROPOSED")
        panel = paired.observation(row, None, candidate, pair, bound["request"]["instrument_id"])
        measured[row["experiment_id"]] = row["artifact_id"]
        packets.append(pair)
        panels.append(panel)
        trials.append(
            dict(
                report,
                experiment=row["experiment_id"],
                artifact=row["artifact_id"],
                parameters=row["parameters"],
                search=search["search_identity"],
                holdout=panel["panel"],
                signals=panel["signals"],
                equity=panel["equity"],
            )
        )
    # The spread reader needs only the two already authenticated historical packets.
    archive = dict(zip(list(measured.values())[:2], packets[:2], strict=True))
    view = SimpleNamespace(_read_packet=archive.__getitem__, get=lambda key: archive[key][0])
    _, spread = prior.spread.return_v1(
        prior.EvaluationReceiptArchiveV1(run),
        view,
        bound["scheduled_spread"],
        follow["decision"],
        verify=True,
    )
    require(
        digest(spread) == digest(follow["spread_return"]) == digest(trace["spread_return"]),
        "SPREAD",
    )
    original = trace["optimization_review"]
    rebuilt = continuation.archived_optimization_review_v1(
        run, bound, result, packets, original["gvef"]
    )
    require(digest(original) == digest(rebuilt), "OPT")
    return dict(
        session=session,
        source=SHADOW[session][2],
        evaluation=trace["evaluation"],
        trials=trials,
        optimization=digest(rebuilt),
        spread=digest(spread),
        paired=paired.compare(panels[1], panels[2]),
    )


def verify():
    return sealed(
        dict(
            schema="historical_learning_i29.v1",
            scope="ADDITIONAL_SHADOW_ONLY",
            sessions=[replay(session) for session in SHADOW],
            authority="NONE",
            productive_apply_authorized=False,
            training_allowed=False,
            independent_improvement=None,
        )
    )


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, allow_nan=False))
