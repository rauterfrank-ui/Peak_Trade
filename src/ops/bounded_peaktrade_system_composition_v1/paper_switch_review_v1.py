"""Recheck a pending Paper exit against its original trigger and the new finalized window.

This review can only veto an existing L10 decision. It never advances the cursor,
changes the original risk distance or manufactures a replacement decision.
"""

from math import isfinite

from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    _snapshot_digest,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.contracts_v1 import (
    BullBearSwitchInputV1,
    CounterMoveInputV1,
    RunningReferenceStateV1,
    RunningReferenceStepInputV1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l8_running_reference_v1 import (
    apply_l8_running_reference_step_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l9_counter_move_v1 import (
    apply_l9_counter_move_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l10_bull_bear_switch_v1 import (
    apply_l10_bull_bear_switch_v1,
)
from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1

from . import slot2_paper_scope_watch_v1 as watch


def review_pending_switch(scope, market, episode, side):
    mark, snapshot = scope["mark"], scope["snapshot"]
    regime = NakedRegimeV1(mark["regime_pre"])
    trigger = mark["prices"][-1]
    movement = mark["counter_move"]
    if (
        scope["digest"] != _snapshot_digest(dict(mark=mark, snapshot=snapshot))
        or mark["pending_reversal_episode_id"] != episode
        or mark["position_episode_id"] != episode
        or mark["pending_close_episode_id"] is not None
        or mark["switch_condition_met"] is not True
        or (regime is NakedRegimeV1.BULL) != (side == "long")
        or snapshot["regime"] == regime.value
        or snapshot["running_reference"]["reference_price_r_t"] != trigger
        or not isfinite(movement)
        or not movement >= snapshot["scope"]["d_t"] > 0
        or not market.market_event_unix > mark["event_unix"]
    ):
        raise ValueError("PAPER_RETRY_TRIGGER_UNPROVEN")
    slot = market.slot
    g17 = watch.mk.extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        market.g17_payload,
        venue="okx_eea",
        canonical_instrument_id=slot.instrument_id,
        venue_instrument_id=slot.native_id,
        receive_or_capture_timestamp=market.g17_acquired_at,
    )
    if (
        g17.failure_codes
        or not g17.samples
        or g17.samples[-1].event_time_unix_seconds != market.g17_c1_open_unix
    ):
        raise ValueError("PAPER_RETRY_G17_UNPROVEN")
    price = float(market.mark)
    distance = watch._distance(
        slot, g17.samples, market.g17_c1_open_unix, price, market.source_hashes["mark"]
    )
    # L10 reset the reference to the trigger price. At a positive CM the
    # pre-reset extreme is recoverable from the sealed direction and CM.
    anchor = trigger + movement if regime is NakedRegimeV1.BULL else trigger - movement
    if not isfinite(anchor) or anchor <= 0 or not isfinite(distance) or distance <= 0:
        raise ValueError("PAPER_RETRY_REFERENCE_INVALID")
    reference = apply_l8_running_reference_step_v1(
        RunningReferenceStepInputV1(
            regime, price, RunningReferenceStateV1(slot.instrument_id, anchor)
        )
    ).state
    cm = apply_l9_counter_move_v1(CounterMoveInputV1(regime, price, reference)).counter_move.cm_t
    check = apply_l10_bull_bear_switch_v1(
        BullBearSwitchInputV1(regime, cm, distance, price, reference)
    )
    return dict(
        scope=scope,
        reference=anchor,
        event=market.market_event_unix,
        mark_sha256=market.source_hashes["mark"],
        c1=market.g17_c1_open_unix,
        counter_move=cm,
        distance=distance,
        confirmed=check.switch_condition_met and check.regime_post.value == snapshot["regime"],
    )
