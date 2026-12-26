"""One-shot CURRENT_PRODUCTIVE Master-V2 cycle from observed venue inputs.

Reuses the canonical decision owner
``run_integrated_offline_trading_logic_replay_v1``. Does not fabricate
ENTER, direction, quantity, or CMC fields. Missing observed inputs deny.
Does not POST. Does not consume a permit. Does not apply simulated fills.
Requires the existing productive typed-volatility presence gate on the
already-bound G17/CMC value. Does not own HardeningSession, rewrite JOIN-1
or JOIN-2, or mutate bind-module owner locks.

RUNTIME_AUTHORIZATION_EFFECT=NONE
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
    CANDIDATE_REJECTED,
    candidate_market_context_rejection_codes_v1,
    invalid_candidate_cycle_input_codes_v1,
)
from src.ops.decision_config_ownership_and_consumer_closure_v1.canonical_values_v1 import (
    CANONICAL_CONFIRMATION_EPOCHS,
    CANONICAL_DECISION_CONFIG_DIGEST,
)
from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
    resolve_layer_c_event_distances_from_canonical_market_context_v1,
)
from src.ops.exit_policy_producer_binding_v1.host_binding_v1 import (
    HostExitPolicyBindingV1,
    evaluate_host_exit_policy_producers_v1,
)
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
    PositionEpisodeBindingV1,
    PositionEpisodeScopeV1,
)
from src.ops.hard_facts_system_closure_v1.durable_kill_switch_mv2_binding_v1 import (
    resolve_durable_kill_switch_for_mv2_host_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_typed_vol_cmc_bind_v1 import (
    CurrentProductiveG17CmcBindError,
    apply_current_productive_g17_typed_vol_cmc_bind_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_capture_to_offline_export_join_v1 import (
    ProductiveDdoCaptureToOfflineExportHandoffRequestV1,
    run_productive_ddo_capture_to_offline_export_handoff_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
    build_productive_ddo_capture_binding_v1,
    run_integrated_offline_replay_with_productive_ddo_capture_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    CURSOR_LINEAGE_ID,
    CurrentProductiveCursorError,
    CurrentProductiveSideStateConfirmationCursorV1,
    build_current_productive_sidestate_confirmation_cursor_v1,
    restore_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.stateful_confirmation_and_c1_productive_binding_v1.constants_v1 import (
    DEFAULT_VENUE,
)
from src.ops.stateful_confirmation_and_c1_productive_binding_v1.host_binding_v1 import (
    HostConfirmationBindingV1,
    commit_host_confirmation_after_replay_v1,
    ObservationCycleKindV1,
    ensure_host_confirmation_binding_v1,
    evaluate_host_observation_acceptance_v1,
)
from src.ops.stateful_confirmation_and_c1_productive_binding_v1.persistence_v1 import (
    ConfirmationPersistenceError,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_venue_plan_v1 import (
    CURRENT_MASTER_V2_RUNTIME_CYCLE_ABSENT,
)
from src.ops.feature_regime_pipeline_v1 import (
    FEATURE_WINDOW_MIN,
    compute_feature_regime_from_mid_prices_v1,
)
from src.ops.master_v2_replay_configuration_v1 import (
    _component_versions,
    _default_policies,
    _policy_versions,
    _strategy_registry,
)
from src.ops.sidestate_restore_v1 import (
    SideStateRestoreError,
    parse_persisted_side_state_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.market_state.elementary_direction_v1 import (
    ElementaryDirectionResultV1,
    evaluate_elementary_direction_from_observation_acceptance_v1,
)
from trading.master_v2.canonical_market_context_v1 import (
    BarFinalityStatus,
    CanonicalMarketContextBindingStateV1,
    CanonicalMarketContextV1,
    ClockTrustStatus,
    DataIntegrityStatus,
    FEATURE_CONTRACT_VERSION,
    WarmupStatus,
    with_computed_input_digest,
)
from trading.master_v2.canonical_volatility_binding_and_provenance_transport_v1 import (
    evaluate_typed_volatility_binding_eligibility_v1,
)
from src.governance.f1_m9_productive_apply_ledger_v1 import F1M9ProductiveApplyLedgerPathsV1
from src.governance.f1_m9_threshold_value_authorization_ledger_v1 import (
    F1M9ThresholdValueAuthorizationLedgerPathsV1,
)
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from trading.master_v2.canonical_scope_initialization_v1 import (
    ScopeInitializationPrerequisitesV1,
    ScopeReinitializationGuardV1,
)
from trading.master_v2.deterministic_scope_event_generator_v1 import (
    ScopeConfirmationStateV1,
    ScopeCooldownStateV1,
    SCOPE_EVENT_GENERATOR_POLICY_VERSION,
)
from trading.master_v2.directional_assessment_v1 import DirectionalConfirmationStateV1
from trading.master_v2.double_play_composition_matrix_v1 import (
    CompositionDirectionState,
    PositionManagementContext,
)
from trading.master_v2.double_play_entry_exit_policy_v0 import (
    EntryExitDirectionState,
    ExistingPositionSide,
    PolicySignalV0,
    TradingGate,
    PositionState,
    ReconciliationState,
)
from trading.master_v2.double_play_futures_input import FuturesMarketType
from trading.master_v2.double_play_state import SideState
from .current_productive_numeric_entry_admission_v1 import SLOT3_DEMO_FLAT_ENTRY_POLICY_VERSION
from trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
    IntegratedOfflineReplayInputV1,
    IntegratedOfflineReplayResultV1,
    _side_state_to_entry_exit_direction,
    build_integrated_offline_replay_input_v1,
    run_integrated_offline_trading_logic_replay_v1,
    scope_direction_from_side_state_v1,
)
from trading.master_v2.suitability_binding_v1 import SuitabilityRegimeStatus

from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    ProductiveCanonicalPriceProvenanceError,
    ProductiveCycleCanonicalPriceProvenanceV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    ProductiveMasterV2ReconciliationAdmissionError,
    ProductiveMasterV2ReconciliationAdmissionV1,
)
from src.ops.productive_reconciliation_runtime_binding_v1.master_v2_entry_reconciliation_contract_v1 import (
    MASTER_V2_RECHECK_REQUIRED,
    RECONCILIATION_AUTHORITY_TRANSFER,
)

assert MASTER_V2_RECHECK_REQUIRED is False
assert RECONCILIATION_AUTHORITY_TRANSFER is False
from src.ops.p5_10_productive_activation_and_binding_v1.productive_cycle_bind_seam_v1 import (
    finalize_productive_layered_core_replay_bind_v1,
    prepare_productive_layered_core_replay_bind_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.constants_v1 import (
    P5_AUTHORITY_CUTOVER_AUTHORIZED,
    PRODUCTIVE_DECISION_PATH_CUTOVER_ENABLED,
)

assert P5_AUTHORITY_CUTOVER_AUTHORIZED is False
assert PRODUCTIVE_DECISION_PATH_CUTOVER_ENABLED is False

CYCLE_OWNER = (
    "trading.master_v2.integrated_offline_trading_logic_replay_v1."
    "run_integrated_offline_trading_logic_replay_v1"
)
IMPL_DIGEST = hashlib.sha256(b"full-core-current-productive-master-v2-runtime-cycle-v1").hexdigest()
ENDPOINT_MARKET_TICKER = "/api/v5/market/ticker"
ENDPOINT_MARKET_CANDLES = "/api/v5/market/candles"
ENDPOINT_MARKET_INDEX_TICKERS = "/api/v5/market/index-tickers"
ENDPOINT_PUBLIC_OPEN_INTEREST = "/api/v5/public/open-interest"
ENDPOINT_PUBLIC_FUNDING_RATE = "/api/v5/public/funding-rate"

_REPO_ROOT = Path(__file__).resolve().parents[3]

SIMULATED_ECONOMICS_CRS_BOUNDARY_WIRING_OWNER = (
    "src.ops.full_core_live_path_composition_root_v1."
    "current_productive_master_v2_runtime_cycle_v1."
    "_wire_simulated_economics_crs_boundary_onto_replay_input_v1"
)


def _wire_simulated_economics_crs_boundary_onto_replay_input_v1(
    replay_input: IntegratedOfflineReplayInputV1,
    *,
    instrument_id: str,
) -> IntegratedOfflineReplayInputV1:
    """Attach canonical simulated-economics CRS boundary (propagation-only).

    Does not fabricate CRS when the producer rejects inputs; leaves replay input
    unchanged so integrated replay retains fail-closed unresolved semantics.
    """
    canonical_instrument_id = str(instrument_id or "").strip()
    if not canonical_instrument_id:
        return replay_input
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_v1.simulated_economics_crs_boundary_binding_v1 import (
        build_simulated_economics_crs_boundary_state_file_v1,
    )

    try:
        boundary = build_simulated_economics_crs_boundary_state_file_v1(
            instrument_id=canonical_instrument_id,
        )
    except ValueError:
        return replay_input
    if str(boundary.instrument_id or "").strip() != canonical_instrument_id:
        return replay_input
    return replace(
        replay_input,
        current_instrument_capital_risk_sizing_boundary_state_file=boundary,
    )


def _resolve_f1_m9_governed_seam_for_integrated_offline_replay_v1(
    *,
    repo_root: Path,
    apply_ledger_paths: F1M9ProductiveApplyLedgerPathsV1 | None,
    threshold_ledger_paths: F1M9ThresholdValueAuthorizationLedgerPathsV1 | None,
) -> tuple[Mapping[str, Any] | None, str]:
    from src.governance.current_productive_activation_policy_v1 import (
        RUNTIME_SURFACE_F1_M9_INTEGRATED_OFFLINE_REPLAY,
    )
    from src.governance.f1_m9_productive_apply_durable_ledger_paths_v1 import (
        F1M9DurableLedgerPathsError,
        resolve_canonical_f1_m9_productive_apply_ledger_paths_v1,
        resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1,
    )
    from src.governance.f1_m9_productive_runtime_threshold_consumer_wiring_v1 import (
        consumer_wiring_authorized_v1,
    )
    from src.governance.governed_f1_m9_productive_runtime_threshold_consumer_wiring_real_mechanical_continuation_v1 import (
        GovernedF1M9ThresholdConsumerWiringRequestV1,
        resolve_runtime_applied_seam_for_consumer_wiring_v1,
    )

    if not consumer_wiring_authorized_v1(repo_root=repo_root):
        return None, ""
    _ = RUNTIME_SURFACE_F1_M9_INTEGRATED_OFFLINE_REPLAY
    try:
        apply_paths = (
            apply_ledger_paths
            or resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(repo_root=repo_root)
        )
        threshold_paths = (
            threshold_ledger_paths
            or resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1(
                repo_root=repo_root
            )
        )
    except F1M9DurableLedgerPathsError:
        return None, "F1_M9_CANONICAL_DURABLE_LEDGER_PATHS_UNAVAILABLE"
    wiring_request = GovernedF1M9ThresholdConsumerWiringRequestV1(
        apply_ledger_paths=apply_paths,
        threshold_ledger_paths=threshold_paths,
        repo_root=repo_root,
    )
    seam = resolve_runtime_applied_seam_for_consumer_wiring_v1(wiring_request)
    if seam is None:
        from src.ops.full_core_live_path_composition_root_v1.current_productive_f1_m9_canonical_durable_bootstrap_v1 import (
            ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1,
        )

        bootstrap = ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1(
            repo_root=repo_root,
            apply_ledger_paths=apply_paths,
            threshold_ledger_paths=threshold_paths,
        )
        if bootstrap.status == "REJECTED":
            reason = (
                bootstrap.blocking_reasons[0]
                if bootstrap.blocking_reasons
                else ("F1_M9_DURABLE_BOOTSTRAP_REJECTED")
            )
            return None, str(reason)
        seam = resolve_runtime_applied_seam_for_consumer_wiring_v1(wiring_request)
    if seam is None:
        return None, "RUNTIME_APPLIED_SEAM_UNAVAILABLE"
    return seam, ""


class CurrentProductiveMasterV2RuntimeCycleError(ValueError):
    """Fail-closed current Master-V2 cycle input violation."""


@dataclass(frozen=True)
class CurrentProductiveMasterV2CycleResultV1:
    replay: Optional[IntegratedOfflineReplayResultV1]
    cycle_id: str
    replay_id: str
    decision_outcome: str
    replay_pass: str
    fail_reasons: tuple[str, ...]
    provenance: str
    input_digest: str
    input_blocker: str
    cursor_restore_status: str = "missing"
    outgoing_cursor: Optional[CurrentProductiveSideStateConfirmationCursorV1] = None
    elementary_direction: Optional[ElementaryDirectionResultV1] = None
    ddo_capture_summary: Optional[dict[str, Any]] = None
    ddo_offline_export_handoff: Optional[dict[str, Any]] = None


def _finite_positive(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")) or number <= 0:
        return None
    return number


def _finite_number(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _iso_utc(ts_unix: float) -> str:
    return datetime.fromtimestamp(float(ts_unix), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _okx_data_rows(payload: Any) -> list[Mapping[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, Mapping)]


def extract_mark_and_index_from_payload_v1(
    payload: Mapping[str, Any] | None, *, native_id: str
) -> tuple[float | None, float | None]:
    if payload is None:
        return None, None
    wanted = str(native_id or "").strip()
    mark = None
    index = None
    for row in _okx_data_rows(payload):
        if str(row.get("instId") or "").strip() != wanted:
            continue
        mark = _finite_positive(row.get("markPx"))
        index = _finite_positive(row.get("idxPx"))
        break
    return mark, index


def extract_ticker_fields_v1(
    payload: Any, *, native_id: str
) -> tuple[float | None, float | None, float | None, float | None]:
    wanted = str(native_id or "").strip()
    for row in _okx_data_rows(payload):
        if str(row.get("instId") or "").strip() != wanted:
            continue
        bid = _finite_positive(row.get("bidPx"))
        ask = _finite_positive(row.get("askPx"))
        volume = _finite_positive(row.get("vol24h"))
        index = _finite_positive(row.get("idxPx"))
        return bid, ask, volume, index
    return None, None, None, None


def resolve_index_ticker_inst_id_v1(native_id: str) -> str:
    """Map SWAP venue-native id to index-tickers instId.

    Reuses the identical CURRENT sibling-orchestrator rule
    (``native_id`` ending in ``-SWAP`` → strip suffix). Proven equivalent
    across six CURRENT productive runtime modules; matches OKX ``uly`` /
    ``instFamily`` for linear USDT perps (e.g. ``0G-USDT-SWAP`` → ``0G-USDT``).
    """

    text = str(native_id or "").strip()
    if text.endswith("-SWAP"):
        return text[: -len("-SWAP")]
    return text


def extract_index_px_from_index_tickers_payload_v1(payload: Any, *, wanted: str) -> float | None:
    """Extract finite-positive ``idxPx`` from ``/api/v5/market/index-tickers``.

    Sibling-equivalent fail-closed extract: row ``instId`` must be empty or
    equal ``wanted``; nonfinite / nonpositive values are rejected. Does not
    read ``markPx`` or synthesize an index from other fields.
    """

    target = str(wanted or "").strip()
    for row in _okx_data_rows(payload):
        inst = str(row.get("instId") or "").strip()
        if inst not in {"", target}:
            continue
        return _finite_positive(row.get("idxPx"))
    return None


def resolve_index_px_primary_secondary_tertiary_v1(
    *,
    index_from_mark: float | None,
    index_from_ticker: float | None,
    index_from_index_tickers: float | None,
) -> float | None:
    """Precedence: mark.idxPx → ticker.idxPx → index-tickers.idxPx."""

    if index_from_mark is not None:
        return index_from_mark
    if index_from_ticker is not None:
        return index_from_ticker
    return index_from_index_tickers


def extract_open_interest_v1(payload: Any, *, native_id: str) -> float | None:
    wanted = str(native_id or "").strip()
    for row in _okx_data_rows(payload):
        if str(row.get("instId") or "").strip() not in {"", wanted}:
            continue
        return _finite_positive(row.get("oi"))
    return None


def extract_funding_rate_v1(payload: Any, *, native_id: str) -> float | None:
    wanted = str(native_id or "").strip()
    for row in _okx_data_rows(payload):
        if str(row.get("instId") or "").strip() not in {"", wanted}:
            continue
        return _finite_number(row.get("fundingRate"))
    return None


def extract_finalized_candle_closes_v1(
    payload: Any,
) -> tuple[tuple[float, ...], float | None]:
    if not isinstance(payload, Mapping):
        return (), None
    data = payload.get("data")
    if not isinstance(data, list):
        return (), None
    finalized: list[tuple[float, float]] = []
    for row in data:
        if not isinstance(row, Sequence) or len(row) < 9:
            continue
        confirm = str(row[8] or "").strip()
        if confirm != "1":
            continue
        ts_ms = _finite_positive(row[0])
        close = _finite_positive(row[4])
        if ts_ms is None or close is None:
            continue
        finalized.append((ts_ms / 1000.0, close))
    if not finalized:
        return (), None
    finalized.sort(key=lambda item: item[0])
    closes = tuple(item[1] for item in finalized)
    return closes, float(finalized[-1][0])


def extract_position_truth_v1(
    payload: Any, *, native_id: str
) -> tuple[str, bool, ExistingPositionSide]:
    wanted = str(native_id or "").strip()
    rows = _okx_data_rows(payload)
    other_open = False
    matched_side = ExistingPositionSide.NONE
    matched_open = False
    for row in rows:
        inst = str(row.get("instId") or "").strip()
        pos = _finite_number(row.get("pos"))
        if pos is None or pos == 0.0:
            continue
        if inst != wanted:
            other_open = True
            continue
        matched_open = True
        pos_side = str(row.get("posSide") or "").strip().lower()
        if pos > 0:
            matched_side = ExistingPositionSide.LONG
        elif pos < 0:
            matched_side = ExistingPositionSide.SHORT
        if pos_side == "short":
            matched_side = ExistingPositionSide.SHORT
        elif pos_side == "long":
            matched_side = ExistingPositionSide.LONG
    if other_open:
        return "FOREIGN_OPEN_POSITION_MAX_POSITIONS_1", False, ExistingPositionSide.NONE
    if matched_open:
        return "BOUND_INSTRUMENT_OPEN", False, matched_side
    return "FLAT", True, ExistingPositionSide.NONE


def resolve_host_market_sample_venue_event_time_unix_v1(
    *,
    last_finalized_event_ts_unix: float,
    accepted_c1_venue_event_time_unix: float | None = None,
) -> float:
    """Canonical accepted C1 venue_event_time for host C1 evaluation when present."""
    if accepted_c1_venue_event_time_unix is not None:
        return float(accepted_c1_venue_event_time_unix)
    return float(last_finalized_event_ts_unix)


def _blocked_cycle_result(
    *,
    cycle_id: str,
    fail_reason: str,
    provenance: str,
    cursor_restore_status: str = "missing",
) -> CurrentProductiveMasterV2CycleResultV1:
    return CurrentProductiveMasterV2CycleResultV1(
        replay=None,
        cycle_id=cycle_id,
        replay_id="",
        decision_outcome="",
        replay_pass="false",
        fail_reasons=(fail_reason,),
        provenance=provenance,
        input_digest="",
        input_blocker=fail_reason,
        cursor_restore_status=cursor_restore_status,
        outgoing_cursor=None,
    )


def _bind_cap61_confirmation_v1(
    *,
    instrument_id: str,
    restored: CurrentProductiveSideStateConfirmationCursorV1 | None,
) -> HostConfirmationBindingV1:
    binding = HostConfirmationBindingV1()
    if restored is not None and restored.cap61_confirmation_state is not None:
        state = restored.cap61_confirmation_state
        binding.confirmation_session_id = state.confirmation_session_id
        binding.observation_acceptance_state = state.observation_acceptance_state
        binding.confirmation_side_carrier = state.confirmation_side_carrier
        binding.commit_sequence = int(state.commit_sequence)
        binding.prior_commit_seen = True
        binding.enabled = True
        binding.venue = state.venue
        binding.instrument_id = state.instrument_id
        binding.venue_instrument_id = instrument_id
        binding.repository_sha = state.repository_sha
        binding.config_digest = state.config_digest
        binding.initialized = True
        return binding
    return ensure_host_confirmation_binding_v1(
        binding,
        instrument_id=instrument_id,
        venue=DEFAULT_VENUE,
        venue_instrument_id=instrument_id,
        repository_sha=CURSOR_LINEAGE_ID,
        state_root=None,
        require_load_if_prior_commit=False,
    )


def _outgoing_cursor_from_replay_v1(
    *,
    bound_instrument: BoundInstrumentV1,
    trading_epoch: int,
    now_tick: int,
    replay: IntegratedOfflineReplayResultV1,
    cap61_binding: HostConfirmationBindingV1 | None,
    price_provenance: ProductiveCycleCanonicalPriceProvenanceV1 | None = None,
) -> Optional[CurrentProductiveSideStateConfirmationCursorV1]:
    if replay.intermediate is None:
        return None
    try:
        next_side = parse_persisted_side_state_v1(replay.intermediate.state_switch.next_side_state)
    except SideStateRestoreError:
        return None
    confirmation = replay.intermediate.scope_event.next_confirmation_state
    cap61_state = None
    if cap61_binding is not None and cap61_binding.initialized:
        try:
            cap61_state = cap61_binding.to_canonical_state()
        except RuntimeError:
            cap61_state = None
    try:
        from .current_core_entry_assessment_frame_v1 import (
            build_current_core_entry_assessment_frame_v1,
        )

        return build_current_productive_sidestate_confirmation_cursor_v1(
            instrument_id=str(bound_instrument.instrument_id or "").strip(),
            venue_native_id=str(bound_instrument.venue_native_id or "").strip(),
            trading_epoch=int(trading_epoch) + 1,
            last_evaluated_trading_epoch=int(trading_epoch),
            now_tick=int(now_tick),
            side_state=next_side,
            scope_confirmation=confirmation,
            existing_scope=replay.intermediate.current_scope,
            runtime_scope_state=replay.intermediate.runtime_scope_state_after,
            confirmation_epochs=int(CANONICAL_CONFIRMATION_EPOCHS),
            cap61_confirmation_state=cap61_state,
            entry_assessment_frame=build_current_core_entry_assessment_frame_v1(
                replay=replay, confirmation_state=cap61_state, price_provenance=price_provenance
            ),
        )
    except CurrentProductiveCursorError:
        return None


def run_current_productive_master_v2_runtime_cycle_v1(
    *,
    bound_instrument: BoundInstrumentV1,
    cycle_id: str,
    observed_unix: float,
    mark_px: float,
    index_px: float,
    bid_px: float,
    ask_px: float,
    volume: float,
    open_interest: float,
    funding_rate: float,
    finalized_closes: Sequence[float],
    last_finalized_event_ts_unix: float,
    venue_flat: bool,
    existing_position_side: ExistingPositionSide,
    accepted_c1_venue_event_time_unix: float | None = None,
    incoming_cursor: object | None = None,
    g17_typed_vol_producer: CanonicalVolatilityTypedRuntimeProducerScaffoldV1 | None = None,
    productive_layered_core_bind_requested: bool = False,
    layered_core_store_root: Path | None = None,
    f1_m9_productive_apply_ledger_paths: F1M9ProductiveApplyLedgerPathsV1 | None = None,
    f1_m9_threshold_ledger_paths: F1M9ThresholdValueAuthorizationLedgerPathsV1 | None = None,
    repo_root: Path | None = None,
    ddo_durable_evidence_ledger_path: Path | None = None,
    canonical_price_provenance: ProductiveCycleCanonicalPriceProvenanceV1,
    master_v2_reconciliation_admission: ProductiveMasterV2ReconciliationAdmissionV1,
    kill_switch_state_path: str | None = None,
    explicit_killstate_active: bool = False,
    position_episode_binding: PositionEpisodeBindingV1 | None = None,
    position_episode_scope: PositionEpisodeScopeV1 | None = None,
    rotation_exit_request: object | None = None,
    rotation_time_exit_only: bool = False,
    occupied_scope_mark: bool = False,
    simulated_entry_sizing: bool = False,
    slot3_demo_card_entry: bool = False,
    slot3_probe_context: tuple | None = None,
    paper_card_entry: bool = False,
) -> CurrentProductiveMasterV2CycleResultV1:
    # Candidate admission only. Never turn an occupied-position cycle into a
    # discarded candidate or bypass its existing risk/exit/reconciliation path.
    checking_new_candidate = (
        venue_flat is True and existing_position_side is ExistingPositionSide.NONE
    )
    if occupied_scope_mark and (
        venue_flat or position_episode_binding is None or not productive_layered_core_bind_requested
    ):
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="OCCUPIED_SCOPE_MARK_REQUIRES_BOUND_POSITION",
            provenance=CYCLE_OWNER,
        )
    if checking_new_candidate:
        input_codes = invalid_candidate_cycle_input_codes_v1(
            values={
                "observed_unix": observed_unix,
                "mark_px": mark_px,
                "index_px": index_px,
                "bid_px": bid_px,
                "ask_px": ask_px,
                "volume": volume,
                "open_interest": open_interest,
                "funding_rate": funding_rate,
                "last_finalized_event_ts_unix": last_finalized_event_ts_unix,
            },
            finalized_closes=finalized_closes,
        )
        for name, value, expected_type in (
            ("bound_instrument", bound_instrument, BoundInstrumentV1),
            (
                "canonical_price_provenance",
                canonical_price_provenance,
                ProductiveCycleCanonicalPriceProvenanceV1,
            ),
            (
                "master_v2_reconciliation_admission",
                master_v2_reconciliation_admission,
                ProductiveMasterV2ReconciliationAdmissionV1,
            ),
        ):
            if not isinstance(value, expected_type):
                input_codes += (f"{name}_missing_or_invalid",)
        if g17_typed_vol_producer is not None and not isinstance(
            g17_typed_vol_producer, CanonicalVolatilityTypedRuntimeProducerScaffoldV1
        ):
            input_codes += ("g17_typed_vol_producer_invalid",)
        if input_codes:
            return _blocked_cycle_result(
                cycle_id=cycle_id,
                fail_reason=f"{CANDIDATE_REJECTED}:{','.join(input_codes)}",
                provenance=CANDIDATE_REJECTED,
            )
    instrument_id = str(bound_instrument.instrument_id or "").strip()
    venue_native_id = str(bound_instrument.venue_native_id or "").strip()
    if not instrument_id:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="BINDING_MISSING",
            provenance=CURRENT_MASTER_V2_RUNTIME_CYCLE_ABSENT,
        )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_future_identity_semantics_v1 import (
        resolve_selected_future_market_type_v1,
    )

    try:
        from src.ops.slot3_demo_dated_future_v1 import ranked_delivery_v1

        demo_occupied = (
            occupied_scope_mark
            and position_episode_binding.identity.lane_id == "LANE_3"
            and position_episode_binding.identity.account_scope.execution_environment == "TESTNET"
            and position_episode_binding.identity.instrument_id == instrument_id
            and position_episode_binding.identity.venue_native_id == venue_native_id
        )
        if (simulated_entry_sizing or demo_occupied) and ranked_delivery_v1(bound_instrument):
            from trading.master_v2.double_play_futures_input import FuturesMarketType

            future_market_type = FuturesMarketType.FUTURES
        else:
            future_market_type = resolve_selected_future_market_type_v1(
                instrument_id=instrument_id,
                venue_native_id=venue_native_id,
            )
    except ValueError as exc:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=str(exc),
            provenance="FUTURE_IDENTITY_FAIL_CLOSED",
        )
    try:
        canonical_price_provenance.validate_against_cycle_inputs_v1(
            mark_px=float(mark_px),
            index_px=float(index_px),
            venue_native_id=venue_native_id or instrument_id,
            observed_unix=observed_unix,
        )
    except ProductiveCanonicalPriceProvenanceError as exc:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=f"CANONICAL_PRICE_PROVENANCE_FAIL_CLOSED:{exc}",
            provenance="CANONICAL_PRICE_PROVENANCE_FAIL_CLOSED",
        )
    try:
        replay_reconciliation_state = (
            master_v2_reconciliation_admission.integrated_replay_reconciliation_state_v1()
        )
    except ProductiveMasterV2ReconciliationAdmissionError as exc:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=f"MASTER_V2_RECONCILIATION_ADMISSION_FAIL_CLOSED:{exc}",
            provenance="MASTER_V2_RECONCILIATION_ADMISSION_FAIL_CLOSED",
        )
    restore = restore_current_productive_sidestate_confirmation_cursor_v1(
        incoming_cursor,
        expected_instrument_id=instrument_id,
        expected_venue_native_id=venue_native_id or instrument_id,
        venue_flat=bool(venue_flat),
    )
    # An occupied position must continue its own scope, never bootstrap a fresh
    # entry context after a missing, foreign, stale, or incomplete cursor.
    occupied_scope_missing = venue_flat is not True and (
        restore.cursor is None or restore.cursor.existing_scope is None
    )
    if restore.fail_closed is True or occupied_scope_missing:
        restore_blocker = (
            "CURSOR_SCOPE_MISSING_FOR_OCCUPIED_POSITION"
            if restore.cursor is not None and occupied_scope_missing
            else restore.reason_code
        )
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=restore_blocker,
            provenance=restore_blocker,
            cursor_restore_status=restore.disposition.value,
        )
    if position_episode_binding is not None:
        from src.ops.exit_policy_producer_binding_v1.current_cursor_recovery_v1 import (
            require_current_cursor_continuity_v1,
        )

        try:
            if not isinstance(position_episode_binding, PositionEpisodeBindingV1):
                raise ValueError("POSITION_EPISODE_BINDING_INVALID")
            require_current_cursor_continuity_v1(
                episode=position_episode_binding,
                incoming=restore.cursor,
                store_root=layered_core_store_root,
            )
        except ValueError as exc:
            return _blocked_cycle_result(
                cycle_id=cycle_id,
                fail_reason=str(exc),
                provenance="POSITION_EPISODE_CURSOR_FAIL_CLOSED",
                cursor_restore_status=restore.disposition.value,
            )
    closes = tuple(float(x) for x in finalized_closes)
    if canonical_price_provenance.mark_source == "ORDINARY_MARKET_CANDLE_CLOSE":
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="CMC_MARK_CANDLE_CLOSE_RELABEL_FORBIDDEN",
            provenance="CMC_MARK_CANDLE_CLOSE_RELABEL_FORBIDDEN",
            cursor_restore_status=restore.disposition.value,
        )
    if len(closes) < FEATURE_WINDOW_MIN:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="MASTER_V2_PRICE_PATH_INSUFFICIENT",
            provenance="MASTER_V2_PRICE_PATH_INSUFFICIENT",
            cursor_restore_status=restore.disposition.value,
        )
    from src.ops import slot3_btc_trial_v1 as trial

    trial_session = trial.trial_bound(bound_instrument)
    trial_entry = trial_session and checking_new_candidate
    if trial_entry:
        if not (
            slot3_demo_card_entry
            and simulated_entry_sizing
            and not paper_card_entry
            and not occupied_scope_mark
        ):
            raise ValueError("SLOT3_BTC_TRIAL_FLAT_DEMO_ONLY")
        features = compute_feature_regime_from_mid_prices_v1(
            closes,
            _btc_trial=(
                bound_instrument,
                cycle_id,
                ddo_durable_evidence_ledger_path,
                slot3_probe_context,
            ),
        )
    else:
        features = compute_feature_regime_from_mid_prices_v1(closes)
    warmup_status = (
        WarmupStatus.WARMUP_COMPLETE if features.warmup_complete else WarmupStatus.WARMUP_REQUIRED
    )
    spread = float(ask_px) - float(bid_px)
    if spread <= 0:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="SPREAD_INVALID",
            provenance="MASTER_V2_TICKER_SPREAD_INVALID",
            cursor_restore_status=restore.disposition.value,
        )
    market_event_time = _iso_utc(last_finalized_event_ts_unix)
    decision_time = _iso_utc(max(float(observed_unix), last_finalized_event_ts_unix + 0.001))
    mark_event_unix = None
    if canonical_price_provenance.mark_clock_json != "null":
        mark_event_unix = canonical_price_provenance.require_current_mark_clock_v1(
            observed_unix=observed_unix
        )
        market_event_time = _iso_utc(mark_event_unix)
        decision_time = _iso_utc(observed_unix)
    if occupied_scope_mark and mark_event_unix is None:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason="OCCUPIED_SCOPE_MARK_CLOCK_REQUIRED",
            provenance=CYCLE_OWNER,
        )
    position_event_unix = (
        mark_event_unix if occupied_scope_mark else float(last_finalized_event_ts_unix)
    )
    restored = restore.cursor if restore.disposition.value == "restored" else None
    trading_epoch = 1 if restored is None else int(restored.trading_epoch)
    last_evaluated = 0 if restored is None else int(restored.last_evaluated_trading_epoch)
    now_tick = 1 if restored is None else int(restored.now_tick) + 1
    existing_scope = None if restored is None else restored.existing_scope
    runtime_scope_state = None if restored is None else restored.runtime_scope_state
    host_market_sample_venue_event_time_unix = resolve_host_market_sample_venue_event_time_unix_v1(
        last_finalized_event_ts_unix=float(last_finalized_event_ts_unix),
        accepted_c1_venue_event_time_unix=accepted_c1_venue_event_time_unix,
    )
    try:
        cap61_binding = _bind_cap61_confirmation_v1(instrument_id=instrument_id, restored=restored)
        observation_acceptance_result = evaluate_host_observation_acceptance_v1(
            cap61_binding,
            mid_price=float(mark_px),
            event_ts_unix=float(host_market_sample_venue_event_time_unix),
            cycle_index=int(now_tick),
            kind=(
                ObservationCycleKindV1.DECISION_CYCLE_ONLY
                if occupied_scope_mark
                else ObservationCycleKindV1.MARKET_SAMPLE
            ),
        )
        elementary_direction = evaluate_elementary_direction_from_observation_acceptance_v1(
            observation_acceptance_result,
            bound_instrument_key=cap61_binding.instrument_key(),
            current_mark=float(mark_px),
        )
    except (ConfirmationPersistenceError, RuntimeError, ValueError) as exc:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=f"CURSOR_CAP61_RESTORE_FAIL_CLOSED:{type(exc).__name__}",
            provenance="CURSOR_CAP61_RESTORE_FAIL_CLOSED",
            cursor_restore_status=restore.disposition.value,
        )
    market_context = with_computed_input_digest(
        CanonicalMarketContextV1(
            context_id=(
                f"ctx-{instrument_id}-epoch{trading_epoch}-full-core-current-v1"
                + (
                    "-mark-"
                    + hashlib.sha256(
                        canonical_price_provenance.mark_clock_json.encode()
                    ).hexdigest()
                    if canonical_price_provenance.mark_clock_json != "null"
                    else ""
                )
            ),
            instrument_id=instrument_id,
            market_type=future_market_type,
            trading_epoch=trading_epoch,
            market_event_time=market_event_time,
            decision_time=decision_time,
            bar_interval="1m",
            bar_finality_status=BarFinalityStatus.FINALIZED,
            mark_price=float(mark_px),
            index_price=float(index_px),
            best_bid=float(bid_px),
            best_ask=float(ask_px),
            spread=spread,
            volume=float(volume),
            open_interest=float(open_interest),
            funding_rate=float(funding_rate),
            volatility_estimate=float(features.volatility_estimate),
            trend_feature_set=dict(features.trend_features),
            momentum_feature_set=dict(features.momentum_features),
            liquidity_feature_set=dict(features.liquidity_features),
            market_structure_feature_set=dict(features.market_structure_features),
            data_integrity_status=DataIntegrityStatus.TRUSTED,
            clock_trust_status=ClockTrustStatus.TRUSTED,
            warmup_status=warmup_status,
            feature_contract_version=FEATURE_CONTRACT_VERSION,
            input_digest="",
        )
    )
    cmc_pre_bind_volatility = float(market_context.volatility_estimate)
    try:
        g17_cmc_bind = apply_current_productive_g17_typed_vol_cmc_bind_v1(
            market_context,
            producer=g17_typed_vol_producer,
            expected_venue_native_id=venue_native_id,
            expected_venue=DEFAULT_VENUE,
        )
    except CurrentProductiveG17CmcBindError as exc:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=exc.reason_code,
            provenance="G17_INSTRUMENT_BINDING_FAIL_CLOSED",
        )
    market_context = g17_cmc_bind.context
    typed_volatility_eligibility = evaluate_typed_volatility_binding_eligibility_v1(market_context)
    if checking_new_candidate:
        rejection_codes = candidate_market_context_rejection_codes_v1(typed_volatility_eligibility)
        if rejection_codes:
            return replace(
                _blocked_cycle_result(
                    cycle_id=cycle_id,
                    fail_reason=f"{CANDIDATE_REJECTED}:{','.join(rejection_codes)}",
                    provenance=CANDIDATE_REJECTED,
                    cursor_restore_status=restore.disposition.value,
                ),
                fail_reasons=rejection_codes,
            )
    scope_resolved_volatility: float | None = None
    try:
        from trading.master_v2.canonical_volatility_binding_and_provenance_transport_v1 import (
            resolve_legacy_volatility_float_for_consumer_v1,
        )

        scope_resolved_volatility = float(
            resolve_legacy_volatility_float_for_consumer_v1(market_context)
        )
    except (ValueError, TypeError):
        scope_resolved_volatility = None
    layer_c_event_distances = resolve_layer_c_event_distances_from_canonical_market_context_v1(
        market_context
    )
    if not layer_c_event_distances.ok:
        codes = ",".join(layer_c_event_distances.failure_codes or ("layer_c_binding_failed",))
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=f"layer_c_event_distance_binding_failed:{codes}",
            provenance="layer_c_event_distance_binding_v1",
            cursor_restore_status=restore.disposition.value,
        )
    side_state = SideState.NEUTRAL_OBSERVE
    direction_state = EntryExitDirectionState.NEUTRAL
    position_mgmt = PositionManagementContext.FLAT
    side_state_from_transition_carryforward = False
    side_state_from_cursor_restore = False
    side_state_from_venue_position = False
    if restored is not None:
        side_state = restored.side_state
        direction_state = _side_state_to_entry_exit_direction(side_state)
        side_state_from_transition_carryforward = True
    if existing_position_side is ExistingPositionSide.LONG:
        position_mgmt = PositionManagementContext.LONG_POSITION
    elif existing_position_side is ExistingPositionSide.SHORT:
        position_mgmt = PositionManagementContext.SHORT_POSITION
    if restored is None:
        confirmation_state = ScopeConfirmationStateV1(
            candidate_kind=None,
            candidate_count=1 if features.warmup_complete else 0,
            last_evaluated_trading_epoch=last_evaluated,
        )
        directional_last_evaluated = last_evaluated
        directional_count = 1 if features.warmup_complete else 0
    else:
        confirmation_state = restored.scope_confirmation
        directional_last_evaluated = int(confirmation_state.last_evaluated_trading_epoch)
        directional_count = int(confirmation_state.candidate_count)
    position_state = (
        PositionState.FLAT_RECONCILED if venue_flat is True else PositionState.OPEN_FULL
    )
    durable_kill = resolve_durable_kill_switch_for_mv2_host_v1(
        kill_switch_state_path=kill_switch_state_path,
        explicit_active=bool(explicit_killstate_active),
    )
    if position_episode_binding is not None:
        try:
            if not isinstance(position_episode_binding, PositionEpisodeBindingV1):
                raise ValueError("POSITION_EPISODE_BINDING_INVALID")
            from src.ops.exit_policy_producer_binding_v1.constants_v1 import (
                FROZEN_PROFIT_PROTECTION_DISTANCE,
            )
            from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
                layer_c_derived_exit_policy_adverse_config_digest_v1,
            )

            if (
                position_episode_binding.binding.config_digest
                != layer_c_derived_exit_policy_adverse_config_digest_v1(
                    profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
                )
            ):
                raise ValueError("POSITION_EPISODE_EXIT_POLICY_CONFIG_MISMATCH")
            exit_binding = position_episode_binding.prepare_for_cycle_v1(
                instrument_id=instrument_id,
                venue_native_id=venue_native_id,
                position_side=str(existing_position_side.value),
                venue_flat=venue_flat,
                event_time=position_event_unix,
                expected_scope=position_episode_scope,
            )
        except ValueError as exc:
            return _blocked_cycle_result(
                cycle_id=cycle_id,
                fail_reason=str(exc),
                provenance="POSITION_EPISODE_FAIL_CLOSED",
                cursor_restore_status=restore.disposition.value,
            )
    else:
        exit_binding = HostExitPolicyBindingV1(instrument_id=instrument_id)
    rotation_time_exit = None
    rotation_entry_hold = False
    rotation_entry_hold_digest = ""
    if rotation_time_exit_only:
        from .current_productive_rotation_close_v1 import (
            assess_rotation_close_v1,
            verify_pending_rotation_close_v1,
            RotationEntryHoldV1,
            RotationJournalEntryHoldV1,
            rotation_entry_hold_digest_v1,
        )

        if checking_new_candidate and type(rotation_exit_request) in (
            RotationEntryHoldV1,
            RotationJournalEntryHoldV1,
        ):
            rotation_entry_hold_digest = rotation_entry_hold_digest_v1(rotation_exit_request)
            try:
                rotation_entry_hold = rotation_exit_request.validate_v1(
                    bound=bound_instrument, now=observed_unix
                )
            except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
                rotation_entry_hold = True
            rotation_exit_request = None
        rotation_time_exit = {"allowed": False, "reason": "ROTATION_CLOSE_SOURCES_MISSING"}
        if exit_binding.pending_rotation_close is not None:
            try:
                rotation_time_exit = verify_pending_rotation_close_v1(
                    exit_binding.pending_rotation_close,
                    bound=bound_instrument,
                    episode_identity=position_episode_binding.identity,
                )
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                return _blocked_cycle_result(
                    cycle_id=cycle_id,
                    fail_reason=str(exc),
                    provenance="ROTATION_CLOSE_PENDING_SOURCE_INVALID",
                    cursor_restore_status=restore.disposition.value,
                )
        elif rotation_exit_request is not None and position_episode_binding is not None:
            try:
                rotation_time_exit = assess_rotation_close_v1(
                    rotation_exit_request,
                    bound=bound_instrument,
                    episode_identity=position_episode_binding.identity,
                    event_time=observed_unix,
                )
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                rotation_time_exit = {"allowed": False, "reason": str(exc)}
    _bundle, exit_signals, exit_safety_mode, exit_trading_gate = (
        evaluate_host_exit_policy_producers_v1(
            exit_binding,
            mark_price=float(mark_px),
            event_ts_unix=position_event_unix,
            observation_digest=str(market_context.input_digest or ""),
            has_open_position=venue_flat is not True,
            existing_position_side=str(existing_position_side.value),
            entry_price=exit_binding.entry_price,
            entry_event_time=exit_binding.entry_event_time,
            entry_trading_epoch=exit_binding.entry_trading_epoch,
            confirmation_binding=cap61_binding if position_episode_binding is not None else None,
            adverse_exit_distance=float(layer_c_event_distances.adverse_exit_distance),
            warmup_complete=bool(features.warmup_complete),
            regime_ok=bool(features.ok),
            price_basis_ok=bool(mark_px > 0),
            killstate_active=bool(durable_kill.killstate_active),
            killstate_trigger=str(durable_kill.killstate_trigger or ""),
            rotation_time_exit=rotation_time_exit,
            occupied_scope_mark=occupied_scope_mark,
            separate_scope_adverse_exit=False,
        )
    )
    root = repo_root or _REPO_ROOT
    if rotation_entry_hold and exit_trading_gate in {
        TradingGate.ENTRY_ALLOWED,
        TradingGate.INCREASE_ALLOWED,
    }:
        exit_trading_gate = TradingGate.EXIT_ONLY
    governed_seam, seam_blocker = _resolve_f1_m9_governed_seam_for_integrated_offline_replay_v1(
        repo_root=root,
        apply_ledger_paths=f1_m9_productive_apply_ledger_paths,
        threshold_ledger_paths=f1_m9_threshold_ledger_paths,
    )
    if seam_blocker:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=seam_blocker,
            provenance=seam_blocker,
            cursor_restore_status=restore.disposition.value,
        )
    replay_id = f"{cycle_id}-master-v2"
    input_material = {
        "cycle_id": cycle_id,
        "instrument_id": instrument_id,
        "mark_px": float(mark_px),
        "index_px": float(index_px),
        "closes": len(closes),
        "config_digest": CANONICAL_DECISION_CONFIG_DIGEST,
        "trading_epoch": int(trading_epoch),
        "cursor_restore_status": restore.disposition.value,
    }
    if position_episode_binding is not None:
        input_material["position_episode"] = {
            **position_episode_binding.input_binding_v1(),
            "exit_producer_digest": _bundle.producers_digest,
        }
    if rotation_time_exit_only:
        input_material["rotation_profile_v1"] = dict(
            exit_producer_digest=_bundle.producers_digest,
            entry_hold=rotation_entry_hold,
            entry_hold_digest=rotation_entry_hold_digest,
        )
    policies = _default_policies()
    policy_versions = _policy_versions()
    if slot3_demo_card_entry:
        from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1

        if not (
            checking_new_candidate
            and simulated_entry_sizing
            and not occupied_scope_mark
            and not paper_card_entry
            and cycle_id.endswith(":LANE_3")
            and isinstance(bound_instrument, RankedDemoBoundV1)
        ):
            raise ValueError("SLOT3_DEMO_CARD_ENTRY_REQUIRES_FLAT_DEMO")
        policies = replace(
            policies,
            directional=replace(policies.directional, confirmation_epochs=1),
            entry_exit=replace(
                policies.entry_exit, policy_version=SLOT3_DEMO_FLAT_ENTRY_POLICY_VERSION
            ),
        )
        if trial_entry:
            policies = replace(policies, directional=trial.direction(policies.directional))
            input_material["btc_demo_trial"] = (trial.PROFILE, trial.SCALE)
            policy_versions["slot3_entry_profile"] = trial.PROFILE
        policy_versions["entry_exit"] = policies.entry_exit.policy_version
        input_material["entry_exit_policy"] = policies.entry_exit.policy_version
        input_material["demo_directional_confirmation_epochs"] = (
            policies.directional.confirmation_epochs
        )
    input_digest = hashlib.sha256(str(sorted(input_material.items())).encode("utf-8")).hexdigest()
    replay_input = build_integrated_offline_replay_input_v1(
        replay_id=replay_id,
        instrument_id=instrument_id,
        trading_epoch=trading_epoch,
        canonical_market_context=market_context,
        market_context_binding_state=CanonicalMarketContextBindingStateV1(),
        scope_prerequisites=ScopeInitializationPrerequisitesV1(
            required_window_complete=features.warmup_complete,
            instrument_metadata_valid=True,
            finalized_market_context=True,
        ),
        scope_reinitialization_guard=ScopeReinitializationGuardV1(),
        existing_scope=existing_scope,
        scope_direction_state=scope_direction_from_side_state_v1(side_state),
        scope_confirmation_state=confirmation_state,
        scope_cooldown_state=ScopeCooldownStateV1(
            active=False,
            remaining_epochs=0,
            policy_version=SCOPE_EVENT_GENERATOR_POLICY_VERSION,
        ),
        up_distance=float(layer_c_event_distances.up_distance),
        adverse_exit_distance=float(layer_c_event_distances.adverse_exit_distance),
        reversal_distance=float(layer_c_event_distances.reversal_distance),
        confirmation_epochs=int(CANONICAL_CONFIRMATION_EPOCHS),
        current_price=float(mark_px),
        price_path=closes,
        directional_confirmation_state=DirectionalConfirmationStateV1(
            candidate_count=directional_count,
            last_evaluated_trading_epoch=directional_last_evaluated,
            last_signal_strength=float(features.momentum_features.get("roc", 0.0)),
        ),
        strategy_registry=_strategy_registry(),
        regime_id=features.regime_id if features.ok else "unclassified",
        regime_status=(
            SuitabilityRegimeStatus.KNOWN if features.ok else SuitabilityRegimeStatus.UNKNOWN
        ),
        previous_composition_direction_state=CompositionDirectionState.NEUTRAL,
        position_management_context=position_mgmt,
        last_evaluated_trading_epoch=last_evaluated,
        side_state=side_state,
        direction_state=direction_state,
        position_state=position_state,
        reconciliation_state=replay_reconciliation_state,
        trading_gate=exit_trading_gate,
        safety_mode=exit_safety_mode,
        existing_position_side=existing_position_side,
        venue_flat=bool(venue_flat),
        cooldown_pass=True,
        scope_adverse_exit_signal=exit_signals["scope_adverse_exit_signal"],
        profit_protection_signal=exit_signals["profit_protection_signal"],
        time_exit_signal=exit_signals["time_exit_signal"],
        strategy_invalidation_signal=exit_signals["strategy_invalidation_signal"],
        hard_risk_reduction_signal=exit_signals["hard_risk_reduction_signal"],
        safety_exit_signal=exit_signals["safety_exit_signal"],
        policies=policies,
        component_versions=_component_versions(),
        policy_versions=policy_versions,
        config_digest=str(CANONICAL_DECISION_CONFIG_DIGEST),
        implementation_digest=IMPL_DIGEST,
        input_digest=input_digest,
        expected_component_contracts=_component_versions(),
        context_reference=f"full-core-current-productive-cycle-{cycle_id}",
        now_tick=now_tick,
        runtime_scope_state=runtime_scope_state,
        runtime_scope_bound_instrument_id=instrument_id
        if runtime_scope_state is not None
        else None,
        directional_confirmation_progress=cap61_binding.confirmation_side_carrier,
        observation_acceptance_result=observation_acceptance_result,
        confirmation_progress_session_id=cap61_binding.confirmation_session_id,
        confirmation_progress_venue=cap61_binding.venue,
        confirmation_progress_instrument=cap61_binding.instrument_key(),
        require_productive_typed_volatility_presence_gate=True,
        productive_typed_volatility_binding_eligibility=typed_volatility_eligibility,
        governed_authorized_productive_parameter_seam_record=governed_seam,
        explicit_runtime_scope_reset=False,
    )
    bind_input, bind_carry = prepare_productive_layered_core_replay_bind_v1(
        productive_layered_core_bind_requested=productive_layered_core_bind_requested,
        layered_core_store_root=layered_core_store_root,
        bound_instrument=bound_instrument,
        replay_input=replay_input,
        mark_price_m_t=float(mark_px),
        finalized_closes=closes,
        last_finalized_event_ts_unix=float(last_finalized_event_ts_unix),
        venue_flat=bool(venue_flat),
        existing_position_side=existing_position_side,
        side_state_from_cursor_restore=side_state_from_cursor_restore,
        side_state_from_venue_position=side_state_from_venue_position,
        side_state_from_transition_carryforward=side_state_from_transition_carryforward,
        canonical_price_provenance=canonical_price_provenance,
        existing_scope_present=existing_scope is not None,
        occupied_mark=(
            (
                mark_event_unix,
                position_episode_binding.identity.episode_id,
                cycle_id,
                json.loads(canonical_price_provenance.mark_clock_json)["payload_sha256"],
            )
            if occupied_scope_mark
            else None
        ),
    )
    if bind_carry.failure_codes:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=bind_carry.failure_codes[0],
            provenance=",".join(bind_carry.failure_codes),
            cursor_restore_status=restore.disposition.value,
        )
    if occupied_scope_mark:
        from trading.master_v2.layered_core_authority_seal_v1 import (
            validate_layered_core_authority_seal_v1,
        )

        seal = bind_input.layered_core_authority_seal
        if (
            seal is None
            or not validate_layered_core_authority_seal_v1(seal, instrument_id=instrument_id).ok
        ):
            return _blocked_cycle_result(
                cycle_id=cycle_id,
                fail_reason="OCCUPIED_SCOPE_SWITCH_SEAL_UNPROVEN",
                provenance="OCCUPIED_SCOPE_SWITCH_SEAL_UNPROVEN",
                cursor_restore_status=restore.disposition.value,
            )
        opposite_regimes = {
            ExistingPositionSide.LONG: ("bull", "bear"),
            ExistingPositionSide.SHORT: ("bear", "bull"),
        }
        if (
            seal.switch_condition_met
            and seal.cm_t >= seal.d_t
            and opposite_regimes.get(existing_position_side) == (seal.regime_pre, seal.regime_post)
        ):
            bind_input = replace(
                bind_input,
                strategy_invalidation_signal=PolicySignalV0(
                    triggered=True, reason_code="l10_scope_switch_exit:" + seal.seal_id
                ),
                input_digest=hashlib.sha256(
                    (bind_input.input_digest + ":" + seal.seal_digest).encode()
                ).hexdigest(),
            )
    # prepare_for_cycle_v1 has matched the open side, instrument and account scope.
    # Live reversals size the target against the reconciled position downstream.
    occupied_live = (
        position_episode_binding is not None
        and position_episode_binding.identity.account_scope.execution_environment == "LIVE"
    )
    if not occupied_live and (not checking_new_candidate or simulated_entry_sizing is True):
        bind_input = _wire_simulated_economics_crs_boundary_onto_replay_input_v1(
            bind_input,
            instrument_id=instrument_id,
        )
    from src.ops.full_core_live_path_composition_root_v1.productive_real_carrier_passive_capture_v1 import (
        enforce_real_carrier_passive_capture_before_replay_v1,
    )

    capture_block = enforce_real_carrier_passive_capture_before_replay_v1(
        replay_input=bind_input,
        cycle_id=cycle_id,
        replay_id=replay_id,
        instrument_id=instrument_id,
        selection_id=str(bound_instrument.selection_id or ""),
        binding_id=str(bound_instrument.selection_integrity_digest or ""),
        trading_epoch=int(trading_epoch),
        market_observation_epoch=int(trading_epoch),
        confirmation_epoch=int(CANONICAL_CONFIRMATION_EPOCHS),
        side_state=bind_input.side_state,
        venue_event_time=float(host_market_sample_venue_event_time_unix),
        context_reference=str(bind_input.context_reference or ""),
        input_digest=str(bind_input.input_digest or input_digest),
        cursor_restore_status=restore.disposition.value,
    )
    if capture_block is not None:
        return _blocked_cycle_result(
            cycle_id=cycle_id,
            fail_reason=capture_block,
            provenance="REAL_CARRIER_PASSIVE_CAPTURE_FAIL_CLOSED",
            cursor_restore_status=restore.disposition.value,
        )
    from .current_productive_numeric_entry_admission_v1 import (
        prepare_current_productive_numeric_entry_v1,
        restrict_slot_scenario_entry_v1,
    )

    slot_reasons = ()
    if paper_card_entry:
        bind_input, slot_reasons = restrict_slot_scenario_entry_v1(bind_input)
    bind_input, numeric_preview, numeric_admission_reasons = (
        prepare_current_productive_numeric_entry_v1(
            bind_input, replay_runner=run_integrated_offline_trading_logic_replay_v1
        )
    )
    input_digest = bind_input.input_digest
    ddo_binding = (
        build_productive_ddo_capture_binding_v1(ledger_path=ddo_durable_evidence_ledger_path)
        if ddo_durable_evidence_ledger_path is not None
        else None
    )
    repo = repo_root or _REPO_ROOT
    repo_sha = _short_repository_sha_v1(repo)
    ddo_summary: dict[str, Any] | None = None
    ddo_export_handoff: dict[str, Any] | None = None
    if ddo_binding is not None:
        replay, ddo_summary = run_integrated_offline_replay_with_productive_ddo_capture_v1(
            bind_input,
            ddo_capture_binding=ddo_binding,
            repository_sha=repo_sha,
            session_id=str(cycle_id),
            cycle_index=int(now_tick),
            event_ts_unix=float(last_finalized_event_ts_unix),
            observation_acceptance_result=observation_acceptance_result,
            features=features,
            confirmation_binding=cap61_binding,
        )
        if trial_session:
            ddo_export_handoff = dict(
                ok=False, status="TECHNICAL_DEMO_ONLY", pending_outcome_created=False
            )
        elif ddo_summary is not None and ddo_summary.get("ok") is True:
            export_result = run_productive_ddo_capture_to_offline_export_handoff_v1(
                ProductiveDdoCaptureToOfflineExportHandoffRequestV1(
                    ddo_capture_binding=ddo_binding,
                    ddo_capture_summary=ddo_summary,
                    session_id=str(cycle_id),
                    cycle_index=int(now_tick),
                    event_ts_unix=float(last_finalized_event_ts_unix),
                    repository_sha=repo_sha,
                    venue="okx_eea",
                    canonical_instrument_id=instrument_id,
                    venue_instrument_id=venue_native_id or instrument_id,
                    finalized_closes=closes,
                    last_finalized_event_ts_unix=float(last_finalized_event_ts_unix),
                )
            )
            ddo_export_handoff = {
                "ok": export_result.ok,
                "status": export_result.status,
                "pending_outcome_created": False,
                "join_seam_id": export_result.join_seam_id,
                "fail_closed": export_result.fail_closed,
                "reason_codes": list(export_result.reason_codes),
                "decision_event_ref": export_result.decision_event_ref,
                "learning_state_record_ref": export_result.learning_state_record_ref,
                "learning_evidence_record_id": export_result.learning_evidence_record_id,
                "optimization_ack_status": export_result.optimization_ack_status,
                "optimization_ack_reason": export_result.optimization_ack_reason,
                "causal_parent_capture_record_ids": list(
                    export_result.causal_parent_capture_record_ids
                ),
                "handoff_artifact_path": export_result.handoff_artifact_path,
            }
    else:
        replay = numeric_preview or run_integrated_offline_trading_logic_replay_v1(bind_input)
    replay = finalize_productive_layered_core_replay_bind_v1(
        replay=replay,
        carry=bind_carry,
        layered_core_store_root=layered_core_store_root,
        host_prior_side_state=side_state,
        trading_epoch=int(trading_epoch),
        instrument_id=instrument_id,
        venue_flat=bool(venue_flat),
        existing_position_side=existing_position_side,
    )
    from src.ops.full_core_live_path_composition_root_v1.productive_golden_happy_vector_forensic_observability_v1 import (
        append_directional_signal_from_productive_replay_v1,
    )

    append_directional_signal_from_productive_replay_v1(
        replay=replay,
        policy=replay_input.policies.directional,
        observation_acceptance_result=observation_acceptance_result,
        confirmation_side_carrier_before=cap61_binding.confirmation_side_carrier,
        instrument_id=instrument_id,
    )
    from src.ops.full_core_live_path_composition_root_v1.productive_golden_happy_vector_forensic_observability_v1 import (
        append_scope_decision_trace_from_productive_cycle_v1,
    )

    append_scope_decision_trace_from_productive_cycle_v1(
        cycle_id=cycle_id,
        replay_id=replay_id,
        instrument_id=instrument_id,
        venue_native_id=str(venue_native_id or ""),
        trading_epoch=int(trading_epoch),
        now_tick=int(now_tick),
        observation_event_time_unix=float(last_finalized_event_ts_unix),
        cmc_pre_bind_volatility=cmc_pre_bind_volatility,
        g17_cmc_bind_outcome=str(g17_cmc_bind.outcome),
        g17_cmc_bind_performed=bool(g17_cmc_bind.bind_performed),
        g17_estimate_present=bool(g17_cmc_bind.estimate_present),
        g17_typed_vol_producer=g17_typed_vol_producer,
        cmc_post_bind_volatility=float(market_context.volatility_estimate),
        scope_resolved_volatility=scope_resolved_volatility,
        layer_c_up_distance=(
            float(layer_c_event_distances.up_distance)
            if layer_c_event_distances.up_distance is not None
            else None
        ),
        layer_c_adverse_exit_distance=(
            float(layer_c_event_distances.adverse_exit_distance)
            if layer_c_event_distances.adverse_exit_distance is not None
            else None
        ),
        layer_c_reversal_distance=(
            float(layer_c_event_distances.reversal_distance)
            if layer_c_event_distances.reversal_distance is not None
            else None
        ),
        layer_c_dynamic_scope_magnitude=(
            float(layer_c_event_distances.dynamic_scope_magnitude)
            if layer_c_event_distances.dynamic_scope_magnitude is not None
            else None
        ),
        side_state_before=str(side_state.value),
        scope_direction=str(scope_direction_from_side_state_v1(side_state).value),
        replay=replay,
        layered_core_authority_seal=bind_carry.seal if bind_carry.bind_active else None,
    )
    from src.ops.full_core_live_path_composition_root_v1.ghv_intelligence_lineage_forensic_observability_v1 import (
        append_intelligence_lineage_observability_from_productive_cycle_v1,
    )

    _lane_state_root = None
    if ddo_durable_evidence_ledger_path is not None:
        _lane_state_root = ddo_durable_evidence_ledger_path.parent.parent
    append_intelligence_lineage_observability_from_productive_cycle_v1(
        cycle_id=cycle_id,
        instrument_id=instrument_id,
        venue_native_id=str(venue_native_id or ""),
        ddo_capture_summary=ddo_summary,
        ddo_offline_export_handoff=ddo_export_handoff,
        replay=replay,
        lane_state_root=_lane_state_root,
    )
    if replay.intermediate is not None:
        commit_host_confirmation_after_replay_v1(
            cap61_binding,
            observation_acceptance_result=observation_acceptance_result,
            confirmation_side_carrier_after=(
                replay.intermediate.directional_confirmation_progress_after
            ),
            persist=False,
        )
    outcome = str(replay.evidence.decision_outcome or "")
    reasons = tuple(str(x) for x in (replay.fail_reasons or ())) + numeric_admission_reasons
    if slot_reasons and "trading_gate_blocks_entry" in replay.evidence.reason_codes:
        reasons += slot_reasons
    else:
        slot_reasons = ()
    outgoing_cursor = _outgoing_cursor_from_replay_v1(
        bound_instrument=bound_instrument,
        trading_epoch=trading_epoch,
        now_tick=now_tick,
        replay=replay,
        cap61_binding=cap61_binding,
        price_provenance=canonical_price_provenance,
    )
    if (
        position_episode_binding is not None
        and replay.replay_pass is True
        and outgoing_cursor is not None
    ):
        from src.ops.exit_policy_producer_binding_v1.current_cursor_recovery_v1 import (
            build_current_cursor_publication_v1,
        )

        exit_binding.current_cursor_publication = build_current_cursor_publication_v1(
            episode=position_episode_binding,
            incoming=restore.cursor,
            outgoing=outgoing_cursor,
            store_root=layered_core_store_root,
        )
        # Retain exact cursor material before the caller publishes its cursor.
        # This is explicit recovery of this pair, not a full-path transaction.
        position_episode_binding.commit_evaluated_v1(exit_binding, writer_session_id=str(cycle_id))
    return CurrentProductiveMasterV2CycleResultV1(
        replay=replay,
        cycle_id=cycle_id,
        replay_id=replay_id,
        decision_outcome=outcome,
        replay_pass="true" if replay.replay_pass is True else "false",
        fail_reasons=reasons,
        provenance=CYCLE_OWNER,
        input_digest=input_digest,
        input_blocker=",".join(slot_reasons),
        cursor_restore_status=restore.disposition.value,
        outgoing_cursor=outgoing_cursor,
        elementary_direction=elementary_direction,
        ddo_capture_summary=ddo_summary,
        ddo_offline_export_handoff=ddo_export_handoff,
    )


def _short_repository_sha_v1(repo_root: Path) -> str:
    try:
        import subprocess

        return (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_root, text=True)
            .strip()[:40]
            .lower()
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
