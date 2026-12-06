"""Reconcile the exact OKX Demo permission refusal against its authenticated readback."""

from dataclasses import replace
from datetime import datetime
import json
import time

from src.ops.btc_demo_budget_owner_v3 import BtcDemoBudgetOwnerV3
from src.ops.btc_demo_session_control_v1 import validate_session_control_v1
from src.ops.execution_reconciliation_proof_store_v1 import (
    _decode_get,
    _read_private_file,
    _unique_json_object,
    read_authenticated_execution_reconciliation_source_v1,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
    load_external_effect_durable_consume_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_exchange_reconciliation_v1 import (
    FullCoreExchangeReconciliationDecisionV1,
    OUTCOME_CONFIRMED_REJECTED,
    REASON_TRANSPORT_UNKNOWN,
    parse_exchange_reconciliation_identity_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_post_response_to_ack_mapper_v1 import (
    classify_full_core_post_result_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
    FullCoreTradeOrderPostResultV1,
    TRANSPORT_CLASS_PRODUCTIVE_HTTP,
)
from src.ops.portfolio_capital_reservation_budget_v1.contract_v1 import ReservationStateV1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.portfolio_capital_reservation_budget_v1.execution_v1 import validate_link_v1


def permission_refusal_v1(post, record, identity):
    result = FullCoreTradeOrderPostResultV1(**post["transport"])
    attempt = record["transport_attempt"]
    classification = classify_full_core_post_result_v1(
        result=result, sent_clordid=identity.clordid, transport_error=result.transport_error_class
    )
    return (
        identity.execution_environment == "TESTNET"
        and identity.slot_id == "LANE_3"
        and identity.venue == "okx"
        and not identity.exchange_ord_id
        and record["execution_identity"] == identity.to_dict()
        and record["execution_identity_digest"] == identity.identity_digest()
        and record["permit_id"] == post["permit_id"] == identity.send_permit_id
        and record["envelope_digest"] == post["envelope_digest"] == identity.envelope_digest
        and record["post_count"] == record["max_post_count"] == 1
        and record["consumed"] is True
        and record["durable_state"] == "SENT_INITIATED"
        and record["resubmit_allowed"] is False
        and attempt["phase"] == "MAY_HAVE_SENT"
        and attempt["socket_boundary_at_utc"] == post["socket_boundary_at_utc"]
        and post["schema"] == "btc_demo_entry_post_result.v1"
        and post["reservation_id"] == identity.portfolio_reservation_id
        and post["submit_attempt_id"] == identity.submit_attempt_id
        and post["client_order_id"] == identity.clordid
        and result.transport_class == TRANSPORT_CLASS_PRODUCTIVE_HTTP
        and result.endpoint == "/api/v5/trade/order"
        and result.method == "POST"
        and result.http_status == 401
        and result.venue_live_contact is True
        and result.post_attempted is True
        and result.unknown_outcome is False
        and result.outcome_phase == "VENUE_RESPONSE_PARSED"
        and result.transport_error_class == "HTTPError"
        and result.payload
        == {
            "code": "50123",
            "msg": "This API Key does not have trading permission for the Crypto",
        }
        and post["classification"] == classification
        and classification["classification"] == "REJECTED"
    )


def _empty_after_refusal(proof_root, proof):
    # The proof reader already verified all six endpoints, account and attempt.
    # Re-bind each decoded body to its authenticated GET before inspecting it.
    packet = json.loads(
        _read_private_file(proof_root / (proof.revision_ref[1] + ".json")),
        object_pairs_hook=_unique_json_object,
    )
    reads = [_decode_get(row) for row in packet["record"]["gets"]]
    return tuple(get for get, _ in reads) == proof.gets and all(
        body["code"] == code and body["data"] == []
        for (_, body), code in zip(reads[1:], ("0", "0", "0", "0", "51603"), strict=True)
    )


def _prior_exchange_evidence(owner, identity):
    # A later empty query cannot erase an earlier confirmed order or fill.
    checksum = owner._store.head
    for sequence in range(owner._store.sequence, identity.budget_submit_sequence, -1):
        row = owner._store.read_revision_v1(sequence, checksum)
        checksum = row["previous"]
        link = row["state"]["execution_links"][identity.portfolio_reservation_id]
        evidence = link["reconciliation"] or {}
        if evidence and (
            evidence.get("matched") is not False
            or evidence.get("confirmed_filled_qty_floor") != "0"
            or evidence.get("reason_codes") != [REASON_TRANSPORT_UNKNOWN]
        ):
            return True
    return False


def read_permission_refusal_v1(owner, rid):
    with owner._lock:
        link = owner._execution_links[rid]
        validate_link_v1(owner, rid, link)
        lane = owner._store.root.parents[1] / "LANE_3"
        root = lane / "entry-submit" / link["identity"]["envelope_digest"]
        if root.resolve() != root or str(root) != link.get("transport_store_root"):
            return None
        path = root / "post-result.json"
        if not path.exists():
            return None
        post = json.loads(_read_private_file(path), object_pairs_hook=_unique_json_object)
        identity = parse_exchange_reconciliation_identity_v1(link["identity"])
        loaded = load_external_effect_durable_consume_v1(store_root=root)
        if loaded["durable_consumed"] and permission_refusal_v1(post, loaded["record"], identity):
            return post, loaded["record"]
        return None


def _refresh_negative_reads(transport, proof):
    from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
        FullCoreProductiveReadOnlyGetTransportV1,
    )

    if (
        type(transport) is not FullCoreProductiveReadOnlyGetTransportV1
        or transport.execution_environment != "TESTNET"
        or transport.offline_l10_close
    ):
        raise ValueError("SLOT3_DEMO_AUTHENTICATED_GET_REQUIRED")
    receipts = []
    for original, code in zip(proof.gets, ("0", "0", "0", "0", "0", "51603"), strict=True):
        result, raw = transport.get_authenticated_response_v1(
            endpoint=original.endpoint, pretrade_decision_id=original.decision_id
        )
        if (
            not result.get_performed
            or not result.auth_header_sent
            or result.error_class
            or not result.venue_live_contact
            or result.historical_reuse
            or result.http_status != 200
            or result.endpoint != original.endpoint
        ):
            raise ValueError("SLOT3_DEMO_PRIVATE_GET_UNPROVEN")
        body = json.loads(raw, object_pairs_hook=_unique_json_object)
        if body.get("code") != code:
            raise ValueError("SLOT3_DEMO_PRIVATE_GET_CONTRADICTION")
        if original.endpoint == "/api/v5/account/config":
            if len(body["data"]) != 1 or body["data"][0]["uid"] != proof.account:
                raise ValueError("SLOT3_DEMO_ACCOUNT_CHANGED")
        elif body.get("data") != []:
            raise ValueError("SLOT3_DEMO_EXPOSURE_UNRESOLVED")
        receipts.append(
            dict(
                endpoint=result.endpoint,
                acquired_at=result.acquired_at_utc,
                body_sha256=result.body_sha256,
                code=code,
            )
        )
    return receipts


def reconcile_permission_refusal_v1(owner, proof, *, transport):
    """Use the original owner transaction. A missing or contradictory proof retains custody."""
    if type(owner) is not BtcDemoBudgetOwnerV3:
        raise ValueError("SLOT3_DEMO_OWNER_REQUIRED")
    with owner._lock:
        rid = proof.reservation_id
        control = owner._bounded_demo_session_control
        registration = validate_session_control_v1(owner, control)
        link = owner._execution_links[rid]
        hold = owner._by_key[owner._by_id[rid]]
        if owner._storage_failed or owner._closed_owner:
            raise ValueError("SLOT3_DEMO_WRITER_UNAVAILABLE")
        previous = link["reconciliation"] or {}
        receipt = previous.get("okx_permission_refusal")
        if hold.state is ReservationStateV1.RELEASED and receipt:
            return receipt["revision_ref"] == list(proof.revision_ref)
        if (
            control["phase"] != "RUNNING"
            or hold.state is not ReservationStateV1.COMMITTED
            or previous.get("reason_codes") != [REASON_TRANSPORT_UNKNOWN]
            or previous.get("confirmed_filled_qty_floor") != "0"
            or previous.get("matched") is not False
            or len(owner._by_key) != 1
            or owner._open_slot_cost_reserves
        ):
            return False
        refusal = read_permission_refusal_v1(owner, rid)
        if refusal is None:
            return False
        post, consume = refusal
        lane = owner._store.root.parents[1] / "LANE_3"
        proof_root = lane / "authenticated-execution-proofs"
        source = read_authenticated_execution_reconciliation_source_v1(
            root=proof_root,
            budget_owner_root=owner._store.root,
            session_id=registration.session_id,
            account=registration.account_identity,
            reservation_id=rid,
            revision_ref=proof.revision_ref,
        )
        identity = source.identity
        if (
            source.proof != proof
            or source.reconciliation != previous
            or identity.to_dict() != link["identity"]
            or source.proof.quantity_incident is not None
            or not _empty_after_refusal(proof_root, proof)
            or _prior_exchange_evidence(owner, identity)
        ):
            return False
        sent = datetime.fromisoformat(post["socket_boundary_at_utc"].replace("Z", "+00:00"))
        if sent > proof.gets[0].acquired_at:
            return False
        refresh = _refresh_negative_reads(transport, proof)
        stamps = [
            datetime.fromisoformat(row["acquired_at"].replace("Z", "+00:00")) for row in refresh
        ]
        now = time.time()
        if not all(0 <= now - stamp.timestamp() <= 5 for stamp in stamps):
            return False
        receipt = dict(
            revision_ref=list(proof.revision_ref),
            refreshed_gets=refresh,
            post_digest=digest(post),
            consume_digest=digest(consume),
        )
        decision = FullCoreExchangeReconciliationDecisionV1(
            outcome=OUTCOME_CONFIRMED_REJECTED,
            reasons=(),
            exposure_retained=False,
            reconciliation_complete=True,
            recommended_atomic_state="TERMINAL_RECONCILED",
            execution_authority_effect="NONE",
            order_state="rejected",
            cumulative_filled_qty="0",
            remaining_qty="0",
            venue_ord_id=None,
        )
        owner._execution_links[rid] = dict(
            link,
            reconciliation=dict(
                previous,
                matched=True,
                reservation_released=True,
                reason_codes=[],
                decision=decision.to_dict(),
                okx_permission_refusal=receipt,
            ),
        )
        owner._by_key[owner._by_id[rid]] = replace(
            hold,
            state=ReservationStateV1.RELEASED,
            transition_trace=hold.transition_trace + ("RELEASED",),
            terminal_reason="RECONCILED_ENTRY_NO_FILL",
        )
        owner._persist_locked()
        return True


def released_permission_result_v1(owner):
    """Report only the sole retained permission-rejected entry, including after restart."""
    with owner._lock:
        if len(owner._by_key) != 1 or owner._open_slot_cost_reserves:
            return None
        hold = next(iter(owner._by_key.values()))
        rid = str(hold.reservation_id)
        evidence = owner._execution_links.get(rid, {}).get("reconciliation") or {}
        if (
            hold.state is ReservationStateV1.RELEASED
            and hold.terminal_reason == "RECONCILED_ENTRY_NO_FILL"
            and evidence.get("reservation_released") is True
            and evidence.get("okx_permission_refusal")
        ):
            return dict(status="PERMISSION_REJECTED_HOLD_RELEASED", reservation_id=rid)
        return None
