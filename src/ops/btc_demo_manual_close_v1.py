"""Settle a manually flattened original Slot 3 Demo entry, without submitting an order."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace
from decimal import Decimal
from hashlib import sha256
import json

from src.ops.btc_demo_session_control_v1 import utc_v1, validate_session_control_v1
from src.ops.execution_reconciliation_proof_store_v1 import (
    find_authenticated_entry_sources_v1,
    read_authenticated_execution_reconciliation_source_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
    _net_reversal_submit_root_v1,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
    load_external_effect_durable_consume_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_exchange_reconciliation_v1 import (
    EvidenceLayer,
)
from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
    acquisition_age_seconds_v1,
    utc_now_iso_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
    FUTURES_FINANCIAL_BASE_GETS,
    futures_financial_pending_gets_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.contract_v1 import (
    ReservationStateV1,
    ReleaseReasonV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

MANUAL_CLOSED = "MANUALLY_CLOSED"


def need(ok, reason):
    if not ok:
        raise ValueError("SLOT3_MANUAL_CLOSE_" + reason)


def order_paths(native, order_id):
    need(
        isinstance(order_id, str) and order_id.isascii() and order_id.isdecimal(),
        "ORDER_ID_REQUIRED",
    )
    return (
        f"/api/v5/trade/order?instId={native}&ordId={order_id}",
        f"/api/v5/trade/fills-history?instType=FUTURES&instId={native}&ordId={order_id}",
    )


def endpoints(native, entry_id, close_id):
    need(close_id != entry_id, "DISTINCT_CLOSE_REQUIRED")
    return (
        *FUTURES_FINANCIAL_BASE_GETS,
        *futures_financial_pending_gets_v1(),
        *order_paths(native, entry_id),
        *order_paths(native, close_id),
        f"/api/v5/account/positions-history?instType=FUTURES&instId={native}&mgnMode=cross&limit=100",
    )


def collect(handle, paths, close_id):
    need(handle.execution_environment == "TESTNET", "DEMO_REQUIRED")
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        handle=handle, execution_environment="TESTNET", max_request_count=len(paths)
    )

    def fetch(path):
        result, body = transport.get_authenticated_response_v1(
            endpoint=path, pretrade_decision_id="slot3-manual-close:" + close_id
        )
        meta = asdict(result)
        del meta["payload"]
        return path, {**meta, "body": body.decode("utf-8")}

    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(pool.map(fetch, paths))


def original_position(owner, rid, link, revision=None):
    root = owner._store.root
    args = dict(
        root=root.parent.parent / "LANE_3/authenticated-execution-proofs",
        budget_owner_root=root,
        account=owner._account_identity,
        reservation_id=rid,
    )
    episode = link["reconciliation"]["identity_digest"]
    if revision is None:
        sources = find_authenticated_entry_sources_v1(**args, episode_id=episode)
    else:
        sources = (
            read_authenticated_execution_reconciliation_source_v1(
                **args, session_id=revision["session_id"], revision_ref=tuple(revision["ref"])
            ),
        )
    for source in sources:
        need(source.proof.identity_digest == episode, "ENTRY_PROOF_REQUIRED")
        positions = [
            item.payload
            for item in source.snapshot.evidence_items
            if item.layer == EvidenceLayer.EXCHANGE_POSITION_STATE
            and item.payload.get("instId") == link["envelope"]["instrument_id"]
            and Decimal(item.payload["pos"]) != 0
        ]
        if positions:
            need(len(positions) == 1, "AMBIGUOUS_ENTRY_POSITION")
            return positions[0], dict(
                session_id=source.proof.session_id, ref=list(source.proof.revision_ref)
            )
    raise ValueError("SLOT3_MANUAL_CLOSE_ENTRY_POSITION_REQUIRED")


def entry(owner):
    need(len(owner._by_key) == 1 and len(owner._execution_links) == 1, "ONE_ENTRY_REQUIRED")
    rid, link = next(iter(owner._execution_links.items()))
    decision = link["reconciliation"]["decision"]
    need(
        link["reconciliation"]["matched"]
        and decision["outcome"] == "CONFIRMED_FILLED"
        and not owner._live_net_reversal_bookings
        and not owner._live_l10_close_bookings,
        "ORIGINAL_FILLED_ENTRY_REQUIRED",
    )
    return rid, link, decision["venue_ord_id"]


def read_packet(packet, paths, close_id):
    need(set(packet) == set(paths), "SOURCE_SET_MISMATCH")
    data = {}
    times = []
    for path in paths:
        get = packet[path]
        body = get["body"].encode()
        need(
            get["endpoint"] == path
            and get["method"] == "GET"
            and get["http_status"] == 200
            and get["get_performed"] is True
            and get["auth_header_sent"] is True
            and get["venue_live_contact"] is True
            and get["historical_reuse"] is False
            and get["data_safety_source_kind"] == "real"
            and not get["error_class"]
            and get["pretrade_decision_id"] == "slot3-manual-close:" + close_id
            and sha256(body).hexdigest() == get["body_sha256"],
            "GET_UNPROVEN",
        )
        payload = json.loads(body)
        need(payload["code"] == "0" and isinstance(payload["data"], list), "GET_FAILED")
        data[path] = payload["data"]
        times.append(utc_v1(get["acquired_at_utc"]))
    need((max(times) - min(times)).total_seconds() <= 5, "INVENTORY_WINDOW")
    return data, min(times), max(times)


def order_fill(data, native, order_id, side, quantity, reducing):
    order_path, fill_path = order_paths(native, order_id)
    (order,) = data[order_path]
    fills = data[fill_path]
    need(
        order["instId"] == native
        and order["instType"] == "FUTURES"
        and order["tdMode"] == "cross"
        and order["posSide"] == "net"
        and order["ordId"] == order_id
        and order["state"] == "filled"
        and order["side"] == side
        and order["reduceOnly"] == ("true" if reducing else "false")
        and Decimal(order["accFillSz"]) == Decimal(order["sz"]) == quantity
        and order["feeCcy"] == "USDC",
        "ORDER_MISMATCH",
    )
    ids = set()
    for f in fills:
        need(
            f["ordId"] == order_id
            and f["instId"] == native
            and f["clOrdId"] == order["clOrdId"]
            and f["instType"] == "FUTURES"
            and f["side"] == side
            and f["posSide"] == "net"
            and f["feeCcy"] == "USDC"
            and Decimal(f["fillSz"]) > 0
            and f["tradeId"]
            and f["tradeId"] not in ids,
            "FILL_MISMATCH",
        )
        ids.add(f["tradeId"])
    need(
        sum(Decimal(f["fillSz"]) for f in fills) == quantity
        and sum(Decimal(f["fee"]) for f in fills) == Decimal(order["fee"]),
        "INCOMPLETE_FILLS",
    )
    return order, fills


def prove(owner, control, packet, close_id, revision):
    rid, link, entry_id = entry(owner)
    reg = control["registration"]
    native = reg["native_id"]
    paths = endpoints(native, entry_id, close_id)
    data, first, last = read_packet(packet, paths, close_id)
    (account,) = data[FUTURES_FINANCIAL_BASE_GETS[0]]
    (balance,) = data[FUTURES_FINANCIAL_BASE_GETS[1]]
    need(
        account["uid"] == reg["account_identity"] == owner._account_identity
        and account["posMode"] == "net_mode"
        and len([d for d in balance["details"] if d["ccy"] == "USDC"]) == 1
        and all(
            not data[p]
            for p in (FUTURES_FINANCIAL_BASE_GETS[2], *futures_financial_pending_gets_v1())
        ),
        "ACCOUNT_NOT_FLAT",
    )
    position, proof = original_position(owner, rid, link, revision)
    signed = Decimal(position["pos"])
    qty = abs(signed)
    side = "sell" if signed < 0 else "buy"
    env = link["envelope"]
    need(
        env["instrument_id"] == native and env["side"] == side and Decimal(env["quantity"]) == qty,
        "ENTRY_MISMATCH",
    )
    opening, fills = order_fill(data, native, entry_id, side, qty, False)
    closing, exits = order_fill(data, native, close_id, "buy" if signed < 0 else "sell", qty, True)
    need(
        opening["clOrdId"] == env["client_order_id"] and closing["clOrdId"] != opening["clOrdId"],
        "ORDER_PARENT",
    )
    history = data[paths[-1]]
    rows = [
        r for r in history if (r["posId"], r["cTime"]) == (position["posId"], position["cTime"])
    ]
    need(len(history) < 100 and len(rows) == 1, "POSITION_HISTORY")
    row = rows[0]
    need(
        (
            row["instId"],
            row["instType"],
            row["direction"],
            row["posSide"],
            row["mgnMode"],
            row["ccy"],
            row["type"],
        )
        == (native, "FUTURES", "short" if signed < 0 else "long", "net", "cross", "USDC", "2")
        and Decimal(row["openMaxPos"]) == Decimal(row["closeTotalPos"]) == qty
        and min(int(f["fillTime"]) for f in fills) == int(row["cTime"])
        and int(position["uTime"]) < min(int(f["fillTime"]) for f in exits)
        and max(int(f["fillTime"]) for f in exits) == int(row["uTime"]) <= first.timestamp() * 1000
        and Decimal(opening["avgPx"]) == Decimal(row["openAvgPx"])
        and Decimal(closing["avgPx"]) == Decimal(row["closeAvgPx"]),
        "POSITION_EPISODE",
    )
    net = Decimal(row["realizedPnl"])
    need(
        Decimal(row["liqPenalty"]) == 0
        and position["mgnMode"] == "cross"
        and position["posSide"] == "net"
        and Decimal(position["fee"]) == Decimal(opening["fee"])
        and Decimal(row["fee"]) == Decimal(opening["fee"]) + Decimal(closing["fee"])
        and Decimal(row["pnl"]) == sum(Decimal(f["fillPnl"]) for f in exits)
        and net == sum(Decimal(row[k]) for k in ("pnl", "fee", "fundingFee", "settledPnl")),
        "NET_SETTLEMENT",
    )
    return dict(
        reservation_id=rid,
        registration_digest=control["registration_digest"],
        episode_id=link["reconciliation"]["identity_digest"],
        position_id=row["posId"],
        position_created_ms=row["cTime"],
        entry_proof=proof,
        entry_order_id=entry_id,
        close_order_id=close_id,
        close_fill_ids=sorted(f["tradeId"] for f in exits),
        settlement_currency="USDC",
        net_result_usdc=str(net),
        proof_digest=digest(packet),
        first_read_utc=first.isoformat(),
        confirmed_at_utc=last.isoformat(),
    )


def validate_manual_close(owner, control):
    receipt = control["close_receipt"]
    expected = prove(
        owner,
        control,
        control["manual_close_originals"],
        receipt["close_order_id"],
        receipt["entry_proof"],
    )
    hold = owner._by_key[owner._by_id[expected["reservation_id"]]]
    need(
        expected == receipt
        and hold.state == ReservationStateV1.RELEASED
        and hold.terminal_reason == ReleaseReasonV1.RECONCILED_POSITION_FLAT.value,
        "BOOKING_MISMATCH",
    )


def book_manual_close_v1(owner, *, close_order_id, signing_handle):
    from src.ops.btc_demo_budget_owner_v3 import BtcDemoBudgetOwnerV3

    need(
        type(owner) is BtcDemoBudgetOwnerV3 and owner.execution_environment_v1() == "TESTNET",
        "DEMO_OWNER_REQUIRED",
    )
    with owner._lock:
        need(not owner._storage_failed and not owner._closed_owner, "WRITER_UNAVAILABLE")
        control = owner._bounded_demo_session_control
        reg = validate_session_control_v1(owner, control)
        need(reg is not None, "REGISTRATION_REQUIRED")
        if control["phase"] == MANUAL_CLOSED:
            need(control["close_receipt"]["close_order_id"] == close_order_id, "CONFLICTING_CLOSE")
            return deepcopy(control["close_receipt"])
        need(
            control["phase"] == "RUNNING" and utc_v1(utc_now_iso_v1()) >= utc_v1(reg.deadline_utc),
            "EXPIRED_SESSION_REQUIRED",
        )
        rid, link, entry_id = entry(owner)
        key = owner._by_id[rid]
        hold = owner._by_key[key]
        need(
            hold.state == ReservationStateV1.COMMITTED and not owner._open_slot_cost_reserves,
            "ACTIVE_HOLD_REQUIRED",
        )
        scope = read_occupied_scope_mark_snapshot_v1(
            owner._store.root.parent.parent / "LANE_3/cursor/LANE_3"
        )
        parent = link["reconciliation"]["identity_digest"]
        need(
            scope
            and scope["mark"]["position_episode_id"] == parent
            and not scope["mark"].get("pending_close_episode_id"),
            "OCCUPIED_EPISODE_REQUIRED",
        )
        pending = scope["mark"].get("pending_reversal_episode_id")
        if pending:
            need(pending == parent, "REVERSAL_PARENT")
            root = _net_reversal_submit_root_v1(owner._store.root.parent, pending)
            send = load_external_effect_durable_consume_v1(store_root=root)
            need(
                not send["present"]
                or send["record"].get("transport_attempt", {}).get("phase") == "ABORTED",
                "UNRESOLVED_REVERSAL",
            )
        _, proof_revision = original_position(owner, rid, link)
        packet = collect(
            signing_handle, endpoints(reg.native_id, entry_id, close_order_id), close_order_id
        )
        receipt = prove(owner, control, packet, close_order_id, proof_revision)
        acquisition_age_seconds_v1(
            acquired_at_utc=receipt["first_read_utc"], now_utc=utc_now_iso_v1()
        )
        acquisition_age_seconds_v1(
            acquired_at_utc=receipt["confirmed_at_utc"], now_utc=utc_now_iso_v1()
        )
        owner._by_key[key] = replace(
            hold,
            state=ReservationStateV1.RELEASED,
            transition_trace=(*hold.transition_trace, "RELEASED"),
            terminal_reason=ReleaseReasonV1.RECONCILED_POSITION_FLAT.value,
        )
        owner._bounded_demo_session_control = dict(
            control, phase=MANUAL_CLOSED, close_receipt=receipt, manual_close_originals=packet
        )
        owner._admitted = False
        owner._recovery_required = True
        owner._persist_locked()
        return deepcopy(receipt)
