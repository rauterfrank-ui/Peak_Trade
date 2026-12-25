"""Research-only downstream comparison with the frozen scenario as a parity control."""

from dataclasses import dataclass, replace, asdict
from hashlib import sha256
import json

from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as owner
from trading.master_v2.integrated_offline_replay_p5_cz4_delegation_v1 import (
    try_build_p5_cz4_delegated_replay_context_v1,
)
from trading.master_v2.survival_numeric_admission_v1 import admit_survival_numeric_inputs_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.learning.deterministic_decision_outcome_v0.capture_v0 import (
    DdoCaptureBindingV0,
    bind_capture_session_v0,
    reset_capture_session_v0,
)


@dataclass(frozen=True)
class Bound:
    original: owner.IntegratedOfflineReplayInputV1
    input_digest: str
    offline_flat_evidence: str


@dataclass(frozen=True)
class ResearchEvidence:
    decision_id: str
    trading_epoch: int
    input_digest: str
    decision_outcome: str
    semantic_digest: str
    execution_eligible: bool = False
    authority: str = "NONE"


@dataclass(frozen=True)
class ResearchReplay:
    evidence: ResearchEvidence
    intermediate: owner.IntegratedOfflineReplayIntermediateV1


def resolve(bound, scenario):
    raw = bound.offline_flat_evidence
    inp = bound.original
    facts = json.loads(raw)
    if not (
        sha256(raw.encode()).hexdigest() == bound.input_digest
        and facts["parent"] == inp.input_digest
        and facts["target"] == "FLAT_VS_WAIT_SIMPLE_GROSS_FRACTION_V1"
        and facts["replay"] == inp.replay_id
        and facts["epoch"] == inp.trading_epoch == scenario.trading_epoch
        and facts["instrument"] == inp.instrument_id == scenario.instrument_id
        and facts["context"] == inp.canonical_market_context.input_digest
        and facts["decision"] == inp.canonical_market_context.decision_time
        and facts["policy"] == asdict(inp.policies.survival)
        and facts["side"]
        == ("BUY" if scenario.side == owner.DirectionalAssessmentSide.LONG else "SELL")
    ):
        raise ValueError("OFFLINE_FLAT_EVIDENCE_CHANGED")
    return replace(
        scenario,
        cost_inputs=owner.SurvivalCostInputsV1(**facts["costs"]),
        metric_inputs=owner.SurvivalMetricInputsV1(**facts["metrics"]),
    )


def _downstream(inp, original, survival_input, context):
    """Reuse the original C3 decision and every owner from Survival to entry policy."""
    assessment = survival_input.directional_assessment
    survival = owner.evaluate_survival_assessment_v1(survival_input, inp.policies.survival)
    suitability = owner.evaluate_suitability_binding_v1(
        owner._suitability_input_for_assessment(inp, assessment, survival), inp.policies.suitability
    )
    long = original.bull_assessment is not None
    candidate = owner.build_single_lane_composition_candidate_v1(
        long_assessment=original.bull_assessment,
        long_survival=survival if long else None,
        long_suitability=suitability if long else None,
        short_assessment=original.bear_assessment,
        short_survival=None if long else survival,
        short_suitability=None if long else suitability,
    )
    composition_inp = owner.DoublePlaySingleLaneCompositionInputV1(
        instrument_id=inp.instrument_id,
        trading_epoch=inp.trading_epoch,
        context_reference=inp.context_reference,
        candidate=candidate,
        previous_direction_state=inp.previous_composition_direction_state,
        position_management_context=inp.position_management_context,
        last_evaluated_trading_epoch=inp.last_evaluated_trading_epoch,
        input_complete=True,
        input_digest="",
        explicit_blocked_reasons=(),
        scope_chop_policy_active=context.scope_chop_policy_active,
        policy_version=inp.policies.composition.policy_version,
    )
    owner.assert_c4_single_lane_assessment_identity_binding_v1(
        candidate=candidate, composition_input=composition_inp, trading_epoch=inp.trading_epoch
    )
    composition = owner.evaluate_double_play_composition_matrix_v1(
        replace(
            composition_inp, input_digest=owner.compute_composition_input_digest(composition_inp)
        ),
        inp.policies.composition,
    )
    comp, side, position, flat = (
        owner.resolve_integrated_reversal_preparation_entry_exit_binding_v0(composition, inp)
    )
    market = original.market_context
    policy = owner.DoublePlayEntryExitPolicyInputV0(
        instrument_id=inp.instrument_id,
        trading_epoch=inp.trading_epoch,
        context_reference=inp.context_reference,
        composition_result=comp,
        direction_state=owner._side_state_to_entry_exit_direction(context.next_side_state),
        position_state=position,
        reconciliation_state=inp.reconciliation_state,
        trading_gate=inp.trading_gate,
        safety_mode=inp.safety_mode,
        data_integrity_state=market.data_integrity_status,
        clock_trust_status=market.clock_trust_status,
        clock_trust_valid=market.clock_trust_status.value == "trusted",
        cooldown_pass=inp.cooldown_pass,
        existing_position_side=side,
        venue_flat=flat,
        scope_adverse_exit_signal=owner.resolve_integrated_scope_adverse_exit_signal_v0(
            original.scope_event, inp.scope_adverse_exit_signal
        ),
        profit_protection_signal=inp.profit_protection_signal,
        time_exit_signal=inp.time_exit_signal,
        strategy_invalidation_signal=inp.strategy_invalidation_signal,
        hard_risk_reduction_signal=inp.hard_risk_reduction_signal,
        safety_exit_signal=inp.safety_exit_signal,
        input_complete=True,
        input_digest="",
        explicit_blocked_reasons=(),
        policy_version=inp.policies.entry_exit.policy_version,
    )
    decision = owner.evaluate_double_play_entry_exit_policy_v0(
        replace(policy, input_digest=owner.compute_entry_exit_policy_input_digest(policy)),
        inp.policies.entry_exit,
    )
    return replace(
        original,
        bull_survival=survival if long else None,
        bear_survival=None if long else survival,
        bull_suitability=suitability if long else None,
        bear_suitability=None if long else suitability,
        composition_result=composition,
        entry_exit_decision=decision,
    )


def evaluate(bound):
    inp = replace(bound.original, regime_bull_bear_switch_evidence_path=None)
    capture_reset = bind_capture_session_v0(DdoCaptureBindingV0(enabled=False))
    try:
        baseline = owner.run_integrated_offline_trading_logic_replay_v1(inp)
    finally:
        reset_capture_session_v0(capture_reset)
    original = baseline.intermediate
    context, errors = try_build_p5_cz4_delegated_replay_context_v1(inp)
    if (
        not baseline.replay_pass
        or not original
        or not context
        or errors
        or not inp.venue_flat
        or inp.existing_position_side != owner.ExistingPositionSide.NONE
        or inp.position_state != owner.PositionState.FLAT_RECONCILED
        or bool(original.bull_assessment) == bool(original.bear_assessment)
    ):
        raise ValueError("FLAT_STUDY_ORIGINAL")
    # The control may contain scenario sizing. Never transfer it to a new decision.
    original = replace(original, canonical_order_intent=None, capital_risk_sizing_decision=None)
    scenario = owner._survival_input_for_assessment(
        inp, original.bull_assessment or original.bear_assessment
    )
    if _downstream(inp, original, scenario, context) != original:
        raise ValueError("FLAT_STUDY_PARITY")
    preview = resolve(bound, scenario)
    admission = admit_survival_numeric_inputs_v1(preview, inp.policies.survival)
    if admission.reason_codes:
        raise ValueError("FLAT_STUDY_NUMERIC")
    result = _downstream(inp, original, preview, context)
    if result != _downstream(inp, original, resolve(bound, scenario), context):
        raise ValueError("FLAT_STUDY_PREVIEW")
    decision = result.entry_exit_decision
    proof = digest_v1(
        [
            bound.input_digest,
            baseline.evidence.semantic_digest,
            decision.policy_decision_id,
            decision.decision_outcome.value,
        ]
    )
    return ResearchReplay(
        ResearchEvidence(
            proof[:32],
            inp.trading_epoch,
            bound.input_digest,
            decision.decision_outcome.value,
            proof,
        ),
        result,
    )
