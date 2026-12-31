"""Lernweg A. Original Core observations, independent of the historical MA search."""

from __future__ import annotations

import json
import math
import platform
import re
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path

import pandas as pd

from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import canonical_experiment_memory_v1 as sl02
from src.experiments import canonical_regime_aware_evaluation_v1 as sl08
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

STRATEGY = "scheduled_original_core_observation_v1"
MAPPING = sl08.RegimeMappingContractV1(
    mapping_mode=sl08.MAPPING_MODE_SEPARATION,
    research_regime_taxonomy="sl08.research.regime.v1",
    runtime_regime_taxonomy="double_play.directional_assessment.v1",
    documented_separation_reason="directional_confirmation_is_not_a_measured_market_regime",
)


def _require(ok, reason):
    if not ok:
        raise ValueError("SCHEDULED_CORE_" + reason)


def _utc(value):
    stamp = pd.Timestamp(value)
    _require(stamp.tzinfo is not None and not pd.isna(stamp), "CLOCK")
    return stamp.tz_convert("UTC")


def _z(stamp):
    return stamp.isoformat().replace("+00:00", "Z")


def shadow_observation(binding, records, bundle, receipt):
    """Only original policy inputs can supply the two directional assessments."""
    ref = binding["decision"]
    selected = receipt["shadow_decision"]
    market = receipt["market_observation"]
    measured = market["measurement"]
    _require(
        selected["decision_event_ref"] == ref
        and selected["session_id"] == binding["session"]
        and selected["canonical_instrument_id"] == binding["instrument"]
        and selected["venue_instrument_id"] == binding["native"]
        and receipt["exact_content_digest"] == binding["source_digest"]
        and _utc(records[ref]["event_time_utc"]) == _utc(binding["measurement"]["decision_at"]),
        "SHADOW_SOURCE",
    )
    original = {}
    input_id = getattr(bundle, "input_evidence_ref", None)
    if input_id is not None:
        row = records[input_id]
        fields = row["producer_input_fields"]
        composition = dict(fields["composition_result"])
        digest = composition.pop("semantic_digest")
        _require(
            bundle.decision_event_ref == row["decision_event_ref"] == ref
            and fields["context_reference"] == composition["context_reference"]
            and bundle.instrument_id == composition["instrument_id"] == binding["instrument"]
            and bundle.trading_epoch == fields["trading_epoch"] == composition["trading_epoch"]
            and bundle.semantic_digest == selected["decision_semantic_digest"]
            and bundle.input_digest
            == selected["decision_input_digest"]
            == row["producer_input_digest"]
            and composition["composition_id"] == bundle.composition_result_ref
            and digest == digest_v1(composition)
            and digest == row["producer_digest_canonical_payload"]["composition_semantic_digest"]
            and row["capture_timing"] in ("BEFORE_PRODUCER_CALL", "FROM_CALL_ARGS"),
            "SHADOW_INPUT",
        )
        _require(
            _utc(row["event_time_utc"]) <= _utc(binding["measurement"]["decision_at"]), "LOOKAHEAD"
        )
        original = dict(
            label_as_of=row["event_time_utc"],
            input_ref=input_id,
            # Preserve the actual policy arguments, including impediments to entry.
            # A gate veto alone is not a classification of a kill switch.
            policy_input={k: v for k, v in fields.items() if k != "composition_result"},
            decision_refs={
                k: records[ref].get(k)
                for k in (
                    "cycle_id",
                    "decision_time_information_set_ref",
                    "market_snapshot_ref",
                    "feature_snapshot_ref",
                    "data_quality_ref",
                    "position_snapshot_ref",
                    "risk_snapshot_ref",
                    "core_state_before_ref",
                    "core_state_after_ref",
                    "artifact_model_version",
                    "hard_block_reasons",
                    "reason_codes",
                )
            },
            market_context_ref=fields["context_reference"],
            composition=composition,
            entry=sl02.canonical_record_payload(bundle.producer_canonical_payload),
        )
    value = measured["log_return"]
    start = _utc(measured["horizon_start_time_utc"])
    end = _utc(measured["evaluation_time_utc"])
    _require(
        type(value) in (float, int)
        and math.isfinite(value)
        and measured["n_bars"] == 2
        and end - start == pd.Timedelta(hours=2)
        and _utc(binding["measurement"]["decision_at"]) <= start < end
        and end <= _utc(binding["observed_at"]),
        "O4_HORIZON",
    )
    return original, dict(
        kind="SHADOW_COUNTERFACTUAL",
        log_return=value,
        horizon_start=_z(start),
        horizon_end=_z(end),
        n_bars=measured["n_bars"],
    )


def paper_observation(binding, measurement, paper):
    """Read the archived opening only. A closing signal is not an exogenous target."""
    opening = measurement["fill_bindings"][0]
    _require(
        measurement["outcome_digest"] == binding["source_digest"]
        and measurement["session_id"] == binding["session"]
        and measurement["instrument_id"] == binding["instrument"]
        and measurement["venue_native_id"] == binding["native"]
        and opening["decision_id"] == binding["decision"]
        and _utc(opening["decision_observed_at_utc"])
        == _utc(binding["measurement"]["decision_at"]),
        "PAPER_SOURCE",
    )
    original = {}
    if "decision_evidence" in opening:
        cursor = paper.parse_current_productive_sidestate_confirmation_cursor_v1(
            opening["decision_evidence"]["cursor"]
        )
        parts = paper.read_current_core_entry_assessment_frame_v1(cursor)
        parent = parts["parent"]
        frame = cursor.entry_assessment_frame
        _require(
            parent["decision_id"] == opening["decision_id"]
            and parent["config_digest"] == opening["decision_config_sha256"]
            and opening["decision_sha256"] == frame["components"]["parent"]["semantic_digest"],
            "PAPER_PARENT",
        )
        original = dict(
            label_as_of=opening["decision_observed_at_utc"],
            parent=parent,
            frame_digest=frame["digest"],
            market_context_ref=frame["market_context"]["input_digest"],
            market_context=json.loads(frame["market_context"]["canonical"])
            if "canonical" in frame["market_context"]
            else None,
            component_outputs={k: v for k, v in parts.items() if k.startswith(("bull_", "bear_"))},
            composition=parts.get("composition"),
            entry=parts.get("entry"),
        )
        if original["composition"]:
            for name, part in parts.items():
                reference = original["composition"].get(name + "_ref")
                if reference is not None and name.startswith(("bull_", "bear_")):
                    _require(
                        part is not None
                        and frame["components"][name]["semantic_digest"]
                        == reference["semantic_digest"]
                        and part["status"] == reference["status"],
                        "PAPER_COMPONENT",
                    )
    outcome = {
        k: measurement[k]
        for k in (
            "currency",
            "simulated_net_pnl",
            "fees",
            "funding_pnl",
            "realized_pnl",
            "slippage_already_reflected_in_fill_prices",
        )
        if k in measurement
    }
    if {"realized_pnl", "fees", "funding_pnl"} <= outcome.keys():
        gross, fees, funding, net = (
            Decimal(str(outcome[k]))
            for k in ("realized_pnl", "fees", "funding_pnl", "simulated_net_pnl")
        )
        _require(
            all(x.is_finite() for x in (gross, fees, funding, net))
            and fees >= 0
            and gross + funding - fees == net,
            "PAPER_ACCOUNTING",
        )
        # Slippage is already in both fills. Only booked cash flows bridge
        # realized PnL to net PnL, including the original sign of funding.
        outcome["same_fills_and_fees_before_funding"] = str(gross - fees)
        outcome["funding_removed_positive_result"] = gross - fees > 0 and net <= 0
        outcome["funding_restored_positive_result"] = gross - fees <= 0 and net > 0
        outcome["net_minus_realized"] = str(net - gross)
        outcome["positive_realized_to_nonpositive_net"] = gross > 0 and net <= 0
        outcome["same_fills_and_funding_before_fees"] = str(gross + funding)
        outcome["fees_removed_positive_result"] = gross + funding > 0 and net <= 0
    # Later execution evidence must never be used as an opening feature.
    events = []
    for fill in measurement["fill_bindings"]:
        if "fill_event_at_utc" not in fill:
            continue
        decided, filled = (_utc(fill[k]) for k in ("decision_observed_at_utc", "fill_event_at_utc"))
        _require(
            _utc(binding["measurement"]["decision_at"])
            <= decided
            <= filled
            <= _utc(binding["observed_at"]),
            "FILL_CLOCK",
        )
        events.append(
            dict(
                decision=fill["decision_id"],
                fill=fill["fill_id"],
                role=fill.get("episode_fill_role"),
                decision_at=_z(decided),
                fill_at=_z(filled),
                simulated_delay_ns=int((filled - decided).value),
                notional=fill.get("notional"),
                fee=fill.get("fee"),
                slippage=fill.get("slippage"),
            )
        )
    if events:
        _require(
            len(events) == len(measurement["fill_bindings"])
            and len({r["fill"] for r in events}) == len(events)
            and all(_utc(x["fill_at"]) <= _utc(y["fill_at"]) for x, y in zip(events, events[1:])),
            "FILL_ORDER",
        )
        outcome["executions"] = events
    return original, dict(kind="PAPER_SIMULATED_POSITION_OUTCOME", **outcome)


def _direction(composition):
    confirmed = []
    for side, expected in (("bull", "long"), ("bear", "short")):
        for step in ("assessment", "survival", "suitability"):
            ref = composition.get(f"{side}_{step}_ref")
            if ref is None:
                continue
            _require(
                ref["side"] == expected and ref["trading_epoch"] == composition["trading_epoch"],
                "DIRECTION_BINDING",
            )
            if step == "assessment" and ref["status"] == "confirmed":
                confirmed.append(side)
    return confirmed[0] if len(confirmed) == 1 else None


def _policy_review(original):
    fields = original.get("policy_input") or {}
    entry = original.get("entry") or {}
    if fields:
        _require(
            fields["direction_state"] == entry["previous_direction_state"]
            and fields["position_state"] == entry["position_state"]
            and fields["input_digest"] == entry["input_digest"]
            and fields["trading_epoch"] == entry["trading_epoch"]
            and fields["instrument_id"] == entry["instrument_id"],
            "POLICY_DECISION",
        )
    return dict(
        inputs=fields or None,
        references=original.get("decision_refs"),
        decision=entry.get("decision_outcome"),
        precedence=entry.get("decision_precedence_trace"),
        reasons=entry.get("reason_codes"),
        sizing=entry.get("quantity_status"),
        kill_switch_correctness="UNKNOWN",
        independent_safety_reference_required=True,
        can_mutate_safety=False,
    )


def _assessment(dataset, identity):
    b = dataset["binding"]
    original = dataset["original"]
    outcome = dataset["outcome"]
    decision = _utc(b["measurement"]["decision_at"])
    label = _utc(original["label_as_of"]) if original else None
    observed = _utc(b["observed_at"])
    _require(
        decision < observed <= _utc(b["known_at"]) and (label is None or label <= decision),
        "LOOKAHEAD",
    )
    composition = original.get("composition") or {}
    if outcome["kind"] == "SHADOW_COUNTERFACTUAL":
        start, end = _utc(outcome["horizon_start"]), _utc(outcome["horizon_end"])
        _require(
            type(outcome["log_return"]) in (float, int)
            and math.isfinite(outcome["log_return"])
            and type(outcome["n_bars"]) is int
            and outcome["n_bars"] == 2
            and decision <= start < end <= observed
            and end - start == pd.Timedelta(hours=2),
            "O4_HORIZON",
        )
    predicted = _direction(composition)
    quality = None
    if not predicted:
        reason = "NO_UNIQUE_CONFIRMED_DIRECTION"
    elif outcome["kind"] != "SHADOW_COUNTERFACTUAL":
        reason = "INDEPENDENT_MARK_WINDOW_REQUIRED"
    elif outcome["log_return"] == 0:
        reason = "FLAT_MARK_WINDOW"
    else:
        realized = "bull" if outcome["log_return"] > 0 else "bear"
        quality = sl08.evaluate_direction_forecast_v1(
            predicted, realized, _z(decision), _z(label), _z(observed)
        )
        reason = quality["quality"]

    # PnL attribution requires a separate causal comparison. A sign error is
    # a forecast observation only. Neither sign supplies a timing tolerance.
    parent = original.get("parent", {})
    stages = {
        sl08.STAGE_MARKET_CONTEXT: original.get("market_context")
        or original.get("market_context_ref"),
        sl08.STAGE_BULL_BEAR: [composition.get(s + "_assessment_ref") for s in ("bull", "bear")],
        sl08.STAGE_STATE_SWITCH: parent.get("state_switch_ref"),
        sl08.STAGE_SURVIVAL: [composition.get(s + "_survival_ref") for s in ("bull", "bear")],
        sl08.STAGE_SUITABILITY: [composition.get(s + "_suitability_ref") for s in ("bull", "bear")],
        sl08.STAGE_DOUBLE_PLAY: composition or None,
        sl08.STAGE_ENTRY_POSITION_EXIT: original.get("entry"),
        sl08.STAGE_ECONOMIC_OUTCOME: outcome
        if outcome["kind"] == "PAPER_SIMULATED_POSITION_OUTCOME"
        else None,
    }
    attribution = []
    for stage in sl08.REQUIRED_ATTRIBUTION_STAGES:
        source = stages[stage]
        field = sl08.STAGE_DIGEST_FIELDS.get(stage, "cost_model_digest")
        evidence_kind = "MISSING"
        present = any(source) if isinstance(source, list) else bool(source)
        if present:
            evidence_kind = "OBSERVED"
            if stage == sl08.STAGE_STATE_SWITCH or (
                stage == sl08.STAGE_MARKET_CONTEXT and not original.get("market_context")
            ):
                evidence_kind = "REFERENCE_ONLY"
        cause = sl08.ATTRIBUTION_NOT_ATTRIBUTABLE
        if stage == sl08.STAGE_ECONOMIC_OUTCOME and outcome.get("fees_removed_positive_result"):
            # Arithmetic effect on this booked paper episode alone, keeping
            # prices, fills and signed funding fixed. No strategy verdict.
            cause = sl08.ATTRIBUTION_EXECUTION_COST_EFFECT
        attribution.append(
            dict(
                stage=stage,
                identity_digest_field=field,
                identity_digest=identity[field],
                evidence=source,
                evidence_kind=evidence_kind,
                attribution_class=cause,
            )
        )
    return dict(
        mapping_contract=sl08._canonicalize_mapping_contract(MAPPING),
        decision_as_of=_z(decision),
        label_as_of=_z(label) if label is not None else None,
        evaluation_as_of=_z(observed),
        predicted_class=predicted,
        direction_status=reason,
        bull_bear_decision_quality=quality,
        core_logic_attribution=attribution,
        policy_review=_policy_review(original),
        scope_ref=parent.get("current_scope_ref") or None,
        risk_sizing_ref=parent.get("risk_sizing_ref") or None,
        strategy_counterfactual_available=False,
        direction_reference="O4_FINAL_MARK_CLOSE_LOG_RETURN"
        if outcome["kind"] == "SHADOW_COUNTERFACTUAL"
        else None,
        regime_qualification=False,
        productive_apply_authorized=False,
        missing_stages=[row["stage"] for row in attribution if row["evidence_kind"] == "MISSING"],
        reference_only=[
            row["stage"] for row in attribution if row["evidence_kind"] == "REFERENCE_ONLY"
        ],
        timing_status="INDEPENDENT_TIMING_REFERENCE_REQUIRED",
        missing_regime_families=list(sl08.REQUIRED_REGIME_FAMILIES),
        required_metrics=[*sl08.REGIME_METRIC_FIELDS, "sample_size"],
        status="INSUFFICIENT_EVIDENCE",
        action="HOLD",
        authority="NONE",
    )


def _identity(dataset, code):
    b = dataset["binding"]
    implementation = dict(
        git_sha=code.git_sha,
        producer=dataset["producer"],
        config=dataset["config"],
        surface=b["surface"],
    )
    fields = (*sl08.STAGE_DIGEST_FIELDS.values(), "feature_pipeline_digest", "risk_policy_digest")
    components = {k: digest_v1(dict(field=k, implementation=implementation)) for k in fields}
    for model in ("fee", "slippage", "funding"):
        components[model + "_model_digest"] = digest_v1(
            dict(
                model=model,
                implementation=implementation,
                accounting=dataset["outcome"]["kind"],
            )
        )
    return sl02.canonical_record_payload(
        sl01.build_canonical_experiment_identity_v1(
            sl01.CanonicalExperimentIdentityRequestV1(
                git_sha=code.git_sha,
                working_tree_status=code.working_tree_status,
                dirty_paths_digest=code.dirty_paths_digest,
                strategy_identity=STRATEGY,
                strategy_params=dict(original=implementation, target=dataset["horizon"]),
                dataset_digest=digest_v1(dataset),
                split_policy_digest=digest_v1(
                    "single_original_decision_later_measurement_no_training_v1"
                ),
                portfolio_digest=digest_v1(
                    dict(instrument=b["instrument"], native=b["native"], slot=b["slot"])
                ),
                seed=0,
                environment=dict(
                    python_implementation=platform.python_implementation(),
                    python_version=platform.python_version(),
                ),
                **components,
            )
        )
    )


def _memory(dataset, identity, eid, created_at, assessment):
    metrics = {}
    if assessment["bull_bear_decision_quality"]:
        metrics["correct_direction"] = int(assessment["direction_status"] == sl08.QUALITY_CORRECT)
    bound = {
        key + "_ref": dict(kind="IDENTITY_DIGEST_BOUND", digest=identity[key + "_digest"])
        for key in ("cost_model", "dataset", "risk_policy", "portfolio")
    }
    return sl02.build_canonical_experiment_memory_record_v1(
        sl02.CanonicalExperimentMemoryRecordRequestV1(
            experiment_identity=identity,
            experiment_id=eid,
            hypothesis_id=STRATEGY,
            hypothesis_fingerprint=identity["strategy_params_digest"],
            parent_experiment=None,
            strategy_family="original_core_direction",
            candidate_role="RESEARCH",
            metrics=metrics,
            robustness_results={},
            regime_results={},
            comparison_status="NOT_COMPARED",
            disposition="RESEARCH_ONLY",
            rejection_reason=None,
            created_at=created_at,
            artifacts=[
                dict(kind="STORE_RELATIVE", ref="observation.json", digest=digest_v1(dataset)),
            ],
            **bound,
        )
    )


def _safe(root, name):
    path = root / name
    _require(path.resolve() == path, "REDIRECTED")
    return path


def _comparable(current, prior, memory, identity):
    # A previous completed direction trial is useful only if it was already
    # knowable at this decision, under the same implementation and target.
    b, old = current["binding"], prior["binding"]
    return (
        all(old[k] == b[k] for k in ("instrument", "native", "slot", "surface"))
        and old["session"] != b["session"]
        and old["decision"] != b["decision"]
        and old["source_digest"] != b["source_digest"]
        and prior["learning_digest"] != current["learning_digest"]
        and memory["experiment_identity"]["git_sha"] == identity["git_sha"]
        and memory["experiment_identity"]["strategy_params_digest"]
        == identity["strategy_params_digest"]
        and _utc(old["known_at"])
        <= _utc(memory["created_at"])
        < _utc(b["measurement"]["decision_at"])
        and _direction(prior["original"].get("composition") or {})
        == _direction(current["original"]["composition"])
    )


# Only the isolated multi-day supervisor installs this read-only resolver.
_day_history = ContextVar("scheduled_offline_day_history", default=None)


def _case_root(store_root, relative):
    history = _day_history.get()
    if history is not None:
        return history.resolve(store_root, relative)
    return _safe(store_root, relative)


def _prior_trial(store_root, relative, current, identity):
    slot = current["binding"]["slot"]
    _require(re.fullmatch(rf"scheduled-[0-9]+-s{slot}/[0-9a-f]{{64}}", relative), "PRIOR_PATH")
    case_root = _case_root(store_root, relative)
    previous = _safe(case_root, "research/core")
    packet = read_v1(_safe(case_root, "admitted.json"))
    b = packet["binding"]
    _require(relative == b["session"] + "/" + b["review_key"], "PRIOR_CASE")
    if any(b[k] != current["binding"][k] for k in ("instrument", "native", "surface", "slot")):
        return None
    if _utc(b["known_at"]) >= _utc(current["binding"]["measurement"]["decision_at"]):
        return None
    data = read_v1(_safe(previous, "observation.json"))
    intake = read_v1(_safe(previous, "intake.json"))
    eid = intake["experiment_id"]
    _require(isinstance(eid, str) and re.fullmatch("[0-9a-f]{64}", eid), "PRIOR_ID")
    _safe(previous, eid)
    memory = sl02.canonical_record_payload(CanonicalExperimentMemoryStoreV1(previous).get(eid))
    _require(
        data["admission"] == digest_v1(packet)
        and data["binding"] == b
        and packet["learning_evidence"]["content_hash"] == data["learning_digest"]
        and packet["authority"] == b["authority"] == data["authority"] == "NONE",
        "PRIOR_ADMISSION",
    )
    if not _comparable(current, data, memory, identity):
        return None
    prior_identity = memory["experiment_identity"]
    assessment = _assessment(data, prior_identity)
    _require(
        memory
        == sl02.canonical_record_payload(
            _memory(data, prior_identity, eid, memory["created_at"], assessment)
        )
        and sl01.domain_separated_digest("dataset", {"source_digest": digest_v1(data)})
        == prior_identity["dataset_digest"]
        and intake["decision"] == b["decision"]
        and intake["learning_digest"] == data["learning_digest"]
        and all(intake[k] == v for k, v in assessment.items()),
        "PRIOR_MEMORY",
    )
    if not assessment["bull_bear_decision_quality"]:
        return None
    return dict(
        case=relative,
        experiment_id=eid,
        memory_digest=memory["integrity"]["content_sha256"],
        created_at=memory["created_at"],
        correct=memory["metrics"]["correct_direction"],
    )


def _session_cases(work, slot):
    """In the dedicated offline copy, late files cannot add unregistered observations."""
    root = work.parents[2]
    history = _day_history.get()
    if history is not None:
        return history.cases(work, slot)
    if root.name != "originals" or root.parent.name != "stunde-null-session-a":
        return None
    session = work.parent.parent.name
    _require(re.fullmatch(rf"scheduled-[0-9]+-s{slot}", session), "SESSION_PATH")
    frozen = read_v1(_safe(root.parent, f"prefix/{session}.json"))
    _require(
        frozen["session"] == session
        and frozen["authority"] == "NONE"
        and frozen["schema"] == "stunde_null_session.v1",
        "SESSION_SCOPE",
    )
    paths = []
    for row in frozen["previous"]:
        case = row["case"]
        _require(
            re.fullmatch(rf"scheduled-[0-9]+-s{slot}/[0-9a-f]{{64}}", case)
            and case.split("/")[0] != session
            and case not in paths,
            "SESSION_CASE",
        )
        plan = read_v1(_safe(root, case + "/research/core/forward.json"))
        _require(row["plan"] == digest_v1(plan) and plan["sample"]["case"] == case, "SESSION_PLAN")
        paths.append(case)
    return paths


def _direction_history(work, data, identity, pinned=None):
    """Descriptive counts only. No ranking or parameter update from this statistic."""
    b = data["binding"]
    if data["outcome"]["kind"] != "SHADOW_COUNTERFACTUAL" or not _direction(
        data["original"].get("composition") or {}
    ):
        return None
    _require(
        work.name == "research"
        and work.parent.name == b["review_key"]
        and work.parent.parent.name == b["session"],
        "CASE_PATH",
    )
    store_root = work.parents[2]
    if pinned is None:
        # Discovery only on the first attempt. Never silently replace the
        # cohort when a late measurement becomes available.
        candidates = _session_cases(work, b["slot"])
        if candidates is None:
            candidates = sorted(
                p.parents[2].relative_to(store_root).as_posix()
                for p in store_root.glob(f"scheduled-*-s{b['slot']}/*/research/core/intake.json")
                if p.parents[3].name != b["session"]
            )
    else:
        candidates = [r["case"] for r in pinned["previous"]]
    rows = []
    for path in candidates:
        row = _prior_trial(store_root, path, data, identity)
        if row:
            rows.append(row)
    _require(len({r["experiment_id"] for r in rows}) == len(rows), "PRIOR_DUPLICATE")
    correct = sum(row["correct"] for row in rows)
    return dict(
        previous=rows,
        sample_size=len(rows),
        correct=correct,
        hit_rate=correct / len(rows) if rows else None,
        scope="EARLIER_SL02_SAME_CONFIRMED_DIRECTION",
        authority="NONE",
    )


def record_core_observation(work, packet, case, code, original, outcome, *, now):
    """Run after the second original admission check, before any MA market request."""
    b, evidence = packet["binding"], packet["learning_evidence"]
    _require(
        type(b["slot"]) is int
        and b["slot"] in (1, 2, 4, 5)
        and b["surface"] == ("SHADOW" if b["slot"] in (1, 4) else "PAPER_EXCHANGE")
        and (b["slot"] in (1, 4)) == (outcome["kind"] == "SHADOW_COUNTERFACTUAL")
        and b["decision"] == case.decision_ref == evidence["decision_event_ref"]
        and b["provenance"] == case.provenance_digest
        and b["surface"] == case.surface
        and outcome["kind"] == evidence["outcome_semantic_class"]
        and packet["authority"] == b["authority"] == "NONE",
        "ADMISSION",
    )
    dataset = dict(
        schema="scheduled_core_observation.v1",
        binding=b,
        admission=digest_v1(packet),
        producer=case.code_sha,
        config=case.config_hash,
        learning_digest=evidence["content_hash"],
        horizon=evidence["evaluation_horizon"],
        original=original,
        outcome=outcome,
        authority="NONE",
    )
    identity = _identity(dataset, code)
    eid = sl02.derive_experiment_id_v1(identity["identity_digest"])
    assessment = _assessment(dataset, identity)
    root = _safe(work, "core")
    publish_v1(_safe(root, "observation.json"), dataset)
    _require(isinstance(eid, str) and re.fullmatch("[0-9a-f]{64}", eid), "EXPERIMENT_ID")
    _safe(root, eid)
    store = CanonicalExperimentMemoryStoreV1(root)
    stamp = store.get(eid)["created_at"] if store.exists(eid) else _z(_utc(now()))
    _require(_utc(b["known_at"]) <= _utc(stamp), "CLOCK")
    record = _memory(dataset, identity, eid, stamp, assessment)
    store.append(record)
    saved = sl02.canonical_record_payload(store.get(eid))
    _require(saved == sl02.canonical_record_payload(record), "MEMORY_READBACK")
    path = _safe(root, "intake.json")
    pinned = read_v1(path)["direction_history"] if path.exists() else None
    report = dict(
        schema="scheduled_core_sl08_intake.v1",
        direction_history=_direction_history(work, dataset, identity, pinned),
        owner=sl08.SCHEMA_VERSION,
        experiment_id=eid,
        learning_digest=evidence["content_hash"],
        decision=b["decision"],
        evidence_refs=[
            dict(kind="EXPERIMENT_RECORD", ref=eid, digest=saved["integrity"]["content_sha256"]),
            *saved["artifacts"],
        ],
        **assessment,
    )
    publish_v1(_safe(root, "intake.json"), report)
    ref = dict(
        experiment_id=eid,
        intake_digest=digest_v1(report),
        status=report["status"],
        action=report["action"],
        direction=report["direction_status"],
    )
    read_core_observation(work, ref, evidence, dataset["admission"])
    return ref


def read_core_observation(work: Path, ref, evidence, admission):
    """Recompute the evidence from the immutable original, even on resumed jobs."""
    root = _safe(work, "core")
    dataset = read_v1(_safe(root, "observation.json"))
    report = read_v1(_safe(root, "intake.json"))
    eid = report["experiment_id"]
    _require(isinstance(eid, str) and re.fullmatch("[0-9a-f]{64}", eid), "EXPERIMENT_ID")
    _safe(root, eid)
    saved = sl02.canonical_record_payload(CanonicalExperimentMemoryStoreV1(root).get(eid))
    identity = saved["experiment_identity"]
    assessment = _assessment(dataset, identity)
    _require(
        report["schema"] == "scheduled_core_sl08_intake.v1"
        and dataset["schema"] == "scheduled_core_observation.v1"
        and dataset["authority"] == dataset["binding"]["authority"] == "NONE"
        and report["owner"] == sl08.SCHEMA_VERSION
        and report["evidence_refs"][0]["ref"] == eid
        and _utc(dataset["binding"]["known_at"]) <= _utc(saved["created_at"])
        and ref["experiment_id"] == eid
        and ref["intake_digest"] == digest_v1(report)
        and ref["action"] == report["action"]
        and ref["status"] == report["status"]
        and ref["direction"] == report["direction_status"]
        and report["decision"] == dataset["binding"]["decision"] == evidence["decision_event_ref"]
        and report["learning_digest"] == dataset["learning_digest"] == evidence["content_hash"]
        and dataset["admission"] == admission
        and report["direction_history"]
        == _direction_history(work, dataset, identity, report["direction_history"])
        and digest_v1(dataset) == saved["artifacts"][0]["digest"]
        and sl01.domain_separated_digest("dataset", {"source_digest": digest_v1(dataset)})
        == identity["dataset_digest"]
        and report["evidence_refs"][0]["digest"] == saved["integrity"]["content_sha256"]
        and report["evidence_refs"][1:] == saved["artifacts"]
        and saved
        == sl02.canonical_record_payload(
            _memory(dataset, identity, eid, saved["created_at"], assessment)
        )
        and set(report)
        == set(assessment)
        | {
            "schema",
            "direction_history",
            "owner",
            "experiment_id",
            "learning_digest",
            "decision",
            "evidence_refs",
        }
        and digest_v1({k: report[k] for k in assessment}) == digest_v1(assessment),
        "READBACK",
    )
    return report
