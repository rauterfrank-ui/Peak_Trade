"""CURRENT productive one-shot join. No venue socket in this work package.

Fresh final-order envelope → envelope-bound single-use permit → durable
SENT_INITIATED consume (existing send seam) → K1 opaque signing handle
(#6746 seam) → existing HTTP trade-order transport.

The join checks the supplied POST Owner-GO against the durable consume
record in the bound store. It uses the supplied K1 backend only after
admission and durable permit consumption.

RUNTIME_AUTHORIZATION_EFFECT=NONE
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.request import OpenerDirector

from src.governance.current_productive_real_venue_post_admission_v1 import (
    STATUS_POST_ADMISSION_GRANTED,
    evaluate_real_venue_post_admission_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_post_safety_veto_v1 import (
    CurrentPostSafetyVetoError,
    resolve_current_post_safety_context_v1,
)
from .current_productive_post_venue_quantity_v1 import (
    CurrentPostVenueQuantityError,
    inspect_current_post_venue_quantity_v1,
)
from .current_productive_post_pending_observation_v1 import (
    CurrentPostPendingObservationError,
    inspect_current_post_pending_v1,
)
from .current_productive_post_budget_admission_v1 import (
    CurrentPostBudgetAdmissionError,
    capture_current_post_budget_admission_v1,
    inspect_current_post_budget_admission_v1,
)
from .current_productive_post_position_close_v1 import (
    CurrentPostPositionCloseError,
    inspect_current_post_position_close_v1,
)
from .current_productive_shared_post_owner_authority_v1 import (
    SharedPostOwnerAuthorityError,
    SharedPostOwnerClaimV1,
)
from src.ops.full_core_live_path_composition_root_v1.checkout_independent_credential_os_native_store_acquisition_v1 import (
    REAL_KEYCHAIN_ACCESS_AUTHORIZED,
    REAL_KEYCHAIN_ACCESS_IMPLEMENTED,
    OsNativeStoreLookupBackendV1,
)
from src.ops.full_core_live_path_composition_root_v1.constants_v1 import (
    EXTERNAL_EFFECT_AUTHORIZED,
    POST_ALLOWED,
    REAL_VENUE_POST_ALLOWED,
    current_productive_first_real_blocker_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_k1_opaque_signing_handle_from_macos_os_native_store_v1 import (
    OWNER_GO as K1_OPAQUE_SIGNING_OWNER_GO,
    CurrentProductiveK1OpaqueSigningHandleError,
    open_current_productive_k1_opaque_signing_handle_session_v1,
)
from src.ops.full_core_live_path_composition_root_v1.envelope_bound_external_effect_send_seam_v1 import (
    FullCoreEnvelopeBoundSendSeamError,
    _payload_from_envelope_v1,
    attempt_envelope_bound_external_effect_send_v1,
    inspect_original_portfolio_execution_context_v1,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
    FullCoreExternalEffectDurableConsumeError,
    claim_original_permit_transport_attempt_v1,
    finalize_external_effect_durable_consume_v1,
    load_external_effect_durable_consume_v1,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_v1 import (
    ExternalEffectPermitV1,
    FullCoreExternalEffectPermitError,
    assert_permit_matches_envelope_v1,
    issue_external_effect_permit_v1,
)
from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
    ISSUED_FOR_EXACT_ACTION,
    FinalOrderEnvelopeV1,
    FullCoreFinalOrderEnvelopeError,
    assert_envelope_unmodified_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
    FullCoreCurrentPostOwnerGrantVetoError,
    FullCoreCurrentPostSafetyVetoError,
    FullCoreCurrentPostQuantityVetoError,
    FullCoreCurrentPostPendingVetoError,
    FullCoreCurrentPostBudgetVetoError,
    FullCoreCurrentPostPositionCloseVetoError,
    FullCoreProductiveHttpPostError,
    FullCoreProductiveHttpTradeOrderTransportV1,
    FullCoreTradeOrderPostResultV1,
)
from .full_core_post_response_to_ack_mapper_v1 import (
    FullCorePostSubmitJoinResultV1,
    classify_full_core_post_result_v1,
)
from src.ops.full_core_live_path_composition_root_v1.gated_productive_wire_transport_v1 import (
    FullCoreSendCredentialHandleV1,
)
from src.ops.full_core_live_path_composition_root_v1.submission_authorized_v1 import (
    STEP_29Q_PLAN_ONLY,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
    MAX_POSITIONS_EFFECTIVE,
)

POST_OWNER_GO = (
    "OWNER_GO_CURRENT_PRODUCTIVE_ACTUAL_VENUE_POST_WITH_FRESH_ENVELOPE_BOUND_SINGLE_USE_PERMIT_V1"
)
POST_GO_STATUS = "UNCONSUMED"
POST_GO_CONSUMED = False
THIS_SLICE = (
    "CURRENT_PRODUCTIVE_ONE_SHOT_FRESH_ENVELOPE_PERMIT_MINT_DURABLE_CONSUME_AND_POST_JOIN_V1"
)
JOIN_SEAM_ID = (
    "CURRENT_PRODUCTIVE_ONE_SHOT_FRESH_ENVELOPE_PERMIT_MINT_DURABLE_CONSUME_AND_POST_JOIN_V1"
)
_WIRE_BODY_KEYS = frozenset(
    {"clOrdId", "instId", "side", "ordType", "sz", "tdMode", "px", "posSide", "reduceOnly"}
)


class CurrentProductiveOneShotFreshEnvelopeJoinError(RuntimeError):
    """Fail-closed one-shot fresh-envelope join violation."""


@dataclass
class OneShotJoinProbeV1:
    """Non-secret call-order probe. Never stores credential material."""

    events: list[str] = field(default_factory=list)
    http_post_attempts: int = 0
    observed_transport_venue_live_contact: int = 0
    external_effect_count: int = 0
    permit_minted: bool = False
    one_shot_real_post_forwarded: bool = False
    minted_permit: ExternalEffectPermitV1 | None = field(default=None, repr=False)


@dataclass(frozen=True)
class OneShotJoinResultV1:
    outcome: str
    permit_id: str
    envelope_id: str
    envelope_digest: str
    durable_consumed: bool
    http_post_attempts: int
    external_effect_count: int
    unknown_outcome: bool
    post_go_status: str
    step_29q_status: str
    http_status: int = 0
    post_outcome_phase: str = ""
    post_submit_join: FullCorePostSubmitJoinResultV1 | None = None


def _assert_standing_pins_v1() -> None:
    if REAL_KEYCHAIN_ACCESS_AUTHORIZED is True or REAL_KEYCHAIN_ACCESS_IMPLEMENTED is True:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(
            "STANDING_REAL_KEYCHAIN_ACCESS_MUST_REMAIN_FALSE"
        )
    if (
        EXTERNAL_EFFECT_AUTHORIZED is True
        or POST_ALLOWED is True
        or REAL_VENUE_POST_ALLOWED is True
    ):
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("POST_STANDING_MUST_REMAIN_FALSE")
    if POST_GO_CONSUMED is True or POST_GO_STATUS != "UNCONSUMED":
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("POST_GO_MUST_REMAIN_UNCONSUMED")
    if str(STEP_29Q_PLAN_ONLY) != "PLAN_ONLY":
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("STEP_29Q_MUST_REMAIN_PLAN_ONLY")
    if int(MAX_POSITIONS_EFFECTIVE) != 1:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(
            "MAX_POSITIONS_EFFECTIVE_MUST_REMAIN_ONE"
        )
    blocker = current_productive_first_real_blocker_v1()
    if blocker != (
        "OWNER_GO_REQUIRED_FOR_ACTUAL_VENUE_POST_WITH_FRESH_ENVELOPE_BOUND_SINGLE_USE_PERMIT"
    ):
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("FIRST_REAL_BLOCKER_DRIFT")


def _reject_request_shape_v1(
    *,
    retry_allowed: bool,
    second_submit_allowed: bool,
    max_post_count: int,
    rerank: bool,
    reselect: bool,
    sizing_recompute: bool,
    mv2_double_play_reevaluate: bool,
) -> None:
    if retry_allowed is True:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("RETRY_ALLOWED_FORBIDDEN")
    if second_submit_allowed is True:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("SECOND_SUBMIT_FORBIDDEN")
    if int(max_post_count) != 1:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("MAX_POST_COUNT_NOT_ONE")
    if (
        rerank is True
        or reselect is True
        or sizing_recompute is True
        or mv2_double_play_reevaluate is True
    ):
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("DECISION_BACKFLOW_FORBIDDEN")


def mint_current_productive_one_shot_post_permit_v1(envelope, *, veto):
    """Mint for the exact one-shot Owner-GO under the original safety readback."""
    return issue_external_effect_permit_v1(
        envelope,
        authority_ref=POST_OWNER_GO,
        kill_switch_blocked=veto.blocked,
        durable_kill_switch_evidence_status=veto.evidence_status,
        filegate_denied=veto.blocked,
    )


def assert_one_shot_join_permit_constraints_v1(
    permit: ExternalEffectPermitV1,
    envelope: FinalOrderEnvelopeV1,
) -> None:
    """Deny wrong authority, digest drift, and any non-single-use shape."""

    try:
        assert_permit_matches_envelope_v1(permit, envelope)
    except FullCoreExternalEffectPermitError as exc:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    if str(permit.authority_ref or "") != POST_OWNER_GO:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("AUTHORITY_REF_MISMATCH")
    if permit.issued_for_exact_action != ISSUED_FOR_EXACT_ACTION:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("ISSUED_FOR_EXACT_ACTION_MISMATCH")
    if permit.single_use is not True or int(permit.max_post_count) != 1:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("SINGLE_USE_REQUIRED")
    if permit.retry_allowed is True or permit.second_submit_allowed is True:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("RETRY_OR_SECOND_SUBMIT_FORBIDDEN")


class _DurableConsumeThenK1HttpTransportV1:
    """Send-seam transport. Consume is already durable before this object runs."""

    def __init__(
        self,
        *,
        envelope: FinalOrderEnvelopeV1,
        store_root: Path | str,
        k1_backend: OsNativeStoreLookupBackendV1 | None,
        opener_factory: Callable[[], OpenerDirector] | None,
        probe: OneShotJoinProbeV1,
        send_handle: FullCoreSendCredentialHandleV1,
        post_safety_context=None,
        post_quantity_context=None,
        post_pending_context=None,
        portfolio_budget_owner=None,
        portfolio_reservation_id="",
        execution_identity=None,
        permit=None,
        post_position_close_context=None,
        shared_post_owner_claim: SharedPostOwnerClaimV1 | None = None,
        testnet_entry_context=None,
        testnet_signing_handle=None,
    ) -> None:
        self._envelope = envelope
        self._store_root = store_root
        self._k1_backend = k1_backend
        self._opener_factory = opener_factory
        self._probe = probe
        self._send_handle = send_handle
        self._post_safety_context = post_safety_context
        self._shared_post_owner_claim = shared_post_owner_claim
        self._post_quantity_context = post_quantity_context
        self._post_pending_context = post_pending_context
        self._portfolio_budget_owner = portfolio_budget_owner
        self._portfolio_reservation_id = portfolio_reservation_id
        self._execution_identity = execution_identity
        self._permit = permit
        self._post_position_close_context = post_position_close_context
        self._testnet_entry_context = testnet_entry_context
        self._testnet_signing_handle = testnet_signing_handle

    def _inspect_order_v1(self, attempt):
        if self._testnet_entry_context is not None:
            try:
                self._testnet_entry_context.inspect_v1(
                    envelope=self._envelope,
                    signing_handle=self._testnet_signing_handle,
                    claim=self._shared_post_owner_claim,
                    stage="BEFORE_K1",
                )
            except (ValueError, RuntimeError, OSError) as exc:
                attempt.abort_before_transport_v1(reason_code=str(exc))
                raise FullCoreCurrentPostOwnerGrantVetoError(str(exc)) from exc
        if self._post_position_close_context is not None:
            try:
                inspect_current_post_position_close_v1(
                    self._post_position_close_context,
                    envelope=self._envelope,
                    transport_attempt=attempt,
                    stage="BEFORE_K1",
                )
            except CurrentPostPositionCloseError as exc:
                attempt.abort_before_transport_v1(reason_code=str(exc))
                raise FullCoreCurrentPostPositionCloseVetoError(str(exc)) from exc
            return None
        try:
            inspect_current_post_venue_quantity_v1(
                self._post_quantity_context, envelope=self._envelope, stage="BEFORE_K1"
            )
            inspect_current_post_pending_v1(
                self._post_pending_context,
                envelope=self._envelope,
                stage="BEFORE_K1",
                execution_environment="TESTNET"
                if self._testnet_entry_context is not None
                else "LIVE",
            )
        except (CurrentPostVenueQuantityError, CurrentPostPendingObservationError) as exc:
            attempt.abort_before_transport_v1(reason_code=str(exc))
            raise FullCoreProductiveHttpPostError(str(exc)) from exc
        try:
            budget_context = capture_current_post_budget_admission_v1(
                owner=self._portfolio_budget_owner,
                reservation_id=self._portfolio_reservation_id,
                envelope=self._envelope,
                identity=self._execution_identity,
                permit=self._permit,
                transport_attempt=attempt,
            )
            inspect_current_post_budget_admission_v1(
                budget_context,
                envelope=self._envelope,
                transport_attempt=attempt,
                stage="BEFORE_K1",
            )
            return budget_context
        except CurrentPostBudgetAdmissionError as exc:
            attempt.abort_before_transport_v1(reason_code=str(exc))
            raise FullCoreCurrentPostBudgetVetoError(str(exc)) from exc

    def post_trade_order(
        self,
        *,
        payload: Mapping[str, Any],
        permit_id: str,
        envelope_id: str,
        envelope_digest: str,
        one_shot_real_post: bool = False,
    ) -> Any:
        existing = load_external_effect_durable_consume_v1(store_root=self._store_root)
        if existing.get("durable_consumed") is not True:
            raise FullCoreProductiveHttpPostError("DURABLE_CONSUME_NOT_BEFORE_TRANSPORT")
        record = existing.get("record") or {}
        if str(record.get("permit_id") or "") != permit_id:
            raise FullCoreProductiveHttpPostError("DURABLE_PERMIT_ID_MISMATCH")
        if str(record.get("durable_state") or "") != "SENT_INITIATED":
            raise FullCoreProductiveHttpPostError("DURABLE_STATE_NOT_SENT_INITIATED")
        if str(record.get("envelope_id") or "") != envelope_id:
            raise FullCoreProductiveHttpPostError("DURABLE_ENVELOPE_ID_MISMATCH")
        if str(record.get("envelope_digest") or "") != envelope_digest:
            raise FullCoreProductiveHttpPostError("DURABLE_ENVELOPE_DIGEST_MISMATCH")
        if record.get("retry_allowed") is True or record.get("resubmit_allowed") is True:
            raise FullCoreProductiveHttpPostError("DURABLE_RETRY_FORBIDDEN")
        expected = _payload_from_envelope_v1(self._envelope)
        if dict(payload) != expected or not set(payload).issubset(_WIRE_BODY_KEYS):
            raise FullCoreProductiveHttpPostError("WIRE_BODY_ENVELOPE_MISMATCH")
        try:
            attempt = claim_original_permit_transport_attempt_v1(
                store_root=self._store_root,
                permit_id=permit_id,
                envelope_id=envelope_id,
                envelope_digest=envelope_digest,
            )
        except FullCoreExternalEffectDurableConsumeError as exc:
            raise FullCoreProductiveHttpPostError(str(exc)) from exc
        try:
            safety = resolve_current_post_safety_context_v1(
                self._envelope, self._post_safety_context, stage="BEFORE_K1"
            )
        except CurrentPostSafetyVetoError as exc:
            attempt.abort_before_transport_v1(reason_code=str(exc))
            raise FullCoreProductiveHttpPostError(str(exc)) from exc
        budget_context = self._inspect_order_v1(attempt)
        self._probe.events.append("DURABLE_CONSUME_OBSERVED")
        self._probe.one_shot_real_post_forwarded = one_shot_real_post is True
        try:
            if self._shared_post_owner_claim is not None:
                try:
                    self._shared_post_owner_claim.recheck_v1()
                except SharedPostOwnerAuthorityError as exc:
                    raise FullCoreCurrentPostOwnerGrantVetoError(str(exc)) from exc
            from contextlib import nullcontext
            from types import SimpleNamespace

            session_source = (
                nullcontext(SimpleNamespace(signing_handle=self._testnet_signing_handle))
                if self._testnet_entry_context is not None
                else open_current_productive_k1_opaque_signing_handle_session_v1(
                    owner_go=K1_OPAQUE_SIGNING_OWNER_GO,
                    backend=self._k1_backend,
                )
            )
            with session_source as session:
                self._probe.events.append("K1_BOUND")
                self._probe.events.append("HTTP_POST_ENTER")
                http = FullCoreProductiveHttpTradeOrderTransportV1(
                    handle=self._send_handle,
                    signing_handle=session.signing_handle,
                    opener_factory=self._opener_factory,
                    post_safety_context=safety,
                    transport_attempt=attempt,
                    post_quantity_context=self._post_quantity_context,
                    post_pending_context=self._post_pending_context,
                    post_budget_context=budget_context,
                    post_position_close_context=self._post_position_close_context,
                    shared_post_owner_claim=self._shared_post_owner_claim,
                    testnet_entry_context=self._testnet_entry_context,
                )
                try:
                    result = http.post_trade_order(
                        payload=payload,
                        permit_id=permit_id,
                        envelope_id=envelope_id,
                        envelope_digest=envelope_digest,
                        one_shot_real_post=one_shot_real_post,
                    )
                finally:
                    self._probe.http_post_attempts += int(http.post_count)
                    if http.venue_live_contact is True:
                        self._probe.observed_transport_venue_live_contact += 1
                        if self._opener_factory is None:
                            self._probe.external_effect_count += 1
                if self._testnet_entry_context is not None:
                    self._testnet_entry_context.retain_post_result_v1(result, permit_id=permit_id)
                return result
        except (
            FullCoreCurrentPostOwnerGrantVetoError,
            FullCoreCurrentPostSafetyVetoError,
            FullCoreCurrentPostQuantityVetoError,
            FullCoreCurrentPostPendingVetoError,
            FullCoreCurrentPostBudgetVetoError,
            FullCoreCurrentPostPositionCloseVetoError,
        ) as exc:
            # K1 context has exited. Only the original still-PRE_SOCKET claim
            # can close negatively; a matching error string or zero counter
            # can never overwrite a recorded MAY_HAVE_SENT boundary.
            try:
                attempt.abort_before_transport_v1(reason_code=str(exc))
                self._probe.events.append("DURABLE_ABORTED_BEFORE_TRANSPORT")
            except (FullCoreExternalEffectDurableConsumeError, OSError):
                self._probe.events.append("DURABLE_ABORT_UNPROVEN")
            raise
        except CurrentProductiveK1OpaqueSigningHandleError as exc:
            self._probe.events.append("K1_FAILED")
            raise FullCoreProductiveHttpPostError("K1_SIGNING_HANDLE_UNAVAILABLE") from exc


def attempt_current_productive_one_shot_fresh_envelope_permit_mint_durable_consume_and_post_join_v1(
    *,
    envelope: FinalOrderEnvelopeV1,
    post_owner_go: str,
    store_root: Path | str | None,
    k1_backend: OsNativeStoreLookupBackendV1 | None,
    opener_factory: Callable[[], OpenerDirector] | None = None,
    probe: OneShotJoinProbeV1 | None = None,
    retry_allowed: bool = False,
    second_submit_allowed: bool = False,
    max_post_count: int = 1,
    rerank: bool = False,
    reselect: bool = False,
    sizing_recompute: bool = False,
    mv2_double_play_reevaluate: bool = False,
    portfolio_budget_owner=None,
    portfolio_reservation_id: str = "",
    execution_identity=None,
    execution_plan_context=None,
    post_safety_context=None,
    post_quantity_context=None,
    post_pending_context=None,
    post_position_close_context=None,
    shared_post_owner_claim: SharedPostOwnerClaimV1 | None = None,
    testnet_entry_context=None,
    testnet_signing_handle=None,
) -> OneShotJoinResultV1:
    """Mint, durable-consume, then sign and post through the existing transport.

    Without the exact POST Owner-GO this returns no permit and does not touch
    transport. A passed GO is not marked consumed.
    """

    _assert_standing_pins_v1()
    observed = probe if probe is not None else OneShotJoinProbeV1()
    _reject_request_shape_v1(
        retry_allowed=retry_allowed,
        second_submit_allowed=second_submit_allowed,
        max_post_count=max_post_count,
        rerank=rerank,
        reselect=reselect,
        sizing_recompute=sizing_recompute,
        mv2_double_play_reevaluate=mv2_double_play_reevaluate,
    )
    if str(post_owner_go or "") != POST_OWNER_GO:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("POST_GO_REQUIRED")
    if store_root is None:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("DURABLE_STORE_REQUIRED")
    try:
        assert_envelope_unmodified_v1(envelope)
    except FullCoreFinalOrderEnvelopeError as exc:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    if envelope.issued_for_exact_action != ISSUED_FOR_EXACT_ACTION:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("ISSUED_FOR_EXACT_ACTION_MISMATCH")
    execution_environment = "LIVE"
    if testnet_entry_context is not None:
        from src.ops.btc_demo_entry_submit_v1 import BtcDemoEntryPostContextV1

        if (
            type(testnet_entry_context) is not BtcDemoEntryPostContextV1
            or type(shared_post_owner_claim) is not SharedPostOwnerClaimV1
            or post_position_close_context is not None
            or testnet_entry_context.host.budget.owner is not portfolio_budget_owner
            or testnet_entry_context.reservation_id != portfolio_reservation_id
            or testnet_entry_context.plan_context != execution_plan_context
            or testnet_entry_context.pending_context is not post_pending_context
            or testnet_entry_context.quantity_context is not post_quantity_context
            or testnet_entry_context.store_root_v1() != Path(store_root)
        ):
            raise CurrentProductiveOneShotFreshEnvelopeJoinError("BTC_DEMO_ENTRY_CONTEXT_MISMATCH")
        testnet_entry_context.inspect_v1(
            envelope=envelope,
            signing_handle=testnet_signing_handle,
            claim=shared_post_owner_claim,
            stage="BEFORE_DEMO_PERMIT",
        )
        execution_environment = "TESTNET"
    elif testnet_signing_handle is not None:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError("SIGNER_ENVIRONMENT_MISMATCH")
    original_context = None
    if post_position_close_context is None:
        try:
            original_context = inspect_original_portfolio_execution_context_v1(
                envelope=envelope,
                portfolio_budget_owner=portfolio_budget_owner,
                portfolio_reservation_id=portfolio_reservation_id,
                execution_identity=execution_identity,
                execution_plan_context=execution_plan_context,
                required_execution_environment=execution_environment,
            )
        except FullCoreEnvelopeBoundSendSeamError as exc:
            raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    elif (
        portfolio_budget_owner is not None
        or portfolio_reservation_id
        or execution_identity is not None
        or execution_plan_context is not None
        or post_quantity_context is not None
        or post_pending_context is not None
    ):
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(
            "POSITION_CLOSE_ENTRY_CONTEXT_CONFLICT"
        )
    try:
        safety = resolve_current_post_safety_context_v1(
            envelope, post_safety_context, stage="BEFORE_ACTUAL_PERMIT"
        )
        veto = safety.inspect_v1(stage="ACTUAL_PERMIT_SOURCE")
    except CurrentPostSafetyVetoError as exc:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    try:
        if post_position_close_context is not None:
            inspect_current_post_position_close_v1(
                post_position_close_context,
                envelope=envelope,
                store_root=store_root,
                stage="BEFORE_ACTUAL_PERMIT",
                verify_retained=True,
            )
            account = post_position_close_context.recovery.account
            action = "L10_CLOSE"
        else:
            inspect_current_post_venue_quantity_v1(
                post_quantity_context, envelope=envelope, stage="BEFORE_ACTUAL_PERMIT"
            )
            pending = inspect_current_post_pending_v1(
                post_pending_context,
                envelope=envelope,
                stage="BEFORE_ACTUAL_PERMIT",
                expected_account=original_context["account"]
                if original_context is not None
                else None,
                execution_environment=execution_environment,
            )
            account = pending["account"]
            action = "ENTER"
    except (
        CurrentPostPositionCloseError,
        CurrentPostVenueQuantityError,
        CurrentPostPendingObservationError,
    ) as exc:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    if shared_post_owner_claim is not None:
        if type(shared_post_owner_claim) is not SharedPostOwnerClaimV1:
            raise CurrentProductiveOneShotFreshEnvelopeJoinError("POST_GRANT_CLAIM_INVALID")
        try:
            shared_post_owner_claim.inspect_v1(
                envelope_digest=envelope.envelope_digest,
                attempt_root=Path(store_root),
                account=account,
                action=action,
                execution_environment=execution_environment,
            )
        except SharedPostOwnerAuthorityError as exc:
            raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    permit = mint_current_productive_one_shot_post_permit_v1(envelope, veto=veto)
    observed.permit_minted = True
    observed.minted_permit = permit
    observed.events.append("PERMIT_MINTED")
    assert_one_shot_join_permit_constraints_v1(permit, envelope)
    admission = evaluate_real_venue_post_admission_v1(
        post_owner_go=post_owner_go,
        one_shot_real_post=True,
        permit=permit,
        store_root=store_root,
        **(
            {"shared_post_owner_claim_digest": shared_post_owner_claim.receipt_digest_v1()}
            if shared_post_owner_claim is not None
            else {}
        ),
    )
    if (
        admission.post_admission_granted is not True
        or admission.admission_status != STATUS_POST_ADMISSION_GRANTED
        or admission.reason_codes
    ):
        codes = ",".join(admission.reason_codes) or admission.admission_status
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(
            f"REAL_VENUE_POST_ADMISSION_DENIED:{codes}"
        )
    observed.events.append("POST_ADMISSION_GRANTED")
    send_handle = FullCoreSendCredentialHandleV1(
        handle_id="full-core-one-shot-join-send-handle",
        bound=True,
        material_loaded=False,
    )
    transport = _DurableConsumeThenK1HttpTransportV1(
        envelope=envelope,
        store_root=store_root,
        k1_backend=k1_backend,
        opener_factory=opener_factory,
        probe=observed,
        send_handle=send_handle,
        post_safety_context=safety,
        post_quantity_context=post_quantity_context,
        post_pending_context=post_pending_context,
        portfolio_budget_owner=portfolio_budget_owner,
        portfolio_reservation_id=portfolio_reservation_id,
        execution_identity=execution_identity,
        permit=permit,
        post_position_close_context=post_position_close_context,
        shared_post_owner_claim=shared_post_owner_claim,
        testnet_entry_context=testnet_entry_context,
        testnet_signing_handle=testnet_signing_handle,
    )
    try:
        seam = attempt_envelope_bound_external_effect_send_v1(
            envelope=envelope,
            permit=permit,
            store_root=store_root,
            transport=transport,
            handle=send_handle,
            portfolio_budget_owner=portfolio_budget_owner,
            portfolio_reservation_id=portfolio_reservation_id,
            execution_identity=execution_identity,
            execution_plan_context=execution_plan_context,
            post_safety_context=safety,
            post_quantity_context=post_quantity_context,
            post_pending_context=post_pending_context,
            execution_environment=execution_environment,
        )
    except FullCoreEnvelopeBoundSendSeamError as exc:
        raise CurrentProductiveOneShotFreshEnvelopeJoinError(str(exc)) from exc
    join_http = 0
    join_phase = ""
    if seam.post_submit_join is not None:
        join_http = int(seam.post_submit_join.http_status)
        join_phase = str(seam.post_submit_join.recon_class or "")
    return OneShotJoinResultV1(
        outcome=str(seam.outcome),
        permit_id=permit.permit_id,
        envelope_id=envelope.envelope_id,
        envelope_digest=envelope.envelope_digest,
        durable_consumed=seam.durable_consumed is True,
        http_post_attempts=int(observed.http_post_attempts),
        external_effect_count=int(observed.external_effect_count),
        unknown_outcome=seam.unknown_outcome is True,
        post_go_status=POST_GO_STATUS,
        step_29q_status=STEP_29Q_PLAN_ONLY,
        http_status=join_http,
        post_outcome_phase=join_phase,
        post_submit_join=seam.post_submit_join,
    )


def execute_authenticated_net_reversal_post_v1(
    *,
    lane_pair,
    recovery,
    authenticated_entry,
    authorization,
    baseline_origin_main_sha,
    perform_real_venue_post: bool,
    k1_backend: OsNativeStoreLookupBackendV1 | None = None,
    opener_factory: Callable[[], OpenerDirector] | None = None,
    execution_integrity_backend=None,
    testnet_signing_handle=None,
) -> FullCoreTradeOrderPostResultV1:
    """Send the sealed occupied-slot net order under its original one-shot grant."""
    from .current_productive_double_play_reversal_v1 import (
        _prepare_authenticated_net_reversal_post_v1,
    )

    testnet = recovery.host.execution_environment == "TESTNET"
    if perform_real_venue_post is not True or (not testnet and k1_backend is None):
        raise ValueError("POST_AUTHORITY_REVERSAL_EXPLICIT_SEND_AND_K1_REQUIRED")
    if testnet:
        from .checkout_independent_credential_okx_venue_auth_headers_v1 import (
            FullCoreK1BoundVenueAuthHandleV1,
            require_same_k1_venue_credential_v1,
        )

        if (
            type(testnet_signing_handle) is not FullCoreK1BoundVenueAuthHandleV1
            or testnet_signing_handle.execution_environment != "TESTNET"
        ):
            raise ValueError("POST_AUTHORITY_REVERSAL_TESTNET_SIGNER_REQUIRED")
        require_same_k1_venue_credential_v1(
            recovery.authenticated_reconciliation.original_handle_v1(), testnet_signing_handle
        )
    elif testnet_signing_handle is not None:
        raise ValueError("POST_AUTHORITY_REVERSAL_SIGNER_ENVIRONMENT_MISMATCH")
    context, safety, attempt, claim = _prepare_authenticated_net_reversal_post_v1(
        lane_pair=lane_pair,
        recovery=recovery,
        authenticated_entry=authenticated_entry,
        authorization=authorization,
        baseline_origin_main_sha=baseline_origin_main_sha,
        execution_integrity_backend=execution_integrity_backend,
    )
    envelope = context.envelope
    try:
        from contextlib import nullcontext
        from types import SimpleNamespace

        session_source = (
            nullcontext(SimpleNamespace(signing_handle=testnet_signing_handle))
            if testnet
            else open_current_productive_k1_opaque_signing_handle_session_v1(
                owner_go=K1_OPAQUE_SIGNING_OWNER_GO, backend=k1_backend
            )
        )
        with session_source as session:
            sender = FullCoreProductiveHttpTradeOrderTransportV1(
                handle=FullCoreSendCredentialHandleV1(
                    handle_id=session.signing_handle.handle_id, bound=True, material_loaded=False
                ),
                signing_handle=session.signing_handle,
                opener_factory=opener_factory,
                post_safety_context=safety,
                transport_attempt=attempt,
                post_net_reversal_context=context,
                shared_post_owner_claim=claim,
            )
            result = sender.post_trade_order(
                payload=_payload_from_envelope_v1(envelope),
                permit_id=attempt.permit_id,
                envelope_id=attempt.envelope_id,
                envelope_digest=attempt.envelope_digest,
                one_shot_real_post=perform_real_venue_post,
            )
    except (ValueError, RuntimeError, OSError):
        record = load_external_effect_durable_consume_v1(store_root=attempt.store_root)["record"]
        if record["transport_attempt"]["phase"] == "PRE_SOCKET":
            attempt.abort_before_transport_v1(reason_code="POST_AUTHORITY_REVERSAL_SEND_DENIED")
        raise

    outcome = classify_full_core_post_result_v1(
        result=result, sent_clordid=envelope.client_order_id
    )
    finalize_external_effect_durable_consume_v1(
        store_root=attempt.store_root,
        permit_id=attempt.permit_id,
        envelope_id=attempt.envelope_id,
        envelope_digest=attempt.envelope_digest,
        outcome=outcome["classification"],
        observed_post_count=sender.post_count,
    )
    return result


def prove_one_shot_join_standing_boundary_v1() -> dict[str, str]:
    _assert_standing_pins_v1()
    return {
        "POST_GO_STATUS": POST_GO_STATUS,
        "POST_GO_CONSUMED": "false",
        "EXTERNAL_EFFECT_AUTHORIZED": "false",
        "POST_ALLOWED": "false",
        "REAL_VENUE_POST_ALLOWED": "false",
        "REAL_KEYCHAIN_ACCESS_AUTHORIZED": "false",
        "REAL_KEYCHAIN_ACCESS_IMPLEMENTED": "false",
        "STEP_29Q_STATUS": STEP_29Q_PLAN_ONLY,
        "EXTERNAL_EFFECT_COUNT": "0",
        "FIRST_REAL_BLOCKER": current_productive_first_real_blocker_v1(),
        "MAX_POSITIONS_EFFECTIVE": str(int(MAX_POSITIONS_EFFECTIVE)),
        "JOIN_SEAM_ID": JOIN_SEAM_ID,
    }
