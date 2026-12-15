"""One typed recipient per observation in scheduled offline research.

Native search results and original decisions have different owners, identities
and targets. Neither route confers execution or configuration authority.
"""

import json

from src.experiments import canonical_meta_evidence_dual_router_v1 as router
from src.experiments import canonical_meta_to_optimization_feedback_v1 as opt
from src.experiments import canonical_meta_to_learning_research_adaptation_input_v1 as learn
from src.experiments import canonical_learning_representation_research_adaptation_plan_v1 as plans
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.canonical_meta_learning_v1 import validate_canonical_meta_learning_v1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    SCHEMA_VERSION as NATIVE_SCHEMA,
)
from src.experiments.scheduled_core_learning_v1 import _require, _utc
from src.learning.deterministic_decision_outcome_v0.meta_evidence_v1 import (
    PROVENANCE_LINEAGE_REF_KEY,
    SemanticRoutingClass as Kind,
)
from src.learning.deterministic_decision_outcome_v0 import meta_learning_evidence_v1 as envelope
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256

UNKNOWN = envelope.UNKNOWN_UNAVAILABLE
PATTERN = "MEASURED_ORIGINAL_CONTEXT_VS_POOLED_BRIER"
QUESTION = "DOES_ORIGINAL_CORE_CONTEXT_REDUCE_BRIER_LOSS_VS_POOLED_RATE"


def _exact(value):
    # Meta hashes do not accept floats. Preserve the measured numeric values.
    return dict(
        codec="exact-json-values-v1",
        sha256=digest_v1(value),
        utf8=json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False),
    )


def _route(*, kind, schema, source, ids, pattern, features, lineage=None, method=None):
    representation = kind is Kind.LEARNING_REPRESENTATION
    optimization = kind is Kind.RESEARCH_CHOICE
    _require(bool(lineage) == representation and bool(method) == optimization, "MIXED_LINEAGE")
    provenance = dict(producer="scheduled_learning_feedback_v1", source_digest=source)
    if lineage:
        provenance[PROVENANCE_LINEAGE_REF_KEY] = lineage
    body = dict(
        schema_version=envelope.SCHEMA_VERSION,
        domain=envelope.META_LEARNING_EVIDENCE_DOMAIN,
        universe_class=envelope.UNIVERSE_CLASS_SELF_LEARNING,
        evidence_class=envelope.EVIDENCE_CLASS_META_LEARNING,
        source_experiment_ids=ids,
        source_envelope_versions=dict(source_schema=schema),
        observed_regime_or_context_ref="scheduled.offline." + source,
        optimization_family=UNKNOWN,
        search_method=(
            dict(
                method_token=method,
                advanced_search_schema_version=opt.ADVANCED_SEARCH_SCHEMA_VERSION,
            )
            if method
            else UNKNOWN
        ),
        repeated_success_or_failure_pattern=pattern,
        oos_robustness_pattern=UNKNOWN,
        cost_slippage_failure_pattern=UNKNOWN,
        predictive_evidence_features=features,
        uncertainty=UNKNOWN,
        support_count=len(ids),
        provenance=provenance,
        # Native SL10/11 source binding. No synthetic plane record is claimed.
        source_optimization_experiment_evidence_record_id=None,
        source_optimization_experiment_evidence_digest=source if optimization else None,
        meta_evidence_authority="NONE",
        learning_state_mutation=False,
        search_execution_performed=False,
        promotion_performed=False,
        external_effect_authorized=False,
        proposal_not_authority=True,
    )
    digest = digest_v1(body)
    evidence = dict(
        body,
        reproducibility_digest=digest,
        meta_evidence_id=envelope.derive_meta_evidence_id_v1(reproducibility_digest=digest),
    )
    cycle = dict(
        router.run_meta_evidence_dual_routing_cycle_v1(
            router.MetaEvidenceDualRouterRequestV1(
                meta_learning_evidence=evidence,
                semantic_routing_class=kind.value,
                classification_provenance=dict(
                    source_schema=schema,
                    source_digest=source,
                    classifier="scheduled_learning_feedback_v1",
                ),
            )
        )
    )
    route = cycle["routing_result"]
    expected = (
        router.ROUTE_OPTIMIZATION_RESEARCH
        if optimization
        else router.ROUTE_LEARNING_RESEARCH
        if representation
        else router.ROUTE_NONE_FAIL_CLOSED
    )
    _require(
        route["route"] == expected
        and route["status"]
        == (
            router.ROUTING_STATUS_ROUTED
            if optimization or representation
            else router.ROUTING_STATUS_FAIL_CLOSED
        )
        and route["semantic_routing_class"] == kind.value
        and route["source_meta_evidence_id"] == evidence["meta_evidence_id"]
        and route["optimization_consumer_invoked"] is optimization
        and route["learning_consumer_invoked"] is representation
        and digest_v1(cycle["meta_evidence"]["meta_learning_evidence"]) == digest_v1(evidence)
        and cycle["meta_evidence"]["automatic_consumer_feedback_authorized"]
        is (representation or optimization)
        and cycle["meta_evidence_authority"] == cycle["optimization_promotion_authority"] == "NONE"
        and cycle["no_automatic_promotion"] is True
        and cycle["no_meta_broadcast"] is True
        and cycle["cycle_digest"]
        == compute_content_sha256({k: v for k, v in cycle.items() if k != "cycle_digest"}),
        "WRONG_FEEDBACK_ROUTE",
    )
    return cycle, evidence


def research_choice(binding, search):
    """Gate the native proposals before the one-attempt search. No new budget."""
    _require(
        binding["content_digest"]
        == compute_content_sha256({k: v for k, v in binding.items() if k != "content_digest"}),
        "CHOICE_BINDING",
    )
    meta = binding["meta_learning_record"]
    validate_canonical_meta_learning_v1(meta)
    _require(
        binding["schema_version"] == NATIVE_SCHEMA
        and binding["productive_apply_authorized"]
        is binding["research_execution_performed"]
        is False
        and _utc(meta["created_at"]) <= _utc(search.created_at)
        and not search.meta_learning_signals
        and not search.meta_learning_identity,
        "CHOICE_CONTEXT",
    )
    proposals = meta["research_proposals"]
    ids = [row["experiment_id"] for row in binding["source_bindings"]]
    _require(
        ids
        and len(set(ids)) == len(ids)
        and sorted(ids) == sorted(meta["input_lineage"]["experiment_ids"]),
        "CHOICE_SOURCES",
    )
    identity = meta["meta_learning_identity"]
    payload = _exact(dict(meta_learning_identity=identity, research_proposals=proposals))
    cycle, evidence = _route(
        kind=Kind.RESEARCH_CHOICE if proposals else Kind.UNKNOWN,
        schema=binding["schema_version"],
        source=binding["content_digest"],
        ids=ids,
        pattern="NATIVE_RESEARCH_PROPOSALS." + identity if proposals else UNKNOWN,
        features=payload,
        method=search.search_method if proposals else None,
    )
    if not proposals:
        return dict(cycle=cycle, decision=None, proposal_ids=[])
    decision = opt.validate_meta_to_optimization_feedback_input_v1(
        opt.MetaToOptimizationFeedbackInputRequestV1(
            meta_learning_evidence=evidence, expected_meta_evidence_id=evidence["meta_evidence_id"]
        )
    )
    opt.validate_bounded_research_feedback_decision_v1(decision)
    # M7 can prioritize the named evidence. It must not choose a search
    # method. Only the original, independently configured search runs.
    methods = [
        x
        for x in decision["feedback_items"]
        if x["disposition"] == opt.DISPOSITION_SELECT_AUTHORIZED_RESEARCH_SEARCH_METHOD
    ]
    _require(
        len(methods) == 1
        and methods[0]["outcome"] == opt.OUTCOME_FAIL_CLOSED
        and methods[0]["reason"] == opt.REASON_SEARCH_CAPABILITY_NOT_REGISTERED
        and methods[0]["payload"]["requested_method"] == search.search_method
        and search.search_method in opt.SUPPORTED_SEARCH_METHODS,
        "METHOD_SELECTION_FORBIDDEN",
    )
    items = {
        x["disposition"]: x["payload"]
        for x in decision["feedback_items"]
        if x["outcome"] == opt.OUTCOME_APPLICABLE
    }
    _require(
        cycle["routing_result"]["optimization_consumer_result_digest"] == decision["result_digest"]
        and decision["source_meta_evidence_id"] == evidence["meta_evidence_id"]
        and decision["search_executed"] is decision["external_effect_authorized"] is False
        and list(
            items.get(opt.DISPOSITION_PRIORITIZE_RESEARCH_EXPERIMENT, {}).get("experiment_ids", ())
        )
        == ids
        and items.get(opt.DISPOSITION_ALLOCATE_BOUNDED_RESEARCH_BUDGET, {}).get(
            "research_budget_units"
        )
        == search.budget
        == 1
        and items.get(opt.DISPOSITION_PROPOSE_RESEARCH_HYPOTHESIS, {}).get(
            "predictive_evidence_features"
        )
        == payload,
        "CHOICE_NOT_ADMITTED",
    )
    return dict(
        cycle=cycle,
        decision=json.loads(json.dumps(dict(decision))),
        proposal_ids=[row["proposal_id"] for row in proposals],
    )


def representation(
    sample,
    measurement,
    outcome,
    *,
    question=QUESTION,
    pattern=PATTERN,
    schema="scheduled_core_forward_test.v1",
):
    """Measure an original decision on the frozen model, then pose the next question."""
    measured = measurement is not None
    lineage = "core.learning_representation." + digest_v1(
        dict(
            scope=sample["scope"],
            question=question,
            fields=sorted(sample["context"] or {}),
        )
    )
    source = digest_v1(dict(sample=sample, measurement=measurement, prior_evaluation=outcome))
    cycle, evidence = _route(
        kind=Kind.LEARNING_REPRESENTATION if measured else Kind.UNKNOWN,
        schema=schema,
        source=source,
        ids=[sample["experiment"]] if measured else [],
        pattern=pattern if measured else UNKNOWN,
        features=_exact(dict(measurement=measurement, prior_evaluation=outcome))
        if measured
        else UNKNOWN,
        lineage=lineage if measured else None,
    )
    if not measured:
        return dict(cycle=cycle, plan=None, evaluation=outcome, recheck_stages=[])
    decision = learn.validate_meta_to_learning_research_adaptation_input_v1(
        learn.MetaToLearningResearchAdaptationInputRequestV1(
            meta_learning_evidence=evidence, expected_meta_evidence_id=evidence["meta_evidence_id"]
        )
    )
    _require(
        cycle["routing_result"]["learning_consumer_result_digest"] == decision["result_digest"],
        "REPRESENTATION_NOT_ADMITTED",
    )
    plan = dict(
        plans.build_learning_representation_research_adaptation_plan_v1(
            plans.LearningRepresentationResearchAdaptationPlanRequestV1(
                adaptation_input_decision=decision
            )
        )
    )
    plans.validate_learning_representation_research_adaptation_plan_v1(plan)
    _require(
        plan["learning_representation_lineage_ref"] == lineage
        and plan["source_meta_evidence_id"] == evidence["meta_evidence_id"]
        and plan["adaptation_input_result_digest"] == decision["result_digest"]
        and plan["adaptation_decision_identity"] == decision["adaptation_decision_identity"]
        and plan["evaluation_fixture_label"] == pattern
        and plan["research_purpose"]
        == plans.RepresentationResearchPurpose.INVESTIGATE_FEATURE_USEFULNESS.value
        and plan["plan_status"] == "PLAN_READY_OFFLINE_EVALUATION"
        and plan["productive_apply_authorized"]
        is plan["learning_state_mutation_authorized"]
        is plan["trading_configuration_mutation_authorized"]
        is False,
        "REPRESENTATION_PLAN",
    )
    stages = sorted(
        k
        for k, v in measurement["stage_scores"].items()
        if v["brier"] > measurement["baseline_brier"]
    )
    return dict(cycle=cycle, plan=plan, evaluation=outcome, recheck_stages=stages)
