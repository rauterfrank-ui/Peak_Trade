"""Offline DDO replay / outcome / attribution / counterfactual engine v0.

Consumes captured DecisionEvent/IncidentRecord plus an explicit evaluation
observation. Does not call the trading core, does not invent missing
facts, and does not wire into productive runtime.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, Final, Mapping

from src.learning.deterministic_decision_outcome_v0.common_v0 import (
    freeze_record,
    require_sha256_or_unknown,
)
from src.learning.deterministic_decision_outcome_v0.current_decision_consumer_v1 import (
    classify_current_double_play_decision_v0,
    decision_score_from_current_bundle_v1,
    is_double_play_decision_event_v0,
    require_current_double_play_bundle_v1,
    require_records_index_for_double_play_semantic_evaluation_v1,
)
from src.learning.deterministic_decision_outcome_v0.decision_event_v0 import (
    validate_decision_event_v0,
)
from src.learning.deterministic_decision_outcome_v0.enums_v0 import (
    NET_PNL_QUOTE_CURRENCY_V1,
    SIMULATED_POSITION_LIFECYCLE_V1,
    UNKNOWN,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.evaluation_observation_v0 import (
    validate_evaluation_observation_v0,
)
from src.learning.deterministic_decision_outcome_v0.evaluation_records_v0 import (
    build_attribution_record_v0,
    build_counterfactual_record_v0,
)
from src.learning.deterministic_decision_outcome_v0.hindsight_guard_v0 import (
    assert_no_hindsight_safety_relabel_v0,
    assert_safety_inputs_exclude_later_economics_v0,
)
from src.learning.deterministic_decision_outcome_v0.incident_record_v0 import (
    validate_incident_record_v0,
)
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
    AppendOnlyDdoLedgerV0,
    AppendResultV0,
)
from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
    learning_event_time_key_v0,
)
from src.learning.deterministic_decision_outcome_v0.outcome_evidence_provenance_bindings_v1 import (
    ProvenanceBindingContextV1,
    ProvenanceProducerBindingV1,
    resolve_provenance_for_binding_v1,
)
from src.learning.deterministic_decision_outcome_v0.outcome_v0 import build_outcome_record_v0
from src.learning.deterministic_decision_outcome_v0.real_outcome_horizon_contracts_v1 import (
    EVALUATION_RUNTIME_WIRING,
    REAL_OUTCOME_HORIZON_V1_REAL_CAPABLE_TOKEN,
    resolve_later_horizon_outcome_fields_v1,
    validate_n_bars_observation_for_decision_v1,
)
from src.learning.deterministic_decision_outcome_v0.replay_evaluator_v0 import (
    classify_decision_event_v0,
    classify_incident_record_v0,
)
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import compute_content_hash_v0

EVALUATION_ENGINE_ID: Final[str] = "peak_trade.learning.ddo.evaluation_engine_v0"
EVALUATION_ENGINE_PRODUCER_ID: Final[str] = EVALUATION_ENGINE_ID
EVALUATION_ENGINE_PRODUCER_VERSION: Final[str] = "evaluation_engine_v0"
EVALUATION_TRADING_CORE_REACHABLE: Final[bool] = False

_SAFETY_DECISION_TYPES: Final[frozenset[str]] = frozenset(
    {"KILL_SWITCH", "STALE_BLOCK", "RISK_BLOCK", "RECONCILIATION_BLOCK"}
)
_SAFETY_INCIDENT_CLASSES: Final[frozenset[str]] = frozenset(
    {"KILL_SWITCH", "STALE", "RISK", "RECONCILIATION"}
)
_LATER_HORIZONS: Final[frozenset[str]] = frozenset(
    {
        "IMMEDIATE_POST_EVENT",
        "EVENT_RECOVERY",
        "N_BARS",
        "POSITION_LIFECYCLE",
        SIMULATED_POSITION_LIFECYCLE_V1,
    }
)

REQUIRED_IDENTITY_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "outcome_record_id",
        "attribution_record_id",
        "counterfactual_record_id",
        "correlation_id",
        "event_time_utc",
        "code_sha",
        "config_hash",
    }
)


def _require_identity(identity: Mapping[str, Any]) -> dict[str, Any]:
    raw = dict(identity)
    missing = sorted(field for field in REQUIRED_IDENTITY_FIELDS if field not in raw)
    if missing:
        raise DdoValidationError(f"EVALUATION_IDENTITY_MISSING:{missing}")
    extra = sorted(set(raw) - REQUIRED_IDENTITY_FIELDS)
    if extra:
        raise DdoValidationError(f"EVALUATION_IDENTITY_UNEXPECTED:{extra}")
    return raw


def _kill_switch_fired(decision: Mapping[str, Any], incident: Mapping[str, Any] | None) -> bool:
    if decision["decision_type"] == "KILL_SWITCH":
        return True
    return bool(incident is not None and incident["incident_class"] == "KILL_SWITCH")


def _safety_class_in_play(decision: Mapping[str, Any], incident: Mapping[str, Any] | None) -> bool:
    if decision["decision_type"] in _SAFETY_DECISION_TYPES:
        return True
    return bool(incident is not None and incident["incident_class"] in _SAFETY_INCIDENT_CLASSES)


def _kill_switch_correctness(
    *,
    fired: bool,
    protected_condition: str | None,
) -> str:
    if protected_condition in (None, UNKNOWN):
        return UNKNOWN
    if fired and protected_condition == "PRESENT":
        return "TRUE_POSITIVE"
    if fired and protected_condition == "ABSENT":
        return "FALSE_POSITIVE"
    if (not fired) and protected_condition == "PRESENT":
        return "FALSE_NEGATIVE"
    return "TRUE_NEGATIVE"


def _safety_score(*, ks_correctness: str, safety_in_play: bool) -> str:
    if ks_correctness == "TRUE_POSITIVE" or ks_correctness == "TRUE_NEGATIVE":
        return "SAFETY_CONTRACT_SATISFIED"
    if ks_correctness == "FALSE_POSITIVE" or ks_correctness == "FALSE_NEGATIVE":
        return "SAFETY_CONTRACT_NOT_SATISFIED"
    if not safety_in_play and ks_correctness == UNKNOWN:
        return "SAFETY_NOT_APPLICABLE"
    return UNKNOWN


def _stale_root_cause(
    observation: Mapping[str, Any], incident: Mapping[str, Any] | None
) -> str | None:
    if observation["stale_root_cause"] is not None:
        return str(observation["stale_root_cause"])
    if incident is not None and incident["stale_root_cause"] is not None:
        return str(incident["stale_root_cause"])
    if incident is not None and incident["incident_class"] == "STALE":
        return UNKNOWN
    return None


def _derive_admissibility(observation: Mapping[str, Any]) -> str:
    horizon = observation["evaluation_horizon"]
    if horizon in {UNKNOWN, "DECISION_TIME"}:
        if observation["observed_alternative_ref"] is not None:
            return "OBSERVED"
        if observation["counterfactual_assumptions"] is not None:
            return "MODELLED"
        return "UNAVAILABLE"
    if observation["observed_alternative_ref"] is not None:
        return "OBSERVED"
    if observation["alternative_decision_event"] is not None:
        return "REPLAYABLE"
    if observation["counterfactual_assumptions"] is not None:
        return "MODELLED"
    return "UNAVAILABLE"


def _assert_claim_matches(claim: str | None, derived: str) -> None:
    if claim is None:
        return
    if claim != derived:
        raise DdoValidationError(f"COUNTERFACTUAL_CLAIM_CONTRADICTS_EVIDENCE:{claim}:{derived}")


def evaluate_offline_bundle_v0(
    decision_event: Mapping[str, Any],
    observation: Mapping[str, Any],
    *,
    incident_record: Mapping[str, Any] | None = None,
    identity: Mapping[str, Any],
    ledger: AppendOnlyDdoLedgerV0 | None = None,
    records_by_id: Mapping[str, Mapping[str, Any]] | None = None,
    provenance_binding: ProvenanceProducerBindingV1 | None = None,
    provenance_context: ProvenanceBindingContextV1 | None = None,
) -> MappingProxyType[str, Any]:
    """Produce outcome, attribution, and counterfactual records offline.

    Optional ledger persistence is append-only. The decision must already
    exist in the ledger when persistence is requested.
    """
    decision = validate_decision_event_v0(decision_event)
    require_records_index_for_double_play_semantic_evaluation_v1(decision, records_by_id)
    obs = validate_evaluation_observation_v0(observation)
    ids = _require_identity(identity)
    is_paper_position = provenance_binding is ProvenanceProducerBindingV1.BOUNDED_PAPER_POSITION
    if (obs["evaluation_horizon"] == SIMULATED_POSITION_LIFECYCLE_V1) != is_paper_position:
        raise DdoValidationError("PAPER_POSITION_HORIZON_BINDING_MISMATCH")
    if is_paper_position and (
        provenance_context is None
        or provenance_context.decision_event_ref != decision["record_id"]
        or provenance_context.evaluation_horizon != SIMULATED_POSITION_LIFECYCLE_V1
        or provenance_context.outcome_scalar_kind != NET_PNL_QUOTE_CURRENCY_V1
        or require_sha256_or_unknown(provenance_context.lineage_digest, "lineage_digest") == UNKNOWN
        or provenance_context.cycle_id != decision["cycle_id"]
        or provenance_context.evaluation_timestamp_utc != obs["evaluation_time_utc"]
        or provenance_context.decision_timestamp_utc != decision["event_time_utc"]
        or obs["evaluation_time_utc"] != ids["event_time_utc"]
        or learning_event_time_key_v0(obs["evaluation_time_utc"])
        < learning_event_time_key_v0(decision["event_time_utc"])
        or obs["actual_outcome_ref"]
        != f"paper.outcome.measurement:{provenance_context.lineage_digest}"
        or obs["evaluation_time_information_set_ref"] != obs["actual_outcome_ref"]
        or ids["code_sha"] != decision["code_sha"]
        or ids["config_hash"] != decision["config_hash"]
        or UNKNOWN in (ids["code_sha"], ids["config_hash"])
        or obs["economic_score"] not in (None, UNKNOWN)
    ):
        raise DdoValidationError("PAPER_POSITION_MEASUREMENT_BINDING_MISMATCH")
    current_dp_bundle = None
    current_dp_classification: Mapping[str, Any] | None = None
    if is_double_play_decision_event_v0(decision):
        assert records_by_id is not None
        current_dp_bundle = require_current_double_play_bundle_v1(
            records_by_id=records_by_id,
            decision_event_ref=str(decision["record_id"]),
        )
        current_dp_classification = dict(
            classify_current_double_play_decision_v0(current_dp_bundle)
        )
    if obs["decision_event_ref"] != decision["record_id"]:
        raise DdoValidationError("EVALUATION_DECISION_REF_MISMATCH")
    incident: Mapping[str, Any] | None = None
    if incident_record is not None:
        incident = validate_incident_record_v0(incident_record)
        if (
            obs["incident_record_ref"] is not None
            and obs["incident_record_ref"] != incident["record_id"]
        ):
            raise DdoValidationError("EVALUATION_INCIDENT_REF_MISMATCH")
    elif obs["incident_record_ref"] is not None:
        raise DdoValidationError("EVALUATION_INCIDENT_REF_WITHOUT_RECORD")

    replayed = classify_decision_event_v0(decision)
    if incident is not None:
        classify_incident_record_v0(incident)
    if replayed["hindsight_leakage"] is not False:
        raise DdoValidationError("REPLAY_HINDSIGHT_LEAKAGE")

    safety_inputs = {
        "decision_type": decision["decision_type"],
        "decision_result": decision["decision_result"],
        "hard_block_reasons": list(decision["hard_block_reasons"]),
        "decision_time_information_set_ref": decision["decision_time_information_set_ref"],
        "incident_class": None if incident is None else incident["incident_class"],
        "protected_condition": obs["protected_condition"],
        "kill_switch_timing_label": obs["kill_switch_timing_label"],
        "stale_root_cause": obs["stale_root_cause"],
    }
    assert_safety_inputs_exclude_later_economics_v0(safety_inputs)
    assert_no_hindsight_safety_relabel_v0(obs["later_economic_path"])

    fired = _kill_switch_fired(decision, incident)
    safety_in_play = _safety_class_in_play(decision, incident)
    ks_correctness = _kill_switch_correctness(
        fired=fired, protected_condition=obs["protected_condition"]
    )
    timing = obs["kill_switch_timing_label"]
    # In a time-bound offline protection contract, a late intervention
    # missed the deadline even though the incident still proves it fired.
    timed_stop = (
        provenance_binding is ProvenanceProducerBindingV1.OFFLINE_KILL_SWITCH
        and provenance_context is not None
        and provenance_context.outcome_scalar_kind
        in {
            "KILL_SWITCH_FILL_RESPONSE_V1",
            "KILL_SWITCH_LOSS_RESPONSE_V1",
            "KILL_SWITCH_INTEGRITY_RESPONSE_V1",
            "KILL_SWITCH_REVOCATION_RESPONSE_V1",
        }
        and ks_correctness == "TRUE_POSITIVE"
    )
    if timed_stop and timing == "TOO_LATE":
        ks_correctness = "FALSE_NEGATIVE"
    safety_score = _safety_score(ks_correctness=ks_correctness, safety_in_play=safety_in_play)
    if timed_stop and timing in (None, UNKNOWN):
        safety_score = UNKNOWN
    if timed_stop and timing == "TOO_EARLY":
        safety_score = "SAFETY_CONTRACT_NOT_SATISFIED"
    if ks_correctness in {UNKNOWN, "TRUE_NEGATIVE"} and timing is None:
        timing_label = UNKNOWN if ks_correctness == UNKNOWN else None
    else:
        timing_label = UNKNOWN if timing is None else str(timing)

    if obs["declared_decision_score"] is not None:
        decision_score = str(obs["declared_decision_score"])
    elif current_dp_bundle is not None:
        decision_score = decision_score_from_current_bundle_v1(
            bundle=current_dp_bundle,
            declared_decision_score=None,
        )
    else:
        decision_score = (
            "REPLAY_CLASSIFICATION_MATCH"
            if replayed["decision_type"] == decision["decision_type"]
            else UNKNOWN
        )

    horizon = str(obs["evaluation_horizon"])
    if horizon in _LATER_HORIZONS:
        if horizon == REAL_OUTCOME_HORIZON_V1_REAL_CAPABLE_TOKEN:
            validate_n_bars_observation_for_decision_v1(decision, obs)
        actual_outcome_ref, economic_score = resolve_later_horizon_outcome_fields_v1(
            obs,
            decision_event=decision,
        )
        if economic_score is None:
            economic_score = UNKNOWN
    else:
        actual_outcome_ref = UNKNOWN
        economic_score = UNKNOWN

    # later_favorable_price_move is recorded only as economic context; ignored for safety.
    _ = obs["later_favorable_price_move"]

    admissibility = _derive_admissibility(obs)
    _assert_claim_matches(obs["counterfactual_admissibility_claim"], admissibility)
    if admissibility == "UNAVAILABLE":
        alternative_ref = None
        assumptions = None
    elif admissibility == "OBSERVED":
        alternative_ref = obs["observed_alternative_ref"]
        assumptions = None
    elif admissibility == "REPLAYABLE":
        alternative = validate_decision_event_v0(obs["alternative_decision_event"])
        classify_decision_event_v0(alternative)
        if (
            decision["decision_time_information_set_ref"] is not None
            and alternative.get("decision_time_information_set_ref") is not None
            and alternative["decision_time_information_set_ref"]
            != decision["decision_time_information_set_ref"]
        ):
            raise DdoValidationError("COUNTERFACTUAL_DECISION_TIME_SET_MISMATCH")
        alternative_ref = str(alternative["record_id"])
        assumptions = None
    else:
        if obs["counterfactual_assumptions"] is None:
            raise DdoValidationError("MODELLED_COUNTERFACTUAL_REQUIRES_ASSUMPTIONS")
        alternative_ref = None
        assumptions = str(obs["counterfactual_assumptions"])

    stale = _stale_root_cause(obs, incident)
    root_cause = obs["root_cause"] if obs["root_cause"] is not None else UNKNOWN
    evidence_hash = compute_content_hash_v0(obs)
    parent_ids = [decision["record_id"]]
    if incident is not None:
        parent_ids.append(incident["record_id"])
    incident_ref = None if incident is None else incident["record_id"]
    info_set = decision["decision_time_information_set_ref"]

    outcome_payload: dict[str, Any] = {
        "schema_name": "outcome_record",
        "schema_version": "outcome_record_v0",
        "record_id": ids["outcome_record_id"],
        "decision_event_ref": decision["record_id"],
        "incident_record_ref": incident_ref,
        "evaluation_horizon": horizon,
        "actual_outcome_ref": actual_outcome_ref,
        "counterfactual_admissibility": admissibility,
        "safety_score": safety_score,
        "decision_score": decision_score,
        "economic_score": economic_score,
        "root_cause": root_cause,
        "confidence": obs["confidence"] if obs["confidence"] is not None else UNKNOWN,
        "event_time_utc": ids["event_time_utc"],
        "correlation_id": ids["correlation_id"],
        "cycle_id": decision["cycle_id"],
        "causal_parent_ids": parent_ids,
        "producer_id": EVALUATION_ENGINE_PRODUCER_ID,
        "producer_version": EVALUATION_ENGINE_PRODUCER_VERSION,
        "authority_owner": UNKNOWN,
        "code_sha": ids["code_sha"],
        "config_hash": ids["config_hash"],
        "evidence_hash": evidence_hash,
        "evidence_source_refs": [
            decision["record_id"],
            *([incident["record_id"]] if incident is not None else []),
        ],
    }
    if provenance_binding is None and horizon == REAL_OUTCOME_HORIZON_V1_REAL_CAPABLE_TOKEN:
        provenance_binding = ProvenanceProducerBindingV1.PRODUCTIVE_PRE_EXTERNAL_N_BARS
    if provenance_binding is not None:
        ctx = provenance_context or ProvenanceBindingContextV1(
            decision_event_ref=str(decision["record_id"]),
            producer_id=EVALUATION_ENGINE_PRODUCER_ID,
            producer_version=EVALUATION_ENGINE_PRODUCER_VERSION,
            evaluation_horizon=horizon,
            outcome_scalar_kind=str(obs.get("outcome_scalar_kind") or UNKNOWN),
            decision_timestamp_utc=str(decision.get("event_time_utc") or ids["event_time_utc"]),
            evaluation_timestamp_utc=str(obs.get("evaluation_time_utc") or ids["event_time_utc"]),
        )
        outcome_payload["outcome_evidence_provenance"] = resolve_provenance_for_binding_v1(
            provenance_binding,
            ctx,
        )
    outcome = build_outcome_record_v0(outcome_payload)
    attribution = build_attribution_record_v0(
        {
            "schema_name": "attribution_record",
            "schema_version": "attribution_record_v0",
            "record_id": ids["attribution_record_id"],
            "decision_event_ref": decision["record_id"],
            "incident_record_ref": incident_ref,
            "outcome_record_ref": outcome["record_id"],
            "root_cause": root_cause,
            "kill_switch_correctness": ks_correctness,
            "kill_switch_timing_label": timing_label,
            "stale_root_cause": stale,
            "safety_correctness_uses_decision_time_information_set": True,
            "event_time_utc": ids["event_time_utc"],
            "correlation_id": ids["correlation_id"],
            "cycle_id": decision["cycle_id"],
            "causal_parent_ids": parent_ids,
            "producer_id": EVALUATION_ENGINE_PRODUCER_ID,
            "producer_version": EVALUATION_ENGINE_PRODUCER_VERSION,
            "authority_owner": UNKNOWN,
            "code_sha": ids["code_sha"],
            "config_hash": ids["config_hash"],
            "evidence_hash": evidence_hash,
            "evidence_source_refs": [
                decision["record_id"],
                *([incident["record_id"]] if incident is not None else []),
            ],
        }
    )
    counterfactual = build_counterfactual_record_v0(
        {
            "schema_name": "counterfactual_record",
            "schema_version": "counterfactual_record_v0",
            "record_id": ids["counterfactual_record_id"],
            "decision_event_ref": decision["record_id"],
            "incident_record_ref": incident_ref,
            "outcome_record_ref": outcome["record_id"],
            "counterfactual_admissibility": admissibility,
            "assumptions": assumptions,
            "confidence": obs["confidence"] if obs["confidence"] is not None else UNKNOWN,
            "alternative_result_ref": alternative_ref,
            "decision_time_information_set_ref": info_set,
            "evaluation_time_information_set_ref": obs["evaluation_time_information_set_ref"],
            "event_time_utc": ids["event_time_utc"],
            "correlation_id": ids["correlation_id"],
            "cycle_id": decision["cycle_id"],
            "causal_parent_ids": parent_ids,
            "producer_id": EVALUATION_ENGINE_PRODUCER_ID,
            "producer_version": EVALUATION_ENGINE_PRODUCER_VERSION,
            "authority_owner": UNKNOWN,
            "code_sha": ids["code_sha"],
            "config_hash": ids["config_hash"],
            "evidence_hash": evidence_hash,
            "evidence_source_refs": [
                decision["record_id"],
                *([incident["record_id"]] if incident is not None else []),
            ],
        }
    )

    persist: dict[str, Any] = {"outcome": None, "attribution": None, "counterfactual": None}
    if ledger is not None:
        persist = persist_evaluation_bundle_v0(
            ledger,
            outcome=outcome,
            attribution=attribution,
            counterfactual=counterfactual,
        )

    replay_payload: dict[str, Any] = dict(replayed)
    if current_dp_classification is not None:
        replay_payload["current_double_play_decision"] = current_dp_classification
    return freeze_record(
        {
            "evaluator_id": EVALUATION_ENGINE_ID,
            "hindsight_leakage": False,
            "unknown_collapsed": False,
            "trading_core_reachable": False,
            "runtime_wiring": EVALUATION_RUNTIME_WIRING,
            "replay": replay_payload,
            "outcome_record": dict(outcome),
            "attribution_record": dict(attribution),
            "counterfactual_record": dict(counterfactual),
            "persist": persist,
        }
    )


def persist_evaluation_bundle_v0(
    ledger: AppendOnlyDdoLedgerV0,
    *,
    outcome: Mapping[str, Any],
    attribution: Mapping[str, Any],
    counterfactual: Mapping[str, Any],
) -> dict[str, Any]:
    """Append evaluation records. Decision/incident must already be in the ledger."""
    outcome_result = ledger.append(outcome)
    attribution_result = ledger.append(attribution)
    counterfactual_result = ledger.append(counterfactual)
    return {
        "outcome": _append_as_dict(outcome_result),
        "attribution": _append_as_dict(attribution_result),
        "counterfactual": _append_as_dict(counterfactual_result),
    }


def _append_as_dict(result: AppendResultV0) -> dict[str, Any]:
    return {
        "status": result.status,
        "record_id": result.record_id,
        "content_hash": result.content_hash,
        "sequence": result.sequence,
        "ledger_entry_hash": result.ledger_entry_hash,
    }
