"""Chronological research feedback. No grants, parameter writes or new market truth."""

from itertools import combinations
import math

from src.experiments import scheduled_core_learning_v1 as core
from src.experiments import scheduled_learning_feedback_v1 as routes
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1

_require, _utc, _safe = core._require, core._utc, core._safe

QUESTION = "DOES_PREVIOUS_CORE_CONTEXT_PREDICT_NEXT_HOLDOUT_SHARPE_ORDER"
SCHEMA = "scheduled_optimization_representation.v1"


def _pairs(panel):
    """Use only the intersection of exact configurations, not the order of selection."""
    trials = {t["experiment_id"]: t["holdout"] for t in panel["trials"]}
    eligible = {
        frozenset((p["left"], p["right"]))
        for p in panel["holdout_pairs"]
        if p["status"] == "COMPARABLE"
    }
    pairs = {}
    for a, b in combinations(sorted(trials, key=lambda e: digest_v1(trials[e]["parameters"])), 2):
        x, y = trials[a], trials[b]
        if frozenset((a, b)) not in eligible or None in (x["sharpe"], y["sharpe"]):
            continue
        _require(
            all(x[k] == y[k] for k in ("start", "end", "observations"))
            and x["parameters"] != y["parameters"]
            and all(math.isfinite(z["sharpe"]) for z in (x, y)),
            "PAIR_BASIS",
        )
        params = [x["parameters"], y["parameters"]]
        pairs[digest_v1(params)] = dict(
            parameters=params,
            experiments=[a, b],
            scores=[x["sharpe"], y["sharpe"]],
            value=int(y["sharpe"] > x["sharpe"]) if y["sharpe"] != x["sharpe"] else None,
            start=x["start"],
            end=x["end"],
            observations=x["observations"],
        )
    return pairs


def _evidence(row, older):
    # A decision is later than its own historical bars. It may explain ONLY
    # the subsequent window. Never label the same window with today's context.
    earlier = [r for r in older if _utc(r["completed"]) < _utc(row["start"])]
    if not earlier:
        return None
    return max(earlier, key=lambda r: _utc(r["completed"]))


def _transition(feature, target, key):
    return dict(
        context=feature["context"],
        value=target["pairs"][key]["value"],
        source=feature["digest"],
        experiment=target["pairs"][key]["experiments"],
        observed=target["digest"],
    )


def _contrast(key, current, previous, earlier):
    from src.experiments.scheduled_learning_continuation_v1 import _fit, _score

    pair = current["pairs"][key]
    source = previous["forecasts"].get(key) if previous else None
    measurement = None
    if source and previous["row"]["context"]:
        test = _transition(previous["row"], current, key)
        measurement = _score(source, test)
        if measurement:
            measurement.update(
                transition=test,
                parameters=pair["parameters"],
                optimizer=current["optimizer"],
                receipt=current["receipt"],
                holdout=[pair["start"], pair["end"]],
            )
    answers = []
    if measurement and source["next_hypothesis"]["plan_identity"]:
        answers.append(
            dict(
                plan_identity=source["next_hypothesis"]["plan_identity"],
                source_plan=digest_v1(source),
                observed=current["digest"],
                observed_pair=pair["experiments"],
                measured=measurement["observed"],
                pooled_minus_context=measurement["baseline_brier"] - measurement["brier"],
                stage_retests=measurement["rechecked"],
                authority="NONE",
            )
        )
    rows = []
    for i, target in enumerate([*earlier, current]):
        feature = _evidence(target, earlier[:i])
        if feature and key in target["pairs"] and key in feature["pairs"]:
            rows.append(_transition(feature, target, key))
    model = _fit(rows)
    sample = dict(
        scope=dict(group=current["scope"], parameters=pair["parameters"]),
        experiment=pair["experiments"][1],
        pair=pair,
        context=current["context"],
        source=current["digest"],
        training=digest_v1(rows),
    )
    review = routes.representation(
        sample,
        measurement,
        answers,
        question=QUESTION,
        pattern="MEASURED_OPTIMIZATION_HOLDOUT_ORDER_BRIER",
        schema=SCHEMA,
    )
    return dict(
        model=model,
        measurement=measurement,
        frozen_at=current["completed"],
        representation=review,
        next_hypothesis=dict(
            question=QUESTION,
            parameters=pair["parameters"],
            plan_identity=(review["plan"] or {}).get("plan_identity"),
            prior=current["digest"],
            recheck_stages=review["recheck_stages"],
            training=sample["training"],
        ),
    )


def _walk_forward(rows):
    """The earlier ranking is frozen before the later dataset starts."""
    from src.backtest.walkforward import _select_best_candidate
    from src.experiments import canonical_robustness_suite_v1 as owner

    windows = []
    for i, test in enumerate(rows):
        fit = _evidence(test, rows[:i])
        if fit is None or not fit["grid"] or set(fit["grid"]) != set(test["grid"]):
            continue

        def ranking(entry):
            return tuple(entry[k] for k in ("sharpe", "max_drawdown", "total_return"))

        if any(None in ranking(x) for r in (fit, test) for x in r["grid"].values()):
            continue
        # The owner breaks exact ties by the original grid order, not a hash.
        ordered = fit["order"]
        index, train_score, _, _, params = _select_best_candidate(
            [
                (i, *ranking(fit["grid"][k]), fit["grid"][k]["parameters"])
                for i, k in enumerate(ordered)
            ]
        )
        holdout = test["grid"][ordered[index]]
        _require(
            params == holdout["parameters"] and _utc(fit["completed"]) < _utc(holdout["start"]),
            "WALK_FORWARD_SCOPE",
        )
        windows.append(
            dict(
                parameters=params,
                train_sharpe=train_score,
                test_sharpe=holdout["sharpe"],
                sample_size=holdout["observations"],
                selected_before=fit["completed"],
                test_start=holdout["start"],
                training_digest=fit["digest"],
                test_digest=test["digest"],
                experiment=holdout["experiment_id"],
            )
        )
    assessment = owner._eval_walk_forward(
        dict(walk_forward_windows=windows), owner.canonical_robustness_policy_v1()
    )
    return dict(
        windows=windows,
        evaluation=assessment,
        scope="RESEARCH_SELECTION_PROCEDURE_ONLY",
        productive_apply_authorized=False,
    )


def optimization_return(sample, job, panel, review, stamp):
    """Return each measured comparison to the learning recipient after GVEF."""
    prior = [p["optimization_return"] for p in job["history"]]
    earlier = [p["row"] for p in prior]
    gvef = review["gvef"] or {}
    trials = panel["trials"]
    pairs = _pairs(panel) if gvef.get("action") == "SEARCH_ONCE" else {}
    grid = {}
    if len(trials) > 1 and len(pairs) == len(trials) * (len(trials) - 1) // 2:
        grid = {
            digest_v1(t["holdout"]["parameters"]): dict(
                **t["holdout"], experiment_id=t["experiment_id"]
            )
            for t in trials
        }
        _require(len(grid) == len(trials), "DUPLICATE_GRID")
    fields = dict(
        scope=digest_v1(sample["scope"]),
        case=sample["case"],
        context=sample["context"],
        source=sample["learning_digest"],
        optimizer=digest_v1(review),
        receipt=gvef.get("system_receipt"),
        start=job["market_start"],
        completed=stamp,
        pairs=pairs,
        grid=grid,
        order=list(grid),
    )
    row = dict(**fields, digest=digest_v1(fields))
    _require(
        review["learning_digest"] == row["source"]
        and all(
            x["scope"] == row["scope"]
            and _utc(x["completed"]) < _utc(row["start"])
            and x["digest"] == digest_v1({k: v for k, v in x.items() if k != "digest"})
            for x in earlier
        )
        and all(
            _utc(row["start"]) <= _utc(p["start"]) < _utc(p["end"]) < _utc(stamp)
            for p in row["pairs"].values()
        ),
        "OPTIMIZATION_RETURN_TIME",
    )
    previous = max(prior, key=lambda p: _utc(p["row"]["completed"])) if prior else None
    forecasts = {k: _contrast(k, row, previous, earlier) for k in row["pairs"]}
    return dict(
        schema=SCHEMA,
        row=row,
        forecasts=forecasts,
        walk_forward=_walk_forward([*earlier, row]),
        authority="NONE",
        metric="ENGINE_HOLDOUT_SHARPE_ORDER",
        economic_acceptance=False,
        productive_apply_authorized=False,
    )


def _market_plan(base, data, key, stamp):
    """Cold rejoin by original timing, contract and target. No trading attribution."""
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        market_ols_next_forecast_v1 as ols,
        independent_market_forecast_measurement_v1 as calibration,
        incremental_information_set_v1 as info,
        phase_22_paired_market_research_v1 as paired,
    )
    from src.meta.learning_loop.paired_market_representation_meta_v1 import (
        route_paired_market_representation_v1,
    )

    def locator(job):
        return dict(store_root=_safe(base, "evidence"), job_key=job)

    models = _safe(base, "models")
    binding = data["binding"]
    forecast = ols.read_market_model_forecast_v1(model_store_root=models, **locator(key))
    packet = calibration.read_independent_market_calibration_v1(**locator(key))
    frozen = forecast["frozen"]
    provider = forecast["provider"]
    observed = packet["measurement_inputs"]["market_observation"]
    request = observed["request"]
    identity = request["market_identity"]
    decision = _utc(binding["measurement"]["decision_at"])
    start = _utc(request["horizon_start_time_utc"])
    acknowledged = packet["calibration_ack"]
    parent = ols.read_market_ols_model_v1(model_store_root=models, model_ref=provider["model_ref"])
    plan = parent["request"]
    context = frozen["context_package"]
    _require(
        frozen == packet["frozen"]
        and identity["instrument_ref"] == binding["instrument"]
        and identity["native_instrument_ref"] == binding["native"]
        and request["source_kind"] == "RECORDED_PUBLIC_MD"
        and request["n_bars"] == 2
        and request["o4_interval_id"] == "PT1H"
        and request["price_family"] == "MARK_PRICE"
        and _utc(plan["trained_as_of"])
        <= _utc(plan["available_at"])
        <= _utc(frozen["forecast_evidence"]["forecast_created_at_utc"])
        <= decision
        <= start
        == decision.ceil("h")
        and _utc(context["as_of"]) <= decision
        and _utc(observed["evaluated_at_utc"]) <= _utc(stamp)
        and _utc(binding["known_at"]) <= _utc(stamp),
        "PARALLEL_MARKET_BINDING",
    )
    # Replay the original triad, not only the wrapper hashes.
    _, _, _, verification, research = calibration._prepare(frozen, observed)
    _require(
        verification == packet["original_record"]["calibration_evidence"]
        and research == packet["original_record"]["research_evidence"],
        "MARKET_TRIAD",
    )
    realized = observed["measurement"]["log_return"]
    mean = provider["computed_payload"]["mean_return"]
    error = acknowledged["calibration_result"]["error"]
    _require(math.isfinite(error) and error == realized - mean, "MARKET_ERROR")
    outcome = data["outcome"]
    if outcome["kind"] == "SHADOW_COUNTERFACTUAL":
        _require(
            start == _utc(outcome["horizon_start"])
            and _utc(outcome["horizon_end"])
            == _utc(observed["measurement"]["bar_close_times_utc"][-1])
            and outcome["log_return"] == realized,
            "MARKET_O4_CONFLICT",
        )
    direction = core._direction(data["original"].get("composition") or {})
    quality = None
    if direction and realized != 0:
        quality = core.sl08.evaluate_direction_forecast_v1(
            direction,
            "bull" if realized > 0 else "bear",
            core._z(decision),
            core._z(_utc(data["original"]["label_as_of"])),
            core._z(_utc(observed["evaluated_at_utc"])),
        )
    jobs = [locator(t["job_key"]) for t in plan["samples"]]
    _require(_utc(plan["trained_as_of"]) < _utc(context["as_of"]), "PAIR_TRAINING_CLOCK")
    args = dict(
        fit_jobs=jobs,
        holdout_jobs=[locator(key)],
        fit_cutoff_utc=context["as_of"],
        evaluated_at_utc=stamp,
        validation_fraction=plan["policy"]["validation_fraction"],
    )
    comparison = paired.compare_paired_market_b1_to_b0_v1(**args)
    routed = route_paired_market_representation_v1(stored_comparison=comparison, **args)
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        phase_22_incremental_research_evidence_v1 as incremental,
    )

    # Stage admission uses the actual sample interval. The paired numeric
    # comparison above is separate. Never substitute the plane's demo defaults.
    stages = incremental.run_phase_22_incremental_research_closure_v1(
        stage_requests=[
            incremental.IncrementalStageResearchRequestV1(
                stage_id=stage,
                source_market_context=context["market_context"],
                horizon_identity=comparison["target_contract"],
                feature_versions=context["market_context"]["feature_versions"],
                provenance_refs=(
                    context["exact_content_digest"],
                    comparison["exact_content_digest"],
                ),
                sample_range=dict(start=plan["samples"][0]["context_as_of"], end=stamp),
                split_definition=dict(
                    kind="TIME_ORDERED_HOLDOUT",
                    cutoff=context["as_of"],
                    fit_count=len(jobs),
                    holdout_count=1,
                ),
            )
            for stage in info.STAGE_CHAIN
        ]
    )
    coverage = {}
    for stage in info.STAGE_CHAIN:
        missing = sorted(
            f
            for f in info.included_context_families_v1(stage)
            if context["market_context"][info.FAMILY_TO_CONTEXT_FIELD[f]]["presence"] != "PRESENT"
        )
        coverage[stage] = dict(predecessor=info.predecessor_stage_id_v1(stage), missing=missing)
    for row in stages["stage_results"]:
        coverage[row["stage_id"]].update(
            information_set=row["information_set"]["information_set_id"],
            disposition=row["research_disposition"],
        )
    coverage["B5"]["admission"] = info.census_true_l2_research_substrate_v1()["b5_status"]
    return (
        dict(
            schema="scheduled_parallel_market.v1",
            decision=binding["decision"],
            admission=data["admission"],
            learning_digest=data["learning_digest"],
            source=binding["source_digest"],
            job_key=key,
            evaluated=stamp,
            parent=parent["model_ref"],
            model_digest=parent["exact_content_digest"],
            forecast=frozen["exact_content_digest"],
            calibration=acknowledged["exact_content_digest"],
            context=context["exact_content_digest"],
            coverage=coverage,
            observation=observed["exact_content_digest"],
            target=request,
            numbers=dict(**provider["computed_payload"], realized_log_return=realized, error=error),
            direction_review=quality,
            comparison=comparison,
            representation=routed,
            observation_only=True,
            decision_consumption_proven=False,
            productive_apply_authorized=False,
            authority="NONE",
        ),
        plan,
        [*jobs, locator(key)],
    )


def _market_roles(base, jobs, slot, *, register):
    """Keep each realized mark bar in one population, including model ancestors."""
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.forecast_measurement_integration_v1 import (
        read_frozen_market_forecast_v1,
    )
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.offline_recorded_market_replay_v1 import (
        recorded_market_target_from_frozen_v1,
    )

    requests = []
    for index, locator in enumerate(jobs):
        frozen = read_frozen_market_forecast_v1(**locator)
        request = recorded_market_target_from_frozen_v1(frozen)["market_request"]
        role = "VALIDATION" if slot == 4 and index == len(jobs) - 1 else "DEVELOPMENT"
        requests.append((request, role))
    _bar_roles(base, requests, register=register)


def _bar_roles(base, requests, *, register):
    """Same hour identity for target windows and self-supervised context."""
    from datetime import timedelta
    from src.experiments.canonical_research_prepared_execution_v1 import publish_v1

    claims = {}
    for request, role in requests:
        _require(role in ("DEVELOPMENT", "VALIDATION"), "MARKET_ROLE")
        identity = request["market_identity"]
        start = _utc(request["horizon_start_time_utc"])
        _require(
            start == start.floor("h")
            and request["o4_interval_id"] == "PT1H"
            and request["n_bars"] == 2,
            "MARKET_ROLE_INTERVAL",
        )
        for hour in range(2):
            bar = dict(
                instrument=identity["instrument_ref"],
                native=identity["native_instrument_ref"],
                family=request["price_family"],
                opened=core._z(start + timedelta(hours=hour)),
            )
            path = _safe(base, "roles/" + digest_v1(bar) + ".json")
            claim = dict(bar=bar, role=role, authority="NONE")
            _require(path not in claims or claims[path] == claim, "MARKET_ROLE_OVERLAP")
            claims[path] = claim
    for path, claim in claims.items():
        if path.exists() or not register:
            _require(read_v1(path) == claim, "MARKET_ROLE_CONFLICT")
    if register:
        for path, claim in sorted(claims.items()):
            publish_v1(path, claim)
            _require(read_v1(path) == claim, "MARKET_ROLE_CHANGED")


def bind_market_study(work, job_key, *, evaluated_at):
    """Explicit local intake after the outcome. Fit a new offline version only."""
    from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        market_ols_next_forecast_v1 as ols,
    )
    from src.experiments.scheduled_learning_continuation_v1 import _sample
    import pandas as pd

    sample = _sample(work)
    _require(sample["scope"]["slot"] in (1, 2), "MARKET_DEVELOPMENT_ONLY")
    _require(
        _utc(evaluated_at) <= pd.Timestamp.now(tz="UTC")
        and _utc(sample["created_at"]) <= _utc(evaluated_at),
        "MARKET_STUDY_CLOCK",
    )
    data = read_v1(_safe(work, "core/observation.json"))
    base = _safe(work.parents[2], "market-research-v1")
    review, plan, jobs = _market_plan(base, data, job_key, evaluated_at)
    _market_roles(base, jobs, sample["scope"]["slot"], register=True)
    child = ols.train_market_ols_model_v1(
        model_store_root=_safe(base, "models"),
        evidence_jobs=jobs,
        features=plan["features"],
        policy=plan["policy"],
        trained_as_of=evaluated_at,
        available_at=evaluated_at,
        parent_model_ref=review["parent"],
    )
    row = dict(**review, child=child["model_ref"], child_digest=child["exact_content_digest"])
    publish_v1(_safe(work, "core/market-study.json"), row)
    return _market_readback(work, row)


def _market_readback(work, stored):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        market_ols_next_forecast_v1 as ols,
    )

    base = _safe(work.parents[2], "market-research-v1")
    data = read_v1(_safe(work, "core/observation.json"))
    expected, plan, jobs = _market_plan(base, data, stored["job_key"], stored["evaluated"])
    child = ols.read_market_ols_model_v1(
        model_store_root=_safe(base, "models"), model_ref=stored["child"]
    )
    _market_roles(base, jobs, data["binding"]["slot"], register=False)
    request = child["request"]
    _require(
        digest_v1(stored)
        == digest_v1(
            dict(**expected, child=child["model_ref"], child_digest=child["exact_content_digest"])
        )
        and request["parent_model_ref"] == expected["parent"]
        and request["available_at"] == request["trained_as_of"] == stored["evaluated"]
        and request["samples"][:-1] == plan["samples"]
        and [s["job_key"] for s in request["samples"]] == [j["job_key"] for j in jobs],
        "MARKET_STUDY_CHANGED",
    )
    return dict(
        digest=digest_v1(stored),
        child=child["model_ref"],
        parent=expected["parent"],
        measurement=expected["numbers"],
        coverage=expected["coverage"],
        direction=expected["direction_review"],
        representation=expected["representation"]["status"],
        next_plan=expected["representation"]["research_plan"],
        authority="NONE",
    )


def prior_market(work, cutoff, pinned):
    path = _safe(work, "core/market-study.json")
    if pinned is False or (pinned is None and not path.exists()):
        return None
    stored = read_v1(path)
    if _utc(stored["evaluated"]) >= cutoff:
        _require(pinned is None, "MARKET_STUDY_LATE")
        return None
    row = _market_readback(work, stored)
    _require(pinned is None or pinned == row, "MARKET_PIN")
    return row


def forecast_next_market(
    work,
    *,
    archive,
    bar_open_utc,
    observed_at,
    context_policy,
    market_request,
    forecast_created_at,
    attempt_generation,
):
    """The recorded-mark research producer consumes only the verified child."""
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.offline_recorded_market_replay_v1 import (
        forecast_from_recorded_market_context_v1,
    )
    from src.experiments.scheduled_learning_continuation_v1 import _sample

    _sample(work)
    prior = prior_market(work, _utc(observed_at), None)
    _require(prior is not None, "NO_PRIOR_MARKET")
    base = _safe(work.parents[2], "market-research-v1")
    return forecast_from_recorded_market_context_v1(
        archive=archive,
        bar_open_utc=bar_open_utc,
        observed_at=observed_at,
        context_policy=context_policy,
        model_store_root=_safe(base, "models"),
        model_ref=prior["child"],
        store_root=_safe(base, "evidence"),
        market_request=market_request,
        forecast_created_at=forecast_created_at,
        attempt_generation=attempt_generation,
    )


def bind_safety_review(work, *, review, context, **proof):
    """Separate DDO ledger, never a strategy sample or a replacement for the gate."""
    from dataclasses import asdict
    from datetime import datetime, timezone
    from src.experiments.offline_killswitch_learning_v1 import _read, admit_offline_killswitch_v1
    from src.experiments.scheduled_learning_continuation_v1 import _sample
    from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
    from src.learning.deterministic_decision_outcome_v0.optimization_provenance_eligibility_v1 import (
        evaluate_optimization_provenance_eligibility_v1,
    )

    sample = _sample(work)
    data = read_v1(_safe(work, "core/observation.json"))
    b = data["binding"]
    original = data["original"]
    fields = original.get("policy_input")
    _require(
        fields
        and b["session"] == review.session_id
        and _utc(proof["evaluation_time_utc"]) <= datetime.now(timezone.utc)
        and review.config_hash == data["config"]
        and sample["scope"]["git_sha"] == review.repository_sha
        and original["decision_refs"]["cycle_id"]
        == f"{review.session_id}:cycle:{review.cycle_index}"
        and _utc(review.decision_time_utc) == _utc(sample["decision_at"])
        and all(
            fields[k] == getattr(context, k).value
            for k in ("safety_mode", "trading_gate", "position_state", "reconciliation_state")
        )
        and fields["safety_exit_signal"] == asdict(context.safety_exit_signal),
        "SAFETY_SOURCE",
    )
    result = admit_offline_killswitch_v1(
        _safe(work, "core/safety"), review=review, context=context, **proof
    )
    evidence = result["learning_evidence"]

    manifest_path = _safe(work, result["manifest_path"])
    _require(manifest_path.parent.parent == work / "core/safety", "SAFETY_DIRECTORY")
    manifest = _read(manifest_path, "offline_kill_switch_case_v1")
    _require(
        result["external_effect_authorized"] is False
        and not evaluate_optimization_provenance_eligibility_v1(evidence).admitted,
        "SAFETY_AUTHORITY",
    )
    row = dict(
        decision=sample["decision"],
        source=sample["source"],
        review=review.digest(),
        learning_digest=sample["learning_digest"],
        safety_digest=evidence["content_hash"],
        export=evidence,
        state_digest=result["learning_state_record"]["content_hash"],
        attribution_digest=result["attribution"]["content_hash"],
        manifest_digest=digest_v1(manifest),
        classification=result["attribution"]["kill_switch_correctness"],
        observed_gate=fields["trading_gate"],
        blocked_in_replay=context.killswitch_blocked,
        original_kill_state_proven=False,
        can_mutate_safety=False,
        authority="NONE",
    )
    from src.learning import stunde_null_protection_review_v1 as protection

    protection.retain_reference(work, proof["reference_snapshot"])
    path = _safe(work, "core/safety-review.json")
    publish_v1(path, row)
    _require(read_v1(path) == row, "SAFETY_READBACK")
    return row
