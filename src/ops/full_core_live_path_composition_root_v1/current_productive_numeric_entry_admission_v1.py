"""Negative host admission before financial/DDO handoff; scenario-only entries remain blocked."""

from dataclasses import replace
import hashlib
import json

from src.learning.deterministic_decision_outcome_v0.capture_v0 import (
    DdoCaptureBindingV0,
    bind_capture_session_v0,
    reset_capture_session_v0,
)
from trading.master_v2.double_play_composition_matrix_v1 import CompositionSelectedSide
from trading.master_v2.double_play_entry_exit_policy_v0 import (
    DecisionOutcome,
    ExistingPositionSide,
    PositionState,
    TradingGate,
)
from trading.master_v2.double_play_state import (
    LONG_ARMED_POLICY_STATES,
    SHORT_ARMED_POLICY_STATES,
    SideState,
)
from trading.master_v2.survival_numeric_admission_v1 import (
    admit_survival_numeric_inputs_v1,
    admit_survival_numeric_policy_v1,
)


SLOT3_DEMO_FLAT_ENTRY_POLICY_VERSION = "slot3_demo_flat_entry_v1"


def _bind_flat_demo_entry(inp, preview):
    # Only the delegated flat-entry replay gets a decision-local armed side.
    # The canonical post-cycle handoff still receives the original host SideState.
    if (
        inp.policies.entry_exit.policy_version != SLOT3_DEMO_FLAT_ENTRY_POLICY_VERSION
        or inp.layered_core_authority_seal is None
        or inp.position_state is not PositionState.FLAT_RECONCILED
        or inp.existing_position_side is not ExistingPositionSide.NONE
        or not inp.venue_flat
        or not preview.replay_pass
    ):
        return inp
    intermediate = preview.intermediate
    if intermediate.entry_exit_decision.decision_outcome is not DecisionOutcome.NO_ACTION:
        return inp
    comp = intermediate.composition_result
    if (
        comp.selected_side is CompositionSelectedSide.SHORT
        and inp.side_state in LONG_ARMED_POLICY_STATES
    ):
        assessment, armed = comp.bear_assessment_ref, SideState.SHORT_ARMED_NEUTRAL_START
    elif (
        comp.selected_side is CompositionSelectedSide.LONG
        and inp.side_state in SHORT_ARMED_POLICY_STATES
    ):
        assessment, armed = comp.bull_assessment_ref, SideState.LONG_ARMED_NEUTRAL_START
    else:
        return inp
    if assessment is None or assessment.status != "confirmed":
        return inp
    material = [inp.input_digest, comp.semantic_digest, inp.side_state.value, armed.value]
    return replace(
        inp,
        side_state=armed,
        input_digest=hashlib.sha256(json.dumps(material).encode()).hexdigest(),
    )


def _restricted_input(inp, policy, reasons, *, source_binding=None):
    gate = inp.trading_gate
    if gate not in (TradingGate.BLOCKED, TradingGate.EXIT_ONLY):
        gate = TradingGate.EXIT_ONLY
    material = dict(
        schema="current_numeric_entry_admission.v1",
        input_digest=inp.input_digest,
        reason_codes=sorted(reasons),
        trading_gate=gate.value,
        authority="NONE",
    )
    if source_binding is not None:
        material["source_binding"] = source_binding
    return replace(
        inp,
        trading_gate=gate,
        policies=replace(inp.policies, survival=policy),
        input_digest=hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(),
    )


def restrict_slot_scenario_entry_v1(inp):
    """Keep the sealed replay's scenario economics out of flat slot admission.

    The current builder supplies the entire cost and metric blocks itself.
    No field has a decision-bound external source. A valid market snapshot,
    a numeric PASS or a change to the literals cannot remedy that. Preserve
    the native assessment for attribution and restrict only new exposure.
    """
    if (
        not inp.venue_flat
        or inp.existing_position_side != ExistingPositionSide.NONE
        or inp.position_state != PositionState.FLAT_RECONCILED
        or inp.trading_gate in (TradingGate.EXIT_ONLY, TradingGate.BLOCKED)
    ):
        return inp, ()

    reasons = (
        "SURVIVAL_GROSS_EDGE_SOURCE_MISSING",
        "SURVIVAL_ROUNDTRIP_COST_SOURCES_MISSING",
        "SURVIVAL_VOLATILITY_RATIO_SOURCE_MISSING",
        "SURVIVAL_SEQUENCE_RATIO_SOURCE_MISSING",
        "SURVIVAL_DRAWDOWN_RATIO_SOURCE_MISSING",
        "SURVIVAL_LIQUIDATION_BUFFER_SOURCE_MISSING",
        "SURVIVAL_COMPLETENESS_SOURCE_MISSING",
    )
    context = inp.canonical_market_context
    binding = {
        "source": "integrated_offline_replay_scenario_v1",
        "instrument_id": inp.instrument_id,
        "trading_epoch": inp.trading_epoch,
        "side_state": inp.side_state.value,
        "market_context_digest": context.input_digest,
        "decision_time": context.decision_time,
    }
    from src.ops.slot_entry_review_v1 import consume_slot_entry_review_v1

    from src.ops.slot_entry_review_v1 import measured_paper_input_v1

    measured = measured_paper_input_v1(inp)
    if measured is not None:
        return measured, ()
    receipt = consume_slot_entry_review_v1(inp)
    if receipt is not None:
        binding["entry_economics_sha256"] = receipt["sha256"]
        reasons += tuple("SLOT_ENTRY_" + r for r in receipt["body"]["reasons"])
    return _restricted_input(inp, inp.policies.survival, reasons, source_binding=binding), reasons


def prepare_current_productive_numeric_entry_v1(inp, *, replay_runner):
    result = _prepare_current_productive_numeric_entry_v1(inp, replay_runner=replay_runner)
    # An explicitly bound offline card observes the final, possibly restricted
    # input. Its detached copy grants no decision or authorization authority.
    from src.ops.instrument_card_input_observation_v1 import record_instrument_card_input_v1

    record_instrument_card_input_v1(result[0])
    return result


def _prepare_current_productive_numeric_entry_v1(inp, *, replay_runner):
    """Validate actual pure replay inputs before its result can enter finance.

    Valid no-capture calls reuse the pure preview. Invalid inputs restrict the
    original Entry gate; confirmation/store writers run only after the final
    replay. No original Survival outcome is rewritten as a new native outcome.
    """
    policy, reasons = admit_survival_numeric_policy_v1(inp.policies.survival)
    if reasons:
        return _restricted_input(inp, policy, reasons), None, reasons

    # Do not publish optional evidence-only files or DDO from the preview.
    preview_input = replace(inp, regime_bull_bear_switch_evidence_path=None)
    capture_token = bind_capture_session_v0(DdoCaptureBindingV0(enabled=False))
    try:
        preview = replay_runner(preview_input)
    finally:
        reset_capture_session_v0(capture_token)
    if preview.intermediate is None:
        return inp, preview, ()
    from trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
        _survival_input_for_assessment,
    )

    from src.ops.slot_entry_review_v1 import measured_survival_input_v1

    blocked = []
    for side in ("bull", "bear"):
        assessment = getattr(preview.intermediate, side + "_assessment")
        if assessment is None:
            continue
        # This frozen builder is pure. Same input/assessment gives the actual
        # cost/metric fields; there is no proxy or duplicated economic formula.
        admission = admit_survival_numeric_inputs_v1(
            measured_survival_input_v1(inp, _survival_input_for_assessment(inp, assessment)), policy
        )
        blocked.extend(admission.reason_codes)
    reasons = tuple(dict.fromkeys(blocked))
    if reasons:
        return _restricted_input(inp, policy, reasons), None, reasons
    bound = _bind_flat_demo_entry(inp, preview)
    if bound is not inp:
        return bound, None, ()
    return inp, preview if inp.regime_bull_bear_switch_evidence_path is None else None, ()
