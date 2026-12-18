"""Bind existing Search/Phase-10 evidence to the existing Phase-11 analyzer.

No metrics, outcomes, stability values, thresholds or research policy are invented.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.canonical_advanced_search_v1 import (
    CanonicalAdvancedSearchRequestV1,
    build_canonical_advanced_search_v1,
    validate_canonical_advanced_search_v1,
)
from src.experiments.canonical_automated_offline_research_loop_v1 import (
    canonical_record_payload_v1,
    validate_canonical_automated_offline_research_loop_v1,
)
from src.experiments.canonical_comparison_ssot_v1 import (
    CanonicalComparisonRequestV1,
    ComparisonCandidateV1,
    ComparisonCompatibilityContractV1,
    build_canonical_comparison_result_v1,
    validate_canonical_comparison_result_v1,
)
from src.experiments.canonical_experiment_memory_v1 import (
    validate_canonical_experiment_memory_record_v1,
)
from src.experiments.canonical_meta_learning_v1 import (
    CanonicalMetaLearningRequestV1,
    MetaLearningExperimentUnitV1,
    MetaLearningPolicyV1,
    build_canonical_meta_learning_v1,
)
from src.experiments.canonical_robustness_suite_v1 import (
    validate_canonical_robustness_evidence_v1,
)
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256

SCHEMA_VERSION = "canonical_research_result_to_meta_input_v1"


class ResearchResultMetaBindingError(ValueError):
    """Existing evidence cannot support the claimed Meta input binding."""


@dataclass(frozen=True)
class ResearchResultMetaInputV1:
    search_record: Mapping[str, Any]
    research_loop_record: Mapping[str, Any]
    # Values cannot be recovered from the comparison owner's opaque digests.
    time_horizon: Mapping[str, str]
    market_universe: Sequence[str]
    late_gaps: tuple = ()
    late_failures: tuple = ()


def _require_equal(actual: Any, expected: Any, field: str) -> None:
    if actual != expected:
        raise ResearchResultMetaBindingError(f"RESEARCH_META_BINDING_MISMATCH:{field}")


def _created_at_key(value: str) -> tuple[str, str]:
    # Both owners already validate UTC-Z timestamps, including nanosecond text.
    whole, _, fraction = value[:-1].partition(".")
    return whole, fraction.ljust(9, "0")


def _measured_reference(search, loop, request):
    """Recognize the single registered synthetic GVEF vector before SL04/SL12.

    The archive 7735bcf7... uses experiment identity for both parents.
    Bind both complete documents, never a self-declared version or a label.
    This is only a provenance read. Current search and loop validators, and
    the exclusion of test-mode evidence at Meta intake, remain strict.
    """
    if (
        "search_inputs" in search
        or not isinstance(search.get("search_space"), Mapping)
        or search["search_space"].get("search_space_id") != "native.session.v1"
    ):
        return False
    if (
        compute_content_sha256([search, loop])
        != "d15fbcd8c72120d3a6b7e9db8ed79486081a9bd1cdb65d890e6cdca089016554"
    ):
        return False
    from src.experiments.canonical_failure_memory_v1 import (
        validate_canonical_failure_memory_record_v1,
    )
    from src.experiments.canonical_reality_gap_store_v1 import (
        validate_canonical_reality_gap_record_v1,
    )

    if request.late_gaps or request.late_failures:
        raise ResearchResultMetaBindingError("REFERENCE_EXTENSION")
    memory = loop["experiment_record"]
    (failure,) = loop["failure_records"]
    gap = loop["reality_gap_record"]
    validate_canonical_failure_memory_record_v1(failure)
    validate_canonical_reality_gap_record_v1(gap)
    reference = dict(
        kind="EXPERIMENT_RECORD",
        ref=memory["experiment_id"],
        digest=memory["experiment_identity"]["identity_digest"],
    )
    for item in (failure, gap):
        _require_equal(item["evidence_refs"], [reference], "reference.parent")
        _require_equal(
            item["experiment_identity"], memory["experiment_identity"], "reference.identity"
        )
    return True


def _bind_unit(request: ResearchResultMetaInputV1):
    search = canonical_record_payload_v1(request.search_record)
    loop = canonical_record_payload_v1(request.research_loop_record)
    if not _measured_reference(search, loop, request):
        validate_canonical_advanced_search_v1(search)
        validate_canonical_automated_offline_research_loop_v1(loop)
    if _created_at_key(search["created_at"]) > _created_at_key(loop["created_at"]):
        raise ResearchResultMetaBindingError("SEARCH_AFTER_RESEARCH_EVIDENCE")
    if "search_inputs" in search:
        _require_equal(
            search["search_inputs"]["retest_reason"],
            loop["research_metadata"].get("retest_reason"),
            "retest_reason",
        )
    memory = loop["experiment_record"]
    robustness = loop["robustness_evidence"]
    comparison = loop["comparison_result"]
    validate_canonical_experiment_memory_record_v1(memory)
    validate_canonical_robustness_evidence_v1(robustness)
    validate_canonical_comparison_result_v1(comparison)
    experiment_id = loop["selected_experiment_id"]
    matches = [row for row in search["candidates"] if row.get("experiment_id") == experiment_id]
    if len(matches) != 1 or matches[0].get("status") != "PROPOSED":
        raise ResearchResultMetaBindingError("SELECTED_SEARCH_CANDIDATE_UNBOUND")
    candidate = matches[0]
    identity = memory["experiment_identity"]
    for owner, payload in (("memory", memory), ("robustness", robustness)):
        _require_equal(payload["experiment_id"], experiment_id, f"{owner}.experiment_id")
        _require_equal(payload["experiment_identity"], identity, f"{owner}.identity")
        _require_equal(
            payload["hypothesis_id"], loop["selected_hypothesis_id"], f"{owner}.hypothesis_id"
        )
        _require_equal(payload["created_at"], loop["created_at"], f"{owner}.created_at")
    _require_equal(candidate["experiment_identity"], identity, "candidate.identity")
    _require_equal(candidate["candidate_ref"], robustness["candidate_ref"], "candidate.ref")
    _require_equal(
        candidate["hypothesis_fingerprint"],
        memory["hypothesis_fingerprint"],
        "candidate.fingerprint",
    )
    _require_equal(
        candidate["hypothesis_id"], loop["selected_hypothesis_id"], "candidate.hypothesis_id"
    )
    _require_equal(candidate["strategy_family"], memory["strategy_family"], "strategy_family")
    _require_equal(
        candidate["parameter_region"], robustness["parameter_region"], "parameter_region"
    )
    _require_equal(comparison["right_experiment_id"], experiment_id, "comparison.experiment_id")
    _require_equal(
        comparison["right_identity_digest"], identity["identity_digest"], "comparison.identity"
    )
    _require_equal(
        candidate["offline_experiment_request"]["regime"], robustness["regime"], "regime"
    )

    # Ask Phase 5 to bind supplied values; never reinterpret its hash domains here.
    context = ComparisonCandidateV1(
        experiment_identity=identity,
        robustness_suite_version=robustness["robustness_suite_version"],
        metric_definitions=robustness["metric_definition_version"],
        time_horizon=dict(request.time_horizon),
        market_universe=list(request.market_universe),
        experiment_id=experiment_id,
    )
    expected = build_canonical_comparison_result_v1(
        CanonicalComparisonRequestV1(left=context, right=context, created_at=loop["created_at"])
    )
    actual_dimensions = {
        row["dimension"]: row["right_value"] for row in comparison["dimension_results"]
    }
    for row in expected["dimension_results"]:
        value = row["right_value"]
        if value is None:
            raise ResearchResultMetaBindingError(f"COMPARISON_CONTEXT_MISSING:{row['dimension']}")
        _require_equal(actual_dimensions[row["dimension"]], value, f"comparison.{row['dimension']}")

    unit = MetaLearningExperimentUnitV1(
        experiment_identity=identity,
        evidence_created_at=loop["created_at"],
        strategy_family=memory["strategy_family"],
        hypothesis_id=loop["selected_hypothesis_id"],
        hypothesis_kind=candidate["hypothesis_kind"],
        search_space_id=candidate["search_space_id"],
        parameter_region=dict(robustness["parameter_region"]),
        regime=robustness["regime"],
        time_horizon=dict(request.time_horizon),
        market_universe=list(request.market_universe),
        robustness_test_statuses={
            row["test_id"]: row["status"] for row in robustness["test_results"]
        },
        backtest_metrics=dict(memory["metrics"]),
        # No source-independent stability formula or later-outcome attribution.
        parameter_stability=None,
        later_outcome=None,
        metric_definitions=robustness["metric_definition_version"],
        robustness_suite_version=robustness["robustness_suite_version"],
    )
    binding = {
        "experiment_id": experiment_id,
        "search_identity": search["search_identity"],
        "search_content_sha256": search["integrity"]["content_sha256"],
        "research_loop_identity": loop["loop_identity"],
        "research_loop_content_sha256": loop["integrity"]["content_sha256"],
        "observation_binding": dict(loop["observation_binding"]),
        "robustness_content_sha256": robustness["integrity"]["content_sha256"],
        "comparison_identity": comparison["comparison_identity"],
    }
    gap = loop["reality_gap_record"]
    for item in (*request.late_gaps, *request.late_failures):
        _require_equal(item["experiment_id"], experiment_id, "late_observation.experiment_id")
        _require_equal(item["experiment_identity"], identity, "late_observation.identity")
        if _created_at_key(item["created_at"]) < _created_at_key(loop["created_at"]):
            raise ResearchResultMetaBindingError("LATE_OBSERVATION_BEFORE_EXPERIMENT")
    for item in request.late_gaps:
        if item.get("observed_surface") == quote.SURFACE:
            proof = item.get("research_quote_evidence") or {}
            plan = proof.get("plan") or {}
            _require_equal(
                plan.get("memory_digest"),
                memory["integrity"]["content_sha256"],
                "quote.memory_digest",
            )
            registered = plan.get("registered")
            if not isinstance(registered, str) or _created_at_key(registered) < _created_at_key(
                loop["created_at"]
            ):
                raise ResearchResultMetaBindingError("QUOTE_REGISTERED_BEFORE_EXPERIMENT")
    if request.late_gaps or request.late_failures:
        from src.experiments.campaign_reality_gap_return_v1 import derive_late_failure_v1

        # No missing failure, unmatched failure or substituted SL02 memory at Meta intake.
        expected = [
            failure
            for item in request.late_gaps
            if (failure := derive_late_failure_v1(loop, item)) is not None
        ]

        def ordered(records):
            return sorted(
                (canonical_record_payload_v1(r) for r in records),
                key=lambda r: r["failure_record_id"],
            )

        _require_equal(
            ordered(request.late_failures), ordered(expected), "late_observation.failure"
        )
    if request.late_gaps:
        binding["late_gap_ids"] = [row["reality_gap_record_id"] for row in request.late_gaps]
    return (
        unit,
        [*loop["failure_records"], *request.late_failures],
        ([gap] if gap is not None else []) + list(request.late_gaps),
        binding,
    )


def build_meta_learning_from_research_results_v1(
    inputs: Sequence[ResearchResultMetaInputV1],
    *,
    created_at: str,
    policy: MetaLearningPolicyV1,
    shadow_research_archive=None,
    offline_pair_receipt: Mapping[str, Any] | None = None,
    compatibility_contract: ComparisonCompatibilityContractV1 | None = None,
) -> Mapping[str, Any]:
    """Consume bound results, including failed research; do not execute research."""
    bound = [_bind_unit(item) for item in inputs]
    meta = build_canonical_meta_learning_v1(
        CanonicalMetaLearningRequestV1(
            units=tuple(row[0] for row in bound),
            created_at=created_at,
            policy=policy,
            failure_records=tuple(record for row in bound for record in row[1]),
            reality_gap_records=tuple(record for row in bound for record in row[2]),
            compatibility_contract=compatibility_contract,
            offline_pair_receipt=offline_pair_receipt,
            shadow_research_archive=shadow_research_archive,
        )
    )
    if shadow_research_archive is not None:
        from src.experiments.eth_swap_shadow_research_v1 import verified_decision_binding

        for _, _, gaps, binding in bound:
            evidence = [
                assessment
                for gap in gaps
                if gap["observed_surface"] == "SHADOW"
                and (
                    assessment := verified_decision_binding(
                        shadow_research_archive, gap, as_of=created_at
                    )
                )
                is not None
            ]
            if evidence:
                binding["open_decision_assessments"] = evidence
    body = {
        "schema_version": SCHEMA_VERSION,
        "source_bindings": sorted((row[3] for row in bound), key=lambda row: row["experiment_id"]),
        "meta_learning_record": canonical_record_payload_v1(meta),
        "productive_apply_authorized": False,
        "research_execution_performed": False,
        "missing_parameter_stability_inferred": False,
        "missing_later_outcome_inferred": False,
    }
    body["content_digest"] = compute_content_sha256(body)
    return MappingProxyType(body)


def validate_meta_search_effect_v1(meta, search):
    """Check the typed priority and budget actually consumed by the follow-up search."""
    from src.experiments import canonical_advanced_search_v1 as owner

    search = canonical_record_payload_v1(search)
    validate_canonical_advanced_search_v1(search)
    proposals = meta["research_proposals"]
    identity = meta["meta_learning_identity"] if proposals else None
    _require_equal(search["input_lineage"]["meta_learning_identity"], identity, "meta.identity")
    signals = owner._canonicalize_meta_signals(proposals, meta_learning_identity=identity)
    if "search_inputs" in search:
        _require_equal(search["search_inputs"]["meta_learning_signals"], signals, "meta.signals")
    eligible = []
    candidates = search["candidates"]
    _require_equal(
        search["parameter_region_proposals"],
        [
            {field: row[field] for field in ("hypothesis_id", "parameter_region", "status")}
            for row in candidates
        ],
        "meta.regions",
    )
    budget = search["budget"]
    if type(budget) is not int or budget < 1:
        raise ResearchResultMetaBindingError("META_BUDGET")
    for row in candidates:
        if row["status"] not in (
            owner.STATUS_PROPOSED,
            owner.STATUS_BUDGET_EXCLUDED,
            owner.STATUS_ALREADY_MEASURED,
        ):
            expected = (
                owner.PRIORITY_DEPRIORITIZE
                if row["status"] == owner.STATUS_DEPRIORITIZED_KNOWN_FAILURE
                else owner.PRIORITY_NEUTRAL
            )
            if (
                type(row["search_priority_score"]) is not int
                or row["search_priority_score"] != expected
            ):
                raise ResearchResultMetaBindingError("META_EXCLUDED_PRIORITY_MISMATCH")
            _require_equal(row["matched_meta_learning_proposal_ids"], [], "excluded.matches")
            continue
        matched, score = owner._priority_from_signals(
            signals,
            strategy_family=row["strategy_family"],
            search_space_id=row["search_space_id"],
            hypothesis_kind=row["hypothesis_kind"],
            parameter_region=row["parameter_region"],
            duplicate_assessment=row["duplicate_assessment"],
        )
        _require_equal(row["matched_meta_learning_proposal_ids"], matched, "meta.matches")
        if type(row["search_priority_score"]) is not int or row["search_priority_score"] != score:
            raise ResearchResultMetaBindingError("META_PRIORITY_MISMATCH")
        if row["status"] != owner.STATUS_ALREADY_MEASURED:
            eligible.append(dict(row, status=owner.STATUS_PROPOSED))
    owner._assign_proposal_budget(eligible, budget=budget)
    chosen = [row for row in eligible if row["status"] == owner.STATUS_PROPOSED]
    actual = [row for row in candidates if row["status"] == owner.STATUS_PROPOSED]
    _require_equal(
        [row["hypothesis_id"] for row in actual],
        [row["hypothesis_id"] for row in chosen],
        "meta.budget",
    )
    _require_equal(
        search["hypotheses"],
        [owner._hypothesis_projection(row) for row in actual],
        "meta.hypotheses",
    )
    _require_equal(
        search["offline_experiment_requests"],
        [row["offline_experiment_request"] for row in actual],
        "meta.requests",
    )
    _require_equal(search["search_evidence"]["proposed_count"], len(actual), "meta.count")


def run_research_result_meta_search_feedback_v1(
    inputs: Sequence[ResearchResultMetaInputV1],
    *,
    created_at: str,
    policy: MetaLearningPolicyV1,
    next_search_request: CanonicalAdvancedSearchRequestV1,
    offline_pair_receipt: Mapping[str, Any] | None = None,
    compatibility_contract: ComparisonCompatibilityContractV1 | None = None,
    archived_experiment_artifacts: Mapping[str, str] | None = None,
) -> Mapping[str, Any]:
    """One bounded feedback step into existing Search; never runs an experiment."""
    if next_search_request.meta_learning_signals or next_search_request.meta_learning_identity:
        raise ResearchResultMetaBindingError("NEXT_SEARCH_META_INPUT_ALREADY_BOUND")
    binding = build_meta_learning_from_research_results_v1(
        inputs,
        created_at=created_at,
        policy=policy,
        compatibility_contract=compatibility_contract,
        offline_pair_receipt=offline_pair_receipt,
    )
    meta = binding["meta_learning_record"]
    search = build_canonical_advanced_search_v1(
        replace(
            next_search_request,
            meta_learning_signals=tuple(meta["research_proposals"]),
            meta_learning_identity=(
                meta["meta_learning_identity"] if meta["research_proposals"] else None
            ),
        ),
        archived_experiment_artifacts=archived_experiment_artifacts,
    )
    validate_meta_search_effect_v1(meta, search)
    if _created_at_key(search["created_at"]) < _created_at_key(meta["created_at"]):
        raise ResearchResultMetaBindingError("NEXT_SEARCH_PRECEDES_META_EVIDENCE")
    body = {
        "schema_version": "canonical_research_result_meta_search_feedback_v1",
        "meta_input_binding": dict(binding),
        "next_search_record": canonical_record_payload_v1(search),
        "experiment_execution_performed": False,
        "productive_apply_authorized": False,
    }
    body["content_digest"] = compute_content_sha256(body)
    return MappingProxyType(body)
