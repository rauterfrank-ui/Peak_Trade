"""Standing N=1 PRE_EXTERNAL runtime supervisor — orchestration only."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, Optional

if TYPE_CHECKING:
    from urllib.request import OpenerDirector

    from src.ops.full_core_live_path_composition_root_v1.checkout_independent_credential_os_native_store_acquisition_v1 import (
        OsNativeStoreLookupBackendV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
        CurrentProductiveEnterLive29PJoinResultV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_l10_close_reconciliation_v1 import (
        AuthenticatedL10CloseReadbackV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_position_management_quantity_handoff_v1 import (
        PositionManagementExecutionHandoffV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_shared_post_owner_authority_v1 import (
        SharedPostOwnerAuthorizationV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
        FinalOrderEnvelopeV1,
    )
    from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
        FullCoreTradeOrderPostResultV1,
    )

from src.ops.execution_incident_safety_v1 import ExecutionIncidentHaltV1
from src.ops.full_core_live_path_composition_root_v1.constants_v1 import (
    EXTERNAL_EFFECT_AUTHORIZED,
    POST_ALLOWED,
    REAL_VENUE_POST_ALLOWED,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_bounded_continuous_run_owner_go_wiring_v1 import (
    validate_bounded_continuous_run_owner_go_decision_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_governed_continuous_cycle_orchestrator_v1 import (
    ContinuousObservationSourceV1,
    DISPOSITION_FAIL_CLOSED,
    DISPOSITION_STALL,
    DISPOSITION_CANCELLED,
    DISPOSITION_PRE_EXTERNAL_EFFECT,
    CurrentProductiveGovernedContinuousCycleRunAuthorizationV1,
    mint_continuous_run_id_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_persistent_natural_enter_convergence_v1 import (
    PersistentNaturalEnterConvergenceError,
    build_s8_occupied_lane_pairs_v1,
    recover_current_n1_occupied_scope_close_v1,
    run_policy_governed_persistent_natural_enter_live_c1_continuous_run_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FullCoreFreshPretradeGetTransportV1,
    collect_fresh_pretrade_runtime_get_v1,
)
from src.ops.gates.risk_gate import canonical_kill_switch_state_path
from src.ops.hard_facts_system_closure_v1.authority_proof_v1 import (
    prove_hard_facts_authority_invariants_v1,
)
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.constants_v1 import (
    PRETRADE_DECISION_ID_SUPERVISOR_TICK,
    SUPERVISOR_ZERO_ECONOMIC_AUTHORITY,
    TRANSPORT_SCOPE_OFFLINE_INJECT,
    TRANSPORT_SCOPE_SCOPED_READONLY_GET,
)
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.errors_v1 import (
    StandingSupervisorError,
)
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.trace_v1 import (
    StandingSupervisorTraceV1,
)
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.wp02_insertion_v1 import (
    Wp02HookV1,
    Wp02InsertionContextV1,
    noop_wp02_hook_v1,
)
from src.ops.n1_whole_system_hard_facts_integration_wp_v1.public_real_md_cap22_n1_chain_v1 import (
    run_public_runtime_ws_normalization_cycle_v1,
)
from src.ops.n1_whole_system_hard_facts_integration_wp_v1.public_runtime_economic_md_adapter_v1 import (
    PublicRuntimeEconomicMdPublicSourceV1,
    persist_bound_ranking_mark_window_v1,
)
from src.ops.n1_whole_system_hard_facts_integration_wp_v1.unified_recovery_orchestration_v1 import (
    UnifiedRecoveryOrchestrationResultV1,
    execute_unified_recovery_orchestration_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import InstrumentRefV1
from src.ops.peak_trade_public_market_data_runtime_v1.rest_recovery_v1 import (
    PublicRestRecoveryError,
    public_instrument_ref_for_binding_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from src.governance.current_continuous_run_runtime_binding_v1 import (
    PolicyGovernedContinuousRunResultV1,
)


from src.ops.runtime_health_recovery_and_failure_injection_closure_v1.runtime_notice_v1 import (
    record_runtime_notice_v1,
)


NET_REVERSAL_BOOKING_CONFIRMED = "NET_REVERSAL_BOOKING_CONFIRMED"


def _record_supervisor_outcome_v1(run):
    @wraps(run)
    def observed(**kwargs):
        config = kwargs["config"]
        # An unsafe evidence path is not a safe place for a fault notice.
        # Validate root ownership before the wrapper can write any notice.
        budget_owner_root_for_config_v1(config)
        try:
            result = run(**kwargs)
        except Exception as exc:
            extra = {
                "exception_type": type(exc).__name__,
                "automatic_restart_allowed": False,
            }
            if isinstance(exc.__cause__, ExecutionIncidentHaltV1):
                receipt = exc.__cause__.receipt
                extra["execution_incident_id"] = receipt["incident_id"]
                extra["execution_incident_kill_revision"] = receipt["kill_revision"]
                extra["execution_incident_raw_get_proof_status"] = (
                    exc.__cause__.raw_get_proof_status
                )
            try:
                record_runtime_notice_v1(
                    evidence_root=config.evidence_root,
                    component="STANDING_N1_SUPERVISOR",
                    run_id="",
                    reason_code=getattr(exc, "reason_code", "SUPERVISOR_FAILURE"),
                    action="Inspect the failing owner, reconcile durable state and verify authorization before a new run. Do not clear safety locks.",
                    owner_action_required=True,
                    notification_kind="FAULT",
                    extra=extra,
                )
            except OSError:
                pass  # local notice writer logs failure; preserve original exception
            raise
        terminal = result.policy_result.orchestrator_result if result.policy_result else None
        reason = "SUPERVISOR_NO_RUNTIME_RESULT"
        action = "Inspect missing runtime result before a new authorized run."
        extra: dict[str, Any] = {
            "disposition": result.trace.terminal_disposition,
            "ok": result.ok,
            "automatic_restart_allowed": False,
        }
        if "net_reversal_post" in result.trace.extra:
            extra["net_reversal_post"] = result.trace.extra["net_reversal_post"]
            reason = result.trace.terminal_disposition
            action = "Reconcile the original net order and retain its slot reservation."
        elif terminal is not None:
            reason, action = terminal.reason_code, terminal.next_required_owner_decision
        elif "net_reversal_readback" in result.trace.extra:
            extra["net_reversal_readback"] = result.trace.extra["net_reversal_readback"]
            if result.trace.terminal_disposition == NET_REVERSAL_BOOKING_CONFIRMED:
                reason = NET_REVERSAL_BOOKING_CONFIRMED
                action = "Retain the confirmed booking and original slot reservation."
            else:
                reason = "NET_REVERSAL_RECONCILIATION_REQUIRED"
                action = "Reconcile the original net order and retain its slot reservation."
        elif result.counter_order_sizing is not None:
            sizing = result.counter_order_sizing
            reason = sizing.first_blocker
            extra["counter_order_sizing_reasons"] = list(sizing.reason_codes)
            if sizing.authenticated_close_timing is not None:
                extra["counter_order_close_timing"] = asdict(sizing.authenticated_close_timing)
            action = (
                "Verify the booked close and original slot binding with the reservation owner. "
                "Retain the original hold."
            )
            if reason == "DOUBLE_PLAY_29P_LIVE_PROTECTIVE_STOP_REQUIRED":
                action = (
                    "Inspect the current 29P sizing reference and funding provenance for the "
                    "original slot. Retain the original hold."
                )
        elif result.close_readback is not None:
            close = result.close_readback
            reason = close.status
            action = "Keep the original close and reconcile venue custody before any continuation."
            if reason == "CLOSE_FLAT_CONFIRMED":
                action = "Resolve the missing settlement evidence before continuation."
                if "L10_CLOSE_BOOKING_POST_OWNER_GO_UNPROVEN" in close.reason_codes:
                    reason = "L10_CLOSE_BOOKING_POST_OWNER_GO_UNPROVEN"
                    extra["close_readback_status"] = close.status
                    action = (
                        "Verify the original consumed POST Owner-GO in the submitted close store. "
                        "Retain the confirmed flat readback and the original hold."
                    )
        elif result.resumed_position_management_close is not None:
            reason = "OCCUPIED_SCOPE_CLOSE_RECOVERED"
            action = (
                "Hand the retained close to its original execution owner under current admission."
            )
        record_runtime_notice_v1(
            evidence_root=config.evidence_root,
            component="STANDING_N1_SUPERVISOR",
            run_id=result.run_id,
            reason_code=reason,
            action=action,
            owner_action_required=(
                result.trace.terminal_disposition != NET_REVERSAL_BOOKING_CONFIRMED
                and (terminal is None or terminal.disposition != DISPOSITION_CANCELLED)
            ),
            extra=extra,
        )
        return result

    return observed


@dataclass(frozen=True)
class StandingSupervisorConfigV1:
    public_store_root: Path
    private_store_root: Path
    lane_state_root: Path
    evidence_root: Path
    lock_root: Path | None = None
    cap24_productivity_root: Path | None = None
    expected_account_identity: str | None = None
    venue_native_id: str = "ETH-USDT-SWAP"
    canonical_instrument_id: str = "inst-eth-usdt-perp"
    kill_switch_state_path: str | None = None
    transport_scope: str = TRANSPORT_SCOPE_OFFLINE_INJECT
    require_pretrade_collection: bool = False
    simulate_restart_before_continuous: bool = False
    wp02_productive_default_enabled: bool = True
    wp02_universe_source_payload: Mapping[str, Any] | None = None
    wp02_universe_mark_price_payload: Mapping[str, Any] | None = None
    wp02_universe_source_event_time: str = "1700000000000"
    wp02_state_root: Path | None = None
    wp02_topology_state_root_base: Path | None = None


def budget_owner_root_for_config_v1(config: StandingSupervisorConfigV1) -> Path:
    """Resolve one private owner, disjoint from run/lane/public roots; no writes."""
    paths = {
        name: Path(getattr(config, name))
        for name in ("private_store_root", "evidence_root", "lane_state_root", "public_store_root")
    }
    if any(not p.is_absolute() for p in paths.values()):
        raise StandingSupervisorError("BUDGET_OWNER_ABSOLUTE_ROOTS_REQUIRED")
    root = (paths["private_store_root"] / "portfolio_budget_host_v1").resolve()
    for name in ("evidence_root", "lane_state_root", "public_store_root"):
        other = paths[name].resolve()
        if root == other or root.is_relative_to(other) or other.is_relative_to(root):
            raise StandingSupervisorError("BUDGET_OWNER_ROOT_OVERLAP", name)
    return root


@dataclass(frozen=True)
class OccupiedNetReversalPostPortV1:
    """Caller-provisioned ready grant lookup and the existing OKX signing ports."""

    ready_authorization: Callable[[FinalOrderEnvelopeV1], SharedPostOwnerAuthorizationV1 | None]
    k1_backend: OsNativeStoreLookupBackendV1
    opener_factory: Callable[[], OpenerDirector] | None = None
    execution_integrity_backend: Any = None


@dataclass(frozen=True)
class StandingSupervisorRunResultV1:
    ok: bool
    run_id: str
    trace: StandingSupervisorTraceV1
    recovery: UnifiedRecoveryOrchestrationResultV1 | None
    policy_result: PolicyGovernedContinuousRunResultV1 | None
    owner_go_consumed: bool
    authority_invariants_ok: bool
    resumed_position_management_close: PositionManagementExecutionHandoffV1 | None = None
    close_readback: AuthenticatedL10CloseReadbackV1 | None = None
    counter_order_sizing: CurrentProductiveEnterLive29PJoinResultV1 | None = None
    net_reversal_post: FullCoreTradeOrderPostResultV1 | None = None


def assert_supervisor_authority_boundary_v1() -> None:
    proof = prove_hard_facts_authority_invariants_v1()
    if not proof.ok or not proof.authority_matrix.get("supervisor_zero_economic_authority"):
        raise StandingSupervisorError("SUPERVISOR_AUTHORITY_BOUNDARY_VIOLATION")
    if not SUPERVISOR_ZERO_ECONOMIC_AUTHORITY:
        raise StandingSupervisorError("SUPERVISOR_ZERO_ECONOMIC_AUTHORITY_FALSE")
    if POST_ALLOWED or EXTERNAL_EFFECT_AUTHORIZED or REAL_VENUE_POST_ALLOWED:
        raise StandingSupervisorError("EXTERNAL_EFFECT_PIN_VIOLATION")


def _run_unified_recovery_v1(
    *,
    config: StandingSupervisorConfigV1,
    public_rest_fetch: Callable[[str, Mapping[str, str]], Mapping[str, Any]],
    private_rest_fetch: Callable[[str, Mapping[str, str]], Mapping[str, Any]],
    public_instrument_ref: InstrumentRefV1 | None = None,
) -> UnifiedRecoveryOrchestrationResultV1:
    return execute_unified_recovery_orchestration_v1(
        public_store_root=config.public_store_root,
        private_store_root=config.private_store_root,
        public_rest_fetch=public_rest_fetch,
        private_rest_fetch=private_rest_fetch,
        venue_native_id=config.venue_native_id,
        public_instrument_ref=public_instrument_ref,
        kill_switch_state_path=config.kill_switch_state_path,
    )


def _refresh_public_supply_v1(
    *,
    config: StandingSupervisorConfigV1,
    ws_messages: list[Mapping[str, Any]],
    public_rest_fetch: Callable[[str, Mapping[str, str]], Mapping[str, Any]],
    public_instrument_ref: InstrumentRefV1 | None = None,
) -> int:
    config.public_store_root.mkdir(parents=True, exist_ok=True)
    run_public_runtime_ws_normalization_cycle_v1(
        store_root=config.public_store_root,
        venue_native_id=config.venue_native_id,
        canonical_instrument_id=config.canonical_instrument_id,
        ws_messages=ws_messages,
        rest_fetch_json=public_rest_fetch,
        instrument_ref=public_instrument_ref,
    )
    adapter = PublicRuntimeEconomicMdPublicSourceV1(store_root=config.public_store_root)
    bundle = adapter.collect_instrument_raw_input_v1(venue_native_id=config.venue_native_id)
    return len(bundle.marks)


def _refresh_pretrade_truth_v1(
    *,
    bound: BoundInstrumentV1,
    transport: FullCoreFreshPretradeGetTransportV1 | None,
    require_collection: bool,
    expected_account_identity: str,
) -> str:
    from src.ops.execution_reconciliation_get_provenance_v1 import (
        resolve_reconciliation_query_options_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.live_account_bound_v1 import (
        LiveAccountBoundStatusV1,
        evaluate_live_account_bound_v1,
    )

    inst_type = "FUTURES"
    if require_collection:
        inst_type = resolve_reconciliation_query_options_v1(
            instrument_id=bound.instrument_id, native_id=bound.venue_native_id
        ).inst_type
    evidence = collect_fresh_pretrade_runtime_get_v1(
        pretrade_decision_id=PRETRADE_DECISION_ID_SUPERVISOR_TICK,
        instrument_id=bound.venue_native_id,
        td_mode="cross",
        inst_type=inst_type,
        transport=transport,
        require_collection=require_collection,
    )
    if require_collection:
        account = evaluate_live_account_bound_v1(
            get_evidence=evidence,
            expected_account_identity=expected_account_identity,
            expected_instrument_id=bound.venue_native_id,
            expected_td_mode="cross",
        )
        if account.evidence_status != LiveAccountBoundStatusV1.TRUSTED_PRESENT.value:
            raise StandingSupervisorError(
                "N1_PRETRADE_ACCOUNT_BINDING_UNPROVEN", ",".join(account.reason_codes)
            )
    return str(evidence.pretrade_freshness_status)


def _require_flat_start_observation(observation, source, account):
    from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
        K1AccountObservationSourceV1,
    )

    if (
        type(source) is not K1AccountObservationSourceV1
        or observation.account_inventory_source is not source
        or source.closed
        or source.credential.execution_environment != "LIVE"
        or observation.account != account
        or observation.pending_orders
        or any(row.signed_quantity != 0 for row in observation.observed.positions)
    ):
        raise StandingSupervisorError("N1_FIRST_HOST_FLAT_ACCOUNT_UNPROVEN")


@_record_supervisor_outcome_v1
def run_n1_standing_pre_external_supervisor_v1(
    *,
    config: StandingSupervisorConfigV1,
    origin_main_sha: str,
    bound: BoundInstrumentV1,
    authorization: CurrentProductiveGovernedContinuousCycleRunAuthorizationV1,
    observation_source: ContinuousObservationSourceV1,
    g17_producers: Mapping[str, object],
    f1_m9_cycle_evaluator: Callable[[int], Any],
    repo_root: Path | None = None,
    public_rest_fetch: Callable[[str, Mapping[str, str]], Mapping[str, Any]],
    private_rest_fetch: Callable[[str, Mapping[str, str]], Mapping[str, Any]],
    public_ws_messages: list[Mapping[str, Any]] | None = None,
    pretrade_transport: FullCoreFreshPretradeGetTransportV1 | None = None,
    wp02_hook: Wp02HookV1 | None = None,
    time_fn: Callable[[], float] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    skip_owner_go_validation: bool = False,
    cancel_requested: Callable[[], bool] | None = None,
    net_reversal_booking_only: bool = False,
    post_close_startup_recovery: Any | None = None,
    occupied_mark_proof_root: Path | None = None,
    net_reversal_post_port: OccupiedNetReversalPostPortV1 | None = None,
    registered_flat_start: bool = False,
) -> StandingSupervisorRunResultV1:
    """Single standing supervisor session: recovery → supply → pretrade → continuous PRE_EXTERNAL run."""

    root = repo_root or Path(__file__).resolve().parents[3]
    assert_supervisor_authority_boundary_v1()
    if registered_flat_start and (
        occupied_mark_proof_root is None
        or net_reversal_post_port is not None
        or net_reversal_booking_only
        or post_close_startup_recovery is not None
    ):
        raise StandingSupervisorError("N1_FIRST_HOST_ENTRY_SCOPE_REQUIRED")
    if net_reversal_post_port is not None and (
        type(net_reversal_post_port) is not OccupiedNetReversalPostPortV1
        or occupied_mark_proof_root is None
        or not callable(net_reversal_post_port.ready_authorization)
        or net_reversal_post_port.k1_backend is None
    ):
        raise StandingSupervisorError("N1_NET_REVERSAL_EXPLICIT_OCCUPIED_POST_PORT_REQUIRED")
    if net_reversal_booking_only and (
        occupied_mark_proof_root is None or authorization.native_id != bound.venue_native_id
    ):
        raise StandingSupervisorError("N1_BOOKING_ONLY_BOUND_OCCUPIED_PROOF_REQUIRED")
    if occupied_mark_proof_root is not None:
        if config.transport_scope != TRANSPORT_SCOPE_SCOPED_READONLY_GET:
            raise StandingSupervisorError("OCCUPIED_MARK_SCOPED_READONLY_HOST_REQUIRED")
        from src.ops.execution_reconciliation_proof_store_v1 import require_private_proof_root_v1

        require_private_proof_root_v1(occupied_mark_proof_root)
        if registered_flat_start:
            # The private root is bound for subsequent booking readback. An empty
            # slot uses the ordinary entry cycle, which has no occupied Mark cursor.
            occupied_mark_proof_root = None

    if not skip_owner_go_validation:
        ok_go, reasons = validate_bounded_continuous_run_owner_go_decision_v1(
            repo_root=root,
            baseline_origin_main_sha=origin_main_sha,
        )
        if not ok_go:
            raise StandingSupervisorError("OWNER_GO_VALIDATION_DENIED", ",".join(reasons))

    auth_proof = prove_hard_facts_authority_invariants_v1()
    if not auth_proof.ok:
        raise StandingSupervisorError("HARD_FACTS_AUTHORITY_INVARIANTS_FAIL")
    if (
        not isinstance(config.expected_account_identity, str)
        or not config.expected_account_identity
        or config.expected_account_identity != config.expected_account_identity.strip()
    ):
        raise StandingSupervisorError("BUDGET_OWNER_EXPECTED_ACCOUNT_REQUIRED")

    run_id = mint_continuous_run_id_v1(authorization)
    trace = StandingSupervisorTraceV1(
        run_id=run_id,
        tick_index=0,
        bound_instrument_id=str(bound.instrument_id),
        venue_native_id=config.venue_native_id,
    )

    owner_go_consumed = False
    policy_result: PolicyGovernedContinuousRunResultV1 | None = None
    net_reversal_post = None
    from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import (
        PortfolioBudgetHostV1,
        StandingStartupAccountObservationPortV1,
    )

    budget_host = None

    def get_budget_host():
        nonlocal budget_host
        if budget_host is None:
            incident_path = None
            if config.transport_scope == TRANSPORT_SCOPE_SCOPED_READONLY_GET:
                incident_path = Path(canonical_kill_switch_state_path()).resolve()
                if config.kill_switch_state_path is not None and (
                    Path(config.kill_switch_state_path).resolve() != incident_path
                ):
                    raise StandingSupervisorError("INCIDENT_FILEGATE_SCOPE_MISMATCH")
            budget_host = PortfolioBudgetHostV1(
                root=budget_owner_root_for_config_v1(config),
                private_rest_fetch=private_rest_fetch,
                repository_sha=origin_main_sha,
                session_id=str(config.evidence_root.name),
                expected_account_identity=config.expected_account_identity,
                durable_mode="recover",
                reconciliation_transport=pretrade_transport,
                execution_incident_state_path=incident_path,
                retry_interval_seconds=authorization.wait_interval_seconds,
                **({"retry_sleep": sleep_fn} if sleep_fn is not None else {}),
            )
        return budget_host

    try:
        public_instrument_ref = None
        if config.transport_scope == TRANSPORT_SCOPE_SCOPED_READONLY_GET:
            from datetime import datetime, timezone
            from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
                recover_submitted_net_reversal_v1,
            )
            from .startup_binding_v1 import acquire_account_bound_n1_startup_v1

            if (
                config.venue_native_id != bound.venue_native_id
                or config.canonical_instrument_id != bound.instrument_id
            ):
                raise StandingSupervisorError("N1_START_CONFIG_INSTRUMENT_MISMATCH")

            lane_pair = build_s8_occupied_lane_pairs_v1(
                lane_state_root=config.lane_state_root, bound=bound
            )["LANE_1"]
            net_reversal = (
                None
                if registered_flat_start
                else recover_submitted_net_reversal_v1(
                    lane_pair=lane_pair,
                    get_budget_host=get_budget_host,
                    proof_root=occupied_mark_proof_root,
                )
            )
            if net_reversal is not None:
                trace.extra["net_reversal_readback"] = {
                    key: value for key, value in asdict(net_reversal).items() if value is not None
                }
            recovered_reversal = (
                net_reversal is not None and net_reversal.booking_digest is not None
            )
            if (net_reversal_booking_only and net_reversal is None) or (
                net_reversal is not None and not (recovered_reversal and occupied_mark_proof_root)
            ):
                trace.terminal_disposition = DISPOSITION_FAIL_CLOSED
                return StandingSupervisorRunResultV1(
                    ok=False,
                    run_id=run_id,
                    trace=trace,
                    recovery=None,
                    policy_result=None,
                    owner_go_consumed=False,
                    authority_invariants_ok=auth_proof.ok,
                )

            if occupied_mark_proof_root is not None:
                from src.ops.full_core_live_path_composition_root_v1.current_productive_l10_close_reconciliation_v1 import (
                    reconcile_submitted_occupied_scope_close_v1,
                )

                if authorization.native_id != bound.venue_native_id:
                    raise StandingSupervisorError(
                        "OCCUPIED_SCOPE_CLOSE_AUTHORIZED_INSTRUMENT_MISMATCH"
                    )
                close_readback = reconcile_submitted_occupied_scope_close_v1(
                    lane_pair=lane_pair,
                    budget_host=get_budget_host(),
                    proof_root=occupied_mark_proof_root,
                )
                if close_readback is not None:
                    counter_order_sizing = None
                    trace.terminal_disposition = close_readback.status
                    trace.extra["close_envelope_digest"] = close_readback.envelope_digest
                    trace.extra["close_readback_reasons"] = list(close_readback.reason_codes)
                    if close_readback.net_booking is not None:
                        trace.extra["close_booking_digest"] = close_readback.net_booking[
                            "booking_digest"
                        ]
                    counter_order = close_readback.counter_order_request
                    if counter_order is not None:
                        from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
                            check_authenticated_double_play_29p_admission_v1,
                        )

                        host = get_budget_host()
                        counter_order_sizing = check_authenticated_double_play_29p_admission_v1(
                            request=counter_order,
                            bound_instrument=bound,
                            owner=host.owner,
                            proof_root=occupied_mark_proof_root,
                        )
                        trace.extra["counter_order"] = {
                            "decision_id": counter_order.decision_id,
                            "venue_native_id": counter_order.bound_instrument.venue_native_id,
                            "target_side": counter_order.target_side,
                            "sizing_status": counter_order_sizing.status,
                            "sizing_reasons": list(counter_order_sizing.reason_codes),
                            "venue_plan_authorized": counter_order_sizing.venue_plan_authorized,
                        }
                        if close_readback.historical_sizing_reference is not None:
                            trace.extra["counter_order"]["historical_sizing_reference"] = asdict(
                                close_readback.historical_sizing_reference
                            )
                        trace.terminal_disposition = DISPOSITION_FAIL_CLOSED
                    return StandingSupervisorRunResultV1(
                        ok=close_readback.status == "CLOSE_FLAT_CONFIRMED",
                        run_id=run_id,
                        trace=trace,
                        recovery=None,
                        policy_result=None,
                        owner_go_consumed=False,
                        authority_invariants_ok=auth_proof.ok,
                        close_readback=close_readback,
                        counter_order_sizing=counter_order_sizing,
                    )
                resumed_close = recover_current_n1_occupied_scope_close_v1(
                    lane_state_root=config.lane_state_root,
                    bound=bound,
                    budget_host=get_budget_host(),
                    proof_root=occupied_mark_proof_root,
                )
                if resumed_close is not None:
                    trace.terminal_disposition = DISPOSITION_PRE_EXTERNAL_EFFECT
                    trace.extra["resumed_close_envelope_digest"] = (
                        resumed_close.envelope.envelope_digest
                    )
                    return StandingSupervisorRunResultV1(
                        ok=True,
                        run_id=run_id,
                        trace=trace,
                        recovery=None,
                        policy_result=None,
                        owner_go_consumed=False,
                        authority_invariants_ok=auth_proof.ok,
                        resumed_position_management_close=resumed_close,
                    )

            if config.cap24_productivity_root is None:
                raise StandingSupervisorError("N1_START_ACCOUNT_AND_SELECTION_ROOT_REQUIRED")

            def reconcile_startup_observation(observation):
                if registered_flat_start:
                    _require_flat_start_observation(
                        observation, private_rest_fetch, config.expected_account_identity
                    )
                get_budget_host().reconcile_standing_startup_observation_v1(
                    {"LANE_1": bound},
                    observation,
                    **(
                        {"net_reversal_proof_root": occupied_mark_proof_root}
                        if recovered_reversal
                        else {}
                    ),
                )

            startup = acquire_account_bound_n1_startup_v1(
                productivity_root=config.cap24_productivity_root,
                repository_sha=origin_main_sha,
                binding_epoch=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                expected_account_identity=config.expected_account_identity,
                session_id=run_id,
                private_rest_fetch=StandingStartupAccountObservationPortV1(
                    fetch=private_rest_fetch,
                    reconcile=reconcile_startup_observation,
                ),
                expected_bound=bound,
            )
            bound = startup.handoff.bound_instrument
            public_instrument_ref = public_instrument_ref_for_binding_v1(bound)
            trace.extra["startup_account_bound"] = True
            trace.extra["startup_selection_id"] = startup.handoff.selection_id

        recovery = _run_unified_recovery_v1(
            config=config,
            public_rest_fetch=public_rest_fetch,
            private_rest_fetch=private_rest_fetch,
            public_instrument_ref=public_instrument_ref,
        )
        if not recovery.ok:
            raise StandingSupervisorError(
                "UNIFIED_RECOVERY_FAIL_CLOSED",
                recovery.fail_closed_reason,
            )
        trace.observation_recovery_completed = True
        trace.recovery_completed = recovery.runtime_owner_recovery_complete
        trace.recovery_steps = list(recovery.steps_completed)
        trace.extra["recovery_evidence_scope"] = recovery.evidence_scope
        trace.extra["pending_runtime_recovery_steps"] = list(recovery.pending_runtime_steps)

        if config.simulate_restart_before_continuous:
            recovery_restart = _run_unified_recovery_v1(
                config=config,
                public_rest_fetch=public_rest_fetch,
                private_rest_fetch=private_rest_fetch,
                public_instrument_ref=public_instrument_ref,
            )
            if not recovery_restart.ok:
                raise StandingSupervisorError(
                    "UNIFIED_RECOVERY_RESTART_FAIL_CLOSED",
                    recovery_restart.fail_closed_reason,
                )
            trace.extra["recovery_restart_before_continuous"] = True

        budget_host = get_budget_host()
        if post_close_startup_recovery is not None:
            from .startup_binding_v1 import recover_post_close_before_runtime_v1

            trace.extra["post_close_startup_recovery"] = recover_post_close_before_runtime_v1(
                post_close_startup_recovery,
                current_bound=bound,
                current_topology_root=config.lane_state_root,
                budget_host=budget_host,
            )
        ws_msgs = public_ws_messages if public_ws_messages is not None else []
        mark_count = _refresh_public_supply_v1(
            config=config,
            ws_messages=ws_msgs,
            public_rest_fetch=public_rest_fetch,
            public_instrument_ref=public_instrument_ref,
        )
        trace.public_supply_refreshed = True

        wp02_chain_error: type[Exception] | None = None
        if occupied_mark_proof_root is not None or registered_flat_start:
            hook = noop_wp02_hook_v1
        elif wp02_hook is not None:
            hook = wp02_hook
        elif config.wp02_productive_default_enabled:
            from src.ops.current_wp02_default_productive_universe_handoff_v1.errors_v1 import (
                Wp02ProductiveDefaultChainError,
            )
            from src.ops.current_wp02_default_productive_universe_handoff_v1.wp02_hook_v1 import (
                Wp02HookBindingV1,
                build_default_wp02_hook_v1,
            )

            wp02_chain_error = Wp02ProductiveDefaultChainError
            if (
                config.wp02_universe_source_payload is None
                or config.wp02_universe_mark_price_payload is None
            ):
                raise StandingSupervisorError("WP02_UNIVERSE_INJECT_REQUIRED")
            wp02_state = config.wp02_state_root or (config.lane_state_root / "wp02_runtime")
            topo_base = config.wp02_topology_state_root_base or (
                config.lane_state_root / "topology"
            )
            bound_mark_window = None
            if (
                public_instrument_ref is not None
                and public_instrument_ref.instrument_type == "FUTURES"
            ):
                try:
                    bound_mark_window = persist_bound_ranking_mark_window_v1(
                        store_root=config.public_store_root,
                        fetch_json=public_rest_fetch,
                        instrument_ref=public_instrument_ref,
                        session_id=run_id,
                    )
                except PublicRestRecoveryError as exc:
                    raise StandingSupervisorError("WP02_PUBLIC_PT1M_FAIL_CLOSED", str(exc)) from exc
                mark_count = len(bound_mark_window.fact_digests)
            binding = Wp02HookBindingV1(
                wp02_state_root=wp02_state,
                topology_state_root_base=topo_base,
                repository_sha=origin_main_sha,
                universe_source_payload=config.wp02_universe_source_payload,
                universe_mark_price_payload=config.wp02_universe_mark_price_payload,
                source_event_time=config.wp02_universe_source_event_time,
                bound_mark_window=bound_mark_window,
            )
            hook = build_default_wp02_hook_v1(binding)
        else:
            hook = noop_wp02_hook_v1
        trace.public_marks_count = mark_count
        wp02_result_sink: dict[str, Any] = {}
        try:
            hook(
                Wp02InsertionContextV1(
                    public_store_root=config.public_store_root,
                    venue_native_id=config.venue_native_id,
                    canonical_instrument_id=config.canonical_instrument_id,
                    economic_md_mark_count=mark_count,
                    tick_index=trace.tick_index,
                    wp02_result_sink=wp02_result_sink,
                )
            )
        except Exception as exc:
            if wp02_chain_error is not None and isinstance(exc, wp02_chain_error):
                raise StandingSupervisorError(getattr(exc, "code", "WP02_FAIL"), str(exc)) from exc
            raise
        trace.wp02_hook_invoked = occupied_mark_proof_root is None and not registered_flat_start
        chain_result = wp02_result_sink.get("chain_result")
        if chain_result is not None:
            trace.wp02_cap21_refresh_invoked = bool(chain_result.cap21_refresh_invoked)
            trace.wp02_hard_facts_handoff_invoked = bool(chain_result.hard_facts_handoff_invoked)
            trace.wp02_membership_persisted = bool(chain_result.membership_persisted)
            trace.extra["wp02_ranking_snapshot_id"] = str(
                (chain_result.ranking_snapshot or {}).get("ranking_snapshot_id") or ""
            )
            trace.extra["wp02"] = {"chain_result": chain_result}

        trace.pretrade_freshness_status = _refresh_pretrade_truth_v1(
            bound=bound,
            transport=pretrade_transport,
            require_collection=config.require_pretrade_collection,
            expected_account_identity=config.expected_account_identity,
        )
        trace.pretrade_truth_refreshed = True

        if net_reversal_booking_only:
            trace.terminal_disposition = NET_REVERSAL_BOOKING_CONFIRMED
            return StandingSupervisorRunResultV1(
                ok=True,
                run_id=run_id,
                trace=trace,
                recovery=recovery,
                policy_result=None,
                owner_go_consumed=False,
                authority_invariants_ok=auth_proof.ok,
            )

        policy_result = run_policy_governed_persistent_natural_enter_live_c1_continuous_run_v1(
            authorization=authorization,
            origin_main_sha=origin_main_sha,
            lane_state_root=config.lane_state_root,
            bound=bound,
            g17_producers=g17_producers,
            observation_source=observation_source,
            evidence_root=config.evidence_root,
            f1_m9_cycle_evaluator=f1_m9_cycle_evaluator,
            repo_root=root,
            lock_root=config.lock_root,
            time_fn=time_fn,
            sleep_fn=sleep_fn,
            fresh_pretrade_get_transport=pretrade_transport,
            cap24_productivity_root=config.cap24_productivity_root,
            portfolio_budget_host=budget_host,
            **(
                {"occupied_mark_proof_root": occupied_mark_proof_root}
                if occupied_mark_proof_root is not None
                else {}
            ),
            cancel_requested=cancel_requested,
        )
        owner_go_consumed = (
            config.evidence_root / "bounded_continuous_run_owner_go_consume_v1.json"
        ).is_file()
        orch = policy_result.orchestrator_result
        if orch.post_count or orch.permit_created or orch.external_effect_count:
            raise StandingSupervisorError("POST_COUNT_NONZERO", str(orch.post_count))
        if policy_result.post_allowed or policy_result.external_effect_authorized:
            raise StandingSupervisorError("POLICY_RESULT_EXTERNAL_EFFECT_LEAK")
        trace.governed_cycle_count = int(orch.cycles_completed)
        trace.accepted_c1_count = int(orch.accepted_c1_count)
        if occupied_mark_proof_root is not None:
            mark_count = sum(
                record.mark_venue_event_time is not None for record in orch.cycle_records
            )
            trace.extra["occupied_mark_cycle_count"] = mark_count
            if trace.accepted_c1_count != 0 or mark_count != trace.governed_cycle_count:
                raise StandingSupervisorError("OCCUPIED_MARK_CYCLE_COUNT_MISMATCH")
        elif trace.accepted_c1_count != trace.governed_cycle_count:
            raise StandingSupervisorError(
                "C1_CYCLE_COUNT_MISMATCH",
                f"{trace.accepted_c1_count}!={trace.governed_cycle_count}",
            )
        if (
            net_reversal_post_port is not None
            and owner_go_consumed
            and orch.disposition == DISPOSITION_FAIL_CLOSED
            and orch.reason_code == "DIRECT_REVERSAL_EXECUTION_ADMISSION_REQUIRED"
            and orch.cycle_records
            and (cancel_requested is None or not cancel_requested())
        ):
            from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_baseline_v1 import (
                EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
            )
            from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
                CurrentPostNetReversalContextV1,
            )
            from src.ops.full_core_live_path_composition_root_v1.current_productive_one_shot_fresh_envelope_permit_mint_durable_consume_and_post_join_v1 import (
                execute_authenticated_net_reversal_post_v1,
            )
            from src.ops.full_core_live_path_composition_root_v1.current_productive_shared_post_owner_authority_v1 import (
                PostOwnerGrantV1,
                SharedPostOwnerAuthorizationV1,
            )

            terminal = orch.cycle_records[-1]
            post = terminal.net_reversal_post_context
            if (
                type(post) is not CurrentPostNetReversalContextV1
                or post.recovery.host is not budget_host
                or budget_host.repository_sha != origin_main_sha
                or post.lane_pair[1] != bound
                or post.reversal != terminal.position_management_reversal
            ):
                raise StandingSupervisorError("N1_NET_REVERSAL_ORIGINAL_POST_CONTEXT_REQUIRED")
            grant = net_reversal_post_port.ready_authorization(post.envelope)
            if grant is not None and (cancel_requested is None or not cancel_requested()):
                if (
                    type(grant) is not SharedPostOwnerAuthorizationV1
                    or type(grant.grant) is not PostOwnerGrantV1
                    or grant.grant.envelope_digest != post.envelope.envelope_digest
                ):
                    raise StandingSupervisorError("N1_NET_REVERSAL_POST_GRANT_ENVELOPE_MISMATCH")
                net_reversal_post = execute_authenticated_net_reversal_post_v1(
                    lane_pair=post.lane_pair,
                    recovery=post.recovery,
                    authenticated_entry=post.authenticated_entry,
                    authorization=grant,
                    baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
                    perform_real_venue_post=True,
                    k1_backend=net_reversal_post_port.k1_backend,
                    opener_factory=net_reversal_post_port.opener_factory,
                    execution_integrity_backend=net_reversal_post_port.execution_integrity_backend,
                )
                trace.extra["net_reversal_post"] = {
                    "envelope_digest": post.envelope.envelope_digest,
                    "slot_id": post.reversal.episode.lane_id,
                    "reservation_id": post.reversal.old_reservation_id,
                    "outcome_phase": net_reversal_post.outcome_phase,
                    "unknown_outcome": net_reversal_post.unknown_outcome,
                }
    except (PersistentNaturalEnterConvergenceError, ExecutionIncidentHaltV1) as exc:
        raise StandingSupervisorError(exc.reason_code, exc.detail) from exc
    finally:
        if budget_host is not None:
            budget_state = (
                budget_host.owner.budget_state_v1() if budget_host.owner is not None else None
            )
            trace.extra["portfolio_budget_host"] = {
                "durable_root": str(budget_host.root),
                "owner_opened": budget_host.owner is not None,
                "active_reservation_sum": str(budget_host.owner.active_sum_v1())
                if budget_host.owner is not None
                else "UNKNOWN",
                "recovery_required_before_close": budget_state.recovery_required
                if budget_state is not None
                else True,
                "transport_retry_count": budget_host.transport_retry_count,
                "venue_fill_integrated": False,
            }
            budget_host.close()

    orch = policy_result.orchestrator_result
    trace.terminal_disposition = str(orch.disposition)
    trace.post_count = int(orch.post_count)
    trace.continuous_admission_granted = all(
        item.continuous_admission_granted for item in policy_result.iteration_evidence
    )
    if policy_result.iteration_evidence:
        trace.continuous_admission_reasons = policy_result.iteration_evidence[0].reason_codes

    if net_reversal_post is not None:
        trace.post_count = int(net_reversal_post.post_attempted)
        trace.terminal_disposition = "NET_REVERSAL_RECONCILIATION_REQUIRED"

    ok = (
        trace.observation_recovery_completed
        and trace.public_supply_refreshed
        and trace.pretrade_truth_refreshed
        and owner_go_consumed
        and net_reversal_post is None
        and trace.post_count == 0
        and trace.terminal_disposition
        not in {DISPOSITION_FAIL_CLOSED, DISPOSITION_STALL, DISPOSITION_CANCELLED}
    )
    return StandingSupervisorRunResultV1(
        ok=ok,
        run_id=run_id,
        trace=trace,
        recovery=recovery,
        policy_result=policy_result,
        owner_go_consumed=owner_go_consumed,
        authority_invariants_ok=auth_proof.ok,
        net_reversal_post=net_reversal_post,
    )


__all__ = [
    "OccupiedNetReversalPostPortV1",
    "StandingSupervisorConfigV1",
    "StandingSupervisorRunResultV1",
    "assert_supervisor_authority_boundary_v1",
    "run_n1_standing_pre_external_supervisor_v1",
]
