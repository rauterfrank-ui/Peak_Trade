"""Self-Learning provenance eligibility gate v1 — semantic admissibility, not trading authority."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final, Mapping

from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.outcome_evidence_provenance_v1 import (
    ExternalCapitalFlowClassV1,
    OutcomeSemanticClassV1,
    extract_outcome_provenance_from_record_v1,
    provenance_implies_productive_truth_v1,
    validate_outcome_evidence_provenance_v1,
)

GATE_ID: Final[str] = "peak_trade.learning.ddo.self_learning_provenance_eligibility_v1"
SELF_LEARNING_TRADING_AUTHORITY: Final[str] = "NONE"

# Only the verified offline handoff may consume these exact records. An
# exported label or a replayed provenance envelope is never a capability.
_kill_switch_records: ContextVar[frozenset[str]] = ContextVar(
    "verified_offline_kill_switch_records", default=frozenset()
)

TEST_SOURCE_EXCLUDED = "TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"


def is_test_surface_v1(surface: str) -> bool:
    return surface.upper() in {
        "PAPER",
        "PAPER_EXCHANGE",
        "SHADOW",
        "TESTNET",
        "INTERNAL_SIMULATED_EXECUTION",
        "PAPER_BOUNDED_OBSERVATION",
        "SHADOW_BOUNDED_OBSERVATION",
        "TESTNET_BOUNDED_OBSERVATION",
    }


def require_learning_surface_v1(surface: str) -> None:
    if is_test_surface_v1(surface):
        raise ValueError(TEST_SOURCE_EXCLUDED)


@dataclass(frozen=True)
class _ScheduledCase:
    surface: str
    source: tuple
    provenance_digest: str
    decision_ref: str
    code_sha: str
    config_hash: str


# An ephemeral capability for one reverified handoff only. Never reconstructed
# from a serialized state, receipt, tag, or command line argument.
_scheduled_case: ContextVar[_ScheduledCase | None] = ContextVar("scheduled_case", default=None)


def _require_scheduled_handoff(surface, *source):
    case = _scheduled_case.get()
    if case is None or case.surface != surface or case.source != source:
        raise ValueError(TEST_SOURCE_EXCLUDED)


def _matches_scheduled(record, provenance):
    case = _scheduled_case.get()
    if case is None:
        return False
    expected = {
        "SHADOW": (
            "SHADOW_COUNTERFACTUAL",
            "I17_SHADOW_OBS",
            "NO_EXECUTION",
            "NO_FILL",
            "I17_SHADOW_OBSERVATION",
        ),
        "PAPER_EXCHANGE": (
            "PAPER_SIMULATED_POSITION_OUTCOME",
            "INTERNAL_SIM_BRIDGE",
            "INTERNAL_SIMULATED_EXECUTION",
            "SIMULATED",
            "SEALED_BOUNDED_PAPER_EPISODE",
        ),
    }
    return (
        case.surface in expected
        and tuple(
            provenance[k]
            for k in (
                "outcome_semantic_class",
                "decision_source",
                "execution_mode_label",
                "fill_source_type",
                "outcome_source",
            )
        )
        == expected[case.surface]
        and provenance["ddo_ledger_environment"] == "dev"
        and provenance["market_observation_source"] == "PUBLIC_MD"
        and provenance["external_capital_flow_class"] == "NONE"
        and provenance["provenance_status"] == "KNOWN"
        and provenance["provenance_digest"] == case.provenance_digest
        and provenance["decision_event_ref"]
        == case.decision_ref
        == record.get("decision_event_ref")
        and record.get("code_sha") == case.code_sha
        and record.get("config_hash") == case.config_hash
    )


def is_test_operation_provenance_v1(provenance: Mapping[str, Any]) -> bool:
    return (
        provenance["ddo_ledger_environment"] in {"shadow", "testnet"}
        or is_test_surface_v1(provenance["order_environment_label"])
        or provenance["market_observation_source"] == "TESTNET_BOUNDED"
        or provenance["execution_mode_label"]
        in {"SIMULATED", "INTERNAL_SIMULATED_EXECUTION", "TESTNET"}
        or provenance["decision_source"]
        in {"INTERNAL_SIM_BRIDGE", "I67_PAPER_SIM", "I17_SHADOW_OBS", "TESTNET_COMPLETION"}
        or provenance["outcome_semantic_class"]
        in {
            OutcomeSemanticClassV1.I67_PAPER_SIM_OUTCOME.value,
            OutcomeSemanticClassV1.PAPER_SIMULATED_POSITION_OUTCOME.value,
            OutcomeSemanticClassV1.SHADOW_COUNTERFACTUAL.value,
            OutcomeSemanticClassV1.TESTNET_VENUE_EVIDENCE.value,
        }
        or provenance["fill_source_type"] in {"SIMULATED", "VENUE_TESTNET"}
    )


_ADMITTED_CLASSES: Final[frozenset[str]] = frozenset(
    {
        OutcomeSemanticClassV1.OBSERVED_PRODUCTIVE_PRE_EXTERNAL.value,
        OutcomeSemanticClassV1.INTERNAL_SIMULATED_OUTCOME.value,
        OutcomeSemanticClassV1.REPLAY_HISTORICAL.value,
        OutcomeSemanticClassV1.DDO_OBSERVATION_ONLY.value,
        OutcomeSemanticClassV1.CANARY_EVIDENCE.value,
    }
)

_REJECTED_EXTERNAL_CAPITAL: Final[frozenset[str]] = frozenset(
    {
        ExternalCapitalFlowClassV1.DEPOSIT.value,
        ExternalCapitalFlowClassV1.WITHDRAWAL.value,
        ExternalCapitalFlowClassV1.INTERNAL_TRANSFER.value,
        ExternalCapitalFlowClassV1.AMBIGUOUS.value,
    }
)


@dataclass(frozen=True)
class SelfLearningEligibilityResultV1:
    admitted: bool
    reason_code: str
    outcome_semantic_class: str
    provenance_digest: str | None


def evaluate_self_learning_provenance_eligibility_v1(
    outcome_record: Mapping[str, Any],
    *,
    prior_outcome_semantic_class: str | None = None,
) -> SelfLearningEligibilityResultV1:
    block = outcome_record.get("outcome_evidence_provenance")
    if block is None:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code="LEGACY_OUTCOME_MISSING_PROVENANCE",
            outcome_semantic_class=OutcomeSemanticClassV1.UNKNOWN.value,
            provenance_digest=None,
        )
    provenance = validate_outcome_evidence_provenance_v1(block)
    status = str(provenance["provenance_status"])
    oclass = str(provenance["outcome_semantic_class"])
    digest = str(provenance["provenance_digest"])
    if provenance["outcome_source"] == "OFFLINE_KILL_SWITCH_V1" and (
        outcome_record.get("content_hash") not in _kill_switch_records.get()
        or oclass != OutcomeSemanticClassV1.DDO_OBSERVATION_ONLY.value
    ):
        return SelfLearningEligibilityResultV1(
            False, "KILL_SWITCH_REQUIRES_VERIFIED_OFFLINE_HANDOFF", oclass, digest
        )
    if status in {"UNKNOWN", "AMBIGUOUS"}:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code=f"PROVENANCE_STATUS_{status}",
            outcome_semantic_class=oclass,
            provenance_digest=digest,
        )
    if oclass in {OutcomeSemanticClassV1.UNKNOWN.value, OutcomeSemanticClassV1.AMBIGUOUS.value}:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code=f"OUTCOME_SEMANTIC_CLASS_{oclass}",
            outcome_semantic_class=oclass,
            provenance_digest=digest,
        )
    ext = str(provenance["external_capital_flow_class"])
    if ext in _REJECTED_EXTERNAL_CAPITAL:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code="EXTERNAL_CAPITAL_FLOW_NOT_TRADING_OUTCOME",
            outcome_semantic_class=oclass,
            provenance_digest=digest,
        )
    if is_test_operation_provenance_v1(provenance):
        if _matches_scheduled(outcome_record, provenance) and prior_outcome_semantic_class in (
            None,
            oclass,
        ):
            return SelfLearningEligibilityResultV1(True, "SCHEDULED_OFFLINE_ONLY", oclass, digest)
        return SelfLearningEligibilityResultV1(False, TEST_SOURCE_EXCLUDED, oclass, digest)
    if oclass not in _ADMITTED_CLASSES:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code="OUTCOME_CLASS_NOT_ADMITTED",
            outcome_semantic_class=oclass,
            provenance_digest=digest,
        )
    if prior_outcome_semantic_class is not None and prior_outcome_semantic_class != oclass:
        return SelfLearningEligibilityResultV1(
            admitted=False,
            reason_code="INCOMPATIBLE_OUTCOME_CLASS_IN_SCOPE",
            outcome_semantic_class=oclass,
            provenance_digest=digest,
        )
    _ = provenance_implies_productive_truth_v1(provenance)
    return SelfLearningEligibilityResultV1(
        admitted=True,
        reason_code="ADMITTED",
        outcome_semantic_class=oclass,
        provenance_digest=digest,
    )


def require_self_learning_provenance_eligibility_v1(
    outcome_record: Mapping[str, Any],
    *,
    prior_outcome_semantic_class: str | None = None,
) -> SelfLearningEligibilityResultV1:
    result = evaluate_self_learning_provenance_eligibility_v1(
        outcome_record, prior_outcome_semantic_class=prior_outcome_semantic_class
    )
    if not result.admitted:
        raise DdoValidationError(result.reason_code)
    return result


def outcome_semantic_class_from_record_v1(outcome_record: Mapping[str, Any]) -> str:
    prov = extract_outcome_provenance_from_record_v1(outcome_record)
    if prov is None:
        return OutcomeSemanticClassV1.UNKNOWN.value
    return str(prov["outcome_semantic_class"])
