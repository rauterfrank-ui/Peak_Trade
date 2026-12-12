"""Original N1 sizing and full net-order cost for Slot 1 offline accounting only."""

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
import json
from pathlib import Path

from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
    acquisition_age_seconds_v1,
)
from src.ops.governed_productive_monetary_normalization_v1.sizing_source_v1 import (
    build_sizing_monetary_source_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import canonical, digest
from src.ops.portfolio_capital_reservation_budget_v1.entry_execution_cost_v1 import (
    EntryExecutionCostObservationV1,
    assess_net_reversal_execution_cost_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import (
    ReservationSizingBindingV1,
    request_digest_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.fill_model_v1 import (
    build_simulated_fill_v1,
)


def _cost(plan, sizing, observation, *, cycle_id, evaluated_at):
    episode = plan.episode
    monetary = sizing.monetary_source
    applied = sizing.applied_input
    bound = json.loads(observation.bound_instrument_json)
    if (
        episode.lane_id != "LANE_1"
        or episode.account_scope.execution_environment != "INTERNAL_SIMULATED_EXECUTION"
        or bound["selection_id"] != plan.selection_id
        or bound["selection_integrity_digest"] != plan.selection_digest
        or bound["instrument_id"] != episode.instrument_id
        or bound["venue_native_id"] != episode.venue_native_id
        or monetary is None
        or monetary.decision_epoch != plan.decision_epoch
        or Decimal(monetary.native_reference_price) != plan.reference_mark
        or Decimal(monetary.native_protective_stop_price) != plan.protective_stop
        or applied.reference_price / plan.reference_mark != plan.quote_to_usdc
        or sizing.request_digest != request_digest_v1(applied)
    ):
        raise ValueError("OFFLINE_REVERSAL_SIZING_SCOPE_MISMATCH")
    sizing.validate_v1(
        amount=plan.target_notional_usdc, decision_id="l10-reversal:" + plan.scope_digest
    )
    # This offline transport retains canonical JSON bodies, including book depth.
    for source in json.loads(observation.sources_json).values():
        if digest(source["payload"]) != source["body_sha256"]:
            raise ValueError("OFFLINE_REVERSAL_SOURCE_DIGEST_MISMATCH")
    receipt = assess_net_reversal_execution_cost_v1(
        observation,
        current_contracts=plan.current_contracts,
        monetary_source=monetary,
        applied_input=applied,
        decision=sizing.decision,
        account_identity=episode.account_scope.account_identity,
        slot_id=episode.lane_id,
        cycle_id=cycle_id,
        evaluated_at_utc=evaluated_at,
    )
    if Decimal(receipt["signed_order_contracts"]) != plan.signed_order_contracts:
        raise ValueError("OFFLINE_REVERSAL_NET_DELTA_MISMATCH")
    return receipt


def bind_reversal_cost_v2(
    plan, *, bound, injected, applied, decision, normalization_digest, equity
):
    """Freeze the actual sizing inputs before the governed cycle hashes the plan."""
    observation = injected.opening_cost_observation
    if (
        type(observation) is not EntryExecutionCostObservationV1
        or observation.bound_instrument_json != canonical(bound.to_dict())
        or not injected.acquisition_cycle_id
    ):
        raise ValueError("OFFLINE_REVERSAL_BOUND_COST_REQUIRED")
    monetary = build_sizing_monetary_source_v1(
        decision_epoch=plan.decision_epoch,
        observed_at=injected.observed_at,
        fresh_pretrade_get_status=injected.fresh_pretrade_get_status,
        canonical_instrument_id=bound.instrument_id,
        account_equity_usdc=equity,
        native_reference_price=plan.reference_mark,
        native_protective_stop_price=plan.protective_stop,
        instruments_payload=injected.instruments_payload,
        venue_native_id=bound.venue_native_id,
        index_tickers_payload=injected.index_tickers_payload,
        conversion_pair_instruments_payload=injected.conversion_pair_instruments_payload,
        normalization_digest=normalization_digest,
    )
    sizing = ReservationSizingBindingV1(
        request_digest=request_digest_v1(applied),
        applied_input=applied,
        decision=decision,
        monetary_source=monetary,
    )
    receipt = _cost(
        plan,
        sizing,
        observation,
        cycle_id=injected.acquisition_cycle_id,
        evaluated_at=plan.decision_epoch,
    )
    evidence = dict(
        schema="offline_net_reversal.v2",
        sizing=sizing.to_dict_v1(),
        observation=observation.to_dict_v1(),
        receipt=receipt,
    )
    return replace(plan, financial_receipt_json=canonical(evidence))


def expected_reversal_fill_v2(plan, contract, event_time):
    """Rebuild the order cost at the fill clock, including on cold recovery."""
    if not plan.financial_receipt_json or event_time is None:
        raise ValueError("OFFLINE_REVERSAL_BOUND_COST_REQUIRED")
    evaluated_at = datetime.fromtimestamp(event_time, timezone.utc).isoformat()
    acquisition_age_seconds_v1(acquired_at_utc=plan.decision_epoch, now_utc=evaluated_at)
    proof = json.loads(plan.financial_receipt_json)
    if proof["schema"] != "offline_net_reversal.v2":
        raise ValueError("OFFLINE_REVERSAL_COST_SCHEMA_INVALID")
    sizing = ReservationSizingBindingV1.from_dict_v1(proof["sizing"])
    observation = EntryExecutionCostObservationV1.from_dict_v1(proof["observation"])
    receipt = _cost(
        plan,
        sizing,
        observation,
        cycle_id=observation.cycle_id,
        evaluated_at=evaluated_at,
    )
    order = receipt["order_cost"]
    instrument = sizing.applied_input.instrument
    if (
        receipt != proof["receipt"]
        or contract.symbol != order["native_id"]
        or contract.quote_currency != order["quote_currency"]
        or contract.contract_size != instrument.contract_multiplier
        or contract.tick_size != instrument.tick_size
        or abs(plan.signed_order_contracts) % instrument.lot_size != 0
    ):
        raise ValueError("OFFLINE_REVERSAL_COST_OR_CONTRACT_MISMATCH")
    price = Decimal(order["book_vwap"])
    delta = plan.signed_order_contracts
    sign = 1 if delta > 0 else -1
    fill = build_simulated_fill_v1(
        fill_id="direct-reversal:" + plan.digest_v1(),
        instrument_id=contract.symbol,
        side="BUY" if delta > 0 else "SELL",
        quantity=abs(delta),
        mark_price=plan.reference_mark,
        contract=contract,
        fee_rate_bps=Decimal(order["charged_rate"]) * 10000,
        slippage_bps=sign * (price / plan.reference_mark - 1) * 10000,
        event_time_unix=event_time,
    )
    # Never turn an unrepresentable depth average into a different executable price.
    if fill.fill_price != price or fill.fee != Decimal(order["fee_quote"]).quantize(
        Decimal("0.00000001"), rounding=ROUND_HALF_EVEN
    ):
        raise ValueError("OFFLINE_REVERSAL_UNREPRESENTABLE_PRICE_OR_FEE")
    return fill


def require_reversal_fill_v2(plan, contract, fill):
    if fill != expected_reversal_fill_v2(plan, contract, fill.event_time_unix):
        raise ValueError("OFFLINE_REVERSAL_FILL_COST_MISMATCH")


def bind_confirmed_reversal_v2(host, pairs, *, accounting=None, expected_plan=None):
    """Derive a successor from booked fills. Leave N1's pending switch and cursor intact."""
    from src.ops.exit_policy_producer_binding_v1.current_cursor_recovery_v1 import (
        require_current_cursor_continuity_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
        load_current_productive_sidestate_confirmation_cursor_v1,
    )
    from src.ops.exit_policy_producer_binding_v1.constants_v1 import (
        FROZEN_PROFIT_PROTECTION_DISTANCE,
    )
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
        _verify,
        create_position_episode_from_simulated_accounting_v1,
        recover_position_episode_from_simulated_accounting_v1,
    )
    from src.ops.offline_first_entry_budget_v2 import (
        OfflineFirstEntryBudgetHostV2,
        _require_checkpoint_v2,
        _successor_identity_v2,
    )
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        read_occupied_scope_mark_snapshot_v1,
    )
    from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
        layer_c_derived_exit_policy_adverse_config_digest_v1,
    )

    lane = "LANE_1"
    if (
        not isinstance(host, OfflineFirstEntryBudgetHostV2)
        or host.closed
        or host.owner is None
        or set(pairs) != {lane}
        or host.bindings != {lane: pairs[lane][1]}
    ):
        raise ValueError("OFFLINE_REVERSAL_ORIGINAL_HOST_REQUIRED")
    plan, restored, fills = host.owner.confirmed_reversal_v2()
    if accounting is not None:
        _require_checkpoint_v2(accounting, restored.to_durable_dict())
    identity = _successor_identity_v2(plan, fills[-1])
    cursor, bound = pairs[lane]
    scope = read_occupied_scope_mark_snapshot_v1(Path(cursor.lane_state_root))
    if (
        (expected_plan is not None and plan != expected_plan)
        or identity.lane_id != lane
        or identity.account_scope.account_identity != host.account
        or identity.account_scope.execution_environment != host.execution_environment
        or identity.instrument_id != bound.instrument_id
        or identity.venue_native_id != bound.venue_native_id
        or scope is None
        or scope["snapshot"]["regime"] != ("bull" if identity.position_side == "long" else "bear")
    ):
        raise ValueError("OFFLINE_REVERSAL_SUCCESSOR_SCOPE_MISMATCH")
    mark = scope["mark"]
    pending = (
        scope["digest"] == plan.scope_digest
        and mark["pending_reversal_episode_id"] == plan.episode.episode_id
    )
    if (
        mark["pending_close_episode_id"] is not None
        or not pending
        and (
            mark["position_episode_id"] != identity.episode_id
            or mark["pending_reversal_episode_id"] is not None
            or mark["event_unix"] < fills[-1].event_time_unix
        )
    ):
        raise ValueError("OFFLINE_REVERSAL_SUCCESSOR_SCOPE_MISMATCH")
    root = host.root / "offline_v2_episodes" / fills[-1].digest()
    archive = root / "accounting"
    state = root / "position"
    options = dict(
        identity=identity,
        state_root=state,
        repository_sha=host.repository_sha,
        writer_session_id=host.session_id,
        config_digest=layer_c_derived_exit_policy_adverse_config_digest_v1(
            profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
        ),
    )
    if not state.exists():
        if not pending:
            raise ValueError("OFFLINE_REVERSAL_SUCCESSOR_STATE_MISSING")
        create_position_episode_from_simulated_accounting_v1(
            **options, session=restored, fills=fills, source_archive_root=archive
        )
    payload, _ = _verify(identity=identity, session=restored, fills=fills)
    episode = recover_position_episode_from_simulated_accounting_v1(
        **options, source_path=archive / (canonical_digest_v1(payload) + ".json")
    )
    if pending != (episode.binding.current_cursor_publication is None):
        raise ValueError("OFFLINE_REVERSAL_SUCCESSOR_CURSOR_MISMATCH")
    if not pending:
        store = Path(cursor.lane_state_root)
        require_current_cursor_continuity_v1(
            episode=episode,
            incoming=load_current_productive_sidestate_confirmation_cursor_v1(store),
            store_root=store,
        )
    host.reversal_episode_v2 = episode
    return restored, episode


def _g17_receipt_v2(plan_digest, history, estimate):
    return {
        "plan_digest": plan_digest,
        "history_digest": history.history_digest,
        "instrument_id": history.canonical_instrument_id,
        "native_id": history.venue_instrument_id,
        "estimate": estimate.to_dict(),
    }


def _resume_g17_v2(root, plan_digest, producer, bound, candle):
    """Recompute a cold estimate in memory only for the exact sealed switch window."""
    from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
        CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
        TypedRuntimeProducerOutcomeV1,
    )

    history = producer.history
    records = history.trailing_window_records_v1()
    if (
        producer.output_port_v1().outcome
        not in {TypedRuntimeProducerOutcomeV1.DUPLICATE_NOOP, TypedRuntimeProducerOutcomeV1.WARMUP}
        or history.canonical_instrument_id != bound.instrument_id
        or history.venue_instrument_id != bound.venue_native_id
        or not records
        or records[-1].event_time.unix_seconds != candle
    ):
        raise ValueError("OFFLINE_REVERSAL_G17_WINDOW_MISMATCH")
    replay = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(
        venue=history.venue,
        canonical_instrument_id=history.canonical_instrument_id,
        venue_instrument_id=history.venue_instrument_id,
    )
    for record in records:
        replay.ingest_finalized_pt1m_mark_sample_v1(sample=record.market_sample_identity)
    estimate = replay.output_port_v1().estimate
    if estimate is None:
        raise ValueError("OFFLINE_REVERSAL_G17_ESTIMATE_MISSING")
    receipt = _g17_receipt_v2(plan_digest, history, estimate)
    key = digest(receipt)
    path = root / "offline_v2_g17" / (key + ".json")
    if not path.is_file() or json.loads(path.read_bytes()) != {
        "payload": receipt,
        "content_digest": key,
    }:
        raise ValueError("OFFLINE_REVERSAL_G17_WINDOW_MISMATCH")
    return replay


def run_occupied_mark_v2(host, pairs, *, accounting, **inputs):
    """Run one occupied N1 mark. Only a sealed simulated reversal can debit the slot."""
    from src.ops.current_mf_n5_full_autonomy_occupied_lane_governed_cycle_n1_consumer_join_v1.invoke_join_v1 import (
        invoke_occupied_lane_governed_cycle_n1_consumer_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_governed_cycle_orchestrator_v1 import (
        LEDGER_FILENAME,
    )
    from src.ops.offline_first_entry_budget_v2 import OfflineFirstEntryBudgetHostV2
    from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
        _retain_payload_v1,
    )
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        read_occupied_scope_mark_snapshot_v1,
    )

    lane = "LANE_1"
    if (
        not isinstance(host, OfflineFirstEntryBudgetHostV2)
        or host.closed
        or host.owner is None
        or set(pairs) != {lane}
        or host.bindings != {lane: pairs[lane][1]}
        or inputs["host_budget_recovery"].host is not host
        or inputs["position_episode_scope"].execution_environment != "INTERNAL_SIMULATED_EXECUTION"
        or inputs.get("authenticated_entry") is not None
    ):
        raise ValueError("OFFLINE_REVERSAL_ORIGINAL_HOST_REQUIRED")
    active = host.owner.reversal_lineage_v2(accounting)
    if active is not None:
        lineage, plan_digest = active
        if host.reversal_episode_v2 is None:
            bind_confirmed_reversal_v2(host, pairs, accounting=accounting)
        episode = host.reversal_episode_v2
        supplied = inputs.get("position_episode_bindings")
        if episode.identity != lineage[1] or (
            supplied is not None
            and (set(supplied) != {lane} or supplied[lane].identity not in lineage)
        ):
            raise ValueError("OFFLINE_REVERSAL_SUCCESSOR_MISMATCH")
        inputs["position_episode_bindings"] = {lane: episode}
        producer = inputs["g17_typed_vol_producers"][lane]
        if producer.output_port_v1().estimate is None and host.durable_mode == "recover":
            if set(inputs["g17_typed_vol_producers"]) != {lane}:
                raise ValueError("OFFLINE_REVERSAL_G17_WINDOW_MISMATCH")
            inputs["g17_typed_vol_producers"] = {
                lane: _resume_g17_v2(
                    host.root,
                    plan_digest,
                    producer,
                    pairs[lane][1],
                    inputs["last_finalized_event_ts_unix"],
                )
            }
    result = invoke_occupied_lane_governed_cycle_n1_consumer_v1(
        pairs, occupied_scope_mark_lane_id=lane, portfolio_budget_owner=host.owner, **inputs
    )[lane]
    governed = result.governed_cycle_result
    plan = governed.position_management_reversal
    if plan is None:
        return result, None
    ledger = json.loads((Path(result.evidence_root) / LEDGER_FILENAME).read_bytes())
    scope = read_occupied_scope_mark_snapshot_v1(Path(result.cursor_store_root))
    if (
        governed.first_genuine_blocker != "DIRECT_REVERSAL_EXECUTION_ADMISSION_REQUIRED"
        or governed.permit_created
        or governed.post_count != 0
        or governed.final_order_envelope is not None
        or governed.position_management_execution_handoff is not None
        or governed.master_v2_decision
        != ("reverse_long" if plan.target_contracts > 0 else "reverse_short")
        or ledger["reason_code"] != governed.first_genuine_blocker
        or ledger["terminal_class"] != "POSITION_MANAGEMENT_REVERSAL_ASSESSED"
        or ledger["native_id"] != plan.episode.venue_native_id
        or ledger["PERMIT_CREATED"] != "false"
        or ledger["POST_COUNT"] != "0"
        or ledger["decision_result"] != "POSITION_MANAGEMENT_REVERSAL_ASSESSED"
        or scope is None
        or scope["digest"] != plan.scope_digest
        or scope["mark"]["pending_reversal_episode_id"] != plan.episode.episode_id
        or scope["mark"]["event_unix"] != ledger["occupied_scope_mark_event_unix"]
        or json.loads(plan.financial_receipt_json)["observation"]["cycle_id"]
        != inputs["cycle_id_prefix"].strip() + ":" + lane
    ):
        raise ValueError("OFFLINE_REVERSAL_GOVERNED_SCOPE_MISMATCH")
    fill = expected_reversal_fill_v2(plan, accounting.contract, host.clock())
    producer = inputs["g17_typed_vol_producers"][lane]
    _retain_payload_v1(
        payload=_g17_receipt_v2(
            plan.digest_v1(), producer.history, producer.output_port_v1().estimate
        ),
        source_archive_root=host.root / "offline_v2_g17",
    )
    outcome = plan.apply_simulated_fill_v1(
        ledger=ledger, accounting=accounting, fill=fill, budget_owner=host.owner
    )
    row = host.owner.latest_simulated_direct_reversal_v1(
        lane, reservation_id=plan.old_reservation_id
    )
    if (
        row is None
        or row["plan_digest"] != plan.digest_v1()
        or row["fill_digest"] != fill.digest()
        or row["accounting_output_digest"] != outcome.accounting_output_digest
    ):
        raise ValueError("OFFLINE_REVERSAL_BOOKING_UNCONFIRMED")
    bind_confirmed_reversal_v2(host, pairs, accounting=accounting, expected_plan=plan)
    return result, row
