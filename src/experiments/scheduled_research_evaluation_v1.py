"""Recompute the scheduled research panel from the bound native measurements.

This does not replace the original single-experiment records. A measured sensitivity
grid becomes available only after the search. No production or economic authority.
"""

from itertools import combinations

import pandas as pd

from src.experiments import canonical_comparison_ssot_v1 as sl05
from src.experiments import canonical_champion_challenger_v1 as sl06
from src.experiments import canonical_robustness_suite_v1 as sl04
from src.experiments import scheduled_core_learning_v1 as core


def _candidate(unit):
    loop = unit.research_loop_record
    robust = loop["robustness_evidence"]
    return sl05.ComparisonCandidateV1(
        experiment_identity=loop["experiment_record"]["experiment_identity"],
        experiment_id=loop["selected_experiment_id"],
        metric_definitions=robust["metric_definition_version"],
        robustness_suite_version=robust["robustness_suite_version"],
        time_horizon=dict(unit.time_horizon),
        market_universe=list(unit.market_universe),
    )


def _returns(run):
    values = pd.Series(
        [x["value"] for x in run["equity"]],
        index=[core._utc(x["timestamp"]) for x in run["equity"]],
        dtype=float,
    )
    core._require(
        # Engine records initial cash and first mark at the same timestamp.
        len(values) >= 3
        and values.index[1:].is_unique
        and values.index[0] == values.index[1] == core._utc(run["period_start"])
        and values.index[-1] == core._utc(run["period_end"])
        and values.index.is_monotonic_increasing
        and (values > 0).all()
        and len(values) == run["return_observations"] + 1,
        "EQUITY",
    )
    return values.pct_change(fill_method=None).iloc[1:]


def _splits(measured):
    runs = {run["split"]: run for run in measured["runs"]}
    core._require(
        len(measured["runs"]) == 4 and set(runs) == {"full", "train", "validation", "holdout"},
        "SPLITS",
    )
    pieces = [runs[k] for k in ("train", "validation", "holdout")]
    core._require(
        all(
            core._utc(a["period_end"]) < core._utc(b["period_start"])
            for a, b in zip(pieces, pieces[1:])
        ),
        "SPLIT_OVERLAP",
    )
    metrics = {}
    for run in pieces:
        core._require(
            all(
                core._utc(run["period_start"])
                <= core._utc(t["entry_time"])
                <= core._utc(t["exit_time"])
                <= core._utc(run["period_end"])
                for t in run["closed_trade_intervals"]
            ),
            "SPLIT_TRADE_OVERLAP",
        )
        metrics[run["split"]] = dict(
            sharpe=run["statistics"]["sharpe"]["value"], sample_size=run["return_observations"]
        )
    return runs, metrics


def _additional_suite(unit, measured, points, stamp):
    """Reuse the original policy, costs and disjoint, separately executed splits."""
    original = unit.research_loop_record["robustness_evidence"]
    policy = sl04.canonical_robustness_policy_v1()
    core._require(
        original["robustness_policy_digest"] == sl04.derive_robustness_policy_digest_v1(policy),
        "ROBUSTNESS_POLICY",
    )
    runs, metrics = _splits(measured)
    observations = dict(returns=_returns(runs["full"]).tolist(), split_metrics=metrics)
    if len(points) > 1:
        observations["parameter_sensitivity"] = dict(points=points)
    original = sl04.canonical_record_payload(original)
    request = sl04.CanonicalRobustnessSuiteRequestV1(
        **{
            k: original[k]
            for k in (
                "experiment_identity",
                "experiment_id",
                "candidate_ref",
                "dataset_ref",
                "split_policy_ref",
                "cost_model_ref",
                "risk_policy_ref",
                "seed",
                "hypothesis_id",
                "regime",
                "parameter_region",
                "promotion_intent",
            )
        },
        robustness_policy=policy,
        observations=observations,
        created_at=stamp,
    )
    result = sl04.build_canonical_robustness_evidence_v1(request)
    sl04.validate_canonical_robustness_evidence_v1(result)
    return sl04.canonical_record_payload(result)


def _shadow_question(loop, measured, extended):
    """Report §22 prerequisites per exact experiment. Never infer a Shadow run."""
    eid = measured["experiment_id"]
    comparison = loop["comparison_result"]
    challenger = loop["challenger_report"]
    original = loop["robustness_evidence"]
    reasons = []
    if original["aggregate_status"] != sl04.STATUS_PASS:
        reasons.append("ORIGINAL_ROBUSTNESS_NOT_PASSED")
    if extended["aggregate_status"] != sl04.STATUS_PASS:
        reasons.append("SUPPLEMENTAL_ROBUSTNESS_NOT_PASSED")
    if comparison["overall_comparability"] != sl05.OVERALL_COMPARABLE:
        reasons.append("CHAMPION_NOT_COMPARABLE")
    if not challenger or not (
        challenger["overall_status"] == sl06.EVALUATION_COMPLETE
        and challenger["research_recommendation"] == sl06.DISPOSITION_RESEARCH_PREFERRED
        and any(
            row["challenger_experiment_id"] == eid
            and row["disposition"] == sl06.DISPOSITION_RESEARCH_PREFERRED
            for row in challenger["challenger_results"]
        )
    ):
        reasons.append("NO_PREFERRED_CHALLENGER")
    return dict(
        experiment_id=eid,
        instrument=measured["instrument_id"],
        parameters=dict(measured["parameters"]),
        memory=loop["experiment_record"]["integrity"]["content_sha256"],
        comparison=comparison["comparison_identity"],
        challenger=challenger["evaluation_identity"] if challenger else None,
        research_recommendation=challenger["research_recommendation"] if challenger else None,
        unresolved_before_shadow=reasons,
        candidate_shadow_evidence=None,
        status="HOLD_RESEARCH" if reasons else "AWAITING_INDEPENDENT_CANDIDATE_SHADOW",
        action="HOLD",
        authority="NONE",
    )


def measured_panel(packets, stamp):
    """One historical window. Pairs are research variants, never two actual slot accounts."""
    entries = []
    for executed, measured in packets:
        unit = executed.next_meta_input
        loop = unit.research_loop_record
        core._require(
            loop["selected_experiment_id"] == measured["experiment_id"]
            and core._utc(loop["created_at"]) <= core._utc(stamp),
            "PANEL_EVIDENCE",
        )
        entries.append((unit, measured))
    pairs = []
    comparable = True
    for (a, x), (b, y) in combinations(entries, 2):
        result = sl05.build_canonical_comparison_result_v1(
            sl05.CanonicalComparisonRequestV1(
                left=_candidate(a), right=_candidate(b), created_at=stamp
            )
        )
        sl05.validate_canonical_comparison_result_v1(result)
        row = dict(
            left=x["experiment_id"],
            right=y["experiment_id"],
            comparison=result["comparison_identity"],
            status=result["overall_comparability"],
            correlation=None,
            covariance=None,
        )
        if row["status"] == "COMPARABLE":
            left, right = (_returns(_splits(m)[0]["holdout"]) for m in (x, y))
            core._require(left.index.equals(right.index), "UNALIGNED_RETURNS")
            if len(left) > 1:
                row["covariance"] = float(left.cov(right))
                if left.nunique() > 1 and right.nunique() > 1:
                    row["correlation"] = float(left.corr(right))
        else:
            comparable = False
        pairs.append(row)
    points = []
    if comparable and len({m["parameters"]["slow_window"] for _, m in entries}) == 1:
        points = sorted(
            [
                dict(
                    fast_window=m["parameters"]["fast_window"],
                    sharpe=u.research_loop_record["experiment_record"]["metrics"][
                        "engine_pre_funding_sharpe"
                    ],
                )
                for u, m in entries
            ],
            key=lambda p: p["fast_window"],
        )
        core._require(len({p["fast_window"] for p in points}) == len(points), "DUPLICATE_PARAMETER")
    trials = []
    for unit, measured in entries:
        loop = unit.research_loop_record
        extended = _additional_suite(unit, measured, points, stamp)
        trials.append(
            dict(
                experiment_id=measured["experiment_id"],
                shadow_question=_shadow_question(loop, measured, extended),
                native_robustness=loop["robustness_evidence"]["aggregate_status"],
                champion_comparison=loop["comparison_result"]["overall_comparability"],
                challenger=loop["challenger_report"]["overall_status"]
                if loop["challenger_report"]
                else None,
                funding_effect=measured["funding_effect_in_equity"],
                failures=[r["failure_record_id"] for r in loop["failure_records"]],
                supplemental=extended,
                original_failed_gates=list(loop["robustness_evidence"]["failed_gates"]),
                unresolved=[
                    r["test_id"]
                    for r in extended["test_results"]
                    if r["test_id"] in sl04.REQUIRED_ROBUSTNESS_TESTS and r["status"] != "PASS"
                ],
            )
        )
    return dict(
        schema="scheduled_native_panel.v1",
        scope="SAME_INSTRUMENT_HISTORICAL_MA_ONLY",
        trials=trials,
        parameters=points,
        holdout_pairs=pairs,
        portfolio_status="UNBOUND_ALLOCATION_POLICY_AND_MEMBER_OBSERVATIONS",
        economic_acceptance=False,
        action="HOLD",
        authority="NONE",
    )


def panel_failures(work, panel, *, verify):
    # SL03 is the only failure owner. Carry only newly measured failures,
    # never count an already known native gate twice.
    from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1

    store = CanonicalFailureMemoryStoreV1(core._safe(work, "panel-failures"))
    result = {}
    for trial in panel["trials"]:
        new = []
        extended = trial["supplemental"]
        records = sl04.build_failure_records_for_failed_gates_v1(extended)
        for gate, record in zip(extended["failed_gates"], records, strict=True):
            if gate in trial["original_failed_gates"]:
                continue
            if not verify:
                store.append(record)
            saved = store.get(record["failure_record_id"])
            core._require(saved == record, "PANEL_FAILURE")
            new.append(saved)
        result[trial["experiment_id"]] = tuple(new)
    return result


def regime_review(work, stamp, *, slices=(), observation_digest=None):
    """SL08 for one admitted decision. Caller-supplied slices never override its labels."""
    from dataclasses import asdict
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1

    owner = core.sl08
    root = core._safe(work, "core")
    report = read_v1(core._safe(root, "intake.json"))
    eid = report["experiment_id"]
    packet = read_v1(core._safe(work.parent, "admitted.json"))
    ref = dict(
        experiment_id=eid,
        intake_digest=digest_v1(report),
        status=report["status"],
        action=report["action"],
        direction=report["direction_status"],
    )
    core.read_core_observation(work, ref, packet["learning_evidence"], digest_v1(packet))
    memory = core.CanonicalExperimentMemoryStoreV1(root).get(eid)
    core._require(
        core._utc(memory["created_at"]) <= core._utc(stamp)
        and memory["integrity"]["content_sha256"] == report["evidence_refs"][0]["digest"],
        "REGIME_MEMORY",
    )
    quality = report["bull_bear_decision_quality"]
    if not slices or not quality:
        return dict(
            status="INSUFFICIENT_EVIDENCE",
            experiment=eid,
            missing_families=sorted(
                set(owner.REQUIRED_REGIME_FAMILIES) - {s.family for s in slices}
            ),
            independent_direction_required=quality is None,
            authority="NONE",
        )
    core._require(
        all(s.decision_as_of == report["decision_as_of"] for s in slices)
        and observation_digest
        == digest_v1(dict(experiment=eid, slices=[asdict(s) for s in slices])),
        "REGIME_OBSERVATIONS",
    )
    attributions = [
        owner.CoreLogicAttributionV1(
            stage=row["stage"],
            attribution_class=row["attribution_class"],
            sample_size=1,
            decision_as_of=report["decision_as_of"],
            label_as_of=report["label_as_of"],
        )
        for row in report["core_logic_attribution"]
    ]
    record = owner.build_canonical_regime_aware_evaluation_v1(
        owner.CanonicalRegimeAwareEvaluationRequestV1(
            experiment_identity=memory["experiment_identity"],
            experiment_id=eid,
            mapping_contract=core.MAPPING,
            regime_slices=slices,
            core_logic_attribution=attributions,
            bull_bear_decision_quality=[owner.BullBearDecisionQualityV1(**quality)],
            evidence_refs=report["evidence_refs"],
            created_at=stamp,
        )
    )
    owner.validate_canonical_regime_aware_evaluation_v1(record)
    return dict(
        status="OFFLINE_REVIEW",
        record=owner.canonical_record_payload(record),
        observations=observation_digest,
        authority="NONE",
        source_authenticated=False,
    )


def portfolio_review(
    packets, panel, stamp, *, observations=None, policy=None, observation_digest=None
):
    """SL09 evaluates research variants, never interprets unrelated slot balances as weights."""
    from dataclasses import asdict
    from src.experiments import canonical_portfolio_learning_v1 as owner
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    if observations is None or policy is None:
        return dict(status="UNBOUND_ALLOCATION_POLICY_AND_MEMBER_OBSERVATIONS", authority="NONE")
    core._require(
        panel == measured_panel(packets, stamp)
        and observation_digest
        == digest_v1(
            dict(panel=digest_v1(panel), observations=observations, policy=asdict(policy))
        ),
        "PORTFOLIO_OBSERVATIONS",
    )
    core._require(
        len(packets) >= 2 and len(observations["members"]) == len(packets), "PORTFOLIO_MEMBERS"
    )
    refs = []
    members = []
    for executed, measurement in packets:
        unit = executed.next_meta_input
        memory = unit.research_loop_record["experiment_record"]
        eid = memory["experiment_id"]
        x = observations["members"][eid]
        refs.append(
            dict(kind="EXPERIMENT_RECORD", ref=eid, digest=memory["integrity"]["content_sha256"])
        )
        members.append(
            owner.PortfolioMemberV1(
                candidate=_candidate(unit),
                strategy_layer=owner.StrategyLayerObservationV1(**x["strategy_layer"]),
                **{
                    name: x[name]
                    for name in (
                        "weight",
                        "marginal_risk",
                        "risk_contribution",
                        "fee_drag",
                        "slippage",
                    )
                },
            )
        )
    pairs = []
    for pair in panel["holdout_pairs"]:
        core._require(
            pair["status"] == "COMPARABLE"
            and pair["correlation"] is not None
            and pair["covariance"] is not None,
            "PORTFOLIO_PAIR",
        )
        pairs.append(
            owner.PairwiseObservationV1(
                pair["left"], pair["right"], pair["correlation"], pair["covariance"]
            )
        )
    request = owner.CanonicalPortfolioLearningRequestV1(
        members=members,
        pairwise=pairs,
        policy=policy,
        created_at=stamp,
        evidence_refs=refs,
        **{
            name: observations[name]
            for name in (
                "diversification",
                "concentration",
                "portfolio_drawdown",
                "turnover",
                "capacity",
                "allocation_stability",
            )
        },
    )
    record = owner.build_canonical_portfolio_learning_v1(request)
    owner.validate_canonical_portfolio_learning_v1(record)
    return dict(
        status="OFFLINE_REVIEW",
        record=owner.canonical_record_payload_v1(record),
        observations=observation_digest,
        authority="NONE",
        source_authenticated=False,
    )
