"""Recompute the scheduled research panel from the bound native measurements.

This does not replace the original single-experiment records. A measured sensitivity
grid becomes available only after the search. No production or economic authority.
"""

from itertools import combinations
import math
import re

import pandas as pd

from src.experiments import canonical_comparison_ssot_v1 as sl05
from src.experiments import canonical_champion_challenger_v1 as sl06
from src.experiments import canonical_robustness_suite_v1 as sl04
from src.experiments import scheduled_core_learning_v1 as core


TRAIN_SELECTION = "TRAIN_SHARPE_THEN_FAST_SLOW_ASC"


def training_key(sharpe, parameters):
    """Rank the fixed MA family without any identifier derived from later bars."""
    fast, slow = parameters["fast_window"], parameters["slow_window"]
    core._require(
        type(sharpe) in (float, int)
        and math.isfinite(sharpe)
        and type(fast) is type(slow) is int
        and 0 < fast < slow,
        "TRAIN_RANK",
    )
    return -sharpe, fast, slow


def measured_training_key(measurement):
    return training_key(_splits(measurement)[1]["train"]["sharpe"], measurement["parameters"])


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
    core._require(all(type(x["value"]) in (int, float) for x in run["equity"]), "EQUITY")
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
        and all(math.isfinite(x) for x in values)
        and len(values) == run["return_observations"] + 1,
        "EQUITY",
    )
    returns = values.pct_change(fill_method=None).iloc[1:]
    core._require(all(math.isfinite(x) for x in returns), "RETURNS")
    return returns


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
    full = _returns(runs["full"])
    joined = []
    for run in runs.values():
        rets = _returns(run)
        if run["split"] != "full":
            joined.extend(rets.index)
        std = rets.std(ddof=1)
        expected = float(rets.mean() / std) if std else 0.0
        score = run["statistics"]["sharpe"]
        core._require(score["status"] == "COMPUTED" and score["value"] == expected, "SPLIT_SHARPE")
    core._require(sorted(joined) == list(full.index), "SPLIT_COVERAGE")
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


SPLIT_WINDOWS = "FIXED_MA_ADJACENT_SPLITS_V1"


def use_split_windows(job, completed):
    """Old jobs must reproduce their original panel, including absent evidence."""
    if "panel_windows" not in job and "panel_windows" not in completed:
        return False
    core._require(
        job.get("panel_windows") == completed.get("panel_windows") == SPLIT_WINDOWS,
        "PANEL_WINDOW_POLICY",
    )
    return True


def panel_window_status(panel):
    """Classify stored evidence before trying to replay the split-window policy."""
    if panel is None:
        return "NO_PANEL"
    trials = panel.get("trials") if isinstance(panel, dict) else None
    core._require(isinstance(trials, list) and trials, "PANEL_TRIALS")
    states = set()
    for trial in trials:
        part = trial.get("supplemental") if isinstance(trial, dict) else None
        core._require(isinstance(part, dict), "PANEL_SUPPLEMENTAL")
        if "observations" not in part:
            states.add("LEGACY_NO_OBSERVATIONS")
            continue
        obs = part["observations"]
        core._require(isinstance(obs, dict) and obs, "PANEL_OBSERVATIONS")
        split = "walk_forward_windows" in obs
        core._require(split != ("rolling_holdout_returns" in obs), "PANEL_WINDOW_SOURCE")
        field = "walk_forward_windows" if split else "rolling_holdout_returns"
        core._require(isinstance(obs[field], list) and obs[field], "PANEL_WINDOW_SOURCE")
        states.add("SPLIT_WINDOWS" if split else "NO_SPLIT_WINDOWS")
    core._require(len(states) == 1, "MIXED_PANEL_WINDOWS")
    return states.pop()


def _has_windows(panel):
    status = panel_window_status(panel)
    core._require(status in ("SPLIT_WINDOWS", "NO_SPLIT_WINDOWS"), status)
    return status == "SPLIT_WINDOWS"


def _additional_suite(unit, measured, points, stamp, *, windows, fixed_path=None):
    """Reuse the original policy, costs and disjoint, separately executed splits."""
    original = unit.research_loop_record["robustness_evidence"]
    policy = sl04.canonical_robustness_policy_v1()
    core._require(
        original["robustness_policy_digest"] == sl04.derive_robustness_policy_digest_v1(policy),
        "ROBUSTNESS_POLICY",
    )
    sl04.validate_canonical_robustness_evidence_v1(original)
    runs, metrics = _splits(measured)
    full = runs["full"]
    values = _returns(full).tolist()
    dimensions = {
        name: full["statistics"][name]["value"]
        for name in ("sharpe", "sortino", "profit_factor")
        if full["statistics"][name]["status"] == "COMPUTED"
    }
    dimensions.update(max_dd=sl04._max_dd(values), sample_size=len(values))
    core._require(
        original["experiment_id"] == measured["experiment_id"]
        and original["observations"]["returns"] == values
        and original["observations"]["split_metrics"] == metrics,
        "ROBUSTNESS_MEASUREMENT",
    )
    observations = dict(
        returns=values,
        split_metrics=metrics,
        metrics=dimensions,
    )
    if windows:
        # Fixed parameters throughout. Each reference ends before the next test begins.
        # This is not a re-optimization or a replacement for the native robustness record.
        observations["walk_forward_windows"] = [
            dict(
                train_sharpe=metrics[left]["sharpe"],
                test_sharpe=metrics[right]["sharpe"],
                sample_size=metrics[right]["sample_size"],
                selected_before=runs[left]["period_end"],
                test_start=runs[right]["period_start"],
            )
            for left, right in (("train", "validation"), ("validation", "holdout"))
        ]
    else:
        observations["rolling_holdout_returns"] = _returns(runs["holdout"]).tolist()
    # These are independently executed splits, not slices of a full equity curve.
    # No training trade can overlap holdout. Leave the entire validation interval
    # unused between the two runs for the embargo contrast (fixed parameters).
    train, test = metrics["train"], metrics["holdout"]
    if train["sharpe"] is not None and test["sharpe"] is not None:
        separated = dict(
            train_sharpe=train["sharpe"],
            test_sharpe=test["sharpe"],
            sample_size=min(train["sample_size"], test["sample_size"]),
        )
        if runs["validation"]["return_observations"] > 0:
            observations["embargo"] = dict(
                separated, embargo_bars=runs["validation"]["return_observations"]
            )
        observations["purged_split"] = dict(separated, purge_bars=0, disjoint_runs=True)
    if len(points) > 1:
        center = next(
            p for p in points if p["fast_window"] == measured["parameters"]["fast_window"]
        )
        core._require(center["sharpe"] == dimensions.get("sharpe"), "PARAMETER_CENTER")
        observations["parameter_sensitivity"] = dict(center=center, points=points)
    original = sl04.canonical_record_payload(original)
    if fixed_path is not None:
        # Only the offline, independently reconstructed path may supply the
        # remaining dimensions. Never fill gaps in a historical summary.
        core._require(
            windows
            and len(points) > 1
            and fixed_path == original["observations"]
            and all(fixed_path.get(k) == v for k, v in observations.items() if k != "metrics")
            and all(fixed_path["metrics"].get(k) == v for k, v in dimensions.items()),
            "FIXED_PATH_MISMATCH",
        )
        observations = fixed_path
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
        and (
            challenger.get("preferred_challenger_experiment_id") == eid
            or (
                "comparison_inputs" not in challenger
                and list(challenger["challenger_experiment_ids"]) == [eid]
            )
        )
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


def _panel_pairs(packets, stamp):
    """Replay the holdout from native packets independently of supplemental SL04 tests."""
    entries = []
    for executed, measured in packets:
        unit = executed.next_meta_input
        loop = unit.research_loop_record
        core._require(
            loop["selected_experiment_id"]
            == measured["experiment_id"]
            == loop["experiment_record"]["experiment_id"]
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
                core._require(math.isfinite(row["covariance"]), "COVARIANCE")
                if left.nunique() > 1 and right.nunique() > 1:
                    row["correlation"] = float(left.corr(right))
                    core._require(math.isfinite(row["correlation"]), "CORRELATION")
        else:
            comparable = False
        pairs.append(row)
    return entries, pairs, comparable


def measured_panel(packets, stamp, *, windows=True):
    """One historical window. Pairs are research variants, never two actual slot accounts."""
    from src.experiments.scheduled_research_family_v1 import PREFIX

    packets = list(packets)
    refs = {getattr(x, "evidence", {}).get("provider_ref", "") for x, _ in packets}
    fixed = any(r.startswith(PREFIX) for r in refs)
    if fixed:
        core._require(windows and len(refs) == 1 and len(packets) == 3, "FIXED_FAMILY")
    entries, pairs, comparable = _panel_pairs(packets, stamp)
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
        if fixed:
            original = sl04.canonical_record_payload(loop["robustness_evidence"])
            extended = _additional_suite(
                unit, measured, points, stamp, windows=windows, fixed_path=original["observations"]
            )
        else:
            extended = _additional_suite(unit, measured, points, stamp, windows=windows)
        splits, split_metrics = _splits(measured)
        test = splits["holdout"]
        trials.append(
            dict(
                experiment_id=measured["experiment_id"],
                shadow_question=_shadow_question(loop, measured, extended),
                holdout=dict(
                    parameters=dict(measured["parameters"]),
                    start=test["period_start"],
                    end=test["period_end"],
                    sharpe=split_metrics["holdout"]["sharpe"],
                    max_drawdown=test["statistics"]["max_drawdown"]["value"],
                    total_return=test["statistics"]["total_return"]["value"],
                    observations=split_metrics["holdout"]["sample_size"],
                ),
                native_robustness=loop["robustness_evidence"]["aggregate_status"],
                champion_comparison=loop["comparison_result"]["overall_comparability"],
                challenger=loop["challenger_report"]["overall_status"]
                if loop["challenger_report"]
                else None,
                funding_effect=measured["funding_effect_in_equity"],
                failures=[r["failure_record_id"] for r in loop["failure_records"]],
                supplemental=extended,
                missing_metrics=sorted(
                    n
                    for n, metric in extended["evidence_dimensions"].items()
                    if metric["status"] == sl04.DIMENSION_MISSING
                ),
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
    from src.experiments.canonical_experiment_memory_store_v1 import (
        CanonicalExperimentMemoryStoreV1,
    )

    # The panel lives one level above the run workspace. Resolve its one
    # learning export and validate every trial before writing the first failure.
    store = CanonicalFailureMemoryStoreV1(core._safe(work, "panel-failures"))
    pending = {}
    learning = None
    for trial in panel["trials"]:
        eid = trial["experiment_id"]
        extended = trial["supplemental"]
        ref = extended["experiment_identity"]["parent_lineage"]["parent_lineage_ref"]
        match = re.fullmatch(r"ddo-learning-evidence:sha256:([a-f0-9]{64})", ref or "")
        core._require(match and learning in (None, ref) and eid not in pending, "PANEL_EXPORT")
        learning = ref
        run = core._safe(core._safe(work, "offline-ddo-research"), match.group(1))
        parent = CanonicalExperimentMemoryStoreV1(core._safe(run, "experiments")).get(eid)
        question = trial["shadow_question"]
        core._require(
            extended["experiment_id"] == question["experiment_id"] == eid
            and question["memory"] == parent["integrity"]["content_sha256"]
            and extended["experiment_identity"] == parent["experiment_identity"],
            "PANEL_PARENT",
        )
        records = sl04.build_failure_records_for_failed_gates_v1(extended, experiment_record=parent)
        pending[eid] = [
            record
            for gate, record in zip(extended["failed_gates"], records, strict=True)
            if gate not in trial["original_failed_gates"]
        ]
    result = {}
    for eid, records in pending.items():
        new = []
        for record in records:
            if not verify:
                store.append(record)
            saved = store.get(record["failure_record_id"])
            core._require(saved == record, "PANEL_FAILURE")
            new.append(saved)
        result[eid] = tuple(new)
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
    packets, panel, stamp, *, panel_at=None, observations=None, policy=None, observation_digest=None
):
    """SL09 evaluates research variants, never interprets unrelated slot balances as weights."""
    from dataclasses import asdict
    from src.experiments import canonical_portfolio_learning_v1 as owner
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    if observations is None and policy is None and observation_digest is None:
        return dict(status="UNBOUND_ALLOCATION_POLICY_AND_MEMBER_OBSERVATIONS", authority="NONE")
    core._require(
        observations is not None
        and type(policy) is owner.PortfolioPolicyV1
        and (panel_at is None or core._utc(panel_at) <= core._utc(stamp))
        and digest_v1(panel)
        == digest_v1(
            measured_panel(
                packets, stamp if panel_at is None else panel_at, windows=_has_windows(panel)
            )
        )
        and observation_digest
        == digest_v1(
            dict(panel=digest_v1(panel), observations=observations, policy=asdict(policy))
        ),
        "PORTFOLIO_OBSERVATIONS",
    )
    core._require(
        len(packets) >= 2
        and set(observations)
        == {
            "members",
            "diversification",
            "concentration",
            "portfolio_drawdown",
            "turnover",
            "capacity",
            "allocation_stability",
        }
        and len(observations["members"]) == len(packets)
        and set(observations["members"]) == {m["experiment_id"] for _, m in packets},
        "PORTFOLIO_MEMBERS",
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
        core._require(
            set(x)
            == {
                "strategy_layer",
                "weight",
                "marginal_risk",
                "risk_contribution",
                "fee_drag",
                "slippage",
            }
            and set(x["strategy_layer"]) == set(owner.STRATEGY_LAYER_FIELDS),
            "PORTFOLIO_MEMBER",
        )
        members.append(
            owner.PortfolioMemberV1(
                candidate=_candidate(unit),
                strategy_layer=owner.StrategyLayerObservationV1(**x["strategy_layer"]),
                **{name: value for name, value in x.items() if name != "strategy_layer"},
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
        **{name: value for name, value in observations.items() if name != "members"},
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


def _read_study(work, packets, chain, stamp, body):
    """Late SL08 / SL09 observations can inform review only. Never infer allocations."""
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
    from src.experiments.canonical_portfolio_learning_v1 import PortfolioPolicyV1

    core._require(
        body["chain"] == digest_v1(chain)
        and body["authority"] == "NONE"
        and body["learning"] == chain["learning_digest"]
        and core._utc(stamp) <= core._utc(body["known"]),
        "STUDY_SCOPE",
    )
    if body["kind"] == "regime":
        slices = tuple(core.sl08.RegimeSliceV1(**row) for row in body["data"])
        report = regime_review(
            work, body["known"], slices=slices, observation_digest=body["source"]
        )
    else:
        core._require(body["kind"] == "portfolio", "STUDY_KIND")
        data = body["data"]
        selected = [p for p in packets if p[1]["experiment_id"] in data["members"]]
        panel = measured_panel(selected, stamp, windows=_has_windows(chain["research_panel"]))
        report = portfolio_review(
            selected,
            panel,
            body["known"],
            panel_at=stamp,
            observations=data,
            policy=PortfolioPolicyV1(**body["policy"]),
            observation_digest=body["source"],
        )
    core._require(report["status"] == "OFFLINE_REVIEW", "STUDY_EVIDENCE")
    return dict(
        observation=body,
        review=report,
        source_authenticated=False,
        productive_apply_authorized=False,
        authority="NONE",
    )


def bind_study(work, *, kind, data, source_digest, known_at, policy=None):
    """Attach an explicitly pinned study to an immutable original. Never alter chain.json."""
    from dataclasses import asdict
    from src.experiments.canonical_research_prepared_execution_v1 import (
        digest_v1,
        publish_v1,
        read_v1,
    )
    from src.experiments.canonical_native_research_session_v1 import (
        NativeResearchExecutionArchiveV1,
    )
    from src.experiments.scheduled_learning_continuation_v1 import _sample

    chain = read_v1(core._safe(work, "chain.json"))
    windows = _has_windows(chain.get("research_panel"))
    sample = _sample(work)
    key = sample["learning_digest"]
    completed = read_v1(core._safe(work, f"completed/{key}.json"))
    root = core._safe(work, f"offline-ddo-research/{key}/native-archive")
    archive = NativeResearchExecutionArchiveV1(root)
    packets = [archive._read_packet(k) for k in completed["artifacts"]]
    stamp = completed["completed_utc"]
    core._require(
        core._utc(known_at) <= pd.Timestamp.now(tz="UTC")
        and chain["learning_digest"] == key == completed["learning_digest"]
        and digest_v1(chain["research_panel"])
        == digest_v1(measured_panel(packets, stamp, windows=windows))
        and kind in ("regime", "portfolio")
        and (policy is None) == (kind == "regime"),
        "STUDY_ORIGINAL",
    )
    body = dict(
        chain=digest_v1(chain),
        learning=key,
        kind=kind,
        source=source_digest,
        known=known_at,
        data=[asdict(r) for r in data] if kind == "regime" else data,
        policy=asdict(policy) if policy is not None else None,
        authority="NONE",
    )
    result = _read_study(work, packets, chain, stamp, body)
    path = core._safe(work, "core/" + kind + "-review.json")
    publish_v1(path, result)
    core._require(digest_v1(read_v1(path)) == digest_v1(result), "STUDY_SAVE")
    return result


def read_late_reviews(work, packets, chain, stamp, cutoff, pinned):
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1

    results = {}
    for kind in ("regime", "portfolio"):
        path = core._safe(work, "core/" + kind + "-review.json")
        if (pinned is not None and kind not in pinned) or (pinned is None and not path.exists()):
            continue
        row = read_v1(path)
        body = row["observation"]
        if core._utc(body["known"]) >= cutoff and pinned is None:
            continue
        core._require(
            body["kind"] == kind
            and core._utc(body["known"]) < cutoff
            and digest_v1(_read_study(work, packets, chain, stamp, body)) == digest_v1(row),
            "STUDY_CHANGED",
        )
        results[kind] = dict(
            digest=digest_v1(row),
            known=body["known"],
            source=body["source"],
            status=row["review"]["status"],
            source_authenticated=False,
            authority="NONE",
        )
    core._require(pinned is None or results == pinned, "PINNED_STUDIES")
    return results
