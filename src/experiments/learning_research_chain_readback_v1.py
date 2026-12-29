"""Read existing DDO/OPT/Meta/GVEF handoffs without creating scientific truth.

All record, numerical, corpus and domain validation stays with its original
owner. This reader binds their retained identities across a completed campaign
job. It neither re-executes historical research nor authenticates venue sources.
"""

from datetime import datetime, timedelta
from pathlib import Path

from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
    learning_event_time_key_v0 as time_key,
)

from src.evaluation.golden_vectors.integration.bounded_required_domain_fanout_v1 import (
    validate_domain_receipt_v1,
)
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import (
    DomainRequirementV1,
    binding_digest_v1,
)
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
    assess_economic_quality_v1,
)
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_advanced_search_v1 import canonical_record_payload_v1
from src.experiments.canonical_meta_learning_v1 import MetaLearningPolicyV1
from src.experiments.canonical_optimization_universe_learning_input_v1 import (
    CanonicalOptimizationUniverseLearningInputRequestV1,
    validate_canonical_optimization_universe_learning_input_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    build_meta_learning_from_research_results_v1,
)
from src.learning.deterministic_decision_outcome_v0.learning_evidence_record_v1 import (
    validate_learning_evidence_record_v1,
)
from src.learning.deterministic_decision_outcome_v0.meta_learning_evidence_v1 import (
    UNIVERSE_CLASS_SELF_LEARNING,
)


def _require(condition, edge):
    if not condition:
        raise ValueError("LEARNING_RESEARCH_CHAIN_MISMATCH:" + edge)


def verify_champion_comparison_v1(baseline, unit):
    """Replay both roles from measured sources, including legacy one-pair decisions."""
    from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
        learning_event_time_key_v0 as time_key,
    )
    from src.experiments import canonical_champion_challenger_v1 as sl06
    from src.experiments.canonical_comparison_ssot_v1 import ComparisonCandidateV1

    loop = unit.research_loop_record
    robust = loop["robustness_evidence"]
    original = loop["challenger_report"]
    champion = baseline.candidate
    experiment = loop["experiment_record"]
    identity = experiment["experiment_identity"]
    eid = loop["selected_experiment_id"]
    _require(
        champion.experiment_id == loop["champion_experiment_id"]
        and champion.time_horizon == unit.time_horizon
        and tuple(champion.market_universe) == tuple(unit.market_universe)
        and all(
            baseline.robustness_evidence[k] == robust[k]
            for k in ("regime", "robustness_policy_digest")
        )
        and time_key(baseline.robustness_evidence["created_at"]) < time_key(loop["created_at"]),
        "CHAMPION_SCOPE",
    )
    challenger = ComparisonCandidateV1(
        experiment_identity=identity,
        experiment_id=eid,
        robustness_suite_version=robust["robustness_suite_version"],
        metric_definitions=robust["metric_definition_version"],
        time_horizon=dict(unit.time_horizon),
        market_universe=list(unit.market_universe),
        evidence_refs=(
            {"kind": "EXPERIMENT_RECORD", "ref": eid, "digest": identity["identity_digest"]},
        ),
    )
    metric = "engine_pre_funding_sharpe"
    replay = sl06.evaluate_canonical_champion_challenger_v1(
        sl06.CanonicalChampionChallengerRequestV1(
            champion=champion,
            challengers=(challenger,),
            created_at=loop["created_at"],
            scores={
                champion.experiment_id: baseline.measurements.observations.metrics[metric],
                eid: experiment["metrics"][metric],
            },
        )
    )
    actual, expected = map(canonical_record_payload_v1, (original, replay))
    if "comparison_inputs" not in original:
        # Legacy summaries predate input-bound identities and per-role references.
        # Compare all judgments and permissions, retaining their original envelope.
        for record in (actual, expected):
            for field in (
                "integrity",
                "evidence_refs",
                "evaluation_identity",
                "comparison_inputs",
                "evaluation_inputs_digest",
                "preferred_challenger_experiment_id",
            ):
                record.pop(field, None)
            if record["ranking"] is not None:
                record["ranking"].pop("ranking_identity")
    _require(digest_v1(actual) == digest_v1(expected), "MEASURED_CHAMPION_COMPARISON")
    return replay


def archive_job_v1(workspace, completed):
    learning_digest = completed["learning_digest"]
    job = read_v1(workspace.safe_path_v1(Path("jobs") / (learning_digest + ".json")))
    recovery = workspace.safe_path_v1(Path("utc-recovery") / (learning_digest + ".json"))
    corrected = workspace.safe_path_v1(Path("input-recovery") / (learning_digest + ".json"))
    if "input_recovery_digest" in completed or corrected.exists():
        repaired = read_v1(corrected)
        hashes = ("dataset_sha256", "config_sha256")
        expected = dict(
            job,
            original_job_digest=digest_v1(job),
            code_sha=repaired["code_sha"],
            input_digest=completed["input_digest"],
            profile={**job["profile"], **{k: repaired["profile"][k] for k in hashes}},
        )
        _require(
            "forward_test" not in job
            and not recovery.exists()
            and "utc_recovery_digest" not in completed
            and repaired == expected
            and repaired["profile"] != job["profile"]
            and repaired["input_digest"] != job["input_digest"]
            and digest_v1(repaired)
            == completed.get("input_recovery_digest")
            == completed.get("archive_job_digest"),
            "INPUT_RECOVERY_BINDING",
        )
        job = repaired
    if "utc_recovery_digest" in completed or recovery.exists():
        recovered = read_v1(recovery)
        _require(
            "forward_test" not in job
            and job["profile"]["times"]["baseline_search"].endswith("Z")
            == ("clock_original" in recovered)
            and digest_v1(job) == recovered["original_job_digest"]
            and digest_v1(recovered) == completed.get("utc_recovery_digest")
            and all(job[key] == recovered[key] for key in ("source", "input", "input_digest")),
            "UTC_RECOVERY_BINDING",
        )
        if "clock_original" in recovered:
            original = workspace.safe_path_v1(Path("clock-originals") / learning_digest)
            _require(clock_original_v1(original) == recovered["clock_original"], "CLOCK_ORIGINAL")
        job = recovered
    if "archive_job_digest" in completed:
        _require(digest_v1(job) == completed["archive_job_digest"], "ARCHIVE_JOB")
    return job


def archive_available_v1(job, completed):
    # This archive publishes the whole experiment, never a partial set of phases.
    available = max(
        completed["completed_at_utc"],
        job["profile"]["follow_up_times"]["measurement"],
        key=time_key,
    )
    _require(completed.get("available_at_utc", available) == available, "ARCHIVE_AVAILABILITY")
    return available


def _check_profile(job, bound):
    from src.experiments.offline_ddo_research_cycle_v1 import OfflineDdoResearchProfileV1

    profile = OfflineDdoResearchProfileV1.model_validate(job["profile"])
    _require(
        bound["profile_digest"] == digest_v1(profile.model_dump(mode="json"))
        and profile.times.baseline_search.endswith("Z")
        and bound["request"]["times"] == profile.times.model_dump(mode="json")
        and bound["follow_up_times"] == profile.follow_up_times.model_dump(mode="json")
        and bound.get("campaign_meta_at") == profile.campaign_meta
        and profile.observed_surface == job["source"]["surface"],
        "ARCHIVE_PROFILE",
    )


def clock_original_v1(run):
    """Only the retained, pre-candidate layout of an interrupted Meta search."""
    from hashlib import sha256

    allowed = {
        "request.json",
        "baseline.json",
        ".fanout.lock",
        "experiments",
        "experiments/.research_step_v1.lock",
    }
    for path in run.rglob("*"):
        _require(
            not path.is_symlink()
            and path.relative_to(run).as_posix() in allowed
            and (path.is_dir() if path.name == "experiments" else path.is_file()),
            "CLOCK_EXECUTION_EXISTS",
        )
    return {
        name: sha256((run / name).read_bytes()).hexdigest()
        for name in ("request.json", "baseline.json")
    }


def check_clock_failure_v1(workspace, key, job, evidence, bars, cfg):
    """Prove a later measurement was bound to this rejected request. Never admit it."""
    from src.experiments.offline_ddo_research_cycle_v1 import read_research_baseline_v1

    from src.experiments.canonical_native_research_measurements_v1 import (
        native_research_input_hashes_v1,
    )

    run = workspace.safe_path_v1(Path("offline-ddo-research") / key)
    original = clock_original_v1(run)
    bound = read_v1(run / "request.json")
    _check_profile(job, bound)
    _require(
        bound["authority"] == "NONE"
        and bound["learning_evidence"] == evidence
        and bound["request"]["learning_evidence_digest"] == key
        and all(
            bound["request"][k] == v for k, v in native_research_input_hashes_v1(bars, cfg).items()
        )
        and bound["identity"]["fields"]["git_sha"] == job["code_sha"],
        "CLOCK_REQUEST",
    )
    baseline = read_v1(run / "baseline.json")
    read_research_baseline_v1(
        run, bound, {"baseline_measurement_digest": baseline["receipt"]["content_digest"]}
    )
    for row in _dependencies(job):
        prior = row["learning_digest"]
        if prior not in job["meta_digests"]:
            continue
        _require(
            read_v1(workspace.safe_path_v1(Path("completed") / (prior + ".json"))) == row
            and row["source"]["surface"] == job["source"]["surface"],
            "CLOCK_PREDECESSOR",
        )
        parent = workspace.safe_path_v1(Path("offline-ddo-research") / prior)
        archive = NativeResearchExecutionArchiveV1(parent / "native-archive")
        for artifact in row["artifacts"]:
            loop = archive.get(artifact).next_meta_input.research_loop_record
            if time_key(loop["created_at"]) > time_key(bound["campaign_meta_at"]) and any(
                ref["experiment_id"] == loop["selected_experiment_id"]
                and ref["result_sha256"] == loop["integrity"]["content_sha256"]
                for ref in bound["campaign_history"]
            ):
                return original
    raise ValueError("RESEARCH_CLOCK_FAILURE_NOT_PROVEN")


def _dependencies(job):
    if "forward_test" in job:
        return []
    meta = job["meta_digests"]
    used = [
        row
        for row in job["history"]
        if row["learning_digest"] in meta or row["input_digest"] == job["input_digest"]
    ]
    keys = [row["learning_digest"] for row in used]
    _require(
        len(keys) == len(set(keys)) and [key for key in keys if key in meta] == meta,
        "ARCHIVE_HISTORY",
    )
    return used


def _inputs(workspace, job, verified):
    from src.experiments.campaign_reality_gap_return_v1 import gap_available_at_v1, with_returns_v1

    references = _dependencies(job)
    if not references:
        _require(not job.get("gap_returns"), "UNBOUND_RETURNS")
        return (), ()
    profile = job["profile"]
    first = profile.get("campaign_meta") or profile["times"]["baseline_search"]
    cutoff = datetime.fromisoformat(first.replace("Z", "+00:00")) - timedelta(microseconds=1)
    limit = time_key(cutoff.isoformat().replace("+00:00", "Z"))
    returns = job.get("gap_returns", ())
    for key in returns:
        receipt = read_v1(workspace.safe_path_v1(Path("late-observations") / key / "ready.json"))
        # A frozen legacy job retains its explicit keys and original arrival
        # check. Receipts without a completion time cannot enter new selections.
        available = gap_available_at_v1(receipt)
        _require(
            receipt["learning_digest"] in job["meta_digests"]
            and time_key(available if available is not None else receipt["received"]) <= limit,
            "GAP_RETURN_CUTOFF",
        )
    units, regions = {}, {}
    for row in references:
        key = row["learning_digest"]
        saved, available, measurements = verified[key]
        _require(
            saved == row
            and row["artifacts"]
            and row["source"]["surface"] == job["source"]["surface"]
            and all(
                row[k] == profile[k] for k in ("instrument_id", "strategy_id", "strategy_version")
            ),
            "ARCHIVE_PREDECESSOR",
        )
        _require(time_key(available) <= limit, "ARCHIVE_PREDECESSOR_CUTOFF")
        for artifact, unit in measurements:
            loop = unit.research_loop_record
            _require(time_key(loop["created_at"]) <= limit, "ARCHIVE_MEASUREMENT_CUTOFF")
            if key in job["meta_digests"]:
                units[loop["selected_experiment_id"]] = (
                    with_returns_v1(unit, workspace.root, returns) if returns else unit
                )
            if row["input_digest"] == job["input_digest"]:
                region = dict(loop["robustness_evidence"]["parameter_region"])
                regions[digest_v1(region)] = {
                    "artifact_id": artifact,
                    "parameter_region": region,
                    "input_digest": job["input_digest"],
                }
    return tuple(units.values()), tuple(regions.values())


def read_archive_inputs_v1(workspace, job):
    """Check all used ancestors once per read, even for long, overlapping histories."""
    verified = {}
    active = set()
    stack = [(row, None) for row in reversed(_dependencies(job))]
    while stack:
        row, parent = stack.pop()
        key = row["learning_digest"]
        if key in verified:
            continue
        if parent is None:
            _require(key not in active, "CYCLIC_HISTORY")
            active.add(key)
            saved = read_v1(workspace.safe_path_v1(Path("completed") / (key + ".json")))
            _require(row == saved, "ARCHIVE_COMPLETION")
            parent = archive_job_v1(workspace, saved)
            _require("forward_test" not in parent, "ARCHIVE_SOURCE")
            stack.append((row, parent))
            stack.extend(
                (prior, None)
                for prior in reversed(_dependencies(parent))
                if prior["learning_digest"] not in verified
            )
        else:
            inputs = _inputs(workspace, parent, verified)
            _, measurements = _read_one(workspace, key, row, parent, inputs, cold=True)
            verified[key] = row, archive_available_v1(parent, row), measurements
            active.remove(key)
    return _inputs(workspace, job, verified)


def read_learning_research_chain_v1(root: Path, learning_digest: str, completed=None) -> dict:
    """Bind retained receipts; a mechanical PASS never becomes economic acceptance."""
    workspace = EvaluationReceiptArchiveV1(root)
    cold = completed is None
    if cold:
        completed = read_v1(workspace.safe_path_v1(Path("completed") / (learning_digest + ".json")))
    _require(completed["learning_digest"] == learning_digest, "DDO_TO_RESEARCH_IDENTITY")
    job = archive_job_v1(workspace, completed)
    inputs = read_archive_inputs_v1(workspace, job) if "forward_test" not in job else None
    report, _ = _read_one(workspace, learning_digest, completed, job, inputs, cold=cold)
    return report


def _read_one(workspace, learning_digest, completed, job, inputs, *, cold):
    root = workspace.root
    run = workspace.safe_path_v1(Path("offline-ddo-research") / learning_digest)
    bound, result = (read_v1(run / name) for name in ("request.json", "result.json"))
    evidence = validate_learning_evidence_record_v1(bound["learning_evidence"])
    request = bound["request"]
    _require(
        evidence["content_hash"]
        == request["learning_evidence_digest"]
        == result["learning_evidence_digest"]
        == completed["learning_digest"]
        == learning_digest,
        "DDO_TO_RESEARCH_IDENTITY",
    )
    admission = validate_canonical_optimization_universe_learning_input_v1(
        CanonicalOptimizationUniverseLearningInputRequestV1(learning_evidence=evidence)
    )
    _require(dict(admission) == bound["optimization_admission"], "SL_TO_OPT_ADMISSION")
    _require(
        result["request_digest"] == digest_v1(bound)
        and result["optimization_admission_digest"] == admission["result_digest"]
        and completed["result_digest"] == digest_v1(result),
        "REQUEST_AND_RESULT",
    )
    _require(
        completed["source"] == job["source"]
        and completed["input_digest"] == job["input_digest"]
        and completed["status"] == result["status"]
        and bound["identity"]["fields"]["git_sha"] == job["code_sha"]
        and bound["authority"] == result["authority"] == completed["authority"] == "NONE",
        "CAMPAIGN_SOURCE_AND_AUTHORITY",
    )
    _require(
        completed["instrument_id"]
        == request["instrument_id"]
        == evidence["outcome_evidence_provenance"]["instrument_id"]
        and completed["strategy_id"] == request["strategy_id"]
        and completed["strategy_version"] == request["strategy_version"],
        "INSTRUMENT_AND_STRATEGY",
    )
    follow_up = result.get("follow_up") or {}
    first_measured = result["first_artifact_id"] is not None
    pair_measured = result["next_artifact_id"] is not None
    evaluation = result.get("evaluation")
    _require(
        (result.get("campaign_meta_feedback") is not None) == bool(job["meta_digests"])
        and (result.get("meta_feedback") is not None) == first_measured
        and (result["next_search"] is not None) == first_measured
        and (first_measured or not pair_measured)
        and (evaluation is not None) == pair_measured
        and bool(follow_up) == (pair_measured and "follow_up_times" in bound),
        "REQUIRED_HANDOFF_MISSING",
    )
    if evaluation is None:
        _require(
            result["status"]
            == ("NEXT_SEARCH_EXHAUSTED" if first_measured else "FIRST_SEARCH_EXHAUSTED"),
            "SEARCH_EXHAUSTION_STATUS",
        )
    else:
        _require(
            result["status"]
            == (
                "MECHANISM_PASS"
                if evaluation["mechanism_status"] == "PASS"
                else "MECHANISM_BLOCKED"
            ),
            "GVEF_TO_CAMPAIGN_STATUS",
        )
    expected = [
        value
        for value in (
            result["first_artifact_id"],
            result["next_artifact_id"],
            follow_up.get("artifact_id"),
        )
        if value is not None
    ]
    _require(completed["artifacts"] == expected, "MEASURED_ARTIFACT_ORDER")
    from src.experiments.offline_ddo_research_cycle_v1 import read_research_baseline_v1

    baseline = read_research_baseline_v1(run, bound, result)
    archive = NativeResearchExecutionArchiveV1(run / "native-archive")
    measurements = []
    panel_inputs = []
    units = {}
    searches = [
        value
        for value in (
            result["first_search"] if result["first_artifact_id"] else None,
            result["next_search"] if result["next_artifact_id"] else None,
            follow_up.get("search") if follow_up.get("artifact_id") else None,
        )
        if value is not None
    ]
    _require(len(searches) == len(expected), "SEARCH_MEASUREMENT_COUNT")
    for key in expected:
        executed, measured = archive._read_packet(key)
        verify_champion_comparison_v1(baseline, executed.next_meta_input)
        panel_inputs.append((executed, measured))
        loop = executed.next_meta_input.research_loop_record
        _require(
            canonical_record_payload_v1(executed.next_meta_input.search_record)
            == searches[len(measurements)],
            "SEARCH_TO_ACTUAL_MEASUREMENT",
        )
        _require(
            measured["instrument_id"] == request["instrument_id"]
            and measured["strategy_id"] == request["strategy_id"]
            and measured["strategy_version"] == request["strategy_version"]
            and measured["source_hashes"]["dataset_sha256"] == request["dataset_sha256"]
            and loop["experiment_record"]["experiment_identity"]["parent_lineage"][
                "parent_lineage_ref"
            ]
            == "ddo-learning-evidence:sha256:" + learning_digest,
            "OPT_MEASUREMENT_TO_ORIGINAL_DDO",
        )
        if "scheduled_spread" in bound and ":BTC:" in request["instrument_id"]:
            from src.backtest.mv2_research_wiring_v1 import scheduled_btc_admission_v1

            _require(
                request["observed_surface"] in ("SHADOW", "PAPER_EXCHANGE")
                and bound["scheduled_spread"]["instrument"] == request["instrument_id"]
                and measured["instrument_admission_mode"]
                == scheduled_btc_admission_v1(request["instrument_id"]),
                "SCHEDULED_BTC_ADMISSION",
            )
        measurements.append(
            {
                "artifact_id": key,
                "experiment_id": measured["experiment_id"],
                "research_loop_status": loop["overall_status"],
                "parameters": dict(measured["parameters"]),
            }
        )
        units[measured["experiment_id"]] = executed.next_meta_input
    if (
        "forward_test" in job
        or "forward_test" in completed
        or (root / "core/forward.json").exists()
    ):
        from src.experiments import scheduled_learning_continuation_v1 as continuation

        _require(
            digest_v1(job.get("forward_test"))
            == digest_v1(completed.get("forward_test"))
            == digest_v1(continuation.forward_test(root))
            and "core_observation" in job
            and "scheduled_spread" in bound,
            "FORWARD_TEST",
        )
        _require(
            all(
                continuation.core._utc(job["market_start"])
                == continuation.core._utc(executed.evidence["time_horizon"]["start"])
                for executed, _ in panel_inputs
            ),
            "CAMPAIGN_MARKET_START",
        )
        for unit in continuation.check_campaign(root, job, bound, result):
            eid = unit.research_loop_record["selected_experiment_id"]
            _require(eid not in units, "DUPLICATE_PRIOR")
            units[eid] = unit
    elif "profile" in job or "completed_at_utc" in completed or "archive_job_digest" in completed:
        from src.experiments.offline_ddo_research_cycle_v1 import campaign_history_binding_v1

        _check_profile(job, bound)
        archive_available_v1(job, completed)
        history, regions = inputs
        _require(
            bound.get("campaign_history", []) == campaign_history_binding_v1(history)
            and bound.get("campaign_regions", []) == list(regions),
            "ARCHIVE_INPUTS",
        )
        for unit in history:
            units[unit.research_loop_record["selected_experiment_id"]] = unit
    spread = bound.get("scheduled_spread")
    extra = {}
    if "forward_test" in job:
        from src.experiments.scheduled_research_evaluation_v1 import (
            measured_panel,
            use_split_windows,
            panel_failures,
            regime_review,
            portfolio_review,
        )

        from src.experiments import scheduled_research_family_v1 as family

        family.verify(panel_inputs, job, completed)
        extra.update(
            forward_test=job["forward_test"],
            prior_campaign=job["history"],
            research_panel=measured_panel(
                panel_inputs, completed["completed_utc"], windows=use_split_windows(job, completed)
            ),
        )
        _require(
            read_v1(root / "completion-clock.json")
            == dict(end=completed["completed_utc"], result=digest_v1(result)),
            "COMPLETION_CLOCK",
        )
        extra["regime_review"] = regime_review(root, completed["completed_utc"])
        extra["portfolio_review"] = portfolio_review(
            panel_inputs, extra["research_panel"], completed["completed_utc"]
        )
        if cold:
            panel_failures(root, extra["research_panel"], verify=True)
    if (
        "core_observation" in job
        or "core_observation" in completed
        or (spread is not None and (root / "core").exists())
    ):
        from src.experiments.scheduled_core_learning_v1 import read_core_observation

        _require(
            "core_observation" in job
            and job["core_observation"] == completed.get("core_observation"),
            "CORE_OBSERVATION",
        )
        read_core_observation(root, job["core_observation"], evidence, job["source"]["admission"])
        extra["core_observation"] = job["core_observation"]
    _require(spread == job.get("scheduled_spread"), "SPREAD_JOB")
    if spread is not None and result["status"] == "MECHANISM_PASS":
        from src.experiments.scheduled_spread_gap_v1 import return_v1
        from src.experiments.research_quote_evidence_v1 import utc

        _require(follow_up["decision"]["prior_artifact_ids"] == expected[:2], "SPREAD_PAIR")
        history, receipt = return_v1(
            EvaluationReceiptArchiveV1(run), archive, spread, follow_up["decision"], verify=True
        )
        _require(
            completed["started_utc"] == job["started_utc"]
            and receipt == follow_up.get("spread_return")
            and utc(completed["started_utc"]) <= utc(receipt["registered"])
            and utc(receipt["times"]["measurement"]) <= utc(completed["completed_utc"]),
            "SPREAD_RECEIPT",
        )
        extra["spread_return"] = receipt
    else:
        _require("spread_return" not in follow_up, "UNPLANNED_SPREAD")
    feedbacks = (
        (result.get("campaign_meta_feedback"), result["first_search"]),
        (result.get("meta_feedback"), result.get("next_search")),
        (follow_up.get("meta_feedback"), follow_up.get("search")),
    )
    meta_bindings = []
    for feedback, search in feedbacks:
        if feedback is None:
            continue
        binding = feedback["meta_input_binding"]
        meta = binding["meta_learning_record"]
        source_units = [units[row["experiment_id"]] for row in binding["source_bindings"]]
        if "spread_return" in extra and feedback is follow_up["meta_feedback"]:
            source_units = history
            _require(
                meta["created_at"] == receipt["times"]["meta"]
                and search["created_at"] == receipt["times"]["search"],
                "SPREAD_CLOCK",
            )
            for consumer in (meta, search):
                lineage = consumer["input_lineage"]
                _require(
                    lineage["reality_gap_record_ids"] == [receipt["gap_id"]]
                    and set(receipt["failure_ids"]) <= set(lineage["failure_record_ids"]),
                    "SPREAD_CONSUMER",
                )
        actual = build_meta_learning_from_research_results_v1(
            source_units,
            created_at=meta["created_at"],
            policy=MetaLearningPolicyV1(**meta["evaluation_policy"]),
        )
        _require(canonical_record_payload_v1(actual) == binding, "MEASURED_RESULTS_TO_META")
        _require(feedback["next_search_record"] == search, "META_TO_ACTUAL_SEARCH")
        _require(
            search["input_lineage"]["meta_learning_identity"]
            == (meta["meta_learning_identity"] if meta["research_proposals"] else None),
            "META_IDENTITY_CONSUMED_BY_SEARCH",
        )
        meta_bindings.append(
            {
                "meta_learning_identity": meta["meta_learning_identity"],
                "experiment_ids": [row["experiment_id"] for row in binding["source_bindings"]],
                "research_proposal_ids": [row["proposal_id"] for row in meta["research_proposals"]],
            }
        )
    verdict = read_research_evaluation(run, bound, result, expected)
    if "forward_test" in job:
        extra["optimization_review"] = continuation.optimization_review(
            run, bound, result, panel_inputs, verdict
        )
        from src.experiments.scheduled_learning_cycle_v1 import optimization_return

        extra["optimization_return"] = optimization_return(
            continuation._sample(root),
            job,
            extra["research_panel"],
            extra["optimization_review"],
            completed["completed_utc"],
        )
    provenance = evidence["outcome_evidence_provenance"]
    return {
        **extra,
        "schema_version": "learning_research_causal_chain_readback.v1",
        "authority": "NONE",
        "learning_digest": learning_digest,
        "source": completed["source"],
        "decision_event_ref": evidence["decision_event_ref"],
        "outcome_semantic_class": provenance["outcome_semantic_class"],
        "outcome_scalar_kind": evidence["outcome_scalar_kind"],
        "evaluation_horizon": evidence["evaluation_horizon"],
        "meta_learning_universe": UNIVERSE_CLASS_SELF_LEARNING,
        "measurements": measurements,
        "meta_bindings": meta_bindings,
        "evaluation": evaluation,
        "follow_up_status": follow_up.get("status"),
        "status": result["status"],
        "source_authentication_performed": False,
        "economic_acceptance_inferred": False,
        "productive_apply_authorized": False,
    }, tuple(
        (key, executed.next_meta_input)
        for key, (executed, _) in zip(expected, panel_inputs, strict=True)
    )


def read_research_evaluation(run, bound, result, expected):
    """Check the same original receipts on initial return and later inter-session reuse."""
    from src.evaluation.golden_vectors.integration.bounded_required_domain_fanout_v1 import (
        read_system_evaluation_v1,
    )
    from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import (
        DomainExclusionV1,
        EvaluationPlanV1,
    )

    evaluation = result.get("evaluation")
    follow_up = result.get("follow_up") or {}
    _require(
        (evaluation is not None) == (result.get("next_artifact_id") is not None)
        and bool(follow_up) == (evaluation is not None and "follow_up_times" in bound),
        "REQUIRED_HANDOFF_MISSING",
    )
    if evaluation is None:
        _require(
            result["status"] == ("NEXT_SEARCH_EXHAUSTED" if expected else "FIRST_SEARCH_EXHAUSTED"),
            "SEARCH_EXHAUSTION_STATUS",
        )
        return None
    _require(len(expected) >= 2, "GVEF_REQUIRES_TWO_ORIGINAL_MEASUREMENTS")
    receipts = EvaluationReceiptArchiveV1(run / "gvef/evidence")
    system = receipts.get_v1("system", evaluation["receipt_id"])
    _require(
        system["plan_id"] == binding_digest_v1("plan.v1", system["plan"])
        and system["plan"]["source_tree_digest"] == bound["source_tree_digest"]
        and system["mechanism_status"] == evaluation["mechanism_status"]
        and system["economic_quality"] == assess_economic_quality_v1(system["economic_request"])
        and system["economic_quality"]["status"] == evaluation["economic_status"]
        and system["productive_apply_authorized"] is False
        and system["full_system_accepted"] is False,
        "GVEF_PLAN_AND_CLAIM_SCOPE",
    )
    from src.evaluation.golden_vectors.integration import offline_native_learning_replay_v1 as owner

    plan = system["plan"]
    requirements = tuple(DomainRequirementV1(**row) for row in plan["required"])
    _require(
        [r.domain for r in requirements] == ["self_learning"]
        and requirements[0].vector_id == owner._VECTOR
        and plan["affected_consumer_edges"] == [owner._EDGE]
        and plan["change_id"] == "offline-ddo-research:" + digest_v1(bound)
        and system["mechanism_status"] in ("PASS", "BLOCKED")
        and result["status"] == "MECHANISM_" + system["mechanism_status"],
        "GVEF_REQUEST_SCOPE",
    )
    expected_plan = EvaluationPlanV1(
        change_id="offline-ddo-research:" + digest_v1(bound),
        source_tree_digest=bound["source_tree_digest"],
        affected_consumer_edges=tuple(plan["affected_consumer_edges"]),
        required=requirements,
        not_required=tuple(DomainExclusionV1(**row) for row in plan["not_required"]),
    )
    _require(
        read_system_evaluation_v1(receipts, evaluation["receipt_id"], expected_plan=expected_plan)
        == system,
        "GVEF_SYSTEM_VERDICT",
    )
    (requirement,) = requirements
    reference = system["domains"]["self_learning"]
    _require(reference["receipt_id"] == evaluation["domain_receipt_id"], "GVEF_DOMAIN")
    domain = validate_domain_receipt_v1(
        receipts, reference["receipt_id"], requirement=requirement, plan_id=system["plan_id"]
    )
    _require(
        [row["original_artifact_id"] for row in domain["numeric_evidence"]] == expected[:2],
        "GVEF_NUMERIC_PAIR",
    )
    if follow_up:
        decision = follow_up["decision"]
        saved = read_v1(run / "follow-up-decisions" / (evaluation["receipt_id"] + ".json"))
        _require(
            decision == saved
            and decision["evaluation"] == evaluation
            and decision["authority"] == "NONE"
            and decision["request_digest"] == result["request_digest"]
            and list(decision["prior_artifact_ids"]) == expected[:2]
            and decision["action"]
            == ("SEARCH_ONCE" if evaluation["mechanism_status"] == "PASS" else "HOLD"),
            "GVEF_RECEIPT_TO_FOLLOW_UP",
        )
        if decision["action"] == "SEARCH_ONCE":
            _require(
                follow_up.get("meta_feedback") is not None
                and follow_up.get("search") is not None
                and follow_up["status"]
                == ("MEASURED" if follow_up.get("artifact_id") else "SEARCH_EXHAUSTED"),
                "FOLLOW_UP_TO_MEASUREMENT",
            )
        else:
            _require(
                follow_up["status"] == "HELD_BY_EVALUATION"
                and not any(
                    follow_up.get(key) is not None
                    for key in ("artifact_id", "meta_feedback", "search")
                ),
                "HELD_FOLLOW_UP",
            )
    return dict(
        plan_id=system["plan_id"],
        system_receipt=evaluation["receipt_id"],
        domain_receipt=reference["receipt_id"],
        required_domains=[requirement.domain],
        excluded_domains=sorted(row["domain"] for row in system["not_required"]),
        baseline=expected[0],
        candidate=expected[1],
        mechanism=system["mechanism_status"],
        economics=system["economic_quality"]["status"],
        action=follow_up["decision"]["action"] if follow_up else None,
        productive_apply_authorized=False,
    )
