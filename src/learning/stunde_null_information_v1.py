"""06c. Read-only context coverage, paired stage research and a separate age study."""

import math

from scripts.ops import scheduled_learning_economics_v1 as economics
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.scheduled_core_learning_v1 import _safe, _utc
from src.learning import stunde_null_forecast_v1 as forecast
from src.learning import stunde_null_ols_v1 as lineage
from src.learning import stunde_null_v1 as start
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
    incremental_information_set_v1 as info,
    phase_22_paired_market_research_v1 as paired,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    digest_v1 as digest,
    validate_seal_v1,
)

VERSION = "stunde_null_information.v1"
# One existing materialized scalar per additional family. No inferred fallback.
EXTRA = {
    "B2": "basis_log_mark_over_index",
    "B3": "relative_return_1bar",
    "B4": "volatility_estimate",
}


def _check(ok, reason):
    if not ok:
        raise ValueError("INFORMATION_" + reason)


def _result(**fields):
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            independent_quality_proven=False,
            distribution_calibration_proven=False,
            decision_consumption_proven=False,
            productive_apply_authorized=False,
            **fields,
        )
    )


def _projection(context, contract, stage, parents):
    families = info.included_context_families_v1(stage)
    required = sorted(families)
    present = [
        k for k in required if context[info.FAMILY_TO_CONTEXT_FIELD[k]]["presence"] == "PRESENT"
    ]
    missing = sorted(families - set(present))
    versions = context["feature_versions"]
    names = [k.lower() for k in required]
    spec = info.build_incremental_information_set_v1(
        info.IncrementalInformationSetRequestV1(
            stage_id=stage,
            horizon_identity=contract,
            feature_versions={k: versions[k] for k in names if k in versions},
            provenance_refs=parents,
            microstructure_kind=paired.MICROSTRUCTURE_KIND_PROXY_OHLCV
            if stage in ("B1", "B2", "B3", "B4")
            else None,
        )
    )
    proof = dict(
        stage=stage,
        previous=info.predecessor_stage_id_v1(stage),
        present=present,
        missing=missing,
        information_set=spec["information_set_id"],
    )
    if stage == "B5":
        census = dict(info.census_true_l2_research_substrate_v1())
        _check(
            census["b5_status"]
            == info.TrueL2AdmissibilityStatus.DEFERRED_NOT_CURRENTLY_ADMISSIBLE.value,
            "REVIEW_L2_OWNER",
        )
        return dict(
            proof, status="B5_DEFERRED_NOT_ADMISSIBLE", census=census, true_l2_admitted=False
        )
    if missing:
        return dict(proof, status="SOURCE_MISSING_REQUIRED_FAMILY")
    _check(all(k in versions for k in names), "FEATURE_VERSION")
    projected = info.project_market_context_to_stage_v1(
        context, stage_id=stage, information_set_id=spec["information_set_id"]
    )
    return dict(proof, status="PROJECTED", projection=projected["context_id"])


def coverage(base, prior, *, forecast_pin):
    """No measurement input. Preserve omissions at the original forecast clock."""
    forecast.attribution._offline()
    f = read(prior, forecast_pin)
    _check(f["schema"] == forecast.VERSION and f["authority"] == "NONE", "FORECAST")
    frozen = forecast.fc.recorded.read_frozen_market_forecast_v1(
        store_root=_safe(base, "evidence"), job_key=f["job"]
    )
    context = paired.replay_admitted_market_context_v1(frozen["context_package"])
    req = forecast.fc.recorded.recorded_market_target_from_frozen_v1(frozen)["market_request"]
    _check(
        frozen["exact_content_digest"] == f["frozen"]
        and req == f["request"]
        and context["exact_content_digest"] == f["context"]
        and context["context_status"] == "VALID"
        and _utc(context["as_of"]) == _utc(f["issued"]) < _utc(req["horizon_start_time_utc"]),
        "BINDING",
    )
    contract = lineage.ols._target_contract(req)
    stages = [
        _projection(context["market_context"], contract, s, (f["frozen"],))
        for s in info.STAGE_CHAIN
    ]
    return _result(
        session=f["scope"]["session"],
        forecast=forecast_pin,
        context=f["context"],
        issued=f["issued"],
        contract=digest(contract),
        stages=stages,
    )


def _case(base, row, target, cut, end):
    slot = 1 if row["split"] == "FIT" else 4
    frozen, obs, _, _ = lineage._calibrated(base, row["job_key"], slot)
    ctx = paired.replay_admitted_market_context_v1(frozen["context_package"])
    req = obs["request"]
    available = _utc(obs["evaluated_at_utc"])
    clock = _utc(ctx["as_of"])
    _check(
        ctx["context_status"] == "VALID"
        and ctx["exact_content_digest"] == row["context_digest"]
        and frozen["exact_content_digest"] == row["frozen_digest"]
        and obs["exact_content_digest"] == row["observation_digest"]
        and obs["measurement"]["actual_outcome_ref"] == row["actual_outcome_ref"]
        and obs["measurement"]["log_return"] == row[paired.TARGET]
        and obs["evaluated_at_utc"] == row["label_available_at"]
        and dict(target, horizon_start_time_utc=req["horizon_start_time_utc"]) == req
        and clock
        <= _utc(frozen["forecast_evidence"]["forecast_created_at_utc"])
        <= _utc(req["horizon_start_time_utc"])
        and row["context_as_of"]
        == paired.instant_v1(ctx["as_of"]).isoformat(timespec="microseconds")
        and _utc(req["horizon_start_time_utc"]) + forecast.HOUR * 2 <= available
        and (clock < cut and available <= cut if slot == 1 else cut <= clock and available <= end),
        "ORIGINAL",
    )
    return ctx


def _extra(ctx, stage, anchor):
    native = ctx["market_context"]
    (family,) = info.included_context_families_v1(stage) - info.included_context_families_v1(
        info.predecessor_stage_id_v1(stage)
    )
    values = ctx["derivations"][native[info.FAMILY_TO_CONTEXT_FIELD[family]]["state_ref"]]
    if stage == "B2" and values.get("basis_log_mark_over_index") is not None:
        clocks = {
            b["role"]: b["event_time"]
            for b in ctx["source_bindings"]
            if b["role"] in ("derivatives_mark", "derivatives_index")
        }
        _check(_utc(clocks["derivatives_mark"]) == _utc(clocks["derivatives_index"]), "BASIS_CLOCK")
    if stage == "B3":
        values = values["anchor_metrics"].get(anchor, {})
    value = values.get(EXTRA[stage])
    if value is None:
        return None
    numeric = float(value)
    _check(math.isfinite(numeric), "NUMBER")
    return numeric


def _score(rows, n, features, fraction, market):
    if n < max(4, len(features) + 2):
        return dict(status="FIT_BLOCKED", reason="INSUFFICIENT_DATA")
    fit = paired._fit(rows[:n], tuple(features), fraction, market)
    if fit["status"] != "CALIBRATION_CANDIDATE":
        return dict(status="FIT_BLOCKED", fit=fit)
    weights = fit["coefficients"]
    errors = []
    for row in rows[n:]:
        predicted = weights["intercept"] + sum(
            w * row["features"][k] for k, w in weights.items() if k != "intercept"
        )
        error = row[paired.TARGET] - predicted
        _check(math.isfinite(error), "ERROR")
        errors.append(error)
    return dict(
        status="MEASURED",
        fit=fit,
        errors=errors,
        rmse=math.sqrt(math.fsum(e * e for e in errors) / len(errors)),
    )


def compare(base, comparison, *, comparison_pin, anchor):
    """Extend a pinned B0/B1 comparison without changing its cohort, split or owner."""
    forecast.attribution._offline()
    evidence = validate_seal_v1(comparison, paired.SCHEMA)
    rows = evidence["cases"]
    _check(
        evidence["exact_content_digest"] == comparison_pin
        and evidence["authority"] == "NONE"
        and evidence["productive_apply_authorized"] is False
        and evidence["independent_quality_proven"] is False
        and len(rows) == evidence["declared_case_count"]
        and isinstance(anchor, str)
        and anchor,
        "COMPARISON",
    )
    if evidence["status"] != "MEASURED_CHRONOLOGICAL_HOLDOUT":
        _check(
            evidence["status"] in ("INSUFFICIENT_EVIDENCE", "FIT_BLOCKED")
            and evidence["stage_comparison"] is None,
            "STATE",
        )
        return _result(
            comparison=comparison_pin,
            status=evidence["status"],
            reason=evidence.get("reason"),
            cases=[r["status"] for r in rows],
            stages={},
        )
    n = sum(r["split"] == "FIT" for r in rows)
    cut, end = map(_utc, (evidence["fit_cutoff_utc"], evidence["evaluated_at_utc"]))
    fraction = evidence["validation_fraction"]
    _check(
        n >= 5
        and n < len(rows) == evidence["paired_case_count"]
        and cut < end
        and 0 < fraction < 1
        and [r["split"] for r in rows] == ["FIT"] * n + ["HOLDOUT"] * (len(rows) - n)
        and all(r["status"] == "PAIRED" for r in rows)
        and len({r["actual_outcome_ref"] for r in rows}) == len(rows),
        "POPULATION",
    )
    target = evidence["target_contract"]
    split = max(1, min(n - 1, round(n * (1 - fraction))))
    _check(
        target["n_bars"] == 2
        and target["o4_interval_id"] == "PT1H"
        and target["price_family"] == "MARK_PRICE"
        and target["expected_price_basis_kind"] == "O4_BAR_CLOSE_FINALIZED"
        and split >= 4
        and evidence["stage_comparison"]["walk_forward_summary"]
        == dict(
            kind="SINGLE_CHRONOLOGICAL_HOLDOUT",
            training_rows=split,
            fit_validation_rows=n - split,
            holdout_rows=len(rows) - n,
        )
        and evidence["feature_units"]
        == dict(
            mark_price=target["price_unit"],
            signed_flow_quote=dict(price_unit=target["price_unit"], size_unit="BASE"),
            signed_return_volume_pressure="SIGNED_LOG1P_OF_BASE_VOLUME",
        ),
        "CONTRACT",
    )
    contexts = [_case(base, r, target, cut, end) for r in rows]
    _check(
        all(_utc(r["label_available_at"]) <= _utc(c["as_of"]) for r, c in zip(rows, contexts[1:])),
        "OVERLAP",
    )
    provenance = ("mi.paired.population." + digest([r["frozen_digest"] for r in rows]),)
    projections = {
        s: [_projection(c["market_context"], target, s, provenance) for c in contexts]
        for s in info.STAGE_CHAIN
    }
    specs = {s: {"information_set_id": projections[s][0]["information_set"]} for s in ("B0", "B1")}
    _check(
        specs["B0"]["information_set_id"]
        == evidence["stage_comparison"]["predecessor_information_set_id"]
        and specs["B1"]["information_set_id"]
        == evidence["stage_comparison"]["stage_information_set_id"],
        "STAGES",
    )
    matrix = []
    for r, c in zip(rows, contexts, strict=True):
        bound = paired._bind_features(c, specs, target["price_unit"])
        _check(all(digest(r[k]) == digest(v) for k, v in bound.items()), "FEATURES")
        matrix.append(dict(r, features=dict(bound["features"])))
    _check(len({r["price_fact_kind"] for r in matrix}) == 1, "PRICE_KIND")
    market = digest(target["market_identity"])
    scores = {}
    features = list(paired.BASELINE_FEATURES)
    for stage, group in projections.items():
        prev = info.predecessor_stage_id_v1(stage)
        if stage == "B5":
            scores[stage] = dict(status=group[0]["status"], census=group[0]["census"])
            continue
        if prev and scores[prev]["status"] != "MEASURED":
            scores[stage] = dict(status="PREDECESSOR_UNAVAILABLE")
            continue
        gaps = [i for i, g in enumerate(group) if g["status"] != "PROJECTED"]
        if gaps:
            scores[stage] = dict(status="MISSING_FAMILY", cases=gaps)
            continue
        _check(len({p["information_set"] for p in group}) == 1, "FEATURE_VERSION")
        if stage == "B1":
            features.append(paired.PROXY_FEATURE)
        if stage in EXTRA:
            values = [_extra(c, stage, anchor) for c in contexts]
            missing = [i for i, v in enumerate(values) if v is None]
            if missing:
                scores[stage] = dict(status="MISSING_SCALAR", feature=EXTRA[stage], cases=missing)
                continue
            if stage == "B3":
                native = {
                    b["payload"]["instrument"]["venue_native_id"]
                    for c in contexts
                    for b in c["source_bindings"]
                    if b["role"] == "anchor:" + anchor
                }
                _check(
                    len(native) == 1
                    and target["market_identity"]["native_instrument_ref"] not in native,
                    "ANCHOR_IDENTITY",
                )
                _check(
                    len(
                        {
                            (
                                c["materialization_parameters"]["cross_market_horizon_id"],
                                c["materialization_parameters"]["cross_market_lookback_bars"],
                            )
                            for c in contexts
                        }
                    )
                    == 1,
                    "ANCHOR_GRID",
                )
            features.append(EXTRA[stage])
            for row, value in zip(matrix, values, strict=True):
                row["features"][EXTRA[stage]] = value
        score = _score(matrix, n, features, fraction, market)
        scores[stage] = dict(
            score,
            features=list(features),
            previous=prev,
            information_set=group[0]["information_set"],
            projections=[p["projection"] for p in group],
            column=[r["features"][features[-1]] for r in matrix] if stage in EXTRA else None,
        )
        if stage in ("B0", "B1"):
            _check(
                digest(score["fit"]) == digest(evidence["fits"][stage])
                and score["errors"] == [r["holdout_errors"][stage] for r in rows[n:]],
                "REFERENCE",
            )
        if prev and score["status"] == "MEASURED":
            _check(score["fit"]["target_digest"] == scores[prev]["fit"]["target_digest"], "TARGET")
            scores[stage]["delta"] = scores[prev]["rmse"] - score["rmse"]
    owner = evidence["stage_comparison"]
    _check(
        scores["B1"]["delta"] == owner["challenger_delta"]
        and owner["calibration_summary"]["rmse_by_stage"]
        == {k: scores[k]["rmse"] for k in ("B0", "B1")},
        "DELTA",
    )
    return _result(
        comparison=comparison_pin,
        anchor=anchor,
        fit_count=n,
        split=evidence["stage_comparison"]["walk_forward_summary"],
        unit="DIMENSIONLESS_LOG_RETURN",
        feature_units={
            **evidence["feature_units"],
            "basis_log_mark_over_index": "LOG_RATIO",
            "relative_return_1bar": "LOG_RETURN_DIFFERENCE_PT1M",
            "volatility_estimate": "PT1M_LOG_RETURN_STD",
        },
        status="PAIRED_RESEARCH",
        outcomes=[r["actual_outcome_ref"] for r in rows],
        stages=scores,
    )


def age(record, history, *, study_pin, history_pin):
    """Replay the recorded Mark event-to-input study. Never use a market return as its label."""
    forecast.attribution._offline()
    _check(
        economics.digest_v1(record) == study_pin and economics.digest_v1(history) == history_pin,
        "STUDY_PIN",
    )
    prior = []
    seen = set()
    for entry in [*history, record]:
        batch = entry["batch"]
        slot = batch["slot"]
        _check(
            entry["schema"] == "scheduled_economics_study.v1"
            and entry["authority"] == "NONE"
            and entry["action"] == "HOLD"
            and entry["productive_apply_authorized"] is False
            and entry["independent_quality_proven"] is False
            and type(slot) is int
            and slot in (1, 4)
            and entry["role"] == economics.b.ROLES[slot]
            and (entry is record or slot == 1)
            and len(batch["rows"]) == 1
            and batch["created"] <= batch["completed"] <= entry["frozen_at"]
            and (not prior or prior[-1]["frozen_at"] < batch["created"]),
            "STUDY_CLOCK",
        )
        row = batch["rows"][0]
        label = row["label"]
        seconds = label["age_seconds"]
        _check(
            type(seconds) in (float, int)
            and math.isfinite(seconds)
            and seconds >= 0
            and (
                label["correct"] is None
                or type(label["correct"]) is int
                and label["correct"] in (0, 1)
            )
            and row["source"] not in seen,
            "STUDY_LABEL",
        )
        seen.add(row["source"])
        expected = economics._result(batch, prior)
        _check(
            all(
                economics.digest_v1(entry[k]) == economics.digest_v1(v) for k, v in expected.items()
            ),
            "STUDY_RESULT",
        )
        prior.append(entry)
    score = economics.study._age_score(row, history[-1]["models"] if history else {})
    if slot == 4:
        _check(
            score == record["scores"][0] and not {"models", "representation"} & set(record),
            "VALIDATION",
        )
    delta = None
    if score["status"] == "PAIRED_REPLAY":
        delta = score["baseline_brier"] - score["age_brier"]
    return _result(
        study=study_pin,
        history=history_pin,
        session=batch["session"],
        slot=slot,
        age_seconds=seconds,
        correct=label["correct"],
        score=score,
        pooled_minus_age=delta,
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("coverage", "stages", "age", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "06c" else None)
        for k, v in start.routes(raw).items()
    }
