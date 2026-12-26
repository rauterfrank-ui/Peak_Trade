"""Wallclock observation session runtime orchestrator (fake-clock / fake-transport)."""

from __future__ import annotations

import json
import os
import platform
import re
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Optional, Set

from src.ops.soph_slot_assignment_v1 import SophSlotSourcesV1

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import LEDGER_FILENAME_DEFAULT
from src.ops.integrated_paper_shadow_observation_session_v1.market_data_policy_v1 import (
    ObservationMarketTickV1,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.constants_v1 import (
    AUTHORIZED_NETWORK_SCOPE,
    AUTHORIZED_VENUE,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.wallclock_v2_gatekeeper_v1 import (
    consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.candidate_observation_v1 import (
    CANDIDATE_COMPONENT_PREFIX,
    I17CandidateHostObservationV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    AUTHORITY_EFFECT_NONE,
    CANONICAL_HOST,
    CANONICAL_INSTRUMENT_ID,
    CAPABILITY_ID,
    DEFAULT_CONSECUTIVE_STALE_BUDGET,
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    DEFAULT_HEARTBEAT_LOSS_SECONDS,
    DEFAULT_MAX_GAP_SECONDS,
    DEFAULT_MAX_RECONNECT_ATTEMPTS,
    DEFAULT_MAX_RECONNECT_WINDOW_SECONDS,
    DEFAULT_MAX_SESSION_DURATION_SECONDS,
    DEFAULT_MAX_STALE_SECONDS,
    DEFAULT_MIN_QUALITY_WINDOW_SECONDS,
    DEFAULT_POLL_INTERVAL_SECONDS,
    DEFAULT_SHUTDOWN_GRACE_SECONDS,
    EXECUTION_CLASS_ANALYTICAL,
    MARKET_TYPE_FUTURES,
    NETWORK_SCOPE,
    PACKAGE_MARKER,
    SESSION_EXECUTION_SCOPE,
    VENUE_OKX,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportError,
    EeaPublicMdTransportV1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.error_classes_v1 import (
    MarketDataBindingErrorV1,
    classify_transport_message_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ETH_I17,
    SOPH_I17,
    require_shadow_preregistration_scope_v1,
    ranked_shadow_scope_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.normalized_market_data_v1 import (
    dual_identity_provenance_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.productive_md_fetch_v1 import (
    fetch_normalized_public_market_data_v1,
    resolve_mapping_with_transport_inventory_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.venue_instrument_mapping_v1 import (
    VenueInstrumentMappingV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.heartbeat_staleness_v1 import (
    HeartbeatTrackerV1,
    StalenessTrackerV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.import_surface_guard_v1 import (
    attest_wallclock_import_surface_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.killstate_runtime_v1 import (
    KillstateRuntimeV1,
    TerminalVerdict,
    classify_terminal_verdict,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
    NetworkBoundaryError,
    validate_request_boundary_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_lock_v1 import (
    SessionLockError,
    SessionLockV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_state_machine_v1 import (
    WallclockSessionState,
    WallclockStateMachineError,
    assert_transition_allowed,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceError,
    WallclockEvidenceWriterV1,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.constants_v2 import (
    AI_LAYER_CAN_OVERRIDE_DECISIONS,
    AI_LAYER_NON_AUTHORITY,
    AI_LAYER_ROLE,
    CAPABILITY_ID as DECISION_ECONOMICS_BRIDGE_CAPABILITY_ID,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.evidence_streams_v2 import (
    append_productive_cycle_evidence_streams_v2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
    verify_full_economic_reconstruction_v2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
    HardenedBridgeSessionStateV2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.wallclock_hardening_binding_v2 import (
    run_hardened_wallclock_bridge_observation_cycle_v2,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
    OperatorGoContractV1,
)
from src.ops.nonlive_mark_timing_v1 import observe_nonlive_mark_v1
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    SessionPreregistrationContractV1,
)


@dataclass
class WallclockRuntimeConfigV1:
    max_session_duration_seconds: int = DEFAULT_MAX_SESSION_DURATION_SECONDS
    poll_interval_seconds: float | None = None
    heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS
    heartbeat_loss_seconds: float = DEFAULT_HEARTBEAT_LOSS_SECONDS
    max_stale_seconds: float = DEFAULT_MAX_STALE_SECONDS
    max_gap_seconds: float = DEFAULT_MAX_GAP_SECONDS
    consecutive_stale_budget: int = DEFAULT_CONSECUTIVE_STALE_BUDGET
    max_reconnect_attempts: int = DEFAULT_MAX_RECONNECT_ATTEMPTS
    max_reconnect_window_seconds: float = DEFAULT_MAX_RECONNECT_WINDOW_SECONDS
    min_quality_window_seconds: int = DEFAULT_MIN_QUALITY_WINDOW_SECONDS
    shutdown_grace_seconds: float = DEFAULT_SHUTDOWN_GRACE_SECONDS
    max_cycles: Optional[int] = None  # test bound; None = duration-driven
    # Default true: WALLCLOCK_FULL_CANONICAL_DECISION_TO_SIMULATED_ECONOMICS_RUNTIME_BRIDGE_HARDENING_V2
    # BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE: bridge-disabled cannot emit full-system PASS evidence.
    decision_economics_bridge_enabled: bool = True
    require_decision_economics_bridge: bool = True
    soph_entry_cost_limit_usdc: Decimal | None = None


@dataclass
class WallclockSessionResultV1:
    terminal_verdict: str
    state: str
    session_id: str
    incomplete: bool
    consumed: bool
    network_opened: bool
    cycle_count: int
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evidence_root: str = ""
    economic_validity_pass: bool = False
    promotion_pass: bool = False
    paper_execution: bool = False
    orders_submitted: bool = False
    credentials_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WallclockSessionRuntimeV1:
    def __init__(
        self,
        *,
        evidence_root: Path,
        transport: EeaPublicMdTransportV1,
        config: WallclockRuntimeConfigV1 | None = None,
        clock_wall: Callable[[], float] | None = None,
        clock_mono: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        repo_root: Path | None = None,
        stop_flag: Optional[Callable[[], bool]] = None,
        candidate_observation: I17CandidateHostObservationV1 | None = None,
        instrument_card_source: Callable[..., Any] | None = None,
        instrument_card_budget_source: Callable[..., Any] | None = None,
        instrument_card_ranking_bound: Any = None,
        instrument_card_selection_root: Path | SophSlotSourcesV1 | None = None,
    ) -> None:
        self.evidence_root = evidence_root
        self.transport = transport
        self.config = config or WallclockRuntimeConfigV1()
        self.clock_wall = clock_wall or time.time
        self.clock_mono = clock_mono or time.monotonic
        self.sleep = sleep or time.sleep
        self.repo_root = repo_root or Path(__file__).resolve().parents[3]
        self.stop_flag = stop_flag or (lambda: False)
        self.candidate_observation = candidate_observation
        self.instrument_card_source = instrument_card_source
        self.instrument_card_budget_source = instrument_card_budget_source
        self.instrument_card_ranking_bound = instrument_card_ranking_bound
        self.instrument_card_selection_root = instrument_card_selection_root
        self.instrument_card_stream = None
        self._card_g17_window = None
        self.state = WallclockSessionState.CREATED
        self.killstate = KillstateRuntimeV1()
        self.writer = WallclockEvidenceWriterV1(evidence_root=evidence_root)
        self.lock: SessionLockV1 | None = None
        self.consumed = False
        self.network_opened = False
        self.cycle_count = 0
        self.accepted_ticks = 0
        self.sequence = 0
        self._shadow_booking_checkpoint: tuple[Path, str] | None = None
        self.reconnect_attempts = 0
        self.reconnect_window_start: float | None = None
        self.venue_mapping: VenueInstrumentMappingV1 | None = None
        self.quality_fail = False
        self.blockers: list[str] = []
        self.started_wall = 0.0
        self.started_mono = 0.0
        self.bridge_state = HardenedBridgeSessionStateV2(instrument_id=CANONICAL_INSTRUMENT_ID)
        self.session_id: str = ""
        self._session_side_effects_allowed = False
        self._o7_live_ohlcv_bridge = None
        self.reconnect_success_count = 0
        self.post_reconnect_continuation_count = 0
        self.post_reconnect_reconciliation_count = 0
        self.stale_gate_activation_count = 0
        self._post_reconnect_reconciliation_required = False
        self._expected_repository_sha = ""
        self._runtime_overrides: dict[str, Any] = {}
        self._governed_stale_data_control: Any = None
        self.natural_transport_fault_count = 0
        self.last_retry_after_raw: str | None = None
        self.last_retry_after_parsed_seconds: float | None = None
        self.last_backoff_source: str | None = None
        self.last_backoff_seconds: float | None = None
        self._confirmation_advance_count_at_reconnect = 0
        self._fill_count_at_reconnect = 0
        self.duplicate_confirmation_advance_detected = False
        self.duplicate_fill_detected = False

    def _init_o7_live_ohlcv_bridge_v1(
        self,
        *,
        session_id: str,
        repository_sha: str,
        config_digest: str,
        state_root: Path,
    ) -> None:
        """Initialize the optional PSO→O4→O5 bridge using the checked path."""
        from src.ops.canonical_public_md_and_ohlcv_transport_reconciliation_v1.pso_to_o4_o5_live_bridge_v1 import (
            PsoToO4O5LiveBridgeV1,
        )

        self._o7_live_ohlcv_bridge = PsoToO4O5LiveBridgeV1(
            session_id=session_id,
            repository_sha=repository_sha,
            config_digest=config_digest,
            state_root=state_root,
        )

    def _transition(self, to_state: WallclockSessionState) -> None:
        assert_transition_allowed(from_state=self.state, to_state=to_state)
        self.state = to_state

    def _fault_origin_for_message_v1(self, message: str) -> str:
        from src.ops.phase_9_2_productive_public_md_rate_limit_reconnect_wallclock_binding_v1.governed_injected_transport_fault_v1 import (  # noqa: E501
            FAULT_ORIGIN_GOVERNED,
            FAULT_ORIGIN_NATURAL,
        )

        if FAULT_ORIGIN_GOVERNED in str(message or ""):
            return FAULT_ORIGIN_GOVERNED
        return FAULT_ORIGIN_NATURAL

    def _dispatch_reconnectable_transport_error_v1(
        self,
        *,
        msg: str,
        session_id: str,
        now_mono: float,
    ) -> Literal["continue", "abort"]:
        """Single productive Session-Reconnect-Owner for transient transport failures.

        Direct dispatch (no sibling-except reraise). Callers must not ``raise`` an
        ``EeaPublicMdTransportError`` from inside ``except MarketDataBindingErrorV1``
        expecting a sibling ``except EeaPublicMdTransportError`` to catch it —
        Python does not re-enter sibling handlers for a newly raised exception.
        """
        if "ABORT_CREDENTIAL_OR_AUTH_SURFACE" in msg:
            self._abort("ABORT_CREDENTIAL_OR_AUTH_SURFACE", msg)
            return "abort"
        if "HTTP_429_BUDGET_EXCEEDED" in msg or "RATE_LIMIT_SESSION_BUDGET_EXCEEDED" in msg:
            self._abort("HTTP_429_BUDGET_EXCEEDED", msg)
            return "abort"
        err_cls, reconnectable = classify_transport_message_v1(msg)
        fault_origin = self._fault_origin_for_message_v1(msg)
        if "GOVERNED_INJECTED_TRANSPORT_FAULT" not in msg and "RATE_LIMIT" not in msg:
            self.natural_transport_fault_count += 1
        if not reconnectable:
            self._abort(err_cls, msg)
            return "abort"
        # reconnect path — transient transport failures only
        if self.state == WallclockSessionState.RUNNING:
            self._transition(WallclockSessionState.RECONNECTING)
        if self.reconnect_window_start is None:
            self.reconnect_window_start = now_mono
        self.reconnect_attempts += 1
        self.writer.append_event(
            "reconnect_events.jsonl",
            {
                "attempt": self.reconnect_attempts,
                "error": msg,
                "error_class": err_cls,
                "reconnectable": True,
                "fault_origin": fault_origin,
                "mono_ts": now_mono,
                "session_id": session_id,
            },
        )
        self.writer.append_event(
            "connectivity_events.jsonl",
            {
                "event": "transport_disconnect",
                "fault_origin": fault_origin,
                "error": msg,
                "error_class": err_cls,
                "mono_ts": now_mono,
                "session_id": session_id,
            },
        )
        if self.reconnect_attempts > self.config.max_reconnect_attempts:
            self._abort("RECONNECT_BUDGET_EXCEEDED", msg)
            return "abort"
        if now_mono - self.reconnect_window_start > self.config.max_reconnect_window_seconds:
            self._abort("RECONNECT_BUDGET_EXCEEDED", "window")
            return "abort"
        delay = 0.001
        is_dns = "DNS_RESOLUTION_FAILED:" in msg and "GOVERNED_INJECTED" not in msg
        if is_dns:
            # DNS can fail synchronously. Space retries within the existing
            # monotonic budget. A wakeup is not proof of recovered market data.
            remaining = self.config.max_reconnect_window_seconds - (
                self.clock_mono() - self.reconnect_window_start
            )
            if remaining <= 0:
                self._abort("RECONNECT_BUDGET_EXCEEDED", "window")
                return "abort"
            delay = min(remaining, 2 ** min(self.reconnect_attempts - 1, 3))
            self.writer.append_event(
                "connectivity_events.jsonl",
                dict(
                    event="dns_retry_wait",
                    attempt=self.reconnect_attempts,
                    session_id=session_id,
                    delay_seconds=delay,
                ),
            )
        self.sleep(delay)
        if is_dns and (
            self.clock_mono() - self.reconnect_window_start
            >= self.config.max_reconnect_window_seconds
        ):
            self._abort("RECONNECT_BUDGET_EXCEEDED", "window")
            return "abort"
        if self.state == WallclockSessionState.RECONNECTING:
            self._transition(WallclockSessionState.RUNNING)
            self.reconnect_success_count += 1
            checkpoint = self.bridge_state.slot4_pre_tick_checkpoint
            with checkpoint.changing("RECONNECT") if checkpoint is not None else nullcontext():
                self._post_reconnect_reconciliation_required = True
            self.writer.append_event(
                "connectivity_events.jsonl",
                {
                    "event": "transport_reconnect_success",
                    "fault_origin": fault_origin,
                    "attempt": self.reconnect_attempts,
                    "session_id": session_id,
                    "mono_ts": self.clock_mono(),
                },
            )
        return "continue"

    def _transport_message_for_reconnectable_mdb_v1(self, exc: MarketDataBindingErrorV1) -> str:
        """Derive transport message for reconnect owner without sibling-except reraise."""
        cause = exc.__cause__
        if isinstance(cause, EeaPublicMdTransportError):
            return str(cause)
        return str(EeaPublicMdTransportError(str(exc)))

    def _retain_shadow_booking_v1(self, ranked_slot, session_id, cycle, now_wall):
        from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
            immutable_json_v1,
        )
        from src.ops.ranked_shadow_entry_selection_v1 import observe_ranked_shadow_positions_v1

        # A completed booking establishes the expected inventory before any outage.
        # Each session owns its evidence root and each booking its own baseline.
        truth = observe_ranked_shadow_positions_v1(
            self.bridge_state, ranked_slot, session_id=session_id, now=now_wall
        )
        root = self.evidence_root / "shadow_booking_reconciliation" / str(cycle["cycle_index"])
        immutable_json_v1(root / "booked.json", truth.to_dict())
        self._shadow_booking_checkpoint = root, truth.digest()

    def _run_post_reconnect_reconciliation_before_alpha_v1(
        self,
        *,
        session_id: str,
        now_wall: float,
        ranked_slot=None,
    ) -> bool:
        """Reuse Cap-1.1 productive reconciliation owner after reconnect; fail-closed."""
        from src.ops.productive_reconciliation_runtime_binding_v1 import (
            run_productive_reconciliation_startup_gate_v1,
        )

        if ranked_slot is not None:
            from src.ops.ranked_shadow_entry_selection_v1 import observe_ranked_shadow_positions_v1

            try:
                observed = observe_ranked_shadow_positions_v1(
                    self.bridge_state, ranked_slot, session_id=session_id, now=now_wall
                )
            except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as exc:
                self.blockers.append(f"SHADOW_POSITION_OBSERVATION_INVALID:{exc}")
                return False
        else:
            observed = self._legacy_reconnect_portfolio_v1(now_wall)
        recon_root = self.evidence_root / "post_reconnect_reconciliation"
        canonical_root = recon_root
        booking = self._shadow_booking_checkpoint
        if booking is not None:
            from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
                immutable_json_v1,
            )
            from src.ops.productive_reconciliation_runtime_binding_v1.constants_v1 import (
                PORTFOLIO_STATE_FILENAME,
            )
            from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
                snapshot_from_payload,
                read_verified_portfolio_v1,
                persist_reconciliation_bundle_atomic,
            )
            from src.ops.productive_reconciliation_runtime_binding_v1.single_writer_v1 import (
                ProductivePortfolioSingleWriterV1,
            )

            booking_root, booking_digest = booking
            expected = snapshot_from_payload(
                json.loads((booking_root / "booked.json").read_bytes())
            )

            def inventory(snapshot):
                return [(p.instrument_id, p.signed_quantity, p.side) for p in snapshot.positions]

            if expected.digest() != booking_digest or inventory(expected) != inventory(observed):
                self.blockers.append("SHADOW_BOOKED_INVENTORY_MISMATCH")
                return False
            recon_root = booking_root / f"reconnect-{self.sequence}"
            immutable_json_v1(recon_root / PORTFOLIO_STATE_FILENAME, expected.to_dict())
        gate = run_productive_reconciliation_startup_gate_v1(
            state_root=recon_root,
            require_persisted_present=booking is not None,
            observed=observed,
            session_id=session_id,
            repository_sha=str(self._expected_repository_sha or "UNKNOWN"),
            now_unix=now_wall,
        )
        if booking is not None and gate.ok and gate.alpha_enabled:
            # Keep the canonical reconciliation readback for closeout consumers.
            revision = str(self._expected_repository_sha or "UNKNOWN")
            result, _ = read_verified_portfolio_v1(revision, recon_root)
            owner = ProductivePortfolioSingleWriterV1(canonical_root, session_id=session_id)
            owner.acquire(now_unix=now_wall)
            try:
                if any(p != owner.lock_path for p in canonical_root.iterdir()):
                    read_verified_portfolio_v1(revision, canonical_root)
                persist_reconciliation_bundle_atomic(
                    state_root=canonical_root,
                    writer=owner,
                    portfolio=result,
                    evidence=gate.evidence,
                )
            finally:
                owner.release()
        if (
            ranked_slot is not None
            and self.bridge_state.venue_instrument_id == "PIEVERSE-USDT-SWAP"
        ):
            from src.ops.ranked_shadow_slot4_rotation_v1 import retain_slot4_observation_v1

            retain_slot4_observation_v1(self.bridge_state, ranked_slot, observed, "reconnect")
        self.post_reconnect_reconciliation_count += 1
        self.writer.append_event(
            "runtime_events.jsonl",
            {
                "event": "post_reconnect_reconciliation_before_alpha",
                "session_id": session_id,
                "ok": bool(gate.ok),
                "alpha_enabled": bool(gate.alpha_enabled),
                "classification": str(getattr(gate.classification, "value", gate.classification)),
                "reconciliation_before_alpha": True,
            },
        )
        if not bool(gate.ok) or not bool(gate.alpha_enabled):
            self.blockers.append("POST_RECONNECT_RECONCILIATION_FAILED")
            return False
        return True

    def _legacy_reconnect_portfolio_v1(self, now_wall):
        from src.ops.productive_reconciliation_runtime_binding_v1 import (
            PortfolioTruthSnapshotV1,
            PositionTruthV1,
        )

        positions: list[PositionTruthV1] = []
        try:
            snap = self.bridge_state.portfolio.snapshot()
            pos = snap.get("position") if isinstance(snap, dict) else None
            if isinstance(pos, dict) and pos.get("instrument_id"):
                positions.append(
                    PositionTruthV1.from_signed(
                        instrument_id=str(pos.get("instrument_id")),
                        signed_quantity=Decimal(str(pos.get("signed_quantity") or "0")),
                        source_id="post_reconnect_observed",
                        mark_price=(
                            None
                            if pos.get("mark_price") is None
                            else Decimal(str(pos.get("mark_price")))
                        ),
                        event_time_unix=now_wall,
                        wall_time_unix=now_wall,
                    )
                )
        except Exception:  # noqa: BLE001
            positions = []

        return PortfolioTruthSnapshotV1(
            positions=tuple(positions),
            cash=None,
            source_id="post_reconnect_observed",
            event_time_unix=now_wall,
            wall_time_unix=now_wall,
            missing=False,
        )

    def _seal_transport_telemetry_v1(self, *, session_id: str) -> None:
        from src.ops.phase_9_2_productive_public_md_rate_limit_reconnect_wallclock_binding_v1.governed_injected_transport_fault_v1 import (  # noqa: E501
            FAULT_ORIGIN_GOVERNED,
            build_transport_telemetry_document_v1,
            extract_wrapper_telemetry_v1,
        )

        if (self.evidence_root / "transport_telemetry.json").exists():
            return
        wrapper_tel = extract_wrapper_telemetry_v1(getattr(self.transport, "fetcher", None))
        http_429 = int(getattr(self.transport, "http_429_count", 0) or 0)
        # Prefer last Retry-After / backoff from wrapper injection events.
        last_retry_raw = self.last_retry_after_raw
        last_retry_parsed = self.last_retry_after_parsed_seconds
        if wrapper_tel is not None:
            for ev in wrapper_tel.events:
                if ev.get("kind") == "HTTP_429":
                    last_retry_raw = ev.get("retry_after_raw")
                    last_retry_parsed = ev.get("retry_after_parsed_seconds")
        # Retry-After scheduled sleep is the rate-limit backoff path; keep
        # backoff evidence when last_backoff_* was never mirrored onto session.
        last_backoff_source = self.last_backoff_source
        last_backoff_seconds = self.last_backoff_seconds
        if last_backoff_source is None and last_retry_parsed is not None:
            last_backoff_source = "retry_after"
            last_backoff_seconds = float(last_retry_parsed)
        doc = build_transport_telemetry_document_v1(
            session_id=session_id,
            transport_http_429_count=http_429,
            transport_events=list(getattr(self.transport, "events", []) or []),
            wrapper_telemetry=wrapper_tel,
            reconnect_attempt_count=int(self.reconnect_attempts),
            reconnect_success_count=int(self.reconnect_success_count),
            post_reconnect_continuation_count=int(self.post_reconnect_continuation_count),
            post_reconnect_reconciliation_count=int(self.post_reconnect_reconciliation_count),
            stale_gate_activation_count=int(self.stale_gate_activation_count),
            # Authoritative transport counter is the typed rate-limit source here;
            # Step-4 verifier also re-runs compute_rate_limit_event_count_v1 on evidence.
            rate_limit_event_count=http_429,
            natural_transport_fault_count=int(self.natural_transport_fault_count),
            last_retry_after_raw=last_retry_raw,
            last_retry_after_parsed_seconds=last_retry_parsed,
            last_backoff_source=last_backoff_source,
            last_backoff_seconds=last_backoff_seconds,
        )
        if wrapper_tel is not None and any(
            str(e.get("fault_origin")) == FAULT_ORIGIN_GOVERNED for e in wrapper_tel.events
        ):
            doc["GOVERNED_INJECTED_TRANSPORT_FAULT_USED"] = True
        self.writer.write_immutable_json("transport_telemetry.json", doc)

    def _initialize_ranked_shadow_account(self, slot):
        state = HardenedBridgeSessionStateV2(
            instrument_id=slot.instrument.canonical_instrument_id,
            venue_instrument_id=slot.instrument.venue_native_inst_id,
            session_id=self.session_id,
        )
        portfolio = state.portfolio
        state.portfolio = portfolio.from_params(
            replace(portfolio.model.params, linear_futures_collateral=True)
        )
        if slot.lane_id == "LANE_4":
            from src.ops.ranked_shadow_slot4_pre_tick_v1 import Slot4PreTickCheckpointV1

            state.slot4_pre_tick_checkpoint = Slot4PreTickCheckpointV1(self, slot, state)
        self.bridge_state = state

    def _abort(self, trigger: str, detail: str = "") -> None:
        checkpoint = self.bridge_state.slot4_pre_tick_checkpoint
        if checkpoint is not None:
            try:
                checkpoint.begin("KILLSTATE")
            except (OSError, RuntimeError, ValueError) as exc:
                # Losing the writer or an unfinished change must never suppress a kill.
                self.blockers.append(f"SHADOW_SLOT4_CHECKPOINT_UNAVAILABLE:{exc}")
                checkpoint = None
        self.killstate.raise_killstate(
            trigger=trigger,
            detail=detail,
            mono_ts=self.clock_mono(),
            wall_ts=self.clock_wall(),
        )
        if checkpoint is not None:
            try:
                checkpoint.finish("KILLSTATE")
            except (OSError, RuntimeError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                self.blockers.append(f"SHADOW_SLOT4_CHECKPOINT_UNAVAILABLE:{exc}")
        try:
            self.writer.append_event(
                "killstate_events.jsonl",
                self.killstate.events[-1].to_dict(),
            )
        except Exception:
            pass
        if self.state not in {
            WallclockSessionState.ABORTED,
            WallclockSessionState.KILLSTATE,
            WallclockSessionState.INVALID,
        }:
            try:
                if self.state in {
                    WallclockSessionState.RUNNING,
                    WallclockSessionState.RECONNECTING,
                    WallclockSessionState.STARTING,
                    WallclockSessionState.STOPPING,
                }:
                    if self.state != WallclockSessionState.STOPPING:
                        try:
                            self._transition(WallclockSessionState.STOPPING)
                        except WallclockStateMachineError:
                            pass
                target = (
                    WallclockSessionState.KILLSTATE
                    if trigger
                    in {
                        "STALE_DATA",
                        "FORBIDDEN_ENDPOINT",
                        "ORDER_SURFACE_REACHED",
                        "EVIDENCE_TAMPER",
                        "IMPORT_GUARD_BREACH",
                    }
                    else WallclockSessionState.ABORTED
                )
                try:
                    self._transition(target)
                except WallclockStateMachineError:
                    self.state = target
            except Exception:
                self.state = WallclockSessionState.ABORTED

    def run(
        self,
        *,
        prereg: SessionPreregistrationContractV1,
        go: OperatorGoContractV1,
        confirm_token: str,
        artifact_path: Path,
        expected_repository_sha: str,
        fingerprint_ledger_path: Path,
        known_session_ids: Optional[Set[str]] = None,
        config_snapshot: Optional[Mapping[str, Any]] = None,
        runtime_overrides: Optional[Mapping[str, Any]] = None,
        cli_overrides: Optional[Mapping[str, Any]] = None,
        env_overrides: Optional[Mapping[str, Any]] = None,
        defaults: Optional[Mapping[str, Any]] = None,
        config_files: Optional[Mapping[str, str]] = None,
        artifact: Any = None,
    ) -> WallclockSessionResultV1:
        session_id = go.session_id
        self.session_id = session_id
        self._expected_repository_sha = str(expected_repository_sha)
        # Optional governed stale-data control (Step-6). Default absent/disabled.
        # Duck-typed: must expose resolve_receive_ts_v1(wall_now=, natural_receive_ts=).
        # Must not fabricate observation payloads. Step-4 transport fault remains separate.
        self._runtime_overrides = dict(runtime_overrides or {})
        self._governed_stale_data_control = self._runtime_overrides.get(
            "governed_stale_data_control"
        )
        # Fail-closed: V1 artifact objects are never accepted for productive start.
        if artifact is not None:
            self.state = WallclockSessionState.INVALID
            self.blockers.append("AUTHORIZATION_SCHEMA_REJECTED_LEGACY")
            return self._finalize_result(
                session_id=session_id,
                incomplete=False,
                force_verdict=TerminalVerdict.ABORT,
            )

        # Import surface preflight (read-only AST; no evidence mkdir / no consume).
        import_att = attest_wallclock_import_surface_v1(repo_root=self.repo_root)
        if not import_att.ok:
            self.state = WallclockSessionState.INVALID
            self.blockers.extend(import_att.blockers)
            return self._finalize_result(
                session_id=session_id,
                incomplete=False,
                force_verdict=TerminalVerdict.ABORT,
            )

        o7_state_root, o7_blocker = preflight_o7_state_root_v1()
        if o7_blocker is not None:
            self.state = WallclockSessionState.INVALID
            self.blockers.append(o7_blocker)
            return self._finalize_result(
                session_id=session_id,
                incomplete=False,
                force_verdict=TerminalVerdict.ABORT,
            )

        try:
            instrument = require_shadow_preregistration_scope_v1(prereg)
            from src.ops.soph_shadow_capital_risk_binding_v1 import (
                parse_soph_entry_cost_limit_usdc_v1,
            )

            entry_limit = parse_soph_entry_cost_limit_usdc_v1(
                self.config.soph_entry_cost_limit_usdc
            )
            ranked_slot = None
            if instrument.instrument_type == "SWAP" or ranked_shadow_scope_v1() is not None:
                from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1

                restart = getattr(self.transport, "ranked_shadow_restart", None)
                profile_session = (
                    restart.profile_session(session_id)
                    if restart is not None and instrument.native_id == "CSOPSKHYNIX2L-USDT-SWAP"
                    else session_id
                )
                ranked_slot = read_ranked_shadow_profile_v1(
                    self.instrument_card_selection_root, instrument, profile_session
                )
                binding = ranked_shadow_scope_v1()
                if ranked_slot.global_assignment and (
                    binding is None or ranked_slot.reference() != binding.assignment.reference()
                ):
                    raise ValueError("I17_RANKED_SHADOW_N5_SOURCE_REQUIRED")
                if (
                    entry_limit is not None
                    or self.instrument_card_source is not None
                    or self.instrument_card_ranking_bound is not None
                ):
                    raise ValueError("I17_SWAP_OBSERVATION_SCOPE_MISMATCH")
            slot_assignment = None
            if isinstance(self.instrument_card_selection_root, SophSlotSourcesV1):
                if instrument != SOPH_I17:
                    raise ValueError("I17_CARD_SOPH_LANE_SOURCE_CONFLICT")
                slot_assignment = self.instrument_card_selection_root.inspect(
                    expected_repository_sha
                )
                slot_assignment.entry_binding(self.instrument_card_ranking_bound)
            if entry_limit is not None and instrument != SOPH_I17:
                raise ValueError("SOPH_SHADOW_ENTRY_COST_LIMIT_FOREIGN_INSTRUMENT")
            if (
                tuple(go.instrument_allowlist) != (instrument.native_id,)
                or self.transport.venue_instrument_id != instrument.native_id
            ):
                raise ValueError("I17_SHADOW_INSTRUMENT_SCOPE_MISMATCH")
            if self.candidate_observation is not None:
                if instrument != ETH_I17:
                    raise ValueError("I17_CANDIDATE_INSTRUMENT_SCOPE_MISMATCH")
                self.candidate_observation.bind(
                    prereg, evidence_root=self.evidence_root, repo_root=self.repo_root
                )
            elif self.transport.candidate_last or any(
                identity.startswith(CANDIDATE_COMPONENT_PREFIX)
                for identity in prereg.strategy_component_identities
            ):
                raise ValueError("I17_CANDIDATE_HOST_OBSERVATION_REQUIRED")
        except (OSError, RuntimeError, ValueError) as exc:
            self.state = WallclockSessionState.INVALID
            self.blockers.append(str(exc))
            return self._finalize_result(
                session_id=session_id,
                incomplete=False,
                force_verdict=TerminalVerdict.ABORT,
            )

        # Atomic canonical v2 consumption BEFORE any session lock / evidence / transport.
        consumption = consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1(
            prereg=prereg,
            go=go,
            confirm_token=confirm_token,
            evidence_writer=self.writer,
            artifact_path=artifact_path,
            now_unix=self.clock_wall(),
            expected_repository_sha=expected_repository_sha,
            fingerprint_ledger_path=fingerprint_ledger_path,
            known_session_ids=known_session_ids,
            runtime_overrides=runtime_overrides,
            cli_overrides=cli_overrides,
            env_overrides=env_overrides,
            defaults=defaults,
            config_files=config_files,
            expected_venue=AUTHORIZED_VENUE,
            expected_network_scope=AUTHORIZED_NETWORK_SCOPE,
        )
        if not consumption.ok or not consumption.transport_open_allowed:
            self.state = WallclockSessionState.INVALID
            self.blockers.extend(consumption.blockers)
            return self._finalize_result(
                session_id=session_id,
                incomplete=False,
                force_verdict=TerminalVerdict.ABORT,
            )

        # Side effects allowed only after successful atomic consumption.
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self.writer.ensure_append_files()
        self._session_side_effects_allowed = True

        self.consumed = True
        try:
            self._transition(WallclockSessionState.CONSUMED)
        except WallclockStateMachineError as exc:
            self._abort("ABORT_AFTER_CONSUMPTION", str(exc))
            return self._finalize_result(session_id=session_id, incomplete=True)

        shadow_restart = getattr(self.transport, "ranked_shadow_restart", None)
        if shadow_restart is not None:
            if (
                ranked_slot is None
                or o7_state_root is not None
                or self.candidate_observation is not None
            ):
                raise ValueError("SHADOW_RESTART_OBSERVER_ONLY")
            prereg, go = shadow_restart.bind(self, ranked_slot, prereg, go)
            if shadow_restart.logical_slot is not None:
                ranked_slot = shadow_restart.logical_slot
            session_id = self.session_id = go.session_id

        if o7_state_root is not None:
            self._init_o7_live_ohlcv_bridge_v1(
                session_id=session_id,
                repository_sha=str(expected_repository_sha),
                config_digest=str(
                    os.environ.get("PEAK_TRADE_CONFIG_DIGEST")
                    or (config_snapshot or {}).get("config_digest")
                    or "unspecified_config_digest"
                ),
                state_root=o7_state_root,
            )

        # Write remaining immutable snapshots.
        try:
            self.writer.write_immutable_json(
                "config_snapshot.json",
                dict(config_snapshot or {"schema": "wallclock_runtime_v1"}),
            )
            self.writer.write_immutable_json(
                "runtime_env_fingerprint.json",
                {
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                    "no_secrets": True,
                },
            )
        except WallclockEvidenceError as exc:
            self._abort("EVIDENCE_SINK_FAILURE", str(exc))
            return self._finalize_result(session_id=session_id, incomplete=True)

        # Lock
        self.lock = SessionLockV1(
            lock_path=self.evidence_root / "session.lock",
            session_id=session_id,
            owner=CAPABILITY_ID,
        )
        try:
            self.lock.acquire()
            self._transition(WallclockSessionState.LOCKED)
        except (SessionLockError, WallclockStateMachineError) as exc:
            self._abort("ABORT_DUPLICATE_SESSION", str(exc))
            return self._finalize_result(session_id=session_id, incomplete=True)

        # Open transport only after consume + lock; resolve venue mapping before MD loop.
        try:
            self._transition(WallclockSessionState.STARTING)
            from src.ops.ranked_shadow_ws_v1 import current_stream

            shadow_ws = current_stream()
            if shadow_ws is not None and (
                ranked_slot is None
                or not shadow_ws.matches(ranked_slot, session_id)
                or shadow_ws.bound.session != session_id
                or shadow_ws.bound is not ranked_shadow_scope_v1()
            ):
                raise ValueError(f"SLOT{shadow_ws.number}_WS_SCOPE_MISMATCH")
            self.transport.open()
            self.network_opened = True
            self.writer.append_event(
                "connectivity_events.jsonl",
                {"event": "transport_opened", "host": CANONICAL_HOST},
            )
            ranked_entry = None
            if ranked_slot is not None:
                from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowFirstPurchaseV1
                from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
                    load_slot_entry_budget_v1,
                )

                inventory = self.transport.fetch_instruments(
                    venue_instrument_id=instrument.native_id, inst_type=instrument.instrument_type
                )
                if shadow_ws:
                    shadow_ws.bind_inventory(inventory.payload)
                ranked_entry = RankedShadowFirstPurchaseV1(
                    config=self.instrument_card_selection_root,
                    assignment=ranked_slot,
                    inventory=inventory.payload,
                    policy=load_slot_entry_budget_v1(
                        self.repo_root
                        / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"
                    ),
                    reconciliation_root=self.evidence_root.parent
                    / "entry-reconciliation"
                    / session_id,
                    card_stream_root=self.evidence_root.parent
                    / "instrument-card-stream"
                    / session_id,
                    transport=self.transport,
                    clock=self.clock_wall,
                )
            self.venue_mapping = resolve_mapping_with_transport_inventory_v1(
                transport=self.transport,
                canonical_instrument_id=instrument.canonical_id,
                i17_scope=instrument,
                **({"instruments_payload": ranked_entry.inventory} if ranked_entry else {}),
            )
            if ranked_slot is not None:
                self._initialize_ranked_shadow_account(ranked_slot)
            elif instrument != ETH_I17:
                self.bridge_state = HardenedBridgeSessionStateV2(
                    instrument_id=self.venue_mapping.canonical_instrument_id,
                    venue_instrument_id=self.venue_mapping.venue_instrument_id,
                    soph_entry_cost_limit_usdc=entry_limit,
                    soph_selection_root=self.instrument_card_selection_root,
                    soph_cap24_receipt_digest=slot_assignment.cap24.digest
                    if slot_assignment
                    else None,
                    soph_selection_repository_sha=self._expected_repository_sha,
                )
                from src.ops.instrument_card_stream_v1 import (
                    InstrumentCardStreamV1,
                    shadow_budget_source_v1,
                )
                from src.ops.single_selected_future_runtime_binding_v1.models_v1 import (
                    BoundInstrumentV1,
                )
                from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

                bound = BoundInstrumentV1(
                    instrument_id=instrument.canonical_id,
                    venue_native_id=instrument.native_id,
                    selection_id=f"shadow-session:{session_id}",
                    selection_integrity_digest=canonical_digest_v1(
                        dict(
                            session_id=session_id,
                            native=instrument.native_id,
                            canonical=instrument.canonical_id,
                        )
                    ),
                    ranking_snapshot_id="",
                    ranking_integrity_digest="",
                    universe_snapshot_id="",
                    selection_state="EXPLICIT_SINGLE_INSTRUMENT_SHADOW",
                )
                self.instrument_card_stream = InstrumentCardStreamV1(
                    root=self.evidence_root.parent / "instrument-card-stream" / session_id,
                    bound=bound,
                    lane_id=instrument.lane_id,
                    source_mode="SHADOW",
                    session_id=session_id,
                    budget_source=self.instrument_card_budget_source
                    or shadow_budget_source_v1(self.bridge_state, repo=self.repo_root),
                    ranking_bound=self.instrument_card_ranking_bound,
                    slot_assignment=slot_assignment,
                )
            provenance = dual_identity_provenance_v1(mapping=self.venue_mapping)
            self.writer.write_immutable_json(
                "venue_instrument_binding.json",
                {
                    "venue": VENUE_OKX,
                    "market_type": MARKET_TYPE_FUTURES,
                    "canonical_instrument_id": self.venue_mapping.canonical_instrument_id,
                    "instrument_id": self.venue_mapping.canonical_instrument_id,
                    "venue_instrument_id": self.venue_mapping.venue_instrument_id,
                    "instrument_type": self.venue_mapping.instrument_type,
                    "contract_family": self.venue_mapping.contract_family,
                    "settlement_currency": self.venue_mapping.settlement_currency,
                    "mapping_source": self.venue_mapping.mapping_source,
                    "mapping_version": self.venue_mapping.mapping_version,
                    "mapping_digest": self.venue_mapping.mapping_digest,
                    "host": CANONICAL_HOST,
                    "network_scope": NETWORK_SCOPE,
                    "session_execution_scope": SESSION_EXECUTION_SCOPE,
                    **({"lane_id": instrument.lane_id} if instrument.lane_id else {}),
                    **({"n5_assignment": ranked_slot.reference()} if ranked_slot else {}),
                    **(
                        {"ranked_shadow_component": ranked_shadow_scope_v1().component}
                        if ranked_shadow_scope_v1() is not None
                        else {}
                    ),
                    **provenance,
                },
            )
            self.writer.write_immutable_json(
                "session_manifest.json",
                {
                    "capability_id": CAPABILITY_ID,
                    "package_marker": PACKAGE_MARKER,
                    "session_id": session_id,
                    **({"lane_id": instrument.lane_id} if instrument.lane_id else {}),
                    **({"n5_assignment": ranked_slot.reference()} if ranked_slot else {}),
                    **(
                        {"ranked_shadow_component": ranked_shadow_scope_v1().component}
                        if ranked_shadow_scope_v1() is not None
                        else {}
                    ),
                    **({"book_receive_clock": "unix_seconds"} if ranked_slot else {}),
                    "wallclock_session_started": True,
                    "authority_effect": AUTHORITY_EFFECT_NONE,
                    "execution_class": EXECUTION_CLASS_ANALYTICAL,
                    "paper_execution": False,
                    "canonical_instrument_id": self.venue_mapping.canonical_instrument_id,
                    "venue_instrument_id": self.venue_mapping.venue_instrument_id,
                    "mapping_digest": self.venue_mapping.mapping_digest,
                    "mark_price_endpoint": "mark-price"
                    if shadow_ws
                    else "/api/v5/public/mark-price",
                    **(shadow_ws.manifest() if shadow_ws else {}),
                    "mark_price_field": "markPx",
                },
            )
            self._transition(WallclockSessionState.RUNNING)
        except MarketDataBindingErrorV1 as exc:
            self._abort(exc.error_class, str(exc))
            return self._finalize_result(
                session_id=session_id, incomplete=True, ranked_slot=ranked_slot
            )
        except Exception as exc:  # noqa: BLE001
            err_cls, reconnectable = classify_transport_message_v1(str(exc))
            if not reconnectable:
                self._abort(err_cls, str(exc))
            else:
                self._abort("ABORT_AFTER_CONSUMPTION", str(exc))
            return self._finalize_result(
                session_id=session_id, incomplete=True, ranked_slot=ranked_slot
            )

        self.started_wall = self.clock_wall()
        self.started_mono = self.clock_mono()
        self.writer.write_immutable_json(
            "planned_actual_timestamps.json",
            {
                "planned_duration_seconds": go.planned_duration_seconds,
                "started_wall": self.started_wall,
                "earliest_start": prereg.earliest_start,
                "expires_at": go.expires_at,
            },
        )

        heartbeat = HeartbeatTrackerV1(
            interval_seconds=self.config.heartbeat_interval_seconds,
            loss_seconds=self.config.heartbeat_loss_seconds,
        )
        staleness = StalenessTrackerV1(
            max_stale_seconds=self.config.max_stale_seconds,
            consecutive_stale_budget=self.config.consecutive_stale_budget,
        )
        heartbeat.beat(mono_ts=self.clock_mono(), wall_ts=self.clock_wall())
        self.writer.append_event("heartbeat.jsonl", heartbeat.events[-1])

        duration = min(
            int(go.planned_duration_seconds),
            int(self.config.max_session_duration_seconds),
        )
        shadow_capital = None
        if (
            ranked_slot is not None
            and ranked_slot.lane_id == "LANE_1"
            and ranked_slot.global_assignment
            and ranked_slot.independent_shadow_session == session_id
        ):
            from src.ops.shadow_slot1_capital_v1 import FIELD, ShadowSlot1Capital

            shadow_capital = ShadowSlot1Capital(ranked_slot.reference())
        elif (
            ranked_slot is not None
            and ranked_slot.lane_id == "LANE_4"
            and ranked_slot.global_assignment
            and ranked_slot.prepared_slot4_session == session_id
        ):
            from src.ops.shadow_slot4_capital_v1 import FIELD, ShadowSlot4Capital

            shadow_capital = ShadowSlot4Capital(ranked_slot.reference(), session_id)
        if ranked_entry is not None and ranked_entry.assignment.supports_net_reversal(session_id):
            ranked_entry.session_ends_at = self.started_wall + duration
            try:
                admission = ranked_entry.assignment
                if admission.prepared_slot4_session == session_id:
                    from src.ops.ranked_slot_run_source_v1 import read_shadow_entry_admission_v1

                    admission = read_shadow_entry_admission_v1(
                        json.loads(ranked_entry.config.read_bytes()), admission
                    )
                admission.require_current_v1(self.started_wall)
                admission.require_current_v1(ranked_entry.session_ends_at)
            except ValueError as exc:
                self._abort("INVARIANT_VIOLATION", str(exc))
                return self._finalize_result(
                    session_id=session_id, incomplete=True, ranked_slot=ranked_slot
                )
        from src.ops.independent_shadow_clock_v1 import (
            ShadowClock,
            MAXIMUM,
            requested,
            capture_delay,
        )

        fill_clock = None
        if go.planned_duration_seconds == MAXIMUM or requested(session_id):
            if not (
                requested(session_id)
                and duration
                == go.planned_duration_seconds
                == prereg.planned_duration_seconds
                == MAXIMUM
                and shadow_capital is not None
                and ranked_entry is not None
                and shadow_restart is None
                and session_id.startswith("pt-s" + ranked_slot.lane_id[-1] + "-")
                and ranked_entry.assignment.supports_net_reversal(session_id)
                and self.started_wall + MAXIMUM <= min(go.expires_at, prereg.expires_at)
            ):
                self._abort("INVARIANT_VIOLATION", "INDEPENDENT_SHADOW_SCOPE")
                return self._finalize_result(
                    session_id=session_id, incomplete=True, ranked_slot=ranked_slot
                )
            fill_clock = ShadowClock(
                session_id, ranked_slot.lane_id, self.started_wall, self.started_mono
            )
            ranked_entry.session_ends_at = fill_clock.deadline

        def record_skip(tick, reason, review=None):
            if fill_clock is not None:
                from src.ops.independent_shadow_clock_v1 import record_skip_v1

                record_skip_v1(self.writer, fill_clock, tick, reason, review)

        last_tick: ObservationMarketTickV1 | None = None
        last_market_event = None
        ranked_event_prices = set()
        measured_start = None
        scheduled = re.fullmatch(r"scheduled-([1-9][0-9]*)-s([14])", session_id)
        recovery_clock = bool(
            scheduled
            and int(scheduled[1]) < 1 << 52
            and duration == go.planned_duration_seconds == 7200
            and shadow_capital is not None
            and ranked_entry is not None
            and ranked_entry.assignment.supports_net_reversal(session_id)
            and ranked_slot.lane_id == f"LANE_{scheduled[2]}"
            and shadow_restart is None
        )
        interrupted = None

        def mark_outage():
            nonlocal interrupted
            if recovery_clock and interrupted is None:
                interrupted = poll_started

        def window_open(wall, mono):
            # Keep polling during a recoverable outage, never beyond the grant.
            if fill_clock is not None:
                return fill_clock.open(wall, mono)
            if interrupted is None:
                return wall - self.started_wall < duration
            return (
                0 <= mono - interrupted <= self.config.max_reconnect_window_seconds
                and wall < min(go.expires_at, prereg.expires_at)
                and wall - self.started_wall < duration + (mono - interrupted)
            )

        discarded_capture_at = None
        recovery_anchor = None
        recovery_deadline = None
        poll_interval = self.config.poll_interval_seconds
        if poll_interval is None:
            poll_interval = 0.2 if ranked_slot is not None else DEFAULT_POLL_INTERVAL_SECONDS

        def pace(start):
            delay = poll_interval
            if ranked_slot is not None:
                delay = max(0.0, delay - (self.clock_mono() - start))
            if delay > 0:
                self.sleep(delay)

        def record_shadow_reconnect_heartbeat():
            mark_outage()
            # Only an accepted transport recovery can account for a missed beat.
            # The next mark must still pass the gap and reconciliation gates.
            if not (
                self._post_reconnect_reconciliation_required
                and ranked_slot is not None
                and ranked_slot.supports_net_reversal(session_id)
                and last_market_event is not None
                and recovery_anchor is None
            ):
                return
            resumed = self.clock_mono()
            if heartbeat.check_loss(mono_ts=resumed):
                self.writer.append_event(
                    "connectivity_events.jsonl",
                    {
                        "event": "shadow_reconnect_heartbeat_gap",
                        "session_id": session_id,
                        "lane_id": ranked_slot.lane_id,
                        "last_beat_mono": heartbeat.last_beat_mono,
                        "mono_ts": resumed,
                    },
                )
                heartbeat.beat(mono_ts=resumed, wall_ts=self.clock_wall())
                self.writer.append_event("heartbeat.jsonl", heartbeat.events[-1])

        ddo_capture_binding = DdoCaptureBindingV0(
            ledger_path=self.evidence_root.absolute() / LEDGER_FILENAME_DEFAULT,
            reuse_validated_append_index=True,
            precise_host_decision_time=True,
        )

        try:
            while True:
                entry_transport_error = None
                if self.stop_flag():
                    self._transition(WallclockSessionState.STOPPING)
                    break
                now_wall = self.clock_wall()
                now_mono = self.clock_mono()
                poll_started = now_mono
                if not window_open(now_wall, now_mono):
                    if interrupted is not None:
                        self._abort("RECONNECT_BUDGET_EXCEEDED", "scheduled_shadow_clock")
                        break
                    self._transition(WallclockSessionState.TIMED_OUT)
                    break
                if recovery_deadline is not None and now_wall > recovery_deadline:
                    self._abort("RECONNECT_BUDGET_EXCEEDED", "shadow_gap_window")
                    break
                if (
                    self.config.max_cycles is not None
                    and self.cycle_count >= self.config.max_cycles
                ):
                    self._transition(WallclockSessionState.STOPPING)
                    break

                try:
                    self.lock.assert_held()
                except SessionLockError as exc:
                    self._abort("LOCK_LOSS", str(exc))
                    break

                # Check the prior beat before a delayed iteration can replace it.
                loss = heartbeat.check_loss(mono_ts=now_mono)
                if loss:
                    self._abort(loss)
                    break
                if heartbeat.due(mono_ts=now_mono):
                    heartbeat.beat(mono_ts=now_mono, wall_ts=now_wall)
                    self.writer.append_event("heartbeat.jsonl", heartbeat.events[-1])

                if interrupted is None and recovery_deadline is None:
                    delay = capture_delay(fill_clock, self.clock_wall()) if fill_clock else 0
                    if delay:
                        self.sleep(delay)
                        continue

                try:
                    if self.venue_mapping is None:
                        raise MarketDataBindingErrorV1(
                            "CANONICAL_INSTRUMENT_MAPPING_MISSING",
                            "venue_mapping_unset",
                        )
                    if self.transport.candidate_last and self.candidate_observation is not None:
                        self.candidate_observation.refresh_last(
                            transport=self.transport, clock=self.clock_wall
                        )
                    card_market = None
                    swap_market = None
                    normalized_transport = self.transport
                    if ranked_slot is not None:
                        from uuid import uuid4
                        from src.ops.ranked_swap_shadow_observation_v1 import (
                            collect_ranked_swap_observation_v1,
                            invalid_swap_observation_v1,
                        )

                        from decimal import DecimalException
                        from src.ops.shadow_slot1_capture_deadline_v1 import CaptureExpired

                        if ranked_slot.lane_id == "LANE_4":
                            from src.ops.shadow_slot4_market_worker_v1 import (
                                WorkerStarting,
                                WorkerUnavailable,
                            )
                        else:
                            from src.ops.shadow_slot1_market_worker_v1 import (
                                WorkerStarting,
                                WorkerUnavailable,
                            )

                        capture_root = (
                            self.evidence_root.parent
                            / "swap-public-facts"
                            / session_id
                            / (
                                shadow_restart.directory()
                                if shadow_restart is not None
                                else uuid4().hex
                            )
                        )
                        try:
                            swap_market = collect_ranked_swap_observation_v1(
                                ranked_slot,
                                capture_root,
                                self.clock_wall,
                                transport=self.transport,
                            )
                        except WorkerStarting:
                            if last_tick is not None:
                                mark_outage()
                            pace(poll_started)
                            continue
                        except WorkerUnavailable as exc:
                            self._abort("TRANSPORT_FAILURE", str(exc))
                            break
                        except CaptureExpired:
                            slot4_capture = (
                                ranked_slot.lane_id == "LANE_4"
                                and ranked_slot.prepared_slot4_session == session_id
                            )
                            if not ranked_slot.global_assignment or (
                                ranked_slot.lane_id != "LANE_1" and not slot4_capture
                            ):
                                raise
                            mark_outage()
                            discarded_capture_at = self.clock_wall()
                            self.bridge_state.card_confirmation = None
                            self.bridge_state.card_scope_confirmation = None
                            self.bridge_state.offline_confirmation_progress = None
                            self.writer.append_event(
                                "stale_events.jsonl",
                                {
                                    "event": "slot4_capture_deadline"
                                    if slot4_capture
                                    else "slot1_capture_deadline",
                                    "wall_ts": discarded_capture_at,
                                    "last_accepted_sequence": last_tick.sequence
                                    if last_tick
                                    else None,
                                    "capture_receipt": str(
                                        (capture_root / "capture-deadline.json").relative_to(
                                            self.evidence_root.parent
                                        )
                                    ),
                                },
                            )
                            self.stale_gate_activation_count += 1
                            if not slot4_capture:
                                pace(poll_started)
                            continue
                        except NetworkBoundaryError:
                            raise
                        except OSError as exc:
                            raise WallclockEvidenceError(
                                "I17_SWAP_PUBLIC_FACTS_WRITE_FAILED"
                            ) from exc
                        except (
                            ValueError,
                            KeyError,
                            TypeError,
                            IndexError,
                            DecimalException,
                        ) as exc:
                            raise invalid_swap_observation_v1(exc) from exc
                        capture_retried = discarded_capture_at is not None
                        if discarded_capture_at is not None:
                            if swap_market.market_event_unix <= discarded_capture_at:
                                pace(poll_started)
                                continue
                            discarded_capture_at = None
                        normalized_transport = swap_market
                    if self.instrument_card_stream is not None:
                        if self.instrument_card_source is not None:
                            from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
                                XperpPaperSlotV1,
                            )
                            from src.ops.instrument_card_stream_v1 import snapshot_transport_v1

                            try:
                                card_market = self.instrument_card_source(
                                    slot=XperpPaperSlotV1(
                                        instrument.lane_id,
                                        instrument.base,
                                        instrument.native_id.rsplit("-", 1)[1],
                                    ),
                                    capture_id=f"{session_id}:card:{self.sequence + 1}",
                                    clock=self.clock_wall,
                                )
                                self.instrument_card_stream.update_v1(
                                    card_market, now=self.clock_wall()
                                )
                                window = (
                                    card_market.g17_c1_open_unix,
                                    card_market.g17_window_digest,
                                )
                                if window != self._card_g17_window:
                                    if (
                                        self._card_g17_window is not None
                                        and window[0] <= self._card_g17_window[0]
                                    ):
                                        raise ValueError("CARD_SHADOW_FINALIZED_WINDOW_CHANGED")
                                    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
                                        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
                                    )
                                    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
                                        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
                                    )

                                    g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                                        evidence_store_root=self.instrument_card_stream.root,
                                        bound_instrument=self.instrument_card_stream.bound,
                                        mark_candles_payload=card_market.g17_payload,
                                        receive_or_capture_timestamp=card_market.g17_acquired_at,
                                    )
                                    if (
                                        g17.fail_closed
                                        or not g17.estimate_present
                                        or g17.producer is None
                                    ):
                                        raise ValueError(
                                            g17.reason_code or "CARD_SHADOW_G17_UNAVAILABLE"
                                        )
                                    self.bridge_state.typed_volatility_cmc_binding_host = (
                                        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(
                                            producer=g17.producer
                                        )
                                    )
                                    self._card_g17_window = window
                            except (OSError, ValueError, TypeError, KeyError) as exc:
                                self.instrument_card_stream.unavailable_v1(
                                    exc, now=self.clock_wall()
                                )
                                raise MarketDataBindingErrorV1(
                                    "TRANSPORT_FAILURE", str(exc)
                                ) from exc
                            normalized_transport = snapshot_transport_v1(card_market)
                        else:
                            # Legacy injected observation fixtures retain their scope;
                            # an incomplete source never becomes an admitted card.
                            self.instrument_card_stream.unavailable_v1(
                                "CARD_COMPLETE_SOURCE_PORT_REQUIRED", now=self.clock_wall()
                            )
                    normalized = fetch_normalized_public_market_data_v1(
                        transport=normalized_transport,
                        mapping=self.venue_mapping,
                        receive_ts_unix=swap_market.mark_acquired_unix
                        if swap_market
                        else self.clock_wall,
                        max_stale_seconds=float(self.config.max_stale_seconds),
                        include_ticker=True,
                    )
                    now_wall = self.clock_wall()
                    if shadow_ws:
                        try:
                            shadow_ws.check()
                        except ValueError as exc:
                            raise invalid_swap_observation_v1(exc) from exc
                        normalized = replace(normalized, mark_price_endpoint="mark-price")
                    decision_input_available_ts = now_wall
                    now_mono = self.clock_mono()
                    # A blocking fetch may itself exhaust the heartbeat window.
                    loss = heartbeat.check_loss(mono_ts=now_mono)
                    if loss:
                        self._abort(loss)
                        break
                    price = float(normalized.mark_px)
                    if self.bridge_state.slot4_pre_tick_checkpoint is not None:
                        self.bridge_state.slot4_pre_tick_checkpoint.first_mark()
                    self.sequence += 1
                    # Natural receive timestamp from wall clock; optional Step-6
                    # governed stale control may adjust receive_ts for classification
                    # only (RECEIVE_LAG / DATA_HOLD). Observation payload stays natural.
                    receive_ts = normalized.receive_ts_unix
                    stale_ctrl = self._governed_stale_data_control
                    if stale_ctrl is not None and hasattr(stale_ctrl, "resolve_receive_ts_v1"):
                        faults_before = int(
                            getattr(getattr(stale_ctrl, "telemetry", None), "faults_applied", 0)
                            or 0
                        )
                        receive_ts = float(
                            stale_ctrl.resolve_receive_ts_v1(
                                wall_now=float(now_wall),
                                natural_receive_ts=float(receive_ts),
                            )
                        )
                        faults_after = int(
                            getattr(getattr(stale_ctrl, "telemetry", None), "faults_applied", 0)
                            or 0
                        )
                        if faults_after > faults_before:
                            events = list(
                                getattr(getattr(stale_ctrl, "telemetry", None), "events", []) or []
                            )
                            if events:
                                last_evt = events[-1]
                                if str(last_evt.get("kind") or "") == "DATA_HOLD":
                                    hold_s = float(last_evt.get("hold_seconds") or 0.0)
                                    if hold_s > 0.0:
                                        self.sleep(hold_s)
                                        now_wall = self.clock_wall()
                                        now_mono = self.clock_mono()
                        if hasattr(stale_ctrl, "assert_no_decision_injection_v1"):
                            stale_ctrl.assert_no_decision_injection_v1()
                    quote_market = swap_market or card_market
                    tick = ObservationMarketTickV1(
                        instrument_id=normalized.canonical_instrument_id,
                        venue=VENUE_OKX,
                        market_type=MARKET_TYPE_FUTURES,
                        sequence=self.sequence,
                        event_ts_unix=float(normalized.event_ts_unix),
                        receive_ts_unix=receive_ts,
                        mono_ts=now_mono,
                        mid_price=price,
                        source="eea_public_ws_mark_price"
                        if shadow_ws
                        else "eea_public_rest_mark_price",
                    )
                    self.writer.append_event(
                        "market_data_sequence.jsonl",
                        {
                            "sequence": tick.sequence,
                            "mid_price": tick.mid_price,
                            "mark_px": normalized.mark_px,
                            "receive_ts_unix": tick.receive_ts_unix,
                            "mark_receive_ts_unix": normalized.receive_ts_unix,
                            "event_ts_unix": tick.event_ts_unix,
                            "canonical_instrument_id": normalized.canonical_instrument_id,
                            "venue_instrument_id": normalized.venue_instrument_id,
                            "mark_price_endpoint": normalized.mark_price_endpoint,
                            "mark_price_field": normalized.mark_price_field,
                            **(
                                {
                                    "swap_public_facts": {
                                        "relative_receipt": str(
                                            swap_market.receipt_path.relative_to(
                                                self.evidence_root.parent
                                            )
                                        ),
                                        "source_sha256": swap_market.source_hashes,
                                        **(
                                            shadow_ws.snapshot_evidence(swap_market)
                                            if shadow_ws
                                            else {}
                                        ),
                                        "decision_blocker": swap_market.decision_blocker,
                                    }
                                }
                                if swap_market
                                else {}
                            ),
                            "price_basis_quote": (
                                None
                                if quote_market is None
                                else {
                                    "bid_px": float(quote_market.book.bids[0][0]),
                                    "ask_px": float(quote_market.book.asks[0][0]),
                                    "endpoint": "books5" if shadow_ws else "/api/v5/market/books",
                                    "body_sha256": quote_market.source_hashes["book"],
                                    "event_ts_unix": quote_market.book_event_unix,
                                    **(
                                        {"acquired_at_unix": swap_market.book_acquired_unix}
                                        if swap_market
                                        else {}
                                    ),
                                    "acquired_at_utc": swap_market.book_acquired_at_utc
                                    if swap_market
                                    else quote_market.source_observations["book"].acquired_at_utc,
                                }
                            ),
                            "mapping_digest": normalized.mapping_digest,
                        },
                    )
                    if scheduled and ranked_slot is not None and measured_start is None:
                        from .measurement_v1 import begin

                        measured_start = begin(self, session_id, ranked_slot, tick, normalized)
                    if self._o7_live_ohlcv_bridge is not None:
                        bridge_out = self._o7_live_ohlcv_bridge.ingest_normalized_event(
                            normalized,
                            runtime_cycle_index=int(self.cycle_count),
                            projection_time_unix=now_wall,
                        )
                        self.writer.append_event(
                            "o7_o4_o5_bridge_trace.jsonl",
                            {
                                "sequence": tick.sequence,
                                "accepted": bridge_out.get("accepted"),
                                "advance": bridge_out.get("advance"),
                                "classification": bridge_out.get("classification"),
                                "timestamp_chain": bridge_out.get("timestamp_chain"),
                                "connection_state": (bridge_out.get("read_model") or {}).get(
                                    "connection_state"
                                ),
                                "bar_count": (bridge_out.get("read_model") or {}).get("bar_count"),
                            },
                        )
                    status, kill = staleness.observe(
                        receive_ts=receive_ts, wall_now=now_wall, mono_ts=now_mono
                    )
                    if status == "warn":
                        self.writer.append_event("stale_events.jsonl", staleness.events[-1])
                        self.stale_gate_activation_count += 1
                    if kill:
                        self.stale_gate_activation_count += 1
                        self._abort(kill)
                        break
                    previous_event = (
                        last_market_event
                        if ranked_slot is not None
                        else (last_tick.event_ts_unix if last_tick else None)
                    )
                    market_age = now_wall - tick.event_ts_unix
                    fresh_mark = status == "ok" and 0 <= market_age <= self.config.max_stale_seconds
                    if previous_event is not None:
                        gap = tick.event_ts_unix - previous_event
                        if gap > self.config.max_gap_seconds:
                            independent = (
                                ranked_slot is not None
                                and ranked_slot.supports_net_reversal(session_id)
                            )
                            if not (
                                independent
                                and (
                                    self._post_reconnect_reconciliation_required or capture_retried
                                )
                                and recovery_anchor is None
                                and gap <= self.config.max_reconnect_window_seconds
                                and fresh_mark
                                and window_open(now_wall, now_mono)
                            ):
                                self._abort("DATA_GAP", f"gap={gap}")
                                break
                            # This observation anchors the new segment. No strategy cycle
                            # consumes the discontinuity or the old entry confirmations.
                            recovery_deadline = (
                                previous_event + self.config.max_reconnect_window_seconds
                            )
                            recovery_anchor = tick.event_ts_unix
                            last_market_event = recovery_anchor
                            self.bridge_state.card_confirmation = None
                            self.bridge_state.card_scope_confirmation = None
                            self.bridge_state.offline_confirmation_progress = None
                            self._post_reconnect_reconciliation_required = True
                            self.writer.append_event(
                                "connectivity_events.jsonl",
                                {
                                    "event": "shadow_gap_recovery_anchor",
                                    "session_id": session_id,
                                    "lane_id": ranked_slot.lane_id,
                                    "gap_seconds": gap,
                                    "event_ts_unix": recovery_anchor,
                                },
                            )
                            record_skip(tick, "GAP_RECOVERY_ANCHOR")
                            pace(poll_started)
                            continue
                    if recovery_anchor is not None:
                        if now_wall > recovery_deadline:
                            self._abort("RECONNECT_BUDGET_EXCEEDED", "shadow_gap_window")
                            break
                        if not window_open(now_wall, now_mono):
                            self._transition(WallclockSessionState.TIMED_OUT)
                            break
                        if tick.event_ts_unix <= recovery_anchor or not fresh_mark:
                            record_skip(tick, "RECOVERY_MARK_PENDING")
                            pace(poll_started)
                            continue
                    if ranked_slot is not None:
                        if last_market_event is not None and tick.event_ts_unix < last_market_event:
                            record_skip(tick, "OLDER_MARK")
                            pace(poll_started)
                            continue
                        last_market_event = tick.event_ts_unix
                    if swap_market is not None and swap_market.decision_blocker:
                        # The mark is already visible and archived. This poll supplies no
                        # admitted funding input to the strategy or the virtual portfolio.
                        record_skip(tick, swap_market.decision_blocker)
                        pace(poll_started)
                        continue
                    if ranked_slot is not None:
                        # Every receipt passed the ordinary transport and clock checks.
                        # A repeated or older exchange event cannot advance Master V2.
                        if last_tick is not None and (
                            tick.event_ts_unix < last_tick.event_ts_unix
                            or tick.event_ts_unix == last_tick.event_ts_unix
                            and price in ranked_event_prices
                        ):
                            record_skip(tick, "REPEATED_MARK")
                            pace(poll_started)
                            continue
                    ticks = [tick]  # latest tick only for MD policy / bridge cycle
                    if (
                        self.config.require_decision_economics_bridge
                        and not self.config.decision_economics_bridge_enabled
                    ):
                        self._abort(
                            "BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE",
                            "decision_economics_bridge_enabled=false",
                        )
                        break
                    if self.config.decision_economics_bridge_enabled:
                        if self._post_reconnect_reconciliation_required:
                            recon_ok = self._run_post_reconnect_reconciliation_before_alpha_v1(
                                session_id=session_id,
                                now_wall=now_wall,
                                **({"ranked_slot": ranked_slot} if ranked_slot is not None else {}),
                            )
                            if not recon_ok:
                                self._abort(
                                    "POST_RECONNECT_RECONCILIATION_FAILED",
                                    "reconciliation_before_alpha",
                                )
                                break
                            self._post_reconnect_reconciliation_required = False
                            recovery_anchor = None
                            recovery_deadline = None
                            self.post_reconnect_continuation_count += 1
                        if interrupted is not None:
                            if not fresh_mark:
                                record_skip(tick, "INTERRUPTION_MARK_PENDING")
                                pace(poll_started)
                                continue
                            resumed = self.clock_mono()
                            lost = resumed - interrupted
                            end = self.started_wall + duration + lost
                            try:
                                if not (
                                    0 <= lost <= self.config.max_reconnect_window_seconds
                                    and self.clock_wall()
                                    < end
                                    <= min(go.expires_at, prereg.expires_at)
                                ):
                                    raise ValueError("SHADOW_RECOVERY_WINDOW")
                                admission.require_current_v1(end)
                            except ValueError as exc:
                                self._abort("RECONNECT_BUDGET_EXCEEDED", str(exc))
                                break
                            self.writer.append_event(
                                "connectivity_events.jsonl",
                                dict(
                                    event="scheduled_shadow_resume",
                                    session_id=session_id,
                                    lane_id=ranked_slot.lane_id,
                                    interrupted_mono=interrupted,
                                    resumed_mono=resumed,
                                    session_end=end,
                                ),
                            )
                            duration += lost
                            ranked_entry.session_ends_at = end
                            interrupted = None
                        ddo_capture_binding.clear_cycle_observations()
                        try:
                            with (
                                (
                                    self.instrument_card_stream.observe_v1()
                                    if card_market is not None
                                    else nullcontext()
                                ),
                                observe_nonlive_mark_v1(
                                    mode="SHADOW",
                                    session=session_id,
                                    lane=instrument.lane_id,
                                    native=normalized.venue_instrument_id,
                                    canonical=normalized.canonical_instrument_id,
                                    event_ms=round(normalized.event_ts_unix * 1000),
                                    price=price,
                                    receipt=card_market.mark_acquired_at
                                    if card_market
                                    else normalized.receive_ts_unix,
                                ),
                            ):
                                outcome_bridge = run_hardened_wallclock_bridge_observation_cycle_v2(
                                    bridge_state=self.bridge_state,
                                    ticks=[tick],
                                    reference_price=Decimal(str(price)),
                                    price_field=normalized.mark_price_field,
                                    wall_now_unix=now_wall,
                                    session_id=session_id,
                                    ddo_capture_binding=ddo_capture_binding,
                                    ddo_repository_sha=self._expected_repository_sha,
                                    **(
                                        {
                                            "ranked_swap_observation": swap_market,
                                            "ranked_entry": ranked_entry,
                                        }
                                        if swap_market
                                        else {}
                                    ),
                                    **(
                                        {
                                            "instrument_card_market": card_market,
                                            "instrument_card_bound": (
                                                self.instrument_card_stream.ranking_bound
                                                or self.instrument_card_stream.bound
                                            ),
                                            "instrument_card_budget": self.instrument_card_stream.current[
                                                "budget"
                                            ],
                                            "instrument_card_execution_clock": self.clock_wall,
                                        }
                                        if card_market is not None
                                        else {}
                                    ),
                                )
                            if card_market is not None and "deferred_card" in outcome_bridge.labels:
                                self.instrument_card_stream.defer_entry_v1(
                                    outcome_bridge.labels["deferred_card"]
                                )
                            elif card_market is not None:
                                self.instrument_card_stream.complete_v1(outcome_bridge.bridge_cycle)
                        except NetworkBoundaryError:
                            raise
                        except ValueError as exc:
                            from src.ops.ranked_shadow_first_purchase_v1 import (
                                IndependentShadowSessionEnded,
                            )

                            if isinstance(exc, IndependentShadowSessionEnded):
                                self._transition(WallclockSessionState.TIMED_OUT)
                                break
                            # The core has rejected this input. Preserve earlier cycles and
                            # seal the abort without turning the rejected cycle into a decision.
                            detail = "SHADOW_BRIDGE_CYCLE_VALUE_ERROR"
                            if str(exc) == "gge_base_geometry_unavailable:volatility_non_positive":
                                detail = "SHADOW_BRIDGE_ZERO_OR_NEGATIVE_VOLATILITY"
                            self.blockers.append(detail)
                            self._abort("INVARIANT_VIOLATION", detail)
                            break
                        if outcome_bridge.bridge_cycle is not None:
                            self.cycle_count += 1
                            cycle = outcome_bridge.bridge_cycle
                            decision_return_ts = self.clock_wall()
                            if ranked_entry is not None:
                                entry_transport_error = ranked_entry.transport_error
                                ranked_entry.transport_error = None
                            cycle["shadow_decision_timing"] = {
                                "market_sequence": tick.sequence,
                                "mark_event_ts_unix": tick.event_ts_unix,
                                "mark_receive_ts_unix": normalized.receive_ts_unix,
                                "decision_input_available_ts_unix": decision_input_available_ts,
                                "decision_cycle_ts_unix": now_wall,
                                "bridge_return_ts_unix": decision_return_ts,
                            }
                            # Capture follows the canonical decision owner's clock.
                            # Keep it distinct from input availability and the
                            # bridge invocation timestamp; do not retime the core.
                            if ddo_capture_binding.capture_event_time_utc is not None:
                                cycle["shadow_decision_timing"]["canonical_decision_time_utc"] = (
                                    ddo_capture_binding.capture_event_time_utc
                                )
                            if self.candidate_observation is not None:
                                cycle["i17_candidate_comparison"] = (
                                    self.candidate_observation.observe(
                                        replace(tick, receive_ts_unix=normalized.receive_ts_unix),
                                        parent_decision_id=cycle["decision_id"],
                                        clock=self.clock_wall,
                                    )
                                )
                            self.writer.append_event(
                                "decision_trace.jsonl",
                                {
                                    "cycle": self.cycle_count,
                                    "cycle_id": cycle.get("cycle_id"),
                                    "decision_id": cycle.get("decision_id"),
                                    "decision_result": cycle.get("decision_outcome"),
                                    "direction": cycle.get("direction"),
                                    "selected_side": cycle.get("selected_side"),
                                    "intended_action": cycle.get("intended_action"),
                                    "feature_regime": cycle.get("feature_regime"),
                                    "labels": {
                                        **outcome_bridge.labels,
                                        "ai_layer_non_authority": AI_LAYER_NON_AUTHORITY,
                                        "ai_layer_can_override_decisions": (
                                            AI_LAYER_CAN_OVERRIDE_DECISIONS
                                        ),
                                        "ai_layer_role": AI_LAYER_ROLE,
                                    },
                                    "bridge_capability_id": DECISION_ECONOMICS_BRIDGE_CAPABILITY_ID,
                                },
                            )
                            self.writer.append_event(
                                "risk_telemetry.jsonl",
                                {
                                    "cycle": self.cycle_count,
                                    "risk_decision_id": cycle.get("risk_decision_id"),
                                    "risk_sizing_result": cycle.get("risk_sizing_result"),
                                    "safety_result": cycle.get("safety_result"),
                                    "safety_evaluation": cycle.get("safety_evaluation"),
                                },
                            )
                            recorded_cycle = cycle
                            if shadow_capital is not None:
                                recorded_cycle = {**cycle, FIELD: shadow_capital.for_writer(cycle)}
                            self.writer.append_event(
                                "bridge_cycle_ledger.jsonl",
                                recorded_cycle,
                            )
                            if cycle.get("fill") is not None:
                                self.writer.append_event(
                                    "bridge_fill_ledger.jsonl",
                                    cycle["fill"],
                                )
                                self.writer.append_event(
                                    "simulated_fills.jsonl",
                                    cycle["fill"],
                                )
                                if ranked_slot is not None and ranked_slot.supports_net_reversal(
                                    session_id
                                ):
                                    self._retain_shadow_booking_v1(
                                        ranked_slot, session_id, cycle, now_wall
                                    )
                                    if fill_clock is not None and fill_clock.booking is None:
                                        fill_clock.confirm(
                                            cycle, self.clock_wall(), self.clock_mono()
                                        )
                                        self.writer.write_immutable_json(
                                            "first-shadow-booking.json", fill_clock.booking
                                        )
                                        ranked_entry.session_ends_at = fill_clock.deadline
                            append_productive_cycle_evidence_streams_v2(
                                append_event=self.writer.append_event,
                                session_id=session_id,
                                cycle=cycle,
                            )
                            if (
                                shadow_restart is not None
                                and outcome_bridge.ok
                                and entry_transport_error is None
                            ):
                                shadow_restart.completed_cycle(
                                    self,
                                    recorded_cycle
                                    if ranked_slot is not None and ranked_slot.lane_id == "LANE_4"
                                    else cycle,
                                )
                        if outcome_bridge.bridge_cycle is None:
                            record_skip(
                                tick,
                                "DEFERRED_CARD"
                                if "deferred_card" in outcome_bridge.labels
                                else "NO_BRIDGE_CYCLE",
                                outcome_bridge.labels.get("deferred_card"),
                            )
                        outcome_ok = outcome_bridge.ok
                        md_blockers = outcome_bridge.md_blockers
                    else:
                        self._abort(
                            "BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE",
                            "legacy_observation_adapter_disabled",
                        )
                        break
                    if not outcome_ok:
                        # quality issue unless md kill-like
                        if any(
                            x.startswith("STALE_") or x.startswith("DATA_GAP") for x in md_blockers
                        ):
                            self._abort(
                                md_blockers[0].split(":")[0],
                                ",".join(md_blockers),
                            )
                            break
                        self.quality_fail = True
                    else:
                        self.accepted_ticks += 1
                    if ranked_slot is not None:
                        if last_tick is None or tick.event_ts_unix != last_tick.event_ts_unix:
                            ranked_event_prices.clear()
                        ranked_event_prices.add(price)
                    last_tick = tick
                    if entry_transport_error is not None:
                        # Preserve the completed decision before applying the transport policy.
                        raise entry_transport_error
                    self.reconnect_attempts = 0
                    self.reconnect_window_start = None
                except (NetworkBoundaryError,) as exc:
                    self._abort("FORBIDDEN_ENDPOINT", str(exc))
                    break
                except MarketDataBindingErrorV1 as exc:
                    # Deterministic schema/mapping defects never consume reconnect budget.
                    # Reconnectable TRANSPORT_FAILURE must reach the session reconnect
                    # owner via direct dispatch — never sibling-except reraise.
                    if bool(exc.reconnectable) and str(exc.error_class) == "TRANSPORT_FAILURE":
                        msg = self._transport_message_for_reconnectable_mdb_v1(exc)
                        if (
                            self._dispatch_reconnectable_transport_error_v1(
                                msg=msg,
                                session_id=session_id,
                                now_mono=now_mono,
                            )
                            == "abort"
                        ):
                            break
                        record_shadow_reconnect_heartbeat()
                        continue
                    self._abort(exc.error_class, str(exc))
                    break
                except EeaPublicMdTransportError as exc:
                    if (
                        self._dispatch_reconnectable_transport_error_v1(
                            msg=str(exc),
                            session_id=session_id,
                            now_mono=now_mono,
                        )
                        == "abort"
                    ):
                        break
                    record_shadow_reconnect_heartbeat()
                    continue

                pace(poll_started)
        except WallclockEvidenceError as exc:
            self._abort("EVIDENCE_SINK_FAILURE", str(exc))
        except WallclockStateMachineError as exc:
            self._abort("INVARIANT_VIOLATION", str(exc))

        if fill_clock is not None:
            self.writer.write_immutable_json(
                "shadow-measurement.json", fill_clock.finish(self.clock_wall(), self.clock_mono())
            )
        if measured_start is not None:
            from .measurement_v1 import finish

            try:
                finish(self, measured_start, duration)
            except WallclockEvidenceError as exc:
                self._abort("EVIDENCE_SINK_FAILURE", str(exc))
        # Shutdown finalize
        if self.state == WallclockSessionState.RUNNING:
            try:
                self._transition(WallclockSessionState.STOPPING)
            except WallclockStateMachineError:
                pass
        if self.state == WallclockSessionState.STOPPING:
            elapsed = self.clock_wall() - self.started_wall
            if elapsed < self.config.min_quality_window_seconds and not self.killstate.active:
                # short test sessions may set min_quality_window via config; if not met -> FAIL quality
                if self.config.max_cycles is None:
                    self.quality_fail = True
            try:
                self._transition(
                    WallclockSessionState.FAILED
                    if self.quality_fail
                    else WallclockSessionState.COMPLETED
                )
            except WallclockStateMachineError:
                pass
        if self.state == WallclockSessionState.TIMED_OUT:
            elapsed = self.clock_wall() - self.started_wall
            if self.accepted_ticks <= 0:
                self.quality_fail = True

        return self._finalize_result(
            session_id=session_id, incomplete=self.killstate.active, ranked_slot=ranked_slot
        )

    def _finalize_result(
        self,
        *,
        session_id: str,
        incomplete: bool,
        force_verdict: Optional[TerminalVerdict] = None,
        ranked_slot=None,
    ) -> WallclockSessionResultV1:
        if self.instrument_card_stream is not None:
            self.instrument_card_stream.unavailable_v1(
                "ORIGINAL_SHADOW_SESSION_ENDED", now=self.clock_wall()
            )
        from src.ops.ranked_shadow_ws_v1 import current_stream

        shadow_ws = current_stream()
        if shadow_ws is not None:
            shadow_ws.close()
        if self.transport.opened:
            try:
                self.transport.close()
            except Exception:
                pass
        if (
            self.bridge_state.slot4_pre_tick_checkpoint is not None
            and self.consumed
            and not self.killstate.active
            and force_verdict is None
            and self.state
            in {
                WallclockSessionState.ABORTED,
                WallclockSessionState.KILLSTATE,
                WallclockSessionState.INVALID,
            }
        ):
            # Persist the terminal fallback kill while the generation lock is still held.
            self._abort("ABORT_AFTER_CONSUMPTION", "post_consumption_terminal")
        abort_observation = None
        if (
            ranked_slot is not None
            and ranked_slot.lane_id == "LANE_4"
            and self.bridge_state.venue_instrument_id == "PIEVERSE-USDT-SWAP"
            and self.killstate.active
        ):
            from src.ops.ranked_shadow_slot4_rotation_v1 import capture_slot4_shadow_abort_v1

            try:
                abort_observation = capture_slot4_shadow_abort_v1(self, ranked_slot, session_id)
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                ArithmeticError,
                OSError,
                RuntimeError,
            ) as exc:
                abort_observation = {"session_id": session_id, "unavailable": str(exc)}
        if self.lock and self.lock.acquired:
            try:
                self.lock.release()
            except Exception:
                pass

        aborted = self.state in {
            WallclockSessionState.ABORTED,
            WallclockSessionState.KILLSTATE,
            WallclockSessionState.INVALID,
        }
        if force_verdict is not None:
            verdict = force_verdict
        else:
            verdict = classify_terminal_verdict(
                killstate_active=self.killstate.active,
                quality_fail=self.quality_fail,
                incomplete=incomplete and self.consumed,
                aborted=aborted,
            )
            if self.consumed and aborted and not self.killstate.active:
                # start failure after consumption
                verdict = TerminalVerdict.ABORT
                if "ABORT_AFTER_CONSUMPTION" not in self.killstate.last_trigger:
                    self.killstate.raise_killstate(
                        trigger="ABORT_AFTER_CONSUMPTION",
                        detail="post_consumption_terminal",
                        mono_ts=self.clock_mono(),
                        wall_ts=self.clock_wall(),
                    )

        # Write attestations / counters if missing — only after consumption side effects allowed.
        if not self._session_side_effects_allowed and not self.consumed:
            verdict_early = force_verdict or TerminalVerdict.ABORT
            return WallclockSessionResultV1(
                terminal_verdict=verdict_early.value
                if isinstance(verdict_early, TerminalVerdict)
                else str(verdict_early),
                state=self.state.value,
                session_id=session_id,
                incomplete=False,
                consumed=False,
                network_opened=False,
                cycle_count=0,
                blockers=list(self.blockers),
                notes=[
                    "NO_SESSION_SIDE_EFFECTS_BEFORE_CONSUMPTION",
                    "EVIDENCE_NOT_CREATED_ON_AUTH_FAILURE",
                ],
                evidence_root=str(self.evidence_root),
            )

        try:
            if not (self.evidence_root / "no_order_attestation.json").exists():
                self.writer.write_immutable_json(
                    "no_order_attestation.json",
                    {
                        "ok": True,
                        "orders_submitted": 0,
                        "broker_writes_performed": 0,
                        "orders_allowed": False,
                    },
                )
            if not (self.evidence_root / "network_boundary_attestation.json").exists():
                att = validate_request_boundary_v1(
                    url=f"https://{CANONICAL_HOST}/api/v5/public/time",
                    method="GET",
                    headers={"Accept": "application/json", "User-Agent": "x"},
                    environ={},
                    allow_proxy=True,
                    candidate_last=self.transport.candidate_last,
                    venue_instrument_id=self.transport.venue_instrument_id,
                )
                # re-validate with UA from constants via transport headers in real path
                self.writer.write_immutable_json(
                    "network_boundary_attestation.json",
                    {
                        "ok": True,
                        "host": CANONICAL_HOST,
                        "network_opened": self.network_opened,
                        "notes": att.notes,
                        **(
                            {f"shadow{shadow_ws.number}_ws": shadow_ws.attestation()}
                            if shadow_ws
                            else {}
                        ),
                        **(
                            {"allowed_paths": att.allowed_paths}
                            if self.transport.candidate_last
                            else {}
                        ),
                    },
                )
            if not (self.evidence_root / "observation_cycle_counters.json").exists():
                self.writer.write_immutable_json(
                    "observation_cycle_counters.json",
                    {
                        "cycle_count": self.cycle_count,
                        "accepted_ticks": self.accepted_ticks,
                    },
                )
            if not (self.evidence_root / "portfolio_snapshot.json").exists():
                if (
                    self.config.decision_economics_bridge_enabled
                    and self.bridge_state.cycle_index > 0
                ):
                    portfolio = dict(self.bridge_state.portfolio.snapshot())
                    self.writer.write_immutable_json("portfolio_snapshot.json", portfolio)
                    metrics_payload = {
                        **self.bridge_state.portfolio.economic_metrics().to_dict(),
                        "execution_class": EXECUTION_CLASS_ANALYTICAL,
                        "analytical_only": True,
                        "bridge_capability_id": DECISION_ECONOMICS_BRIDGE_CAPABILITY_ID,
                        "stub": False,
                        "ai_layer_non_authority": AI_LAYER_NON_AUTHORITY,
                        "ai_layer_can_override_decisions": AI_LAYER_CAN_OVERRIDE_DECISIONS,
                        "forced_fixture_economic_metrics_excluded": True,
                    }
                    self.writer.write_immutable_json("economic_metrics.json", metrics_payload)
                    verification = verify_full_economic_reconstruction_v2(
                        cycle_ledger=self.bridge_state.cycle_ledger,
                        fill_ledger=self.bridge_state.fill_ledger,
                        final_portfolio_snapshot=portfolio,
                        economic_metrics=self.bridge_state.portfolio.economic_metrics().to_dict(),
                    )
                    self.writer.write_immutable_json(
                        "full_economic_reconstruction_verifier.json",
                        verification.to_dict(),
                    )
                    self.writer.write_immutable_json(
                        "completion_verdict.json",
                        {
                            "ok": bool(verification.ok),
                            "capability_id": DECISION_ECONOMICS_BRIDGE_CAPABILITY_ID,
                            "mode": "productive_wallclock",
                            "full_economic_reconstruction_pass": bool(verification.ok),
                            "ai_layer_non_authority": AI_LAYER_NON_AUTHORITY,
                            "ai_layer_can_override_decisions": AI_LAYER_CAN_OVERRIDE_DECISIONS,
                            "exclude_from_economic_metrics": False,
                            "economic_validity_pass": False,
                            "promotion_pass": False,
                        },
                    )
                    if not (self.evidence_root / "authorization_consumption.json").exists():
                        self.writer.write_immutable_json(
                            "authorization_consumption.json",
                            {
                                "status": "CONSUMED" if self.consumed else "NOT_CONSUMED",
                                "consumed": bool(self.consumed),
                                "productive_authorization": True,
                                "mode": "productive_wallclock",
                                "forced_wiring_fixture": False,
                            },
                        )
                    if not verification.ok:
                        self.quality_fail = True
                        self.blockers.extend(verification.blockers)
                else:
                    # Fail-closed: no economics placeholder PASS impression.
                    self.quality_fail = True
                    self.blockers.append("BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE")
                    self.writer.write_immutable_json(
                        "portfolio_snapshot.json",
                        {
                            "execution_class": EXECUTION_CLASS_ANALYTICAL,
                            "paper_execution": False,
                            "stub": True,
                            "full_system_evidence": False,
                            "blocker": "BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE",
                        },
                    )
                    self.writer.write_immutable_json(
                        "completion_verdict.json",
                        {
                            "ok": False,
                            "capability_id": DECISION_ECONOMICS_BRIDGE_CAPABILITY_ID,
                            "mode": "productive_wallclock",
                            "full_economic_reconstruction_pass": False,
                            "blocker": "BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE",
                        },
                    )
            if not (self.evidence_root / "economic_metrics.json").exists():
                self.quality_fail = True
                self.blockers.append("ECONOMIC_METRICS_MISSING_BRIDGE_REQUIRED")
                self.writer.write_immutable_json(
                    "economic_metrics.json",
                    {
                        "execution_class": EXECUTION_CLASS_ANALYTICAL,
                        "analytical_only": True,
                        "stub": True,
                        "full_system_evidence": False,
                        "blocker": "BRIDGE_REQUIRED_FOR_FULL_SYSTEM_EVIDENCE",
                    },
                )
            if (
                ranked_slot is not None
                and self.bridge_state.venue_instrument_id == "PIEVERSE-USDT-SWAP"
            ):
                from src.ops.ranked_shadow_slot4_rotation_v1 import (
                    RECEIPT,
                    capture_slot4_shadow_closeout_v1,
                )

                try:
                    closeout = (
                        abort_observation
                        if abort_observation is not None
                        else capture_slot4_shadow_closeout_v1(self, ranked_slot, session_id)
                    )
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    ArithmeticError,
                    OSError,
                    RuntimeError,
                ) as exc:
                    # Record the unavailable handoff without changing the observation verdict.
                    closeout = {"session_id": session_id, "unavailable": str(exc)}
                self.writer.write_immutable_json(RECEIPT, closeout)
            if not (self.evidence_root / "shutdown_reason.json").exists():
                self.writer.write_immutable_json(
                    "shutdown_reason.json",
                    {
                        "state": self.state.value,
                        "killstate": self.killstate.to_dict(),
                        "blockers": list(self.blockers),
                    },
                )
            if self.network_opened or self.consumed:
                self._seal_transport_telemetry_v1(session_id=session_id)
        except WallclockEvidenceError as exc:
            incomplete = True
            verdict = TerminalVerdict.ABORT
            self.blockers.append(str(exc))

        try:
            if not self.writer.finalized:
                self.writer.finalize(
                    verdict=verdict, incomplete=incomplete or bool(self.killstate.active)
                )
        except WallclockEvidenceError as exc:
            self.blockers.append(str(exc))
            incomplete = True
            verdict = TerminalVerdict.ABORT

        verify_wallclock_evidence_bundle_v1(evidence_root=self.evidence_root)

        return WallclockSessionResultV1(
            terminal_verdict=verdict.value,
            state=self.state.value,
            session_id=session_id,
            incomplete=incomplete,
            consumed=self.consumed,
            network_opened=self.network_opened,
            cycle_count=self.cycle_count,
            blockers=list(self.blockers),
            notes=[
                "NO_REAL_NETWORK_IN_DEFAULT_TESTS",
                "AUTHORIZATION_IS_NOT_STANDALONE_START",
                f"EXECUTION_CLASS={EXECUTION_CLASS_ANALYTICAL}",
            ],
            evidence_root=str(self.evidence_root),
        )


def preflight_o7_state_root_v1() -> tuple[Path | None, str | None]:
    """Read the optional dashboard output root without opening the state store."""
    if os.environ.get("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED") != "1":
        return None, None
    configured_root = os.environ.get("PEAK_TRADE_STATE_ROOT", "")
    if not configured_root.strip():
        return None, "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_REQUIRED"
    try:
        state_root = Path(configured_root).expanduser()
    except RuntimeError:
        return None, "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_NOT_ABSOLUTE"
    if not state_root.is_absolute():
        return None, "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_NOT_ABSOLUTE"
    return state_root, None


def preflight_wallclock_session_v1(
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Offline preflight: no network, no consumption, no mutation of auth artifacts."""
    root = repo_root or Path(__file__).resolve().parents[3]
    import_att = attest_wallclock_import_surface_v1(repo_root=root)
    _, o7_blocker = preflight_o7_state_root_v1()
    blockers = list(import_att.blockers)
    if o7_blocker is not None:
        blockers.append(o7_blocker)
    return {
        "ok": import_att.ok and o7_blocker is None,
        "blockers": blockers,
        "network_used": False,
        "consumed": False,
        "capability_id": CAPABILITY_ID,
        "notes": ["PREFLIGHT_OFFLINE_ONLY"],
    }
