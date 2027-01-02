"""Phase 11 Canonical Meta-Learning v1 (research evidence only).

Analyzes existing Phase 1-7 research evidence to describe recurrent or
associative properties of the research process. This layer does not invent
identity, robustness, comparability, failure, or reality-gap truth. It does
not mutate historical records, write config, promote, fund, or submit orders.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Mapping, Sequence

from src.experiments.offline_learning_permissions_v1 import require_offline_permissions
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    require_learning_surface_v1,
)
from src.experiments.canonical_comparison_ssot_v1 import (
    CanonicalComparisonRequestV1,
    ComparisonCandidateV1,
    ComparisonCompatibilityContractV1,
    OVERALL_COMPARABLE,
    SCHEMA_VERSION as COMPARISON_SSOT_VERSION,
    build_canonical_comparison_result_v1,
    comparison_inputs_v1,
    read_comparison_inputs_v1,
    _optional_time_horizon,
    _optional_market_universe,
)
from src.experiments.canonical_experiment_identity_v1 import (
    CanonicalExperimentIdentityError,
    validate_canonical_experiment_identity_v1,
)
from src.experiments.canonical_experiment_memory_v1 import derive_experiment_id_v1
from src.experiments.canonical_failure_memory_v1 import (
    SCHEMA_VERSION as FAILURE_MEMORY_VERSION,
    validate_canonical_failure_memory_record_v1,
)
from src.experiments.canonical_reality_gap_store_v1 import (
    SCHEMA_VERSION as REALITY_GAP_VERSION,
    validate_canonical_reality_gap_record_v1,
)
from src.meta.learning_loop.contract_safety_v1 import (
    compute_content_sha256,
)

SCHEMA_VERSION: Final[str] = "canonical_meta_learning_v1"
META_LEARNING_DOMAIN: Final[str] = "peak_trade.canonical_meta_learning.v1"
DIGEST_ALGORITHM: Final[str] = "sha256"
RECORD_COMPLETENESS_COMPLETE: Final[str] = "COMPLETE"
EVALUATION_POLICY_VERSION: Final[str] = "canonical_meta_learning_policy_v1"
METRIC_DEFINITION_VERSION: Final[str] = "canonical_robustness_metrics_v1"
ROBUSTNESS_SUITE_VERSION: Final[str] = "canonical_robustness_suite_v1"
IDENTITY_SCHEMA_VERSION: Final[str] = "canonical_experiment_identity_v1"
EXPERIMENT_MEMORY_SCHEMA_VERSION: Final[str] = "canonical_experiment_memory_v1"

META_LEARNING_PRESENT: Final[bool] = True
META_LEARNING_AUTHORITY: Final[str] = "RESEARCH_ONLY"
META_LEARNING_HAS_RUNTIME_AUTHORITY: Final[bool] = False
META_LEARNING_CAN_MUTATE_LIVE_CONFIG: Final[bool] = False
META_LEARNING_CAN_WRITE_LIVE_CONFIG: Final[bool] = False
META_LEARNING_CAN_PROMOTE: Final[bool] = False
META_LEARNING_CAN_PROMOTE_TO_LIVE: Final[bool] = False
META_LEARNING_CAN_INCREASE_RISK: Final[bool] = False
META_LEARNING_CAN_INCREASE_LEVERAGE: Final[bool] = False
META_LEARNING_CAN_FUND: Final[bool] = False
META_LEARNING_CAN_SUBMIT_ORDER: Final[bool] = False
META_LEARNING_CAN_ARM: Final[bool] = False
META_LEARNING_CAN_ENABLE: Final[bool] = False
META_LEARNING_CAN_CREATE_CONFIRM_TOKEN: Final[bool] = False
META_LEARNING_CAN_USE_CONFIRM_TOKEN: Final[bool] = False
META_LEARNING_CAN_AUTHORIZE_CANARY: Final[bool] = False
AUTONOMOUS_CHAMPION_SWAP: Final[bool] = False
AUTONOMOUS_PROMOTION: Final[bool] = False
LEARNING_MAY_AUTONOMOUSLY_REPLACE_CORE_LOGIC: Final[bool] = False
SELF_LEARNING_SELF_AUTHORIZING_SEPARATION: Final[bool] = True
SELF_LEARNING_NOT_SELF_AUTHORIZING: Final[bool] = True
HISTORICAL_RECORD_MUTATION: Final[bool] = False
PRODUCTIVE_CONFIG_MUTATION: Final[bool] = False
CORRELATION_IS_NOT_CAUSALITY: Final[bool] = True
NO_LOOKAHEAD: Final[bool] = True
NO_SILENT_ZERO_DEFAULT: Final[bool] = True
PROMOTION_AUTHORITY: Final[str] = "NONE"
RUNTIME_AUTHORITY_IMPACT: Final[str] = "NONE"
PHASE_12_STARTED: Final[bool] = False

STATUS_PASS: Final[str] = "PASS"
STATUS_FAIL: Final[str] = "FAIL"
STATUS_BLOCKED: Final[str] = "BLOCKED"
STATUS_NOT_APPLICABLE: Final[str] = "NOT_APPLICABLE"
STATUS_NOT_EVALUATED: Final[str] = "NOT_EVALUATED"
STATUS_BLOCKED_MISSING_CAPABILITY: Final[str] = "BLOCKED_MISSING_CAPABILITY"
TEST_STATUSES: Final[tuple[str, ...]] = (
    STATUS_PASS,
    STATUS_FAIL,
    STATUS_BLOCKED,
    STATUS_NOT_APPLICABLE,
    STATUS_NOT_EVALUATED,
    STATUS_BLOCKED_MISSING_CAPABILITY,
)
OOS_TEST_IDS: Final[tuple[str, ...]] = ("WALK_FORWARD", "ROLLING_OOS")
INSAMPLE_TEST_ID: Final[str] = "TRAIN_VALIDATION_HOLDOUT"
COST_GAP_DIMENSIONS: Final[tuple[str, ...]] = ("fee", "slippage", "funding")
COST_DIMENSION_DIGEST_FIELDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "fee": "fee_model_digest",
        "slippage": "slippage_model_digest",
        "funding": "funding_model_digest",
    }
)

QUESTION_STRATEGY_FAMILY_OOS_SURVIVAL: Final[str] = "STRATEGY_FAMILY_OOS_SURVIVAL"
QUESTION_PARAMETER_REGION_REPEATED_OVERFIT: Final[str] = "PARAMETER_REGION_REPEATED_OVERFIT"
QUESTION_SEARCH_SPACE_FALSE_POSITIVES: Final[str] = "SEARCH_SPACE_FALSE_POSITIVES"
QUESTION_ROBUSTNESS_REALITY_GAP_ASSOCIATION: Final[str] = "ROBUSTNESS_REALITY_GAP_ASSOCIATION"
QUESTION_BACKTEST_METRIC_PREDICTIVE_ASSOCIATION: Final[str] = (
    "BACKTEST_METRIC_PREDICTIVE_ASSOCIATION"
)
QUESTION_COST_MODEL_REALITY_UNDERESTIMATION: Final[str] = "COST_MODEL_REALITY_UNDERESTIMATION"
QUESTION_REGIME_RECURRING_FAILURE_MODES: Final[str] = "REGIME_RECURRING_FAILURE_MODES"
QUESTION_PARAMETER_INSTABILITY: Final[str] = "PARAMETER_INSTABILITY"
QUESTION_HYPOTHESIS_KIND_POOR_RESULTS: Final[str] = "HYPOTHESIS_KIND_POOR_RESULTS"
QUESTION_RESEARCH_PATH_INFORMATION_GAIN: Final[str] = "RESEARCH_PATH_INFORMATION_GAIN"
CANONICAL_QUESTIONS: Final[tuple[str, ...]] = (
    QUESTION_STRATEGY_FAMILY_OOS_SURVIVAL,
    QUESTION_PARAMETER_REGION_REPEATED_OVERFIT,
    QUESTION_SEARCH_SPACE_FALSE_POSITIVES,
    QUESTION_ROBUSTNESS_REALITY_GAP_ASSOCIATION,
    QUESTION_BACKTEST_METRIC_PREDICTIVE_ASSOCIATION,
    QUESTION_COST_MODEL_REALITY_UNDERESTIMATION,
    QUESTION_REGIME_RECURRING_FAILURE_MODES,
    QUESTION_PARAMETER_INSTABILITY,
    QUESTION_HYPOTHESIS_KIND_POOR_RESULTS,
    QUESTION_RESEARCH_PATH_INFORMATION_GAIN,
)

EVIDENCE_COMPUTED: Final[str] = "COMPUTED"
EVIDENCE_INSUFFICIENT_EVIDENCE: Final[str] = "INSUFFICIENT_EVIDENCE"
EVIDENCE_REJECTED_COMPARABILITY: Final[str] = "REJECTED_COMPARABILITY"
EVIDENCE_INSUFFICIENT_SAMPLE: Final[str] = "INSUFFICIENT_SAMPLE"
CLAIM_TYPE_NONE: Final[str] = "NONE"
CLAIM_TYPE_DESCRIPTIVE: Final[str] = "DESCRIPTIVE"
CLAIM_TYPE_ASSOCIATION: Final[str] = "ASSOCIATION"
CLAIM_STRENGTH_NONE: Final[str] = "NONE"
CLAIM_STRENGTH_WEAK: Final[str] = "WEAK"
OOS_SURVIVED: Final[str] = "SURVIVED"
OOS_FAILED: Final[str] = "FAILED"
OOS_UNKNOWN: Final[str] = "UNKNOWN"
PROPOSAL_PRIORITIZE_RESEARCH: Final[str] = "PRIORITIZE_RESEARCH"
PROPOSAL_DEPRIORITIZE_RESEARCH: Final[str] = "DEPRIORITIZE_RESEARCH"
PROPOSAL_INVESTIGATE: Final[str] = "INVESTIGATE"
PROPOSAL_RETEST: Final[str] = "RETEST_WITH_EXPLICIT_REASON"
CANONICAL_PROPOSAL_KINDS: Final[tuple[str, ...]] = (
    PROPOSAL_PRIORITIZE_RESEARCH,
    PROPOSAL_DEPRIORITIZE_RESEARCH,
    PROPOSAL_INVESTIGATE,
    PROPOSAL_RETEST,
)
OVERALL_COMPLETE: Final[str] = "META_LEARNING_COMPLETE"
RESEARCH_PUBLIC_OKX_MARK: Final = "RESEARCH_PUBLIC_OKX_MARK"

OBSERVED_SURFACES: Final[tuple[str, ...]] = (
    RESEARCH_PUBLIC_OKX_MARK,
    "SHADOW",
    "PAPER_EXCHANGE",
    "TESTNET",
    "LIVE",
)

_CREATED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_UNAVAILABLE_TOKENS = frozenset(
    {
        "",
        "unknown",
        "unavailable",
        "n/a",
        "na",
        "none",
        "null",
        "implicit",
        "default",
        "compatible",
        "zero",
    }
)

_LOGGER = logging.getLogger(__name__)


class MetaLearningValidationError(ValueError):
    """Fail-closed Canonical Meta-Learning v1 validation error."""


class MetaAnalysisMismatch(MetaLearningValidationError):
    """Rehashed findings diverge from their measurement inputs."""


@dataclass(frozen=True)
class MetaLearningLaterOutcomeV1:
    observed_surface: str
    metric_name: str
    value: float
    observed_at: str


@dataclass(frozen=True)
class MetaLearningExperimentUnitV1:
    experiment_identity: Mapping[str, Any]
    evidence_created_at: str
    strategy_family: str
    hypothesis_id: str
    hypothesis_kind: str
    search_space_id: str
    parameter_region: Mapping[str, Any]
    regime: str
    time_horizon: Mapping[str, str]
    market_universe: Sequence[str]
    robustness_test_statuses: Mapping[str, str]
    backtest_metrics: Mapping[str, float]
    research_path_id: str | None = None
    parameter_stability: float | None = None
    later_outcome: MetaLearningLaterOutcomeV1 | None = None
    robustness_suite_version: str = ROBUSTNESS_SUITE_VERSION
    metric_definitions: str = METRIC_DEFINITION_VERSION
    opening_reference_digest: str | None = None


@dataclass(frozen=True)
class MetaLearningPolicyV1:
    min_sample_size_descriptive: int
    min_sample_size_associative: int
    min_recurrence_count: int
    min_parameter_stability: float
    evaluation_policy_version: str = EVALUATION_POLICY_VERSION


@dataclass(frozen=True)
class CanonicalMetaLearningRequestV1:
    units: Sequence[MetaLearningExperimentUnitV1]
    created_at: str
    policy: MetaLearningPolicyV1
    failure_records: Sequence[Mapping[str, Any]] = ()
    reality_gap_records: Sequence[Mapping[str, Any]] = ()
    compatibility_contract: ComparisonCompatibilityContractV1 | None = None
    metric_definitions: str = METRIC_DEFINITION_VERSION
    offline_pair_receipt: Mapping[str, Any] | None = None
    robustness_suite_version: str = ROBUSTNESS_SUITE_VERSION
    shadow_research_archive: object | None = None
    eth_mark_archive: Path | None = None
    eth_failure_evidence_root: Path | None = None


_REPLICATION_QUESTION = "REPLICATE_UNRESOLVED_MODELED_PAIR"
HISTORICAL_ETH_FUNCTIONAL_WALK_FORWARD_V1 = "historical_eth_adaptive_ma_walk_forward.v1"
_PANEL_REPLICATION_QUESTION = "REPLICATE_DAY_SENSITIVE_MODELED_PAIR"
_WINDOW_REPLICATION_QUESTION = "REPLICATE_SELECTION_ABOVE_COMMON_REFERENCE_ON_DISTINCT_WINDOW"


ADA_EXECUTION_STUDY = "measure_signal_to_eligible_order_book"
ADA_REPLICATION = "repeat_double_play_vs_continuous_long"


def select_ada_offline_study_v1(*, agenda, source_class, decision_ns, next_start_ns, receipt=None):
    """Select a research path from the caller's ordered agenda, with a budget of one."""
    from src.evaluation.golden_vectors.integration.ada_window_receipt_v1 import (
        CONTROL,
        MARKET,
        DURATION_NS,
        INSTRUMENT,
        KIND,
        MEASUREMENT_TERMS,
        PROTOCOL,
        validate_measurement_v1,
    )
    from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1

    if (
        not agenda
        or len(set(agenda)) != len(agenda)
        or not set(agenda) <= {ADA_EXECUTION_STUDY, ADA_REPLICATION}
        or source_class not in {CONTROL, MARKET}
        or type(decision_ns) is not int
        or type(next_start_ns) is not int
        or not 0 < decision_ns < next_start_ns
    ):
        raise MetaLearningValidationError("ADA_FOLLOW_UP_PLAN_INVALID")
    plan = dict(
        instrument=INSTRUMENT,
        protocol=PROTOCOL,
        source_class=source_class,
        start_ns=next_start_ns,
        end_ns=next_start_ns + DURATION_NS,
    )
    candidates = [dict(**plan, research_path=path) for path in agenda]
    for candidate in candidates:
        candidate["experiment_request_id"] = binding_digest_v1("ada_offline_study", candidate)

    proposal = None
    observed_difference = None
    if receipt is not None:
        body = receipt["body"]
        measurement = body["measurement"]
        if (
            binding_digest_v1(KIND, body) != receipt["id"]
            or body["authority"] != "NONE"
            or body["schema_version"] != "gvef_ada_double_play_window.v1"
            or body["protocol"] != PROTOCOL
            or body["measurement_terms"] != MEASUREMENT_TERMS
            or body["instrument"] != INSTRUMENT
            or body["source"]["class"] != source_class
            or not measurement["ende_ns"] <= body["known_ns"] <= decision_ns
        ):
            raise MetaLearningValidationError("ADA_FOLLOW_UP_RECEIPT_MISMATCH")
        validate_measurement_v1(measurement, body["source"])
        if measurement["status"] == "ausgewertet":
            observed_difference = measurement["differenz_double_play_minus_long_usdt"]
            proposal = _proposal(
                PROPOSAL_PRIORITIZE_RESEARCH,
                target_kind="research_path",
                target=ADA_REPLICATION,
                reason="REMEASURE_ONE_MODELED_ADA_PAIR",
                question_id="REPLICATE_ADA_NET_DIFFERENCE_ON_DISTINCT_WINDOW",
                claim_type=CLAIM_TYPE_NONE,
            )
    # Scope is the declared ADA agenda. Stable ordering preserves other priorities.
    ordered = sorted(
        candidates, key=lambda c: not (proposal and c["research_path"] == proposal["target"])
    )
    return dict(
        schema_version="ada_offline_study_selection.v1",
        authority="RESEARCH_ONLY",
        decision_ns=decision_ns,
        receipt_id=receipt["id"] if receipt else None,
        observed_double_play_minus_long_usdt=observed_difference,
        economic_proposal=proposal,
        input_agenda=list(agenda),
        ordered_candidates=ordered,
        selected=ordered[0],
    )


def _window_replication_question(receipt, units, created_at):
    from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1
    from src.evaluation.golden_vectors.integration.offline_window_receipt_v1 import (
        WINDOW_CLAIM,
        WINDOW_KIND,
        window_differences_v1,
    )

    body = receipt["body"]
    arms = body["arms"]
    differences = window_differences_v1(arms)
    by_id = {u["experiment_id"]: u for u in units}
    if (
        receipt["id"] != binding_digest_v1(WINDOW_KIND, body)
        or body["claim"] != WINDOW_CLAIM
        or body["authority"] != "NONE"
        or _utc_order_key(_require_created_at(body["known_at"])) > _utc_order_key(created_at)
        or body["differences"] != differences
        or any(
            by_id.get(arms[role]["experiment_id"], {}).get("parameter_region")
            != arms[role]["parameters"]
            for role in ("panel_selection", "single_selection")
        )
    ):
        raise MetaLearningValidationError("WINDOW_META_RECEIPT_MISMATCH")
    # One observed research window supports a replication hypothesis only.
    # Compare the winner independently with the common reference, also when the single selection wins.
    question = _WINDOW_REPLICATION_QUESTION
    proposals = []
    delta = differences["panel_minus_single_usdt"]
    winner = arms["panel_selection" if delta > 0 else "single_selection"]
    if delta != 0 and winner["net_pnl_usdt"] > arms["reference"]["net_pnl_usdt"]:
        proposals.append(
            _proposal(
                PROPOSAL_PRIORITIZE_RESEARCH,
                target_kind="parameter_region",
                target=derive_meta_parameter_region_digest_v1(winner["parameters"]),
                reason="REMEASURE_WINDOW_SELECTION_ABOVE_REFERENCE",
                question_id=question,
                claim_type=CLAIM_TYPE_NONE,
            )
        )
    return {
        "question_id": question,
        "claim_type": CLAIM_TYPE_NONE,
        "window_sample_size": 1,
        "generalization_established": False,
        "claim_strength": CLAIM_STRENGTH_NONE,
        "causal_claim": False,
        "offline_pair_receipt": dict(receipt),
        "research_proposals": proposals,
    }


def _offline_replication_question(receipt, units, created_at):
    from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1

    body = receipt["body"]
    if body["schema_version"] == "gvef_offline_selection_window.v1":
        return _window_replication_question(receipt, units, created_at)
    panel = body["schema_version"] == "gvef_offline_pair_panel.v1"
    kind = "offline_pair_panel" if panel else "offline_pair"
    expected_claim = (
        "RETROSPECTIVE_MODELED_NET_PNL_ON_THREE_DISTINCT_UTC_DAYS"
        if panel
        else "RETROSPECTIVE_MODELED_NET_PNL_ON_ONE_HELD_OUT_WINDOW"
    )
    by_id = {unit["experiment_id"]: unit for unit in units}
    if (
        receipt["id"] != binding_digest_v1(kind, body)
        or (not panel and body["schema_version"] != "gvef_offline_pair_assessment.v1")
        or body["claim"] != expected_claim
        or body["authority"] != "NONE"
        or _utc_order_key(_require_created_at(body["known_at"])) > _utc_order_key(created_at)
        or body["reference"] == body["candidate"]
        or any(
            _utc_order_key(unit["evidence_created_at"]) > _utc_order_key(body["known_at"])
            for unit in units
            if unit["experiment_id"] in (body["reference"], body["candidate"])
        )
        or not {body["reference"], body["candidate"]} <= by_id.keys()
    ):
        raise MetaLearningValidationError("OFFLINE_PAIR_RECEIPT_BINDING_MISMATCH")
    question = _REPLICATION_QUESTION
    if panel:
        from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
            offline_pair_panel_totals_v1,
        )

        for key, value in offline_pair_panel_totals_v1(body["days"]).items():
            if body[key] != value:
                raise MetaLearningValidationError("OFFLINE_PAIR_PANEL_TOTAL_MISMATCH")
        question = _PANEL_REPLICATION_QUESTION
        deltas = body["net_delta_omitting_day_usdt"].values()
        low, high = min(deltas), max(deltas)
    else:
        low, high = body["within_day_interval_usdt"]
        if _require_finite_number("interval.low", low) > _require_finite_number(
            "interval.high", high
        ):
            raise MetaLearningValidationError("OFFLINE_PAIR_RECEIPT_INTERVAL")
    proposals = []
    if low <= 0 <= high:
        proposals.append(
            _proposal(
                PROPOSAL_PRIORITIZE_RESEARCH,
                target_kind="parameter_region",
                target=derive_meta_parameter_region_digest_v1(
                    by_id[body["candidate"]]["parameter_region"]
                ),
                reason="REPLICATE_ON_DISTINCT_MARKET_WINDOW",
                question_id=question,
                claim_type=CLAIM_TYPE_DESCRIPTIVE,
            )
        )
    return {
        "question_id": question,
        "claim_type": CLAIM_TYPE_DESCRIPTIVE,
        "claim_strength": CLAIM_STRENGTH_NONE,
        "causal_claim": False,
        "offline_pair_receipt": dict(receipt),
        "research_proposals": proposals,
    }


def canonical_meta_learning_policy_v1() -> MetaLearningPolicyV1:
    return MetaLearningPolicyV1(
        evaluation_policy_version=EVALUATION_POLICY_VERSION,
        min_sample_size_descriptive=3,
        min_sample_size_associative=8,
        min_recurrence_count=2,
        min_parameter_stability=0.5,
    )


def build_canonical_meta_learning_v1(
    request: CanonicalMetaLearningRequestV1,
) -> Mapping[str, Any]:
    record = _compute_analysis(request)
    _validate_envelope(record)
    _LOGGER.info(
        "canonical_meta_learning_v1 built identity=%s experiments=%s authority=%s",
        record["meta_learning_identity"],
        record["input_lineage"]["experiment_ids"],
        META_LEARNING_AUTHORITY,
    )
    return _freeze(record)


def _compute_analysis(request):
    created_at = _require_created_at(request.created_at)
    metric_definitions = _require_phase4_token(
        "metric_definitions", request.metric_definitions, METRIC_DEFINITION_VERSION
    )
    robustness_suite_version = _require_phase4_token(
        "robustness_suite_version",
        request.robustness_suite_version,
        ROBUSTNESS_SUITE_VERSION,
    )
    policy = _canonicalize_policy(request.policy)
    bound_units = _canonicalize_units(
        request.units,
        created_at=created_at,
        metric_definitions=metric_definitions,
        robustness_suite_version=robustness_suite_version,
    )
    failure_records = _canonicalize_failure_records(
        request.failure_records, bound_units, created_at=created_at
    )
    decision_links = _eth_failure_links(request, bound_units, failure_records)
    gap_records = _canonicalize_gap_records(
        request.reality_gap_records,
        bound_units,
        created_at=created_at,
        shadow_research_archive=request.shadow_research_archive,
    )
    for failure in failure_records:
        if failure["failure_class"] == "REJECTED_REALITY_GAP" and not any(
            gap["experiment_id"] == failure["experiment_id"]
            and gap["overall_disposition"] == failure["failure_class"]
            and gap["evidence_refs"] == failure["evidence_refs"]
            and _utc_order_key(gap["created_at"]) == _utc_order_key(failure["created_at"])
            for gap in gap_records
        ):
            raise MetaLearningValidationError("REALITY_GAP_FAILURE_REQUIRES_BOUND_OBSERVATION")
    # This protocol measures the modeled MA selection procedure. Its receipt
    # supplies no independent economic outcome, including on historical replay.
    functional_ids = {
        unit["experiment_id"]
        for unit in bound_units
        if unit["experiment_identity"]["strategy_identity"]
        == HISTORICAL_ETH_FUNCTIONAL_WALK_FORWARD_V1
    }
    eligible_units = [unit for unit in bound_units if unit["experiment_id"] not in functional_ids]
    pair_results, cohorts = _partition_comparable_cohorts(
        eligible_units, request.compatibility_contract, created_at
    )
    # A wrong directional forecast establishes no cause of rejection.
    # Preserve the externally supplied label for replay, exclude it from
    # recurrence counts and proposals until a gate owner substantiates it.
    diagnostic_ids = {row["failure_record_id"] for row in decision_links}
    questions = _evaluate_questions(
        bound_units=eligible_units,
        cohorts=cohorts,
        failure_records=[
            row for row in failure_records if row["failure_record_id"] not in diagnostic_ids
        ],
        gap_records=gap_records,
        policy=policy,
    )
    if request.offline_pair_receipt is not None:
        questions.append(
            _offline_replication_question(request.offline_pair_receipt, eligible_units, created_at)
        )
    research_proposals = _collect_proposals(questions)
    input_lineage = {
        "contract_versions": {
            "comparison_ssot": COMPARISON_SSOT_VERSION,
            "experiment_identity": IDENTITY_SCHEMA_VERSION,
            "experiment_memory": EXPERIMENT_MEMORY_SCHEMA_VERSION,
            "failure_memory": FAILURE_MEMORY_VERSION,
            "meta_learning": SCHEMA_VERSION,
            "metric_definitions": metric_definitions,
            "reality_gap_store": REALITY_GAP_VERSION,
            "robustness_suite": robustness_suite_version,
        },
        "experiment_ids": [item["experiment_id"] for item in bound_units],
        "failure_record_ids": [item["failure_record_id"] for item in failure_records],
        "identity_digests": [item["identity_digest"] for item in bound_units],
        "reality_gap_record_ids": [item["reality_gap_record_id"] for item in gap_records],
    }
    if decision_links:
        input_lineage["eth_mark_failure_links"] = decision_links
        input_lineage["eth_forecast_diagnostic_only"] = sorted(diagnostic_ids)
    opening_observations = [
        dict(
            experiment_id=item["experiment_id"],
            regime=item["regime"],
            as_of=item["time_horizon"]["start"],
            reference_digest=item["opening_reference_digest"],
        )
        for item in bound_units
        if "opening_reference_digest" in item
    ]
    if opening_observations:
        input_lineage["opening_observations"] = opening_observations
    if functional_ids:
        input_lineage["functional_only_experiment_ids"] = sorted(functional_ids)
    body = {
        "analysis_inputs": {
            "revision": "sl11.i27.v1",
            "units": bound_units,
            "failure_records": failure_records,
            "reality_gap_records": gap_records,
            "compatibility_contract": comparison_inputs_v1((), request.compatibility_contract)[
                "compatibility_contract"
            ],
            "offline_pair_receipt": _plain_mapping(request.offline_pair_receipt),
        },
        "autonomous_champion_swap": AUTONOMOUS_CHAMPION_SWAP,
        "autonomous_promotion": AUTONOMOUS_PROMOTION,
        "champion_experiment_id": None,
        "comparable_cohorts": [
            {
                "cohort_id": cohort["cohort_id"],
                "experiment_ids": list(cohort["experiment_ids"]),
            }
            for cohort in cohorts
        ],
        "comparison_pair_results": pair_results,
        "completeness": RECORD_COMPLETENESS_COMPLETE,
        "correlation_is_not_causality": CORRELATION_IS_NOT_CAUSALITY,
        "created_at": created_at,
        "digest_algorithm": DIGEST_ALGORITHM,
        "evaluation_policy": policy,
        "historical_record_mutation": HISTORICAL_RECORD_MUTATION,
        "input_lineage": input_lineage,
        "learning_may_autonomously_replace_core_logic": (
            LEARNING_MAY_AUTONOMOUSLY_REPLACE_CORE_LOGIC
        ),
        "meta_learning_authority": META_LEARNING_AUTHORITY,
        "meta_learning_can_arm": META_LEARNING_CAN_ARM,
        "meta_learning_can_authorize_canary": META_LEARNING_CAN_AUTHORIZE_CANARY,
        "meta_learning_can_create_confirm_token": META_LEARNING_CAN_CREATE_CONFIRM_TOKEN,
        "meta_learning_can_enable": META_LEARNING_CAN_ENABLE,
        "meta_learning_can_fund": META_LEARNING_CAN_FUND,
        "meta_learning_can_increase_leverage": META_LEARNING_CAN_INCREASE_LEVERAGE,
        "meta_learning_can_increase_risk": META_LEARNING_CAN_INCREASE_RISK,
        "meta_learning_can_mutate_live_config": META_LEARNING_CAN_MUTATE_LIVE_CONFIG,
        "meta_learning_can_promote": META_LEARNING_CAN_PROMOTE,
        "meta_learning_can_promote_to_live": META_LEARNING_CAN_PROMOTE_TO_LIVE,
        "meta_learning_can_submit_order": META_LEARNING_CAN_SUBMIT_ORDER,
        "meta_learning_can_use_confirm_token": META_LEARNING_CAN_USE_CONFIRM_TOKEN,
        "meta_learning_can_write_live_config": META_LEARNING_CAN_WRITE_LIVE_CONFIG,
        "meta_learning_domain": META_LEARNING_DOMAIN,
        "meta_learning_has_runtime_authority": META_LEARNING_HAS_RUNTIME_AUTHORITY,
        "meta_learning_present": META_LEARNING_PRESENT,
        "no_lookahead": NO_LOOKAHEAD,
        "no_silent_zero_default": NO_SILENT_ZERO_DEFAULT,
        "overall_status": OVERALL_COMPLETE,
        "phase_12_started": PHASE_12_STARTED,
        "productive_config_mutation": PRODUCTIVE_CONFIG_MUTATION,
        "promotion_authority": PROMOTION_AUTHORITY,
        "questions": questions,
        "ranked_experiment_ids": [],
        "research_proposals": research_proposals,
        "runtime_authority_impact": RUNTIME_AUTHORITY_IMPACT,
        "schema_version": SCHEMA_VERSION,
        "self_learning_not_self_authorizing": SELF_LEARNING_NOT_SELF_AUTHORIZING,
        "self_learning_self_authorizing_separation": SELF_LEARNING_SELF_AUTHORIZING_SEPARATION,
    }
    meta_learning_identity = derive_meta_learning_identity_v1(body)
    record = dict(body)
    record["meta_learning_identity"] = meta_learning_identity
    record["integrity"] = {
        "content_sha256": compute_content_sha256(
            {key: value for key, value in record.items() if key != "integrity"}
        )
    }
    return record


def derive_meta_learning_identity_v1(record_without_ids: Mapping[str, Any]) -> str:
    payload = {
        key: value
        for key, value in _plain_mapping(record_without_ids).items()
        if key not in {"meta_learning_identity", "integrity"}
    }
    envelope = {
        "digest_algorithm": DIGEST_ALGORITHM,
        "digest_domain": f"{META_LEARNING_DOMAIN}.meta_learning_identity",
        "payload": payload,
        "schema_version": SCHEMA_VERSION,
    }
    return compute_content_sha256(envelope)


def canonical_record_payload_v1(record: Mapping[str, Any]) -> dict[str, Any]:
    return _plain_mapping(record)


def validate_canonical_meta_learning_v1(
    record: Mapping[str, Any],
    *,
    shadow_research_archive=None,
    eth_mark_archive=None,
    eth_failure_evidence_root=None,
) -> None:
    try:
        payload = _validate_envelope(record)
        if "analysis_inputs" in payload:
            _replay_analysis(
                payload, shadow_research_archive, eth_mark_archive, eth_failure_evidence_root
            )
        else:
            _require_neutral_archive(payload)
    except (TypeError, KeyError, AttributeError, IndexError, OverflowError) as exc:
        raise MetaLearningValidationError("malformed meta evidence") from exc


def _replay_analysis(payload, shadow_research_archive, eth_mark_archive, eth_failure_evidence_root):
    inputs = payload["analysis_inputs"]

    def read_unit(row):
        data = dict(row)
        data.pop("experiment_id")
        data.pop("identity_digest")
        if data["later_outcome"] is not None:
            data["later_outcome"] = MetaLearningLaterOutcomeV1(**data["later_outcome"])
        return MetaLearningExperimentUnitV1(**data)

    _, contract = read_comparison_inputs_v1(
        {"candidates": [], "compatibility_contract": inputs["compatibility_contract"]}
    )
    request = CanonicalMetaLearningRequestV1(
        units=tuple(read_unit(row) for row in inputs["units"]),
        created_at=payload["created_at"],
        policy=MetaLearningPolicyV1(**payload["evaluation_policy"]),
        failure_records=inputs["failure_records"],
        reality_gap_records=inputs["reality_gap_records"],
        compatibility_contract=contract,
        offline_pair_receipt=inputs["offline_pair_receipt"],
        shadow_research_archive=shadow_research_archive,
        eth_mark_archive=eth_mark_archive,
        eth_failure_evidence_root=eth_failure_evidence_root,
    )
    expected = _compute_analysis(request)
    if compute_content_sha256(expected) != compute_content_sha256(payload):
        raise MetaAnalysisMismatch("META_ANALYSIS_REPLAY_MISMATCH")


def _require_neutral_archive(payload):
    """Pre-I27 summaries have no replay inputs. Never accept them as a source of hints."""
    count = len(payload["input_lineage"]["experiment_ids"])
    if (
        count not in (1, 2)
        or payload["evaluation_policy"] != _canonicalize_policy(canonical_meta_learning_policy_v1())
        or payload["research_proposals"] != []
        or len(payload["questions"]) != len(CANONICAL_QUESTIONS)
        or any(
            q["findings"] != []
            or q["research_proposals"] != []
            or q["claim_type"] != CLAIM_TYPE_NONE
            or q["claim_strength"] != CLAIM_STRENGTH_NONE
            or type(q["comparable_sample_size"]) is not int
            or q["comparable_sample_size"] != count
            or type(q["sample_size"]) is not int
            or q["sample_size"]
            != (0 if q["question_id"] == QUESTION_PARAMETER_INSTABILITY else count)
            or type(q["missing_evidence_count"]) is not int
            or not 0 <= q["missing_evidence_count"] <= count
            or q["evidence_status"]
            not in (EVIDENCE_INSUFFICIENT_EVIDENCE, EVIDENCE_INSUFFICIENT_SAMPLE)
            for q in payload["questions"]
        )
    ):
        raise MetaLearningValidationError("historical meta evidence requires original inputs")


def _validate_envelope(record):
    if not isinstance(record, Mapping):
        raise MetaLearningValidationError("meta-learning record must be a mapping")
    payload = _plain_mapping(record)
    require_offline_permissions(payload, "meta_learning", MetaLearningValidationError)
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise MetaLearningValidationError("schema_version mismatch")
    if payload.get("meta_learning_domain") != META_LEARNING_DOMAIN:
        raise MetaLearningValidationError("meta_learning_domain mismatch")
    if payload.get("completeness") != RECORD_COMPLETENESS_COMPLETE:
        raise MetaLearningValidationError("non-COMPLETE meta-learning records are forbidden")
    if payload.get("meta_learning_authority") != META_LEARNING_AUTHORITY:
        raise MetaLearningValidationError("meta_learning_authority must be RESEARCH_ONLY")
    if payload.get("promotion_authority") != PROMOTION_AUTHORITY:
        raise MetaLearningValidationError("promotion_authority must be NONE")
    if payload.get("ranked_experiment_ids") != []:
        raise MetaLearningValidationError("ranked_experiment_ids must remain empty")
    if payload.get("champion_experiment_id") is not None:
        raise MetaLearningValidationError("champion_experiment_id must be null")
    if payload.get("causal_claim") is True:
        raise MetaLearningValidationError("causal claims are forbidden")
    if payload.get("historical_record_mutation") is not False:
        raise MetaLearningValidationError("historical_record_mutation must be false")
    if payload.get("phase_12_started") is not False:
        raise MetaLearningValidationError("phase_12_started must be false")
    questions = payload.get("questions")
    question_ids = [q.get("question_id") for q in questions] if isinstance(questions, list) else []
    if question_ids not in (
        list(CANONICAL_QUESTIONS),
        [*CANONICAL_QUESTIONS, _REPLICATION_QUESTION],
        [*CANONICAL_QUESTIONS, _PANEL_REPLICATION_QUESTION],
        [*CANONICAL_QUESTIONS, _WINDOW_REPLICATION_QUESTION],
    ):
        raise MetaLearningValidationError("canonical questions must be complete and ordered")
    for question in questions:
        if question.get("causal_claim") is not False:
            raise MetaLearningValidationError("causal_claim must be false")
        if question.get("claim_type") == "CAUSAL":
            raise MetaLearningValidationError("CAUSAL claim_type is forbidden")
        if question.get("claim_strength") not in {CLAIM_STRENGTH_NONE, CLAIM_STRENGTH_WEAK}:
            raise MetaLearningValidationError("claim_strength must be NONE or WEAK")
        if question.get("claim_strength") == "STRONG":
            raise MetaLearningValidationError("STRONG claim_strength is forbidden")
    for proposal in payload.get("research_proposals") or []:
        if proposal.get("applies_to_champion") is not False:
            raise MetaLearningValidationError("meta-learning proposal cannot apply to champion")
        if proposal.get("kind") not in CANONICAL_PROPOSAL_KINDS:
            raise MetaLearningValidationError("research proposal kind is not canonical")
        if proposal.get("authority") != META_LEARNING_AUTHORITY:
            raise MetaLearningValidationError("research proposal authority must be RESEARCH_ONLY")
        if proposal.get("promotion_authority") != PROMOTION_AUTHORITY:
            raise MetaLearningValidationError("research proposal cannot promote")
    expected_identity = derive_meta_learning_identity_v1(
        {key: value for key, value in payload.items() if key != "integrity"}
    )
    if payload.get("meta_learning_identity") != expected_identity:
        raise MetaLearningValidationError(
            "meta_learning_identity is not bound to canonical content"
        )
    expected_integrity = compute_content_sha256(
        {key: value for key, value in payload.items() if key != "integrity"}
    )
    integrity = payload.get("integrity")
    if not isinstance(integrity, Mapping) or integrity.get("content_sha256") != expected_integrity:
        raise MetaLearningValidationError("integrity.content_sha256 mismatch")
    return payload


def _canonicalize_policy(policy: MetaLearningPolicyV1) -> dict[str, Any]:
    version = _require_token("evaluation_policy_version", policy.evaluation_policy_version)
    if version != EVALUATION_POLICY_VERSION:
        raise MetaLearningValidationError("evaluation_policy_version mismatch")
    descriptive = _require_positive_int(
        "min_sample_size_descriptive", policy.min_sample_size_descriptive
    )
    associative = _require_positive_int(
        "min_sample_size_associative", policy.min_sample_size_associative
    )
    if associative < descriptive:
        raise MetaLearningValidationError(
            "min_sample_size_associative must be >= min_sample_size_descriptive"
        )
    return {
        "evaluation_policy_version": version,
        "min_parameter_stability": _require_finite_number(
            "min_parameter_stability", policy.min_parameter_stability
        ),
        "min_recurrence_count": _require_positive_int(
            "min_recurrence_count", policy.min_recurrence_count
        ),
        "min_sample_size_associative": associative,
        "min_sample_size_descriptive": descriptive,
    }


def _canonicalize_units(
    units: Sequence[MetaLearningExperimentUnitV1],
    *,
    created_at: str,
    metric_definitions: str,
    robustness_suite_version: str,
) -> list[dict[str, Any]]:
    if not units:
        raise MetaLearningValidationError("units must not be empty")
    bound: list[dict[str, Any]] = []
    seen: set[str] = set()
    for unit in units:
        identity = _require_identity(unit.experiment_identity)
        experiment_id = derive_experiment_id_v1(str(identity["identity_digest"]))
        if experiment_id in seen:
            raise MetaLearningValidationError("units must have unique experiment_id values")
        seen.add(experiment_id)
        unit_metrics = _require_phase4_token(
            "metric_definitions", unit.metric_definitions, metric_definitions
        )
        unit_robustness = _require_phase4_token(
            "robustness_suite_version",
            unit.robustness_suite_version,
            robustness_suite_version,
        )
        evidence_created_at = _require_created_at(unit.evidence_created_at)
        if _utc_order_key(evidence_created_at) > _utc_order_key(created_at):
            raise MetaLearningValidationError("evidence_created_at lookahead is forbidden")
        if isinstance(unit.market_universe, (str, bytes)) or not _optional_market_universe(
            unit.market_universe
        ):
            raise MetaLearningValidationError("market_universe required")
        horizon = unit.time_horizon
        if not isinstance(horizon, Mapping):
            raise MetaLearningValidationError("time_horizon required")
        if set(horizon) == {"out_of_sample"}:
            # F2 supplies a UTC period from its archived admissibility contract.
            period = horizon["out_of_sample"]
            if not isinstance(period, str) or period.count("..") != 1:
                raise MetaLearningValidationError("invalid out_of_sample period")
            start, end = period.split("..")

            def instant(value):
                return value.replace(" ", "T").replace("+00:00", "Z")

            horizon = {"start": instant(start), "end": instant(end)}
        if unit.opening_reference_digest is None:
            if not _optional_time_horizon(horizon):
                raise MetaLearningValidationError("time_horizon required")
            if _utc_order_key(horizon["end"]) > _utc_order_key(evidence_created_at):
                raise MetaLearningValidationError("time_horizon lookahead")
        later = _canonicalize_later_outcome(unit.later_outcome, evidence_created_at, created_at)
        bound.append(
            {
                "backtest_metrics": _canonicalize_metrics(unit.backtest_metrics),
                "evidence_created_at": evidence_created_at,
                "experiment_id": experiment_id,
                "experiment_identity": identity,
                "hypothesis_id": _require_token("hypothesis_id", unit.hypothesis_id),
                "hypothesis_kind": _require_token("hypothesis_kind", unit.hypothesis_kind),
                "identity_digest": str(identity["identity_digest"]),
                "later_outcome": later,
                "market_universe": list(unit.market_universe),
                "metric_definitions": unit_metrics,
                "parameter_region": _canonicalize_numeric_tree(
                    "parameter_region", unit.parameter_region
                ),
                "parameter_stability": _optional_finite_number(
                    "parameter_stability", unit.parameter_stability
                ),
                "regime": _require_token("regime", unit.regime),
                "research_path_id": _optional_token("research_path_id", unit.research_path_id),
                "robustness_suite_version": unit_robustness,
                "robustness_test_statuses": _canonicalize_test_statuses(
                    unit.robustness_test_statuses
                ),
                "search_space_id": _require_token("search_space_id", unit.search_space_id),
                "strategy_family": _require_token("strategy_family", unit.strategy_family),
                "time_horizon": dict(unit.time_horizon),
            }
        )
        if unit.opening_reference_digest is not None:
            # SL08 preserves datetime.isoformat() in the signed opening reference.
            # Normalize only for the UTC comparison, retaining the original spelling.
            point = unit.time_horizon.get("start")
            if not isinstance(point, str):
                raise MetaLearningValidationError("missing opening instant")
            instant_utc = point[:-6] + "Z" if point.endswith("+00:00") else point
            if (
                not re.fullmatch(r"[a-f0-9]{64}", unit.opening_reference_digest)
                or unit.hypothesis_kind != "opening_regime"
                or unit.regime != "high_vol"
                or set(unit.time_horizon) != {"start", "end"}
                or point != unit.time_horizon["end"]
                or _utc_order_key(_require_created_at(instant_utc))
                > _utc_order_key(evidence_created_at)
            ):
                raise MetaLearningValidationError("invalid point-in-time opening observation")
            bound[-1]["opening_reference_digest"] = unit.opening_reference_digest
    bound.sort(key=lambda item: str(item["experiment_id"]))
    return bound


def _canonicalize_later_outcome(
    outcome: MetaLearningLaterOutcomeV1 | None,
    evidence_created_at: str,
    created_at: str,
) -> dict[str, Any] | None:
    if outcome is None:
        return None
    require_learning_surface_v1(outcome.observed_surface)
    observed_at = _require_created_at(outcome.observed_at)
    if not (
        _utc_order_key(evidence_created_at)
        <= _utc_order_key(observed_at)
        <= _utc_order_key(created_at)
    ):
        raise MetaLearningValidationError("later_outcome lookahead is forbidden")
    return {
        "metric_name": _require_token("later_outcome.metric_name", outcome.metric_name),
        "observed_at": observed_at,
        "observed_surface": _require_enum(
            "later_outcome.observed_surface", outcome.observed_surface, OBSERVED_SURFACES
        ),
        "value": _require_finite_number("later_outcome.value", outcome.value),
    }


def _eth_failure_links(request, units, failures):
    by_id = {unit["experiment_id"]: unit for unit in units}
    links = []
    seen = set()
    for failure in failures:
        unit = by_id[failure["experiment_id"]]
        if (
            unit["experiment_identity"]["strategy_identity"]
            != "eth_mark_first_entry_decision_replay_v1"
        ):
            continue
        if request.eth_mark_archive is None or request.eth_failure_evidence_root is None:
            raise MetaLearningValidationError("ETH_FAILURE_ARCHIVE_REQUIRED")
        from scripts.ops.eth_mark_pilot_units_v1 import verify_failure_binding

        try:
            link = verify_failure_binding(
                request.eth_mark_archive, request.eth_failure_evidence_root, unit, failure
            )
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            OSError,
            RuntimeError,
            OverflowError,
            AttributeError,
        ) as exc:
            raise MetaLearningValidationError(f"ETH_FAILURE_BINDING_INVALID: {exc}") from exc
        key = (link["experiment_id"], link["decision_id"])
        if key in seen:
            raise MetaLearningValidationError("ETH_FAILURE_DUPLICATE_DECISION")
        if _utc_order_key(failure["created_at"]) < _utc_order_key(unit["evidence_created_at"]):
            raise MetaLearningValidationError("ETH_FAILURE_PRECEDES_EVIDENCE")
        seen.add(key)
        links.append(link)
    return links


def _canonicalize_failure_records(
    records: Sequence[Mapping[str, Any]],
    bound_units: Sequence[Mapping[str, Any]],
    *,
    created_at: str,
) -> list[dict[str, Any]]:
    parents = {item["experiment_id"]: item for item in bound_units}
    bound: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in records:
        payload = _plain_mapping(record)
        validate_canonical_failure_memory_record_v1(payload)
        validate_research_evidence_known_at_v1(
            evidence_created_at=payload["created_at"], consumer_created_at=created_at
        )
        experiment_id = str(payload["experiment_id"])
        if experiment_id not in parents:
            raise MetaLearningValidationError(
                "failure record experiment_id is not in the input experiment set"
            )
        parent = parents[experiment_id]
        if _utc_order_key(payload["created_at"]) < _utc_order_key(
            parent["evidence_created_at"]
        ) or any(
            compute_content_sha256({"value": payload[key]})
            != compute_content_sha256({"value": parent[key]})
            for key in ("experiment_identity", "hypothesis_id", "regime", "parameter_region")
        ):
            raise MetaLearningValidationError("failure parent identity, context or time mismatch")
        record_id = str(payload["failure_record_id"])
        if record_id in seen:
            raise MetaLearningValidationError("failure_record_id values must be unique")
        seen.add(record_id)
        bound.append(payload)
    bound.sort(key=lambda item: str(item["failure_record_id"]))
    return bound


def _canonicalize_gap_records(
    records: Sequence[Mapping[str, Any]],
    bound_units: Sequence[Mapping[str, Any]],
    *,
    created_at: str,
    shadow_research_archive=None,
) -> list[dict[str, Any]]:
    parents = {item["experiment_id"]: item for item in bound_units}
    bound: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in records:
        payload = _plain_mapping(record)
        validate_canonical_reality_gap_record_v1(payload)
        if shadow_research_archive is not None and payload["observed_surface"] == "SHADOW":
            from src.experiments.eth_swap_shadow_research_v1 import require_verified_gap_v1

            require_verified_gap_v1(shadow_research_archive, payload)
        else:
            require_learning_surface_v1(payload["observed_surface"])
        validate_research_evidence_known_at_v1(
            evidence_created_at=payload["created_at"], consumer_created_at=created_at
        )
        experiment_id = str(payload["experiment_id"])
        if experiment_id not in parents:
            raise MetaLearningValidationError(
                "reality-gap record experiment_id is not in the input experiment set"
            )
        parent = parents[experiment_id]
        if parent["experiment_identity"] != payload["experiment_identity"] or _utc_order_key(
            payload["created_at"]
        ) < _utc_order_key(parent["evidence_created_at"]):
            raise MetaLearningValidationError("reality-gap parent identity or time mismatch")
        record_id = str(payload["reality_gap_record_id"])
        if record_id in seen:
            raise MetaLearningValidationError("reality_gap_record_id values must be unique")
        seen.add(record_id)
        bound.append(payload)
    bound.sort(key=lambda item: str(item["reality_gap_record_id"]))
    return bound


def _partition_comparable_cohorts(
    bound_units: Sequence[Mapping[str, Any]],
    contract: ComparisonCompatibilityContractV1 | None,
    created_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    pair_results: list[dict[str, Any]] = []
    comparable_pairs: set[tuple[str, str]] = set()
    for index, left in enumerate(bound_units[:-1]):
        for right in bound_units[index + 1 :]:
            pair = build_canonical_comparison_result_v1(
                CanonicalComparisonRequestV1(
                    left=_as_candidate(left),
                    right=_as_candidate(right),
                    created_at=created_at,
                    compatibility_contract=contract,
                )
            )
            left_id = str(pair["left_experiment_id"])
            right_id = str(pair["right_experiment_id"])
            pair_results.append(
                {
                    "left_experiment_id": left_id,
                    "overall_comparability": pair["overall_comparability"],
                    "rejection_reasons": list(pair["rejection_reasons"]),
                    "right_experiment_id": right_id,
                }
            )
            if pair["overall_comparability"] == OVERALL_COMPARABLE:
                comparable_pairs.add(tuple(sorted((left_id, right_id))))
    remaining = list(bound_units)
    cohorts: list[dict[str, Any]] = []
    while remaining:
        seed = remaining.pop(0)
        members = [seed]
        leftover: list[dict[str, Any]] = []
        for item in remaining:
            if all(
                tuple(sorted((str(item["experiment_id"]), str(member["experiment_id"]))))
                in comparable_pairs
                for member in members
            ):
                members.append(item)
            else:
                leftover.append(item)
        experiment_ids = [str(item["experiment_id"]) for item in members]
        cohort_id = compute_content_sha256(
            {
                "digest_algorithm": DIGEST_ALGORITHM,
                "digest_domain": f"{META_LEARNING_DOMAIN}.cohort",
                "payload": {"experiment_ids": experiment_ids},
                "schema_version": SCHEMA_VERSION,
            }
        )
        cohorts.append(
            {
                "cohort_id": cohort_id,
                "experiment_ids": experiment_ids,
                "units": members,
            }
        )
        remaining = leftover
    pair_results.sort(
        key=lambda item: (str(item["left_experiment_id"]), str(item["right_experiment_id"]))
    )
    return pair_results, cohorts


def _evaluate_questions(
    *,
    bound_units: Sequence[Mapping[str, Any]],
    cohorts: Sequence[Mapping[str, Any]],
    failure_records: Sequence[Mapping[str, Any]],
    gap_records: Sequence[Mapping[str, Any]],
    policy: Mapping[str, Any],
) -> list[dict[str, Any]]:
    failures_by_experiment = _index_by_experiment(failure_records)
    gaps_by_experiment = _index_by_experiment(gap_records)
    evaluators = (
        _question_oos_survival,
        _question_repeated_overfit,
        _question_false_positives,
        _question_robustness_gap_association,
        _question_metric_predictive_association,
        _question_cost_underestimation,
        _question_regime_failures,
        _question_parameter_instability,
        _question_hypothesis_kind,
        _question_research_path,
    )
    return [
        evaluator(
            bound_units=bound_units,
            cohorts=cohorts,
            failures_by_experiment=failures_by_experiment,
            gaps_by_experiment=gaps_by_experiment,
            policy=policy,
        )
        for evaluator in evaluators
    ]


def _question_oos_survival(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        counts: dict[str, dict[str, int]] = {}
        for unit in units:
            status = _oos_status(unit)
            if status == OOS_UNKNOWN:
                missing.add(unit["experiment_id"])
                continue
            family = str(unit["strategy_family"])
            bucket = counts.setdefault(family, {"failed": 0, "survived": 0})
            if status == OOS_SURVIVED:
                bucket["survived"] += 1
            else:
                bucket["failed"] += 1
        findings = [
            {
                "failed": counts[family]["failed"],
                "strategy_family": family,
                "survived": counts[family]["survived"],
            }
            for family in sorted(counts)
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_STRATEGY_FAMILY_OOS_SURVIVAL,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_oos_proposals,
    )


def _question_repeated_overfit(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        contributors = []
        regions: dict[str, Mapping[str, Any]] = {}
        for unit in units:
            failures = kwargs["failures_by_experiment"].get(unit["experiment_id"], [])
            overfit = [item for item in failures if item.get("failure_class") == "REJECTED_OVERFIT"]
            if not overfit:
                if not failures:
                    missing.add(unit["experiment_id"])
                continue
            key = derive_meta_parameter_region_digest_v1(unit["parameter_region"])
            contributors.append(unit["experiment_id"])
            regions[key] = unit["parameter_region"]
        min_recurrence = int(kwargs["policy"]["min_recurrence_count"])
        findings = [
            {
                "occurrence_count": len(contributors),
                "experiment_ids": contributors,
                "parameter_region": regions[key],
                "parameter_region_digest": key,
                "recurring": True,
            }
            for key in sorted(regions)
            if len(contributors) >= min_recurrence
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_PARAMETER_REGION_REPEATED_OVERFIT,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_overfit_proposals,
    )


def _question_false_positives(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        counts: dict[str, int] = {}
        for unit in units:
            statuses = unit["robustness_test_statuses"]
            in_sample = statuses.get(INSAMPLE_TEST_ID)
            oos_statuses = [statuses.get(test_id) for test_id in OOS_TEST_IDS]
            if in_sample not in {STATUS_PASS, STATUS_FAIL} or any(
                status not in {STATUS_PASS, STATUS_FAIL} for status in oos_statuses
            ):
                missing.add(unit["experiment_id"])
                continue
            if in_sample == STATUS_PASS and STATUS_FAIL in oos_statuses:
                search_space = str(unit["search_space_id"])
                counts[search_space] = counts.get(search_space, 0) + 1
        findings = [
            {"false_positive_count": counts[key], "search_space_id": key} for key in sorted(counts)
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_SEARCH_SPACE_FALSE_POSITIVES,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_false_positive_proposals,
    )


def _question_robustness_gap_association(**kwargs: Any) -> dict[str, Any]:
    def collect(units):
        missing = set()
        stats = {}
        for unit in units:
            eid = unit["experiment_id"]
            gaps = kwargs["gaps_by_experiment"].get(eid, [])
            statuses = {
                k: v
                for k, v in unit["robustness_test_statuses"].items()
                if v in {STATUS_PASS, STATUS_FAIL}
            }
            if not gaps or not statuses:
                missing.add(eid)
                continue
            # One binary outcome per experiment and observation protocol.
            exceeded = {}
            for gap in gaps:
                key = (
                    gap["observed_surface"],
                    gap["metric_definitions"],
                    gap["threshold_policy_digest"],
                )
                exceeded[key] = (
                    exceeded.get(key, False) or gap["overall_disposition"] == "REJECTED_REALITY_GAP"
                )
            for protocol, exceeds in exceeded.items():
                for test_id, status in statuses.items():
                    bucket = stats.setdefault(
                        (test_id, *protocol),
                        dict(
                            experiment_ids=[],
                            n_fail_and_gap_exceeds=0,
                            n_fail_and_gap_within=0,
                            n_paired=0,
                            n_pass_and_gap_exceeds=0,
                            n_pass_and_gap_within=0,
                        ),
                    )
                    bucket["experiment_ids"].append(eid)
                    bucket["n_paired"] += 1
                    outcome = "exceeds" if exceeds else "within"
                    bucket[f"n_{status.lower()}_and_gap_{outcome}"] += 1
        return [
            dict(
                claim_type=CLAIM_TYPE_ASSOCIATION,
                test_id=test_id,
                observed_surface=surface,
                metric_definitions=metric,
                threshold_policy_digest=threshold,
                **bucket,
            )
            for (test_id, surface, metric, threshold), bucket in sorted(stats.items())
        ], missing

    return _cohort_question(
        QUESTION_ROBUSTNESS_REALITY_GAP_ASSOCIATION,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        associative=True,
        proposal_builder=_association_proposals,
    )


def _question_metric_predictive_association(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        stats = {}
        for unit in units:
            later = unit["later_outcome"]
            metrics = unit["backtest_metrics"]
            if later is None:
                missing.add(unit["experiment_id"])
                continue
            metric_name = str(later["metric_name"])
            if metric_name not in metrics:
                missing.add(unit["experiment_id"])
                continue
            backtest_value = float(metrics[metric_name])
            later_value = float(later["value"])
            if backtest_value == 0.0 or later_value == 0.0:
                missing.add(unit["experiment_id"])
                continue
            bucket = stats.setdefault(
                (metric_name, later["observed_surface"]),
                {"n_pairs": 0, "n_same_sign": 0, "n_opposite_sign": 0, "experiment_ids": []},
            )
            bucket["experiment_ids"].append(unit["experiment_id"])
            bucket["n_pairs"] += 1
            if (backtest_value > 0.0) == (later_value > 0.0):
                bucket["n_same_sign"] += 1
            else:
                bucket["n_opposite_sign"] += 1
        findings = [
            {
                "causal_claim": False,
                "claim_type": CLAIM_TYPE_ASSOCIATION,
                "metric_name": metric_name,
                "observed_surface": surface,
                **stats[metric_name, surface],
            }
            for metric_name, surface in sorted(stats)
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_BACKTEST_METRIC_PREDICTIVE_ASSOCIATION,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        associative=True,
        proposal_builder=_metric_proposals,
    )


def _question_cost_underestimation(**kwargs: Any) -> dict[str, Any]:
    def collect(units):
        missing = set()
        counts = {}
        for unit in units:
            eid = unit["experiment_id"]
            missing.add(eid)
            for gap in kwargs["gaps_by_experiment"].get(eid, []):
                for dimension in gap["dimension_results"]:
                    name = dimension["name"]
                    if name not in COST_GAP_DIMENSIONS:
                        continue
                    missing.discard(eid)
                    model = unit["experiment_identity"][COST_DIMENSION_DIGEST_FIELDS[name]]
                    key = (
                        name,
                        model,
                        dimension["unit"],
                        gap["observed_surface"],
                        gap["metric_definitions"],
                    )
                    bucket = counts.setdefault(
                        key,
                        dict(
                            cost_model_digest=model,
                            dimension=name,
                            unit=dimension["unit"],
                            observed_surface=gap["observed_surface"],
                            metric_definitions=gap["metric_definitions"],
                            experiment_ids=[],
                            observation_count=0,
                            underestimation_count=0,
                            within_or_overestimate_count=0,
                        ),
                    )
                    if eid not in bucket["experiment_ids"]:
                        bucket["experiment_ids"].append(eid)
                    bucket["observation_count"] += 1
                    if dimension["observed"] > dimension["expected"]:
                        bucket["underestimation_count"] += 1
                    else:
                        bucket["within_or_overestimate_count"] += 1
        return [
            dict(bucket, sample_size=len(bucket["experiment_ids"]))
            for _, bucket in sorted(counts.items())
        ], missing

    return _cohort_question(
        QUESTION_COST_MODEL_REALITY_UNDERESTIMATION,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        associative=False,
        proposal_builder=_cost_proposals,
    )


def _question_regime_failures(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        contributors: dict[tuple[str, str], set[str]] = {}
        for unit in units:
            failures = kwargs["failures_by_experiment"].get(unit["experiment_id"], [])
            if not failures:
                missing.add(unit["experiment_id"])
                continue
            for failure in failures:
                key = (str(failure["regime"]), str(failure["failure_class"]))
                contributors.setdefault(key, set()).add(unit["experiment_id"])
        min_recurrence = int(kwargs["policy"]["min_recurrence_count"])
        findings = [
            {
                "failure_class": failure_class,
                "occurrence_count": len(contributors[(regime, failure_class)]),
                "experiment_ids": sorted(contributors[(regime, failure_class)]),
                "recurring": len(contributors[(regime, failure_class)]) >= min_recurrence,
                "regime": regime,
            }
            for regime, failure_class in sorted(contributors)
            if len(contributors[(regime, failure_class)]) >= min_recurrence
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_REGIME_RECURRING_FAILURE_MODES,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_regime_proposals,
    )


def _question_parameter_instability(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        unstable: dict[str, int] = {}
        for unit in units:
            stability = unit["parameter_stability"]
            if stability is None:
                missing.add(unit["experiment_id"])
                continue
            if float(stability) < float(kwargs["policy"]["min_parameter_stability"]):
                family = str(unit["strategy_family"])
                unstable[family] = unstable.get(family, 0) + 1
        findings = [
            {"strategy_family": family, "unstable_count": unstable[family]}
            for family in sorted(unstable)
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_PARAMETER_INSTABILITY,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_instability_proposals,
    )


def _question_hypothesis_kind(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        counts: dict[str, dict[str, int]] = {}
        for unit in units:
            kind = str(unit["hypothesis_kind"])
            failures = kwargs["failures_by_experiment"].get(unit["experiment_id"], [])
            oos = _oos_status(unit)
            if not failures and oos == OOS_UNKNOWN:
                missing.add(unit["experiment_id"])
                continue
            bucket = counts.setdefault(kind, {"failed": 0, "observed": 0})
            bucket["observed"] += 1
            if failures or oos == OOS_FAILED:
                bucket["failed"] += 1
        findings = [
            {
                "failed_count": counts[kind]["failed"],
                "hypothesis_kind": kind,
                "observed_count": counts[kind]["observed"],
                "recurring": counts[kind]["failed"] >= kwargs["policy"]["min_recurrence_count"],
            }
            for kind in sorted(counts)
        ]
        return findings, missing

    return _cohort_question(
        QUESTION_HYPOTHESIS_KIND_POOR_RESULTS,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_hypothesis_kind_proposals,
    )


def _question_research_path(**kwargs: Any) -> dict[str, Any]:
    def collect(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
        missing = set()
        paths: dict[str, dict[str, Any]] = {}
        for unit in units:
            path_id = unit["research_path_id"]
            if path_id is None:
                missing.add(unit["experiment_id"])
                continue
            bucket = paths.setdefault(
                str(path_id),
                {
                    "distinct_failure_classes": set(),
                    "experiment_count": 0,
                    "failure_count": 0,
                },
            )
            bucket["experiment_count"] += 1
            failures = kwargs["failures_by_experiment"].get(unit["experiment_id"], [])
            bucket["failure_count"] += len(failures)
            for failure in failures:
                bucket["distinct_failure_classes"].add(str(failure["failure_class"]))
        findings = [
            {
                "distinct_failure_classes": len(paths[path_id]["distinct_failure_classes"]),
                "experiment_count": paths[path_id]["experiment_count"],
                "failure_count": paths[path_id]["failure_count"],
                "research_path_id": path_id,
            }
            for path_id in sorted(paths)
        ]
        findings.sort(
            key=lambda item: (-int(item["distinct_failure_classes"]), str(item["research_path_id"]))
        )
        return findings, missing

    return _cohort_question(
        QUESTION_RESEARCH_PATH_INFORMATION_GAIN,
        collect,
        kwargs["cohorts"],
        kwargs["policy"],
        proposal_builder=_path_proposals,
    )


def _question_groups(question_id, units):
    # A cohort can contain several targets. An unrelated family or region must
    # never complete the descriptive sample for another target.
    field = {
        QUESTION_STRATEGY_FAMILY_OOS_SURVIVAL: "strategy_family",
        QUESTION_PARAMETER_REGION_REPEATED_OVERFIT: "parameter_region",
        QUESTION_SEARCH_SPACE_FALSE_POSITIVES: "search_space_id",
        QUESTION_REGIME_RECURRING_FAILURE_MODES: "regime",
        QUESTION_PARAMETER_INSTABILITY: "strategy_family",
        QUESTION_HYPOTHESIS_KIND_POOR_RESULTS: "hypothesis_kind",
        QUESTION_RESEARCH_PATH_INFORMATION_GAIN: "research_path_id",
    }.get(question_id)
    groups = {}
    for unit in units:
        key = unit[field] if field else None
        if field == "parameter_region":
            key = derive_meta_parameter_region_digest_v1(key)
        groups.setdefault(key, []).append(unit)
    return groups.values()


def _cohort_question(
    question_id: str,
    collector: Any,
    cohorts: Sequence[Mapping[str, Any]],
    policy: Mapping[str, Any],
    *,
    associative: bool = False,
    proposal_builder: Any,
) -> dict[str, Any]:
    comparable_n = sum(len(cohort["units"]) for cohort in cohorts)
    missing = 0
    findings = []
    proposals = []
    statuses = []
    for cohort in cohorts:
        supported = []
        for units in _question_groups(question_id, cohort["units"]):
            observed, absent = collector(units)
            missing += len(absent)
            contributors = [u["experiment_id"] for u in units if u["experiment_id"] not in absent]
            for item in observed:
                ids = sorted(item.get("experiment_ids", contributors))
                status, _, _ = _claim_gate(
                    sample_size=len(ids), findings=[item], policy=policy, associative=associative
                )
                statuses.append(status)
                if status == EVIDENCE_COMPUTED:
                    supported.append(
                        {
                            **item,
                            "causal_claim": False,
                            "cohort_id": cohort["cohort_id"],
                            "experiment_ids": ids,
                        }
                    )
        if supported:
            if question_id == QUESTION_RESEARCH_PATH_INFORMATION_GAIN:
                supported.sort(
                    key=lambda item: (-item["distinct_failure_classes"], item["research_path_id"])
                )
            findings.extend(supported)
            proposals.extend(
                proposal_builder(
                    supported,
                    question_id=question_id,
                    claim_type=CLAIM_TYPE_ASSOCIATION if associative else CLAIM_TYPE_DESCRIPTIVE,
                )
            )
    if findings:
        evidence_status = EVIDENCE_COMPUTED
        claim_type = CLAIM_TYPE_ASSOCIATION if associative else CLAIM_TYPE_DESCRIPTIVE
        claim_strength = CLAIM_STRENGTH_WEAK if associative else CLAIM_STRENGTH_NONE
    elif EVIDENCE_INSUFFICIENT_SAMPLE in statuses:
        evidence_status = EVIDENCE_INSUFFICIENT_SAMPLE
        claim_type = CLAIM_TYPE_NONE
        claim_strength = CLAIM_STRENGTH_NONE
    else:
        evidence_status = EVIDENCE_INSUFFICIENT_EVIDENCE
        claim_type = CLAIM_TYPE_NONE
        claim_strength = CLAIM_STRENGTH_NONE
    return {
        "causal_claim": False,
        "claim_strength": claim_strength,
        "claim_type": claim_type,
        "comparable_sample_size": comparable_n,
        "correlation_is_not_causality": True,
        "evidence_status": evidence_status,
        "findings": findings,
        "missing_evidence_count": missing,
        "question_id": question_id,
        "rejected_comparability_count": comparable_n if len(cohorts) > 1 else 0,
        "research_proposals": proposals,
        "sample_size": comparable_n - missing,
    }


def _claim_gate(
    *,
    sample_size: int,
    findings: Sequence[Mapping[str, Any]],
    policy: Mapping[str, Any],
    associative: bool,
) -> tuple[str, str, str]:
    if not findings:
        return EVIDENCE_INSUFFICIENT_EVIDENCE, CLAIM_TYPE_NONE, CLAIM_STRENGTH_NONE
    if sample_size < int(policy["min_sample_size_descriptive"]):
        return EVIDENCE_INSUFFICIENT_SAMPLE, CLAIM_TYPE_NONE, CLAIM_STRENGTH_NONE
    if associative and sample_size < int(policy["min_sample_size_associative"]):
        return EVIDENCE_INSUFFICIENT_SAMPLE, CLAIM_TYPE_NONE, CLAIM_STRENGTH_NONE
    if associative:
        return EVIDENCE_COMPUTED, CLAIM_TYPE_ASSOCIATION, CLAIM_STRENGTH_WEAK
    return EVIDENCE_COMPUTED, CLAIM_TYPE_DESCRIPTIVE, CLAIM_STRENGTH_NONE


def _oos_status(unit: Mapping[str, Any]) -> str:
    statuses = [unit["robustness_test_statuses"].get(test_id) for test_id in OOS_TEST_IDS]
    if any(status not in {STATUS_PASS, STATUS_FAIL} for status in statuses):
        return OOS_UNKNOWN
    if STATUS_FAIL in statuses:
        return OOS_FAILED
    return OOS_SURVIVED


def _oos_proposals(findings: Sequence[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    for item in findings:
        survived = int(item["survived"])
        failed = int(item["failed"])
        if failed > survived:
            proposals.append(
                _proposal(
                    PROPOSAL_DEPRIORITIZE_RESEARCH,
                    target_kind="strategy_family",
                    target=str(item["strategy_family"]),
                    reason="OOS_FAILURE_DOMINATES",
                    **kwargs,
                )
            )
        elif survived > failed:
            proposals.append(
                _proposal(
                    PROPOSAL_PRIORITIZE_RESEARCH,
                    target_kind="strategy_family",
                    target=str(item["strategy_family"]),
                    reason="OOS_SURVIVAL_DOMINATES",
                    **kwargs,
                )
            )
    return proposals


def derive_meta_parameter_region_digest_v1(parameter_region: Mapping[str, Any]) -> str:
    """Address the complete canonical region using the existing Phase-11 identity.

    Both the Meta producer and its Search consumer use this address. It is not
    the identity of an individual parameter value or an experiment.
    """
    return compute_content_sha256(
        {
            "digest_algorithm": DIGEST_ALGORITHM,
            "digest_domain": f"{META_LEARNING_DOMAIN}.parameter_region",
            "payload": parameter_region,
            "schema_version": SCHEMA_VERSION,
        }
    )


def _overfit_proposals(
    findings: Sequence[Mapping[str, Any]], **kwargs: Any
) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_DEPRIORITIZE_RESEARCH,
            target_kind="parameter_region",
            target=str(item["parameter_region_digest"]),
            reason="REPEATED_OVERFIT",
            **kwargs,
        )
        for item in findings
        if item.get("recurring") is True
    ]


def _false_positive_proposals(
    findings: Sequence[Mapping[str, Any]], **kwargs: Any
) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_DEPRIORITIZE_RESEARCH,
            target_kind="search_space",
            target=str(item["search_space_id"]),
            reason="SEARCH_SPACE_FALSE_POSITIVES",
            **kwargs,
        )
        for item in findings
        if int(item["false_positive_count"]) > 0
    ]


def _association_proposals(
    findings: Sequence[Mapping[str, Any]], **kwargs: Any
) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_INVESTIGATE,
            target_kind="robustness_test",
            target=str(item["test_id"]),
            reason="ROBUSTNESS_GAP_ASSOCIATION",
            **kwargs,
        )
        for item in findings
        if int(item["n_fail_and_gap_exceeds"]) > 0
    ]


def _metric_proposals(findings: Sequence[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_INVESTIGATE,
            target_kind="backtest_metric",
            target=str(item["metric_name"]),
            reason="METRIC_LATER_ASSOCIATION",
            **kwargs,
        )
        for item in findings
        if int(item["n_pairs"]) > 0
    ]


def _cost_proposals(findings: Sequence[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_INVESTIGATE,
            target_kind="cost_model",
            target=str(item["cost_model_digest"]),
            reason="COST_MODEL_UNDERESTIMATION",
            **kwargs,
        )
        for item in findings
        if int(item["underestimation_count"]) > 0
    ]


def rebuild_meta_cost_research_proposals_v1(question: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Reuse the original descriptive cost-finding proposal construction."""
    if (
        question.get("question_id") != QUESTION_COST_MODEL_REALITY_UNDERESTIMATION
        or question.get("evidence_status") != EVIDENCE_COMPUTED
        or question.get("claim_type") != CLAIM_TYPE_DESCRIPTIVE
        or question.get("claim_strength") != CLAIM_STRENGTH_NONE
        or question.get("causal_claim") is not False
    ):
        return []
    return _cost_proposals(
        question["findings"],
        question_id=QUESTION_COST_MODEL_REALITY_UNDERESTIMATION,
        claim_type=CLAIM_TYPE_DESCRIPTIVE,
    )


def _regime_proposals(findings: Sequence[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_INVESTIGATE,
            target_kind="regime",
            target=str(item["regime"]),
            reason="RECURRING_FAILURE_MODE",
            **kwargs,
        )
        for item in findings
        if item.get("recurring") is True
    ]


def _instability_proposals(
    findings: Sequence[Mapping[str, Any]], **kwargs: Any
) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_DEPRIORITIZE_RESEARCH,
            target_kind="strategy_family",
            target=str(item["strategy_family"]),
            reason="PARAMETER_INSTABILITY",
            **kwargs,
        )
        for item in findings
        if int(item["unstable_count"]) > 0
    ]


def _hypothesis_kind_proposals(
    findings: Sequence[Mapping[str, Any]], **kwargs: Any
) -> list[dict[str, Any]]:
    return [
        _proposal(
            PROPOSAL_DEPRIORITIZE_RESEARCH,
            target_kind="hypothesis_kind",
            target=str(item["hypothesis_kind"]),
            reason="REPEATED_POOR_RESULTS",
            **kwargs,
        )
        for item in findings
        if item["recurring"]
    ]


def _path_proposals(findings: Sequence[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    if not findings:
        return []
    best = findings[0]
    if not best["distinct_failure_classes"] or (
        len(findings) > 1
        and findings[1]["distinct_failure_classes"] == best["distinct_failure_classes"]
    ):
        return []
    return [
        _proposal(
            PROPOSAL_PRIORITIZE_RESEARCH,
            target_kind="research_path",
            target=str(best["research_path_id"]),
            reason="HIGHEST_INFORMATION_GAIN",
            **kwargs,
        )
    ]


def _proposal(
    kind: str,
    *,
    target_kind: str,
    target: str,
    reason: str,
    question_id: str,
    claim_type: str,
) -> dict[str, Any]:
    body = {
        "applies_to_champion": False,
        "authority": META_LEARNING_AUTHORITY,
        "claim_type": claim_type,
        "kind": kind,
        "promotion_authority": PROMOTION_AUTHORITY,
        "question_id": question_id,
        "reason": reason,
        "target": target,
        "target_kind": target_kind,
    }
    return {
        **body,
        "proposal_id": compute_content_sha256(
            {
                "digest_algorithm": DIGEST_ALGORITHM,
                "digest_domain": f"{META_LEARNING_DOMAIN}.proposal",
                "payload": body,
                "schema_version": SCHEMA_VERSION,
            }
        ),
    }


def _collect_proposals(questions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    seen: set[str] = set()
    for question in questions:
        for proposal in question.get("research_proposals") or []:
            proposal_id = str(proposal["proposal_id"])
            if proposal_id in seen:
                continue
            seen.add(proposal_id)
            proposals.append(dict(proposal))
    proposals.sort(key=lambda item: str(item["proposal_id"]))
    return proposals


def _index_by_experiment(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    indexed: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        indexed.setdefault(str(record["experiment_id"]), []).append(dict(record))
    return indexed


def _as_candidate(unit: Mapping[str, Any]) -> ComparisonCandidateV1:
    return ComparisonCandidateV1(
        experiment_identity=unit["experiment_identity"],
        robustness_suite_version=unit["robustness_suite_version"],
        metric_definitions=unit["metric_definitions"],
        time_horizon=unit["time_horizon"],
        market_universe=unit["market_universe"],
        experiment_id=unit["experiment_id"],
    )


def _canonicalize_test_statuses(value: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise MetaLearningValidationError("robustness_test_statuses must be a mapping")
    statuses: dict[str, str] = {}
    for raw_key, raw_status in value.items():
        test_id = _require_token("robustness_test_id", raw_key)
        status = _require_enum("robustness_test_status", raw_status, TEST_STATUSES)
        if test_id in statuses:
            raise MetaLearningValidationError("duplicate robustness_test_id")
        statuses[test_id] = status
    return dict(sorted(statuses.items()))


def _canonicalize_metrics(value: Mapping[str, float]) -> dict[str, float]:
    if not isinstance(value, Mapping):
        raise MetaLearningValidationError("backtest_metrics must be a mapping")
    metrics: dict[str, float] = {}
    for raw_key, raw_value in value.items():
        name = _require_token("backtest_metric", raw_key)
        metrics[name] = _require_finite_number(f"backtest_metrics.{name}", raw_value)
    return dict(sorted(metrics.items()))


def _canonicalize_numeric_tree(field_name: str, value: Any) -> Any:
    if isinstance(value, Mapping):
        if not value:
            raise MetaLearningValidationError(f"{field_name} must not be empty")
        return {
            _require_token(f"{field_name}.key", str(key)): _canonicalize_numeric_tree(
                f"{field_name}.{key}", item
            )
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        return _require_finite_number(field_name, value)
    if isinstance(value, str):
        return _require_token(field_name, value)
    raise MetaLearningValidationError(f"{field_name} has an unsupported value type")


def _require_identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise MetaLearningValidationError("experiment_identity present and valid is required")
    identity = _plain_mapping(value)
    try:
        validate_canonical_experiment_identity_v1(identity)
    except CanonicalExperimentIdentityError as exc:
        raise MetaLearningValidationError(
            f"experiment_identity is not a valid Phase 1 Canonical Experiment Identity: {exc}"
        ) from exc
    return identity


def _require_phase4_token(field_name: str, value: Any, expected: str) -> str:
    token = _require_token(field_name, value)
    if token != expected:
        raise MetaLearningValidationError(f"{field_name} must reuse the Phase 4 token")
    return token


def validate_research_evidence_known_at_v1(
    *, evidence_created_at: str, consumer_created_at: str
) -> None:
    """Bind declared record availability using the existing exact UTC owner."""
    evidence = _require_created_at(evidence_created_at)
    consumer = _require_created_at(consumer_created_at)
    if _utc_order_key(evidence) > _utc_order_key(consumer):
        raise MetaLearningValidationError("memory evidence created_at lookahead is forbidden")


def _utc_order_key(value: str) -> tuple[datetime, int]:
    """Compare validated UTC instants without losing the supported nanoseconds."""
    try:
        whole_second = datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise MetaLearningValidationError(
            "created_at must be a valid UTC calendar instant"
        ) from exc
    fraction = value[20:-1] if value[19:20] == "." else ""
    return whole_second, int(fraction.ljust(9, "0"))


def _require_created_at(value: Any) -> str:
    if not isinstance(value, str) or not _CREATED_AT_RE.fullmatch(value):
        raise MetaLearningValidationError(
            "created_at must be an explicit UTC timestamp ending with Z"
        )
    _utc_order_key(value)
    return value


def _require_token(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not _TOKEN_RE.fullmatch(value):
        raise MetaLearningValidationError(f"{field_name} is missing or malformed")
    if value.strip().lower() in _UNAVAILABLE_TOKENS:
        raise MetaLearningValidationError(f"{field_name} cannot use implicit unavailable tokens")
    return value


def _optional_token(field_name: str, value: Any) -> str | None:
    if value is None:
        return None
    return _require_token(field_name, value)


def _require_enum(field_name: str, value: Any, allowed: Sequence[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise MetaLearningValidationError(f"{field_name} is not a canonical value")
    return value


def _require_positive_int(field_name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise MetaLearningValidationError(f"{field_name} must be a positive int")
    return value


def _require_finite_number(field_name: str, value: Any) -> float:
    if value is None:
        raise MetaLearningValidationError(
            f"{field_name} is missing; silent zero defaults are forbidden"
        )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MetaLearningValidationError(f"{field_name} must be an explicit finite number")
    number = float(value)
    if not math.isfinite(number):
        raise MetaLearningValidationError(
            f"non-finite numeric values are forbidden in {field_name}"
        )
    return number


def _optional_finite_number(field_name: str, value: Any) -> float | None:
    if value is None:
        return None
    return _require_finite_number(field_name, value)


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return [_freeze(item) for item in value]
    return value


def _plain_mapping(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain_mapping(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain_mapping(item) for item in value]
    return value


__all__ = [
    "AUTONOMOUS_CHAMPION_SWAP",
    "AUTONOMOUS_PROMOTION",
    "CANONICAL_QUESTIONS",
    "CanonicalMetaLearningRequestV1",
    "CLAIM_STRENGTH_NONE",
    "CLAIM_STRENGTH_WEAK",
    "CLAIM_TYPE_ASSOCIATION",
    "CLAIM_TYPE_DESCRIPTIVE",
    "CLAIM_TYPE_NONE",
    "CORRELATION_IS_NOT_CAUSALITY",
    "EVIDENCE_INSUFFICIENT_EVIDENCE",
    "EVIDENCE_INSUFFICIENT_SAMPLE",
    "EVIDENCE_REJECTED_COMPARABILITY",
    "HISTORICAL_RECORD_MUTATION",
    "META_LEARNING_AUTHORITY",
    "META_LEARNING_CAN_MUTATE_LIVE_CONFIG",
    "META_LEARNING_CAN_PROMOTE",
    "META_LEARNING_HAS_RUNTIME_AUTHORITY",
    "META_LEARNING_PRESENT",
    "MetaLearningExperimentUnitV1",
    "MetaLearningLaterOutcomeV1",
    "MetaLearningPolicyV1",
    "MetaLearningValidationError",
    "PHASE_12_STARTED",
    "PROMOTION_AUTHORITY",
    "build_canonical_meta_learning_v1",
    "canonical_meta_learning_policy_v1",
    "canonical_record_payload_v1",
    "derive_meta_parameter_region_digest_v1",
    "rebuild_meta_cost_research_proposals_v1",
    "validate_canonical_meta_learning_v1",
    "validate_research_evidence_known_at_v1",
]
