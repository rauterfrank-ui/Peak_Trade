"""04a. Offline, sealed CORE counterfactuals. No host loop, writes or permits."""

import math
from dataclasses import replace
from datetime import datetime

from src.experiments.canonical_research_prepared_execution_v1 import (
    encode_request_value_v1 as encode,
)
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.learning import stunde_null_v1 as start
from src.learning.deterministic_decision_outcome_v0 import capture_v0 as capture
from src.ops.p5_10b_layered_epoch_remaining_authority_closure_v1 import contract_v1 as side
from trading.market_state import distinct_market_observation_acceptor_v1 as accept
from trading.master_v2 import canonical_market_context_v1 as cm
from trading.master_v2 import golden_geometry_engine_v1 as gge
from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as replay
from trading.master_v2.layered_core_authority_seal_v1 import validate_layered_core_authority_seal_v1
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1 import durable_state_v1 as layers
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l6_dynamic_scope_generator_v1 import (
    ExplicitPassthroughDynamicScopeGeneratorV1,
)
from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1

VERSION = "stunde_null_core.v1"


def _require(ok, reason):
    if not ok:
        raise ValueError("CORE_" + reason)


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def origin(*, selected, initialization_observations):
    """Keep L1–L5 and their exact source separate from the post-step seal."""
    _require(
        capture.current_capture_binding_v0() is None and layers.SLOT3_TESTNET_L10_V1.get() is None,
        "OFFLINE",
    )
    observations = tuple(initialization_observations)
    previous = 0
    for x in observations:
        _require(
            _positive(x.venue_event_time)
            and x.venue_event_time > previous
            and _positive(x.mark_price),
            "HISTORY",
        )
        previous = x.venue_event_time
    episode, errors = layers.initialize_naked_layered_core_episode_v1(
        selected=selected,
        initialization_observations=observations,
        first_mechanical_step=None,
        scope_generator=ExplicitPassthroughDynamicScopeGeneratorV1(),
    )
    _require(episode is not None and not errors, "INIT")
    return sealed(
        dict(
            source=digest(encode((selected, observations))),
            cursor=layers.episode_to_snapshot_v1(episode),
            last=previous,
        )
    )


def _fixed(v, life, source):
    # Only the last Mark and its checked projections may change.
    ctx = replace(v.canonical_market_context, mark_price=0.0, input_digest="")
    fixed = replace(
        v,
        canonical_market_context=ctx,
        price_path=v.price_path[:-1],
        current_price=None,
        observation_acceptance_result=None,
        layered_core_authority_seal=None,
    )
    return digest(encode((fixed, life, source, v.observation_acceptance_result.state_before)))


def _observation(v, episode, last):
    ctx = v.canonical_market_context
    key = episode.instrument_key
    event = datetime.fromisoformat(ctx.market_event_time)
    decision = datetime.fromisoformat(ctx.decision_time)
    _require(
        event.tzinfo and decision.tzinfo and event <= decision and last < event.timestamp(), "TIME"
    )
    _require(
        ctx.input_digest == cm.compute_canonical_market_context_input_digest(ctx)
        and ctx.instrument_id == v.instrument_id == key.canonical_instrument_id
        and ctx.trading_epoch == v.trading_epoch
        and v.confirmation_progress_instrument == key
        and v.confirmation_progress_venue == key.venue
        and v.directional_confirmation_progress is not None
        and v.confirmation_progress_session_id
        and all(
            p.session_id == v.confirmation_progress_session_id
            and p.venue == key.venue
            and p.instrument == key
            for p in (
                v.directional_confirmation_progress.bull_confirmation_state,
                v.directional_confirmation_progress.bear_confirmation_state,
            )
        ),
        "BINDING",
    )
    mark = ctx.mark_price
    a = v.observation_acceptance_result
    _require(
        _positive(mark)
        and len(v.price_path) >= 2
        and mark == v.current_price == v.price_path[-1]
        and a is not None
        and a.strategy_advance_allowed is True,
        "MARK",
    )
    prior = a.state_before.last_accepted_observation_identity
    _require(
        prior is not None
        and prior.mark_price == v.price_path[-2]
        and last <= prior.venue_event_time < event.timestamp()
        and a.state_before.bound_instrument_key == key,
        "PRIOR",
    )
    candidate = accept.ObservationCandidateV1(
        venue=key.venue,
        canonical_instrument_id=key.canonical_instrument_id,
        venue_instrument_id=key.venue_instrument_id,
        venue_event_time=event.timestamp(),
        mark_price=mark,
    )
    _require(
        a == accept.evaluate_distinct_market_observation_v1(a.state_before, candidate), "DISTINCT"
    )


def _mechanics(v, episode):
    seal = v.layered_core_authority_seal
    _require(
        seal is not None
        and validate_layered_core_authority_seal_v1(seal, instrument_id=v.instrument_id).ok
        and seal.cz4_delegation_active is True,
        "SEAL",
    )
    g = gge.compute_canonical_base_geometry_magnitude_from_market_context_v1(
        v.canonical_market_context
    )
    _require(g.output is not None and _positive(g.output.magnitude), "GGE")
    d = g.output.magnitude
    step = layers.execute_naked_layered_core_mechanical_step_v1(
        episode=episode,
        step=layers.MechanicalStepSpecV1(v.current_price, d),
        scope_generator=ExplicitPassthroughDynamicScopeGeneratorV1(),
    )
    _require(not step.fail_closed and step.episode is not None, "STEP")
    post = layers.episode_to_snapshot_v1(step.episode)
    _require(
        digest(post) == seal.store_manifest_digest
        and post["snapshot_id"] == seal.episode_snapshot_id
        and post["mechanical_step_count"] == seal.mechanical_step_count
        and post["nullline"]["nullline_price"] == seal.nullline_price
        and step.d_t == d == seal.d_t
        and step.cm_t == seal.cm_t
        and step.r_t_post == seal.r_t
        and step.regime_post.value == seal.regime_post
        and episode.regime.value == seal.regime_pre
        and step.switch_condition_met is seal.switch_condition_met,
        "POST",
    )
    return dict(
        null=seal.nullline_price,
        r_before=episode.running_reference.reference_price_r_t,
        d=d,
        cm=seal.cm_t,
        ratio=seal.cm_t / d,
        r_after=seal.r_t,
        pre=seal.regime_pre,
        post=seal.regime_post,
        switch=seal.switch_condition_met,
        snapshot=seal.episode_snapshot_id,
    )


def _handoff(v, i, life):
    seal = v.layered_core_authority_seal
    pre = NakedRegimeV1(seal.regime_pre)
    post = NakedRegimeV1(seal.regime_post)
    tr = i.transition_decision
    return side.execute_layered_epoch_canonical_sidestate_handoff_v1(
        side.LayeredEpochCanonicalHandoffRequestV1(
            trading_epoch=v.trading_epoch,
            instrument_id=v.instrument_id,
            host_prior_side_state=v.side_state,
            lifecycle=life,
            venue_flat=v.venue_flat,
            existing_position_side=v.existing_position_side,
            switch_condition_met=seal.switch_condition_met,
            regime_pre=pre,
            regime_post=post,
            regime_pre_equals_post=pre == post,
            scope_event_evidence=i.scope_event,
            scope_event=side.map_scope_event_evidence_to_scope_event_v1(i.scope_event),
            mechanical_next_side_state=None,
            chop_scope_policy_blocked_transition=False,
            layered_bind_mode_active=True,
            legacy_transition_state_writer_would_run=False,
            transition_allowed=bool(tr and tr.allowed),
            transition_reason_code=tr.reason_code
            if tr is not None
            else "layered_bind_no_transition_decision",
        )
    )


def _intent(order):
    if order is None:
        return None
    _require(
        order.execution_eligible is order.adapter_compatible is order.submission_authorized is False
        and order.submission_effect == "NONE",
        "ORDER",
    )
    return dict(
        quantity=list(order.quantity.as_integer_ratio()),
        **{
            k: getattr(order, k)
            for k in "side intent_action quantity_unit reduce_only position_effect order_type_policy price_policy time_in_force_policy max_slippage_policy expected_position_side".split()
        },
    )


def _lane(assessment, survival, suitability):
    return dict(
        signal=assessment.signal_strength if assessment else None,
        direction=assessment.status.value if assessment else None,
        survival=survival.status.value if survival else None,
        suitability=suitability.status.value if suitability else None,
    )


def trace(v, *, life, source, source_pin):
    """Re-run from an explicit pre-cursor. Refuse capture, storage and ambient N1."""
    _require(
        all(
            x is None
            for x in (
                v.regime_bull_bear_switch_evidence_path,
                v.current_instrument_capital_risk_sizing_boundary_state_file,
                v.productive_offline_simulated_portfolio_position_observation_v1,
                v.governed_authorized_productive_parameter_seam_record,
                capture.current_capture_binding_v0(),
                layers.SLOT3_TESTNET_L10_V1.get(),
            )
        ),
        "OFFLINE",
    )
    b = read(source, source_pin)
    episode = layers.episode_from_snapshot_v1(b["cursor"], expected_instrument_id=v.instrument_id)
    _require(
        life.instrument_id == v.instrument_id
        and episode.mechanical_step_count == 0
        and pin(b["source"])
        and b["last"]
        == b["cursor"]["observation_state"]["acceptance_state"][
            "last_accepted_observation_identity"
        ]["venue_event_time"],
        "ORIGIN",
    )
    _observation(v, episode, b["last"])
    mechanics = _mechanics(v, episode)
    before = digest(encode((v, life)))
    result = replay.run_integrated_offline_trading_logic_replay_v1(v)
    i = result.intermediate
    ev = result.evidence
    _require(result.replay_pass and i is not None and ev is not None, "REPLAY")
    scope = i.runtime_scope_state_after
    _require(
        scope is not None
        and i.effective_scope_magnitude == scope.current_hysteresis_band == mechanics["d"]
        and scope.anchor_price == mechanics["r_after"]
        and scope.scope_distance_mode == "sealed_explicit_dt_v1",
        "SCOPE",
    )
    decision = i.entry_exit_decision
    _require(
        ev.execution_eligible
        is ev.adapter_compatible
        is decision.execution_eligible
        is decision.adapter_compatible
        is False
        and ev.decision_outcome == decision.decision_outcome.value
        and ev.entry_exit_policy_ref == decision.policy_decision_id
        and i.state_switch.next_side_state == v.side_state
        and not i.transition_decision.live_authorization_granted,
        "AUTHORITY",
    )
    h = _handoff(v, i, life)
    _require(
        h.ok and h.state_switch_evidence is not None and before == digest(encode((v, life))),
        "HANDOFF",
    )
    lane = i.single_lane_confirmation_after
    _require(lane is not None, "CONFIRMATION")
    progress = lane.confirmation_progress
    composition = i.composition_result
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            input=before,
            source=source_pin,
            fixed=_fixed(v, life, source_pin),
            session=v.confirmation_progress_session_id,
            instrument=v.instrument_id,
            epoch=v.trading_epoch,
            event=v.canonical_market_context.market_event_time,
            known=v.canonical_market_context.decision_time,
            mark=v.current_price,
            mechanics=mechanics,
            bull=_lane(i.bull_assessment, i.bull_survival, i.bull_suitability),
            bear=_lane(i.bear_assessment, i.bear_survival, i.bear_suitability),
            confirmation=[
                lane.kind.value,
                lane.selected_side.value if lane.selected_side else None,
                progress.distinct_confirmation_observation_count if progress else None,
            ],
            composition=[composition.composition_status.value, composition.selected_side.value],
            side=[
                v.side_state.value,
                i.state_switch.next_side_state,
                h.state_switch_evidence.next_side_state,
            ],
            writer=h.epoch_writer.value,
            lifecycle=digest(encode(h.lifecycle_after)),
            decision=[ev.decision_outcome, decision.selected_side.value, decision.reduce_only],
            reasons=list(decision.reason_codes),
            parent=decision.policy_decision_id,
            decision_digest=decision.semantic_digest,
            evidence=digest(encode(ev)),
            decision_id=ev.decision_id,
            quantity=ev.quantity_status,
            order_effect=ev.order_intent_effect,
            intent=_intent(i.canonical_order_intent),
            kill_boundary=ev.killswitch_boundary_effect,
        )
    )


def compare(original, variant, *, original_pin, variant_pin):
    a, b = read(original, original_pin), read(variant, variant_pin)
    _require(
        a["schema"] == b["schema"] == VERSION
        and a["authority"] == b["authority"] == "NONE"
        and a["fixed"] == b["fixed"]
        and a["source"] == b["source"]
        and a["mark"] != b["mark"],
        "PAIR",
    )
    changed = {
        k: a[k] != b[k]
        for k in ("confirmation", "composition", "side", "decision", "reasons", "intent")
    }
    for k in ("signal", "direction", "survival", "suitability"):
        changed[k] = any(a[lane][k] != b[lane][k] for lane in ("bull", "bear"))
    changed["outcome"] = a["decision"][0] != b["decision"][0]
    changed["regime"] = a["mechanics"]["post"] != b["mechanics"]["post"]
    return sealed(
        dict(
            original=original_pin,
            variant=variant_pin,
            changed=changed,
            authority="NONE",
            execution_observed=False,
        )
    )


def project(raw, report, *, report_pin):
    b = read(report, report_pin)
    keys = ("archive", "tests", "matrix", "n1")
    _require(
        set(b) == {"schema", "register", "authority", *keys}
        and b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and all(pin(b[k]) for k in keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "04a" else None)
        for k, v in start.routes(raw).items()
    }
