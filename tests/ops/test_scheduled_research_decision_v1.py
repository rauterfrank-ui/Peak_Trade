"""Exercise the same read-only result at the prospective Shadow consumer."""

import pytest

from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import scheduled_research_decision_v1 as decision
from src.experiments import canonical_robustness_suite_v1 as robust
from tests.experiments.test_canonical_robustness_suite_v1 import _request


@pytest.fixture
def case():
    extra = robust.canonical_record_payload(
        robust.build_canonical_robustness_evidence_v1(_request())
    )
    eid = extra["experiment_id"]
    params = extra["parameter_region"]
    binding = dict(instrument="test-contract", native="TEST-USD-SWAP")
    trial = dict(
        experiment_id=eid,
        supplemental=extra,
        native_robustness="PASS",
        original_failed_gates=[],
        missing_metrics=[],
        unresolved=[],
        champion_comparison="COMPARABLE",
        challenger="EVALUATION_COMPLETE",
        holdout=dict(
            parameters=params,
            start="2026-08-16T00:01:00Z",
            end="2026-08-16T01:00:00Z",
            observations=60,
            total_return=0.01,
        ),
        shadow_question=dict(
            authority="NONE",
            action="HOLD",
            status=decision.AWAITING,
            parameters=params,
            instrument=binding["instrument"],
            experiment_id=eid,
            candidate_shadow_evidence=None,
            research_recommendation="CHALLENGER_RESEARCH_PREFERRED",
            unresolved_before_shadow=[],
        ),
    )
    chain = dict(
        authority="NONE",
        productive_apply_authorized=False,
        economic_acceptance_inferred=False,
        learning_digest="a" * 64,
        status="MECHANISM_PASS",
        measurements=[dict(experiment_id=eid, parameters=params)],
        evaluation=dict(receipt_id="b" * 64, mechanism_status="PASS", economic_status="BLOCKED"),
        research_panel=dict(
            schema="scheduled_native_panel.v1",
            scope="SAME_INSTRUMENT_HISTORICAL_MA_ONLY",
            authority="NONE",
            action="HOLD",
            economic_acceptance=False,
            trials=[trial],
        ),
        optimization_review=dict(
            authority="NONE",
            productive_apply_authorized=False,
            learning_digest="a" * 64,
            gvef=dict(
                action="SEARCH_ONCE",
                mechanism="PASS",
                system_receipt="b" * 64,
                required_domains=["self_learning"],
                productive_apply_authorized=False,
            ),
        ),
    )

    def plan():
        return shadow._plan(
            chain,
            trial,
            binding,
            "2026-08-18T00:00:00Z",
            registered="2026-08-19T00:00:00Z",
            first_close="2026-08-20T00:01:00Z",
            tolerance=0.01,
            underlying="TEST-USD",
        )

    return chain, trial, plan


def test_fully_bound_case_only_opens_a_question(case):
    chain, trial, plan = case
    for confidence in (None, 0, 0.749, 0.75, 0.751, 0.99):
        trial["confidence_score"] = confidence
        assert decision.trial_decision(chain, trial, "test-contract")["status"] == decision.AWAITING
        result = plan()
        assert result["authority"] == "NONE"
        assert result["question"]["action"] == "HOLD"
        assert chain["economic_acceptance_inferred"] is False


@pytest.mark.parametrize(
    ("field", "value", "next_question"),
    [
        ("native_robustness", "BLOCKED", "REVIEW_MISSING_EVIDENCE"),
        ("original_failed_gates", ["WALK_FORWARD"], "REVIEW_FAILED_TESTS"),
        ("missing_metrics", ["fee_drag"], "REVIEW_MISSING_EVIDENCE"),
        ("champion_comparison", "UNKNOWN", "REVIEW_COMPARABILITY"),
        ("challenger", "INCOMPLETE", "NO_PREFERRED_CHALLENGER"),
    ],
)
def test_positive_summary_cannot_override_individual_holds(case, field, value, next_question):
    chain, trial, plan = case
    trial[field] = value
    row = decision.trial_decision(chain, trial, "test-contract")
    assert row["status"] == "HOLD_RESEARCH" and row["next_question"] == next_question
    with pytest.raises(ValueError, match="SHADOW_NOT_QUALIFIED"):
        plan()


@pytest.mark.parametrize("change", ["receipt", "mechanism", "domain", "rank", "hold"])
def test_other_claim_or_wrong_receipt_cannot_qualify(case, change):
    chain, trial, plan = case
    verdict = chain["optimization_review"]["gvef"]
    if change == "receipt":
        verdict["system_receipt"] = "c" * 64
    elif change == "mechanism":
        verdict["mechanism"] = "BLOCKED"
    elif change == "domain":
        verdict["required_domains"] = ["optimization_universe"]
    elif change == "rank":
        trial["shadow_question"]["research_recommendation"] = "CHALLENGER_INFERIOR"
    else:
        verdict["action"] = "HOLD"
    with pytest.raises(ValueError, match="SHADOW_NOT_QUALIFIED"):
        plan()


@pytest.mark.parametrize("change", ["parameters", "duplicate", "instrument", "scope", "authority"])
def test_spliced_evidence_is_isolated(case, change):
    chain, trial, plan = case
    if change == "parameters":
        trial["holdout"]["parameters"] = dict(fast=20, slow=50)
    elif change == "duplicate":
        chain["measurements"] *= 2
    elif change == "instrument":
        trial["shadow_question"]["instrument"] = "other"
    elif change == "scope":
        chain["research_panel"]["scope"] = "DOUBLE_PLAY"
    else:
        chain["productive_apply_authorized"] = True
    with pytest.raises(ValueError, match="RESEARCH_DECISION_BINDING"):
        plan()


def test_missing_required_test_despite_positive_aggregate(case):
    _, trial, plan = case
    trial["supplemental"]["test_results"].pop(0)
    with pytest.raises(robust.RobustnessSuiteValidationError, match="incomplete"):
        plan()


def test_rehashed_chain_cannot_create_a_new_shadow_plan(case, tmp_path, monkeypatch):
    from src.experiments import scheduled_learning_continuation_v1 as continuation
    from src.experiments import learning_research_chain_readback_v1 as receipt

    chain, trial, _ = case
    work = tmp_path.resolve() / "research"
    shadow.publish_v1(work.parent / "admitted.json", dict(binding=dict(instrument="test-contract")))
    shadow.publish_v1(work / "chain.json", chain)
    monkeypatch.setattr(
        continuation, "_sample", lambda _: dict(learning_digest=chain["learning_digest"])
    )
    original = dict(chain, status="MECHANISM_BLOCKED")
    monkeypatch.setattr(receipt, "read_learning_research_chain_v1", lambda *_: original)
    with pytest.raises(ValueError, match="SHADOW_CHAIN"):
        shadow.register(
            work,
            experiment_id=trial["experiment_id"],
            first_close="2026-08-20T00:01:00Z",
            tolerance=0.01,
        )
    assert not (work / "candidate-shadow").exists()
