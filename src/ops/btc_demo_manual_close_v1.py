"""Settle a manually flattened original Slot 3 Demo entry, without submitting an order."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, replace
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import sqlite3

from src.ops.btc_demo_session_control_v1 import (
    BoundedDemoSessionRegistrationV1,
    utc_v1,
    validate_session_control_v1,
)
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


def entry_price_matches(opening, history_price, position, fills):
    order_price = Decimal(opening["avgPx"])
    history_price = Decimal(history_price)
    if order_price == history_price:
        return True

    # Observed OKX discrepancy on a multi-fill BTC dated future. Anchor the
    # order average to the fills and the original authenticated open position.
    if not (
        opening["instId"].startswith("BTC-USD_UM-")
        and len(fills) > 1
        and order_price.as_tuple().exponent == history_price.as_tuple().exponent == -16
        and order_price == Decimal(position["avgPx"])
        and order_price > 0
        and history_price > 0
    ):
        return False
    scale = 10**16
    units = Fraction(order_price) * scale
    if abs(units - Fraction(history_price) * scale) != 1:
        return False
    total = Fraction(0)
    quantity = Fraction(0)
    for fill in fills:
        price = Fraction(Decimal(fill["fillPx"]))
        size = Fraction(Decimal(fill["fillSz"]))
        if price <= 0 or size <= 0:
            return False
        total += price * size
        quantity += size
    average_units = total * scale / quantity
    return average_units.denominator != 1 and round(average_units) == units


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
        and entry_price_matches(opening, row["openAvgPx"], position, fills)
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
    if "pre_mark_evidence" in receipt:
        reg = BoundedDemoSessionRegistrationV1(**control["registration"])
        rid = expected["reservation_id"]
        expected["pre_mark_evidence"] = require_pre_mark_close_evidence(
            owner, reg, rid, owner._execution_links[rid], receipt["entry_proof"]
        )
    hold = owner._by_key[owner._by_id[expected["reservation_id"]]]
    need(
        expected == receipt
        and hold.state == ReservationStateV1.RELEASED
        and hold.terminal_reason == ReleaseReasonV1.RECONCILED_POSITION_FLAT.value,
        "BOOKING_MISMATCH",
    )


def require_pre_mark_close_evidence(owner, reg, rid, link, proof_revision):
    """Recognize the interrupted BTC Demo stream before its first occupied tick."""
    from src.ops.exit_policy_producer_binding_v1.authenticated_execution_entry_source_v1 import (
        _entry_anchors_v1,
    )
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.full_core_live_path_composition_root_v1.current_productive_post_position_close_v1 import (
        occupied_close_submit_root_v1,
    )
    from src.ops.btc_demo_session_close_v1 import close_root_v1
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
        restore_episode_from_store_v1,
    )

    need(reg.native_id.startswith("BTC-USD_UM-"), "PRE_MARK_BTC_REQUIRED")
    root = owner._store.root
    cursor = root.parent.parent / "LANE_3/cursor/LANE_3"
    core = restore_episode_from_store_v1(cursor, expected_instrument_id=reg.instrument_id)
    parent = link["reconciliation"]["identity_digest"]
    source = read_authenticated_execution_reconciliation_source_v1(
        root=root.parent.parent / "LANE_3/authenticated-execution-proofs",
        budget_owner_root=root,
        account=reg.account_identity,
        reservation_id=rid,
        session_id=proof_revision["session_id"],
        revision_ref=tuple(proof_revision["ref"]),
    )
    _, _, anchors = _entry_anchors_v1(source, side="long")
    reversal = _net_reversal_submit_root_v1(root.parent, parent)
    close = occupied_close_submit_root_v1(root.parent, parent)
    need(
        not any(path.exists() for path in (reversal, close, close_root_v1(owner, reg))),
        "PRE_MARK_SUBMIT_PRESENT",
    )
    episode = json.loads((close.parent / "position_episode_identity_v1.json").read_bytes())
    checksum = episode.pop("content_digest")
    need(
        checksum == canonical_digest_v1(episode)
        and episode
        == {
            "schema": "position_episode_identity.v1",
            "identity": {
                "lane_id": "LANE_3",
                "instrument_id": reg.instrument_id,
                "venue_native_id": reg.native_id,
                "episode_id": parent,
                "position_side": "long",
                "account_scope": {
                    "account_identity": reg.account_identity,
                    "execution_environment": "TESTNET",
                },
            },
            "entry_price_basis": "CONFIRMED_POSITION_ENTRY_PRICE",
            "entry_source_ref": "authenticated_execution_entry.v1:"
            + canonical_digest_v1({"attempt": parent, "anchors": anchors}),
        },
        "PRE_MARK_ENTRY_EPISODE_REQUIRED",
    )
    notice_digest = require_suspended_empty_stream(
        root.parents[2] / "slot3-observations/stream",
        reg,
        owner._demo_bound.selection_integrity_digest,
    )
    return dict(
        core_snapshot_id=core.snapshot_id, episode_digest=checksum, notice_digest=notice_digest
    )


def require_suspended_empty_stream(stream, reg, selection_digest):
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.slot3_demo_mark_stream_v1 import REQUIRED_DEMO_PUBLIC_WS_HOST

    notice = json.loads((stream / "latest-notice.json").read_bytes())
    body = notice["body"]
    need(
        notice["sha256"] == canonical_digest_v1(body)
        and body["registration_digest"] == reg.digest_v1()
        and body["session"] == reg.session_id
        and body["instrument"] == reg.native_id
        and body["selection_digest"] == selection_digest
        and (body["lane"], body["environment"]) == ("LANE_3", "TESTNET")
        and (body["status"], body["reason"]) == ("STREAM_SUSPENDED", "SLOT3_PUSH_FRAME_SHAPE"),
        "PRE_MARK_SUSPENSION_REQUIRED",
    )
    frame_digest = body["source_sha256"]
    need(
        len(frame_digest) == 64 and all(c in "0123456789abcdef" for c in frame_digest),
        "PRE_MARK_FRAME_DIGEST",
    )
    record = json.loads((stream / "rejections" / (frame_digest + ".json")).read_bytes())
    raw = bytes.fromhex(record["original_hex"])
    frame = json.loads(raw)
    need(
        record["endpoint"] == REQUIRED_DEMO_PUBLIC_WS_HOST
        and sha256(raw).hexdigest() == frame_digest
        and frame.get("event") == "notice"
        and frame.get("code") == "64010"
        and "arg" not in frame
        and "data" not in frame,
        "PRE_MARK_NOTICE_REQUIRED",
    )
    with closing(sqlite3.connect((stream / "inbox.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        need(
            db.execute("SELECT id, digest FROM binding").fetchall() == [(1, reg.digest_v1())]
            and db.execute("SELECT 1 FROM marks LIMIT 1").fetchone() is None,
            "PRE_MARK_EMPTY_INBOX_REQUIRED",
        )
    return notice["sha256"]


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
        cursor = owner._store.root.parent.parent / "LANE_3/cursor/LANE_3"
        scope = read_occupied_scope_mark_snapshot_v1(cursor)
        parent = link["reconciliation"]["identity_digest"]
        if scope is not None:
            need(
                scope["mark"]["position_episode_id"] == parent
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
        pre_mark_evidence = None
        if scope is None:
            pre_mark_evidence = require_pre_mark_close_evidence(
                owner, reg, rid, link, proof_revision
            )
        packet = collect(
            signing_handle, endpoints(reg.native_id, entry_id, close_order_id), close_order_id
        )
        receipt = prove(owner, control, packet, close_order_id, proof_revision)
        if pre_mark_evidence is not None:
            receipt["pre_mark_evidence"] = pre_mark_evidence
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
