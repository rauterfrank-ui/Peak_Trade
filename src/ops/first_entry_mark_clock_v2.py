"""Run a flat lane's entry decision on venue Marks in isolated offline state."""

from __future__ import annotations

import fcntl
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import LANE_IDS
from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
    read_current_core_entry_assessment_frame_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_core_entry_attempt_v1 import (
    begin_current_core_entry_attempt_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
    finalized_candidate_candle_history_rejection_codes_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    ProductiveMasterV2ReconciliationAdmissionContextV1,
    ProductiveMasterV2ReconciliationAdmissionV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    CurrentProductiveMasterV2CycleResultV1,
    extract_finalized_candle_closes_v1,
    run_current_productive_master_v2_runtime_cycle_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    current_productive_cursor_digest_v1,
    load_current_productive_sidestate_confirmation_cursor_v1,
    parse_current_productive_sidestate_confirmation_cursor_v1,
    persist_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
    acquisition_age_seconds_v1,
)
from src.ops.p5_10_productive_activation_and_binding_v1.productive_cycle_bind_seam_v1 import (
    ensure_productive_layered_core_episode_store_v1,
)
from src.ops.p5_10_productive_activation_and_binding_v1.productive_cycle_layered_core_bind_wiring_v1 import (
    incoming_cursor_has_existing_scope_carrier_v1,
    productive_layered_core_bind_cycle_kwargs_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from trading.master_v2.double_play_entry_exit_policy_v0 import DecisionOutcome, ExistingPositionSide


LANE_ID = "LANE_1"
ENTRY_MARK_STATE_DIRECTORY = "flat-entry-mark-v2"
ENTRY_OUTCOMES = {DecisionOutcome.ENTER_LONG.value, DecisionOutcome.ENTER_SHORT.value}
BAR_SECONDS = 60


@dataclass(frozen=True)
class FirstEntryMarkCycleV2:
    mark_event_unix: float
    candle_open_unix: float
    cycle: CurrentProductiveMasterV2CycleResultV1 | None
    status: str


@dataclass(frozen=True)
class FirstEntryBudgetBindingV2:
    root: str
    account: str
    session_id: str
    has_reservation: bool


def run_first_entry_mark_cycle_v2(
    *,
    offline_state_root: Path,
    bound: BoundInstrumentV1,
    cycle_id: str,
    observed_unix: float,
    candles_payload: Mapping[str, Any],
    mark_price_payload: Mapping[str, Any],
    index_tickers_payload: Mapping[str, Any] | None,
    mark_acquired_at_utc: str,
    index_acquired_at_utc: str = "",
    bid_px: float,
    ask_px: float,
    volume: float,
    open_interest: float,
    funding_rate: float,
    venue_flat: bool,
    g17_producer: CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
    reconciliation: ProductiveMasterV2ReconciliationAdmissionV1,
    budget_binding: FirstEntryBudgetBindingV2 | None = None,
    prepare_pretrade: Callable[[str, str], None] | None = None,
    dated_paper_contract=False,
    review_testnet_card=None,
    review_paper_card: Callable[[float, float], Mapping[str, Any]] | None = None,
    paper_card_prechecked: bool = False,
    lane_id: str = LANE_ID,
    cursor_store_root: Path | None = None,
    capture_demo_decision: bool = False,
) -> FirstEntryMarkCycleV2:
    """Take one fresh Mark through the existing Core and durable entry cursor.

    The caller supplies a finalized 1m window as feature context, a current
    Mark and the same typed G17 and reconciliation inputs as the original
    entry decision. The state directory belongs to this offline run. After an
    ENTER, downstream fill/position ownership is outside this entry clock.
    An explicit isolated cursor address may join the same original writer to
    a lane's occupied consumer. Omitting it preserves the historical path;
    existing state is never moved or adopted automatically.
    """
    if review_testnet_card is not None and (
        not capture_demo_decision or review_paper_card is not None
    ):
        raise ValueError("FIRST_ENTRY_TESTNET_CARD_SCOPE_INVALID")
    if review_testnet_card is not None and (
        budget_binding is None
        or budget_binding.session_id != reconciliation.session_id
        or budget_binding.session_id != review_testnet_card.runtime.registration.session_id
    ):
        raise ValueError("SLOT3_INITIAL_MARK_SESSION_MISMATCH")
    card_review = review_testnet_card or review_paper_card
    if lane_id not in LANE_IDS:
        raise ValueError("FIRST_ENTRY_MARK_INVALID_LANE")
    if venue_flat is not True:
        raise ValueError("FIRST_ENTRY_MARK_REQUIRES_FLAT_POSITION")
    if (
        reconciliation.context_class
        is ProductiveMasterV2ReconciliationAdmissionContextV1.PRODUCTIVE_UPSTREAM_GATE
    ):
        raise ValueError("FIRST_ENTRY_MARK_REQUIRES_OFFLINE_RECONCILIATION")
    reconciliation.validate_for_productive_master_v2_entry_v1(instrument_id=bound.instrument_id)
    history_codes = finalized_candidate_candle_history_rejection_codes_v1(candles_payload)
    if history_codes:
        raise ValueError("FIRST_ENTRY_MARK_HISTORY:" + ",".join(history_codes))
    closes, candle_open = extract_finalized_candle_closes_v1(candles_payload)
    if candle_open is None:
        raise ValueError("FIRST_ENTRY_MARK_FINALIZED_CANDLE_REQUIRED")
    builder = build_cmc_mark_provenance_from_okx_mark_price_payload_v1
    if dated_paper_contract:
        from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
            build_paper_mark_provenance_v1,
        )

        builder = build_paper_mark_provenance_v1
    from src.ops.slot3_demo_dated_future_v1 import ranked_delivery_v1

    provenance = builder(
        mark_price_payload=mark_price_payload,
        venue_native_id=bound.venue_native_id,
        index_from_index_tickers=index_tickers_payload,
        index_acquired_at_utc=index_acquired_at_utc,
        **({"dated_paper_contract": True} if dated_paper_contract else {}),
        **({"slot3_demo_bound": bound} if ranked_delivery_v1(bound) else {}),
        mark_acquired_at_utc=mark_acquired_at_utc,
    )
    mark_event = provenance.require_current_mark_clock_v1(observed_unix=observed_unix)
    if mark_event < candle_open + BAR_SECONDS:
        raise ValueError("FIRST_ENTRY_MARK_PRECEDES_CANDLE_CLOSE")

    base = Path(offline_state_root).resolve()
    lane_root = base / ENTRY_MARK_STATE_DIRECTORY / lane_id
    if cursor_store_root is not None:
        selected = Path(cursor_store_root)
        if (
            not selected.is_absolute()
            or selected != selected.resolve()
            or not selected.is_relative_to(base)
            or selected.name != lane_id
            or selected.parent.name != "cursor"
        ):
            raise ValueError("FIRST_ENTRY_MARK_ISOLATED_CURSOR_ROOT_REQUIRED")
        lane_root = selected
    from contextlib import nullcontext

    capture_scope = nullcontext()
    ledger_path = None
    if capture_demo_decision:
        from src.learning.deterministic_decision_outcome_v0.ledger_v0 import LEDGER_FILENAME_DEFAULT
        from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
        from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
            session_ddo_writer_scope_v1,
        )
        from src.ops import btc_demo_lane3_v2 as demo

        from src.ops.slot3_demo_ranked_binding_v1 import validate_ranked_budget_binding_v1

        demo_lane = demo._demo_lane_root(base, bound=bound)
        ledger_path = demo_lane / "ddo" / LEDGER_FILENAME_DEFAULT
        if (
            lane_id != demo._LANE
            or (
                bound.venue_native_id != demo._NATIVE
                and not validate_ranked_budget_binding_v1(bound)
            )
            or lane_root != demo_lane / "cursor" / lane_id
            or ledger_path.resolve() != ledger_path
        ):
            raise ValueError("FIRST_ENTRY_BTC_DEMO_DECISION_LEDGER_SCOPE")
        capture_scope = session_ddo_writer_scope_v1(
            DdoCaptureBindingV0(
                enabled=True,
                ledger_path=ledger_path,
                precise_host_decision_time=True,
                reuse_validated_append_index=True,
            )
        )
    lane_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with capture_scope, (lane_root / "first_entry_mark_v2.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        prior = load_current_productive_sidestate_confirmation_cursor_v1(lane_root)
        budget_path = lane_root / "first_entry_budget_v2.json"
        stored_budget = budget_path.read_text() if budget_path.exists() else None
        budget_identity = None
        prepare_candidate = False
        if budget_binding is not None:
            budget_identity = json.dumps(
                [budget_binding.root, budget_binding.account, budget_binding.session_id]
            )
            if stored_budget is not None and stored_budget != budget_identity:
                raise ValueError("FIRST_ENTRY_ORIGINAL_BUDGET_BINDING_MISMATCH")
        cursor = None
        if prior is not None:
            cursor = parse_current_productive_sidestate_confirmation_cursor_v1(prior)
            if (cursor.instrument_id, cursor.venue_native_id) != (
                bound.instrument_id,
                bound.venue_native_id,
            ):
                raise ValueError("FIRST_ENTRY_MARK_CURSOR_BINDING_MISMATCH")
            frame_body = cursor.entry_assessment_frame
            deferred = False
            if card_review is not None and isinstance(frame_body, dict):
                from src.ops.bounded_peaktrade_system_composition_v1 import paper_card_deferral_v1

                deferred = frame_body.get("schema") == (
                    paper_card_deferral_v1.TESTNET_SCHEMA
                    if review_testnet_card is not None
                    else paper_card_deferral_v1.SCHEMA
                )
            if review_testnet_card is not None and not deferred:
                review_testnet_card.verify_cursor_v1(prior)
            if deferred:
                paper_card_deferral_v1.verify_deferred_paper_cursor_v1(
                    cursor,
                    root=base,
                    lane=lane_id,
                    testnet_session=budget_binding.session_id
                    if review_testnet_card is not None
                    else None,
                )
                prior_outcome = None
            else:
                frame = read_current_core_entry_assessment_frame_v1(cursor)
                prior_outcome = frame["entry"]["decision_outcome"]
            accepted = cursor.cap61_confirmation_state.observation_acceptance_state
            last = accepted.last_accepted_observation_identity
            if not deferred:
                market_ref = cursor.entry_assessment_frame.get("market_context")
                if market_ref is None:
                    raise ValueError("FIRST_ENTRY_MARK_CURSOR_CLOCK_MISMATCH")
                market = json.loads(market_ref["canonical"])
                if (
                    last is None
                    or last.venue_event_time
                    != datetime.fromisoformat(
                        market["market_event_time"].replace("Z", "+00:00")
                    ).timestamp()
                ):
                    raise ValueError("FIRST_ENTRY_MARK_CURSOR_CLOCK_MISMATCH")
            if prior_outcome in ENTRY_OUTCOMES:
                if (
                    budget_binding is None
                    or stored_budget != budget_identity
                    or budget_binding.has_reservation
                ):
                    return FirstEntryMarkCycleV2(
                        mark_event, candle_open, None, "ENTRY_ALREADY_DECIDED"
                    )
                try:
                    acquisition_age_seconds_v1(
                        acquired_at_utc=market["decision_time"],
                        now_utc=datetime.fromtimestamp(observed_unix, timezone.utc).isoformat(),
                    )
                except ValueError as exc:
                    if str(exc) != "ACQUISITION_STALE":
                        raise
                else:
                    return FirstEntryMarkCycleV2(
                        mark_event, candle_open, None, "WAITING_FOR_ENTRY_EXPIRY"
                    )
            if mark_event <= last.venue_event_time:
                return FirstEntryMarkCycleV2(mark_event, candle_open, None, "WAITING_FOR_NEW_MARK")
            prepare_candidate = (
                prior_outcome == DecisionOutcome.OBSERVE.value or prior_outcome in ENTRY_OUTCOMES
            )

        if budget_identity is not None and stored_budget is None:
            pending = budget_path.with_suffix(".tmp")
            pending.write_text(budget_identity)
            pending.replace(budget_path)

        if prepare_candidate and prepare_pretrade is not None:
            # The candidate may still be rejected. The read-only preparation
            # uses the exact Mark-cycle identity that Core will decide on.
            prepare_pretrade(
                datetime.fromtimestamp(observed_unix, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%S.%fZ"
                ),
                f"{cycle_id}:{lane_id}",
            )

        # In the original Core call this argument feeds capability C1 (the
        # distinct-observation acceptor). Its identity is the venue Mark here.
        # The finalized bar/price series retains its separate input and clock.
        lane_cycle_id = f"{cycle_id}:{lane_id}"
        probe = False
        if review_testnet_card is not None and getattr(
            review_testnet_card.runtime.registration, "single_signal_probe", False
        ):
            from src.ops.slot3_entry_probe_v1 import require_probe

            require_probe(review_testnet_card, bound, lane_id, budget_binding)
            probe = True
        if card_review is not None:
            from src.ops.bounded_peaktrade_system_composition_v1.paper_card_deferral_v1 import (
                deferred_paper_cursor_v1,
            )

            review = card_review(mark_event, provenance.mark_px)
            if probe:
                # The card remains a source and risk check. It cannot reset
                # directional progress or determine the entry signal.
                if not review["sides"] or review.get("reasons"):
                    return FirstEntryMarkCycleV2(
                        mark_event, candle_open, None, "WAITING_FOR_LIQUID_MARKET"
                    )
            elif cursor is None:
                if not any(row["eligible"] for row in review["sides"].values()):
                    return FirstEntryMarkCycleV2(
                        mark_event, candle_open, None, "WAITING_FOR_LIQUID_MARKET"
                    )
            else:
                reset = deferred_paper_cursor_v1(
                    cursor,
                    review=review,
                    event=mark_event,
                    price=provenance.mark_px,
                    testnet=review_testnet_card is not None,
                )
                if reset is not None:
                    persist_current_productive_sidestate_confirmation_cursor_v1(
                        reset,
                        store_root=lane_root,
                        expected_prior_digest=current_productive_cursor_digest_v1(prior),
                    )
                    return FirstEntryMarkCycleV2(
                        mark_event, candle_open, None, "CARD_MARKET_SIDE_NOT_RELEASED"
                    )
        bootstrap_closes, bootstrap_open = tuple(closes), candle_open
        if review_testnet_card is not None:
            if incoming_cursor_has_existing_scope_carrier_v1(prior):
                # A resumed Demo episode must restore its own state before the core runs.
                from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
                    restore_layered_core_episode_v1,
                )

                restore_layered_core_episode_v1(
                    lane_root, expected_instrument_id=bound.instrument_id
                )
            else:
                history = review_testnet_card.initial_mark_history_v1(
                    bound=bound,
                    lane=lane_id,
                    session_id=budget_binding.session_id,
                    cycle_id=cycle_id,
                    event=mark_event,
                    price=provenance.mark_px,
                    version=review["card_version"],
                    history=g17_producer.history,
                )
                bootstrap_closes, bootstrap_open = history.closes, history.last_open_unix
        predecessor = begin_current_core_entry_attempt_v1(
            bound_instrument=bound, store_root=lane_root, cycle_id=lane_cycle_id
        )
        # This bounded start runs the original decision and cursor owners.
        # Only an explicitly registered standalone Demo probe uses one directional observation.
        cycle = run_current_productive_master_v2_runtime_cycle_v1(
            simulated_entry_sizing=True,
            slot3_demo_card_entry=probe,
            slot3_probe_context=(review_testnet_card, budget_binding) if probe else None,
            paper_card_entry=review_paper_card is not None or paper_card_prechecked,
            bound_instrument=bound,
            cycle_id=lane_cycle_id,
            ddo_durable_evidence_ledger_path=ledger_path,
            observed_unix=observed_unix,
            mark_px=provenance.mark_px,
            index_px=provenance.index_px,
            bid_px=bid_px,
            ask_px=ask_px,
            volume=volume,
            open_interest=open_interest,
            funding_rate=funding_rate,
            finalized_closes=closes,
            last_finalized_event_ts_unix=candle_open,
            accepted_c1_venue_event_time_unix=mark_event,
            venue_flat=True,
            existing_position_side=ExistingPositionSide.NONE,
            incoming_cursor=prior,
            g17_typed_vol_producer=g17_producer,
            canonical_price_provenance=provenance,
            master_v2_reconciliation_admission=reconciliation,
            **productive_layered_core_bind_cycle_kwargs_v1(
                layered_core_store_root=lane_root, incoming_cursor=prior
            ),
        )
        if cycle.outgoing_cursor is None:
            return FirstEntryMarkCycleV2(mark_event, candle_open, cycle, "BLOCKED")
        bootstrap_failures = ensure_productive_layered_core_episode_store_v1(
            store_root=lane_root,
            bound_instrument=bound,
            mark_price_m_t=provenance.mark_px,
            finalized_closes=bootstrap_closes,
            last_finalized_event_ts_unix=bootstrap_open,
            outgoing_cursor=cycle.outgoing_cursor,
        )
        if bootstrap_failures:
            raise ValueError("FIRST_ENTRY_SCOPE_STORE:" + ",".join(bootstrap_failures))
        if review_testnet_card is not None:
            review_testnet_card.bind_cursor_v1(
                cycle.outgoing_cursor.to_dict(), review, cycle.decision_outcome
            )
        persist_current_productive_sidestate_confirmation_cursor_v1(
            cycle.outgoing_cursor, store_root=lane_root, expected_prior_digest=predecessor
        )
        status = "BLOCKED"
        if cycle.replay_pass == "true":
            status = "ENTRY_DECIDED" if cycle.decision_outcome in ENTRY_OUTCOMES else "EVALUATED"
        return FirstEntryMarkCycleV2(mark_event, candle_open, cycle, status)
