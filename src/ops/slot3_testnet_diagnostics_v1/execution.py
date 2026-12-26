"""Trace only explicit links. Project exchange fills and session accounting separately."""

from decimal import Decimal
from hashlib import sha256

from .chain import opening_source
from .sources import decode, digest, number, one, require, token, utc

FILL_KEYS = ("tradeId", "fillTime", "fillSz", "fillPx", "side", "fee", "feeCcy")


def response(get):
    body = get["body"].encode()
    require(sha256(body).hexdigest() == get["body_sha256"], "GET_CHANGED")
    data = decode(body)
    require(data["code"] == "0", "GET_REJECTED")
    return data["data"]


def get_for(proof, endpoint):
    return one(
        [g for g in proof["gets"] if g["endpoint"].split("?")[0] == "/api/v5/" + endpoint],
        "GET_REFERENCE",
    )


def proof_for(s, b, link, record, rid):
    kind = b["kind"]
    path = s.lane / "authenticated-execution-proofs"
    oid = b["envelope"]
    if kind == "entry":
        proof = s.sealed(path / (token(b["revision"][1]) + ".json"), "record")
        original = s.revisions.get(tuple(b["revision"]), {}).get(rid)
        require(
            original
            and original["identity"] == link["identity"]
            and original["envelope"] == link["envelope"],
            "ENTRY_REVISION",
        )
        link = original
        require(
            proof["revision_ref"] == b["revision"]
            and proof["session_id"] == s.reg.session_id
            and proof["reservation_id"] == b["reservation"] == rid
            and proof["identity_digest"] == link["reconciliation"]["identity_digest"]
            and proof["snapshot_digest"]
            == b["snapshot_digest"]
            == link["reconciliation"]["snapshot_digest"]
            and link["reconciliation"]["matched"]
            and link["reconciliation"]["decision"]["outcome"] == "CONFIRMED_FILLED"
            and link["envelope"]["envelope_digest"] == oid,
            "ENTRY_PROOF",
        )
        return proof, s.lane / "entry-submit" / oid
    if kind == "reversal":
        require(
            record["booking_digest"]
            == b["booking"]
            == digest({k: v for k, v in record.items() if k != "booking_digest"})
            and b["position_contracts"] == record["position_contracts"]
            and b["original"] == record["settlement_digest"]
            and record["venue_order_id"] == b["order_id"]
            and record["client_order_id"] == b["client_order_id"]
            and record["native_id"] == s.reg.native_id
            and record["selection_digest"] == s.identity["selection_digest"]
            and record["reservation_id"] == rid
            and record["slot_id"] == "LANE_3",
            "REVERSAL_PROOF",
        )
        proof = s.sealed(path / ("net-reversal-" + token(b["original"]) + ".json"), "record")
        bind = proof["binding"]
        require(
            digest(proof) == b["original"]
            and bind["envelope_digest"] == oid
            and bind["reservation_id"] == rid
            and bind["client_order_id"] == b["client_order_id"]
            and bind["instrument_id"] == s.reg.instrument_id,
            "REVERSAL_ORIGINAL",
        )
        return proof, s.root / "testnet-state/budget-owner/position-episodes" / token(
            record["previous_episode_id"]
        ) / "net-reversal-submit"
    require(kind == "close", "UNKNOWN_BOOKING")
    proof = s.read(s.closedir / "confirmed-close-originals.json")
    require(
        b["source_sha256"] == digest(proof) == record["proof_digest"]
        and b["settlement"] == record["settlement_digest"]
        and b["confirmed_utc"] == record["confirmed_at_utc"]
        and b["reservation"] == rid == record["reservation_id"]
        and record["plan_digest"] == proof["plan_digest"],
        "CLOSE_ORIGINAL",
    )
    return proof, s.closedir


def transport(s, plan, attempt, directory):
    raw = s.read(directory / "full_core_external_effect_permit_consume_v1.json")
    require(
        attempt["send_sha256"] == digest(raw)
        and raw["envelope_digest"] == plan["envelope"]
        and attempt["client_order_id"] == plan["client_order_id"]
        and raw["permit_id"] == attempt["permit"],
        "TRANSPORT_BINDING",
    )
    require(
        raw["consumed"] is True
        and raw["max_post_count"] == raw["post_count"] == 1
        and all(
            raw[k] is False for k in ("retry_allowed", "resubmit_allowed", "second_submit_allowed")
        ),
        "NOT_ONE_SHOT",
    )
    outcome = raw["outcome"]
    if (directory / "post-result.json").exists():
        post = s.read(directory / "post-result.json")
        require(
            post["envelope_digest"] == plan["envelope"]
            and post["client_order_id"] == plan["client_order_id"]
            and post["permit_id"] == attempt["permit"],
            "ACK_BINDING",
        )
        outcome = post["classification"]["classification"]
    require(outcome == attempt["outcome"], "TRANSPORT_RESULT")
    return outcome


def fills(s, proof, booking, seen):
    get = get_for(proof, "trade/fills")
    require(
        get["body_sha256"] == booking["fills_sha256"]
        and get["acquired_at"] == booking["reconciliation_utc"],
        "FILL_SOURCE",
    )
    originals = [
        f
        for f in response(get)
        if f.get("clOrdId") == booking["client_order_id"] and f["instId"] == s.reg.native_id
    ]
    originals.sort(key=lambda f: (int(f["fillTime"]), f["tradeId"]))
    require(
        originals
        and [{k: f.get(k) for k in FILL_KEYS} for f in originals] == booking["fills"]
        and int(originals[0]["fillTime"]) == booking["first_fill_ms"]
        and int(originals[-1]["fillTime"]) == booking["full_fill_ms"],
        "FILL_READBACK",
    )
    quantity = Decimal(0)
    fees = Decimal(0)
    for f in originals:
        require(
            f["ordId"] == booking["order_id"]
            and f["tradeId"]
            and f["tradeId"] not in seen
            and f["side"] == originals[0]["side"]
            and f["side"] in ("buy", "sell")
            and number(f["fillSz"]) > 0
            and number(f["fillPx"]) > 0
            and f["feeCcy"] == "USDC",
            "FILL_IDENTITY",
        )
        seen.add(f["tradeId"])
        quantity += number(f["fillSz"]) * (1 if f["side"] == "buy" else -1)
        fees += number(f["fee"])
    return quantity, fees


def history_row(s, proof, kind, opening):
    get = proof["history_get"] if kind == "close" else get_for(proof, "account/positions-history")
    matches = [
        r
        for r in response(get)
        if r["instId"] == s.reg.native_id and r["ccy"] == "USDC" and int(r["cTime"]) == opening
    ]
    if len(matches) != 1:
        s.gaps.add("POSITION_HISTORY_LINK_OPEN")
        return None
    return {k: str(number(matches[0][k])) for k in ("fee", "fundingFee", "realizedPnl")}


def sequence(s, timeline):
    reservation = one(
        [
            h
            for h in s.state["reservations"]
            if h["terminal_reason"] != "VERIFIED_UNSENT_DEMO_ENTRY"
        ],
        "RESERVATION_AMBIGUOUS",
    )
    rid = reservation["reservation_id"]
    link = s.state["execution_links"][rid]
    entry = one(
        [e for e in s.events if e["stage"] == "entry_plan_bound" and e["reservation"] == rid],
        "ENTRY_PLAN_MISSING",
    )
    cycle = entry["cycle"]
    card = one(
        [
            c
            for c in timeline["entry_marks"]
            if c["cycle"] == cycle and c["accepted"] and c["status"] == "ENTRY_DECIDED"
        ],
        "ENTRY_CYCLE",
    )
    identity = link["identity"]
    require(
        rid == entry["reservation"] == identity["portfolio_reservation_id"]
        and reservation["slot_id"] == identity["slot_id"] == "LANE_3"
        and identity["execution_environment"] == "TESTNET"
        and reservation["cycle_id"] == identity["cycle_id"] == cycle + ":LANE_3"
        and reservation["decision_id"] == identity["canonical_decision_id"]
        and entry["envelope"] == identity["envelope_digest"]
        and identity["native_id"] == s.reg.native_id,
        "ENTRY_IDENTITY",
    )
    timeline["opening"] = opening_source(s, rid, link)
    yield "entry", entry["envelope"], card, None, rid, link
    episode = link["reconciliation"]["identity_digest"]
    # A recovered, unsent plan may be observed twice under different process clocks.
    reversal_plans = {}
    for plan in s.events:
        if plan["stage"] == "reversal_plan_bound":
            reversal_plans.setdefault(plan["envelope"], []).append(plan)
    # The budget journal omits an empty history. A present series must still
    # belong to this session's only reservation and contain actual bookings.
    history = s.state.get("live_net_reversal_bookings", {})
    require(
        type(history) is dict
        and (
            not history or (set(history) == {rid} and type(history[rid]) is list and history[rid])
        ),
        "REVERSAL_HISTORY",
    )
    booked = history.get(rid, [])
    for record in booked:
        oid = record["envelope_digest"]
        attempts = reversal_plans.get(oid, [])
        if attempts:
            require(
                len({(a["cycle"], digest(a["signal"])) for a in attempts}) == 1,
                "REVERSAL_PLAN",
            )
            plan = attempts[0]
            mark = one(
                [m for m in timeline["marks"] if m["cycle"] == plan["cycle"]], "REVERSAL_CYCLE"
            )
            require(mark["source_digest"] == digest(plan["signal"]), "REVERSAL_CAUSE")
        else:
            # Only a recorded loss on this exact signal permits a partial report.
            # Require the independent N1 ledger and booking. Never infer a readback time.
            mark = one(
                [m for m in timeline["marks"] if m.get("assessed", {}).get("envelope") == oid],
                "REVERSAL_PLAN",
            )
            # Earlier receipts can explain a wholly missing plan as before.
            # They cannot explain a clock mismatch with a retained observation.
            legacy = digest(dict(envelope=oid, cycle=mark["cycle"], signal=mark["source_digest"]))
            if legacy not in s.lost_plan_observations:
                core = one(s.by_cycle[("core_input", mark["cycle"])], "CORE_PARENT")
                clocks = {core["process_clock"]}
                clocks.update(
                    e["process_clock"]
                    for e in s.events
                    if e["stage"] == "transport_readback" and e["envelope"] == oid
                )
                require(all(s.lost_plan_in_process(mark, c) for c in clocks), "REVERSAL_PLAN")
            s.gaps.add("MISSING_REVERSAL_PLAN_OBSERVATION")
        require(
            mark["recorded"]["switched"]
            and mark["episode"] == episode == record["previous_episode_id"],
            "REVERSAL_CAUSE",
        )
        seals = s.by_cycle[("l10_seal_read", mark["cycle"])]
        if "assessed" in mark:
            assessed = mark["assessed"]
            require(
                assessed["envelope"] == oid
                and assessed["client_digest"] == digest(record["client_order_id"])
                and assessed["reservation_digest"] == digest(rid)
                and number(assessed["current"]) == number(record["current_contracts"])
                and number(assessed["target"]) == number(record["position_contracts"]),
                "PLAN_BOOKING_MISMATCH",
            )
        mark["plan_readbacks"] = len(attempts)
        mark["seal_read_to_plan_ns"] = None
        same = [a for a in attempts if seals and a["process_clock"] == seals[0]["process_clock"]]
        if same:
            elapsed = min(a["monotonic_ns"] for a in same) - seals[0]["monotonic_ns"]
            require(elapsed >= 0, "PLAN_PRECEDES_SEAL_READ")
            mark["seal_read_to_plan_ns"] = elapsed
        mark["envelope"] = oid
        yield "reversal", oid, mark, record, rid, link
        episode = oid
    if set(reversal_plans) - {record["envelope_digest"] for record in booked}:
        s.gaps.add("UNBOOKED_REVERSAL")
    for mark in timeline["marks"]:
        if mark["recorded"]["switched"] and "envelope" not in mark:
            s.gaps.add("SWITCH_WITHOUT_BOUND_ORDER")
    if s.control["phase"] == "CLOSED":
        plan = s.control["close_plan"]
        receipt = s.control["close_receipt"]
        require(
            s.read(s.closedir / "close-plan.json") == plan
            and plan["registration_digest"] == s.registration
            and plan["episode_id"] == receipt["episode_id"] == episode
            and plan["repository_sha"] == s.revision
            and plan["envelope"]["envelope_digest"] == receipt["close_envelope_digest"]
            and plan["plan_digest"] == receipt["plan_digest"]
            and receipt["reservation_id"] == rid
            and reservation["state"] == "RELEASED",
            "CLOSE_PLAN",
        )
        yield "close", receipt["close_envelope_digest"], None, receipt, rid, link


def episode_opening_ms(fills, record):
    """First fill that creates exposure on this side, in exchange milliseconds."""
    closed = Decimal(0) if record is None else abs(number(record["current_contracts"]))
    for fill in fills:
        closed -= number(fill["fillSz"])
        if closed < 0:
            instant = int(fill["fillTime"])
            if record is not None:
                require(instant == int(record["opening_fill_ms"]), "REVERSAL_OPENING_TIME")
            return instant
    require(False, "NO_OPENING_FILL")


def relate_marks_to_openings(marks, openings, gaps):
    """Report temporal ambiguity without changing the execution or ordering the feed."""
    timing = []
    for mark in marks:
        start = openings.get(mark["episode"])
        if start is None:
            gaps.add("MARK_EPISODE_OPENING_UNKNOWN")
            continue
        elapsed = mark["event_ms"] - start
        timing.append(
            dict(
                cycle=mark["cycle"],
                episode=mark["episode"],
                event_ms=mark["event_ms"],
                episode_opening_ms=start,
                since_opening_ms=elapsed,
            )
        )
        if elapsed == 0:
            gaps.add("MARK_OPENING_TIME_TIED")
        elif elapsed < 0:
            gaps.add("MARK_BEFORE_EPISODE_OPENING")
    return timing


def check_opening_exclusions(exclusions, transitions, openings, gaps):
    """Match each inbox disposition to the active episode in the verified order chain."""
    index = 0
    for row in exclusions:
        while index + 1 < len(transitions) and transitions[index + 1][0] < row["sequence"]:
            index += 1
        episode = transitions[index][1]
        require(row["episode"] == episode, "OPENING_EXCLUSION_EPISODE")
        if episode not in openings:
            gaps.add("MARK_EPISODE_OPENING_UNKNOWN")
        else:
            require(row["opening_ms"] == openings[episode], "OPENING_EXCLUSION_ANCHOR")


def execution(s, timeline):
    plans = {}
    for path in s.paths(s.obs / "plans"):
        plan = s.sealed(path)
        key = token(plan["envelope"])
        require(
            path.stem == key
            and plan["registration"] == s.registration
            and plan["instrument"] == s.reg.native_id,
            "FOREIGN_PLAN",
        )
        plans[key] = plan
    bookings = {}
    for path in s.paths(s.obs / "bookings"):
        row = s.read(path)
        oid = token(row["envelope"])
        require(
            path.stem == oid
            and row["registration"] == s.registration
            and oid in plans
            and plans[oid]["client_order_id"] == row["client_order_id"],
            "FOREIGN_BOOKING",
        )
        bookings[oid] = row
    result = dict(
        orders=[], net_usdc=None, fees_usdc=None, funding_usdc=None, account_return_claim=False
    )
    from .unsent import verified_unsent

    if s.reg.single_signal_probe:
        entries = [r["snapshot_digest"] for r in bookings.values() if r["kind"] == "entry"]
        require(
            entries == ([s.reg.first_booking_source] if s.reg.first_booking_utc else []),
            "PROBE_BOOKING",
        )
    unsent = verified_unsent(s, plans, bookings)
    if unsent:
        result["verified_unsent_entries"] = len(unsent)
        plans = {k: v for k, v in plans.items() if k not in unsent}
    if s.control["phase"] == "COMPLETED_NO_ENTRY":
        from src.ops.btc_demo_runtime_no_entry_v1 import validate_flat_inventory_v1

        proof = s.read(s.root / "no-entry-confirmation.json")
        outcome = s.progress["result"]
        require(
            s.progress["status"] == "CONFIRMED_NO_ENTRY"
            and not plans
            and not bookings
            and len(unsent) == len(s.state["reservations"]) == len(s.state["execution_links"])
            and s.control["no_entry_receipt"] == proof
            and proof["registration_digest"] == s.registration
            and outcome["orders_sent"] == outcome["confirmed_trades"] == 0
            and outcome["original_inventory_proof"]
            == proof["proof_digest"]
            == digest({k: v for k, v in proof.items() if k != "proof_digest"}),
            "NO_ENTRY_CONTRADICTION",
        )
        if unsent:
            validate_flat_inventory_v1(s.reg, proof)
        return result
    if s.control["phase"] != "CLOSED":
        s.gaps.add("CLOSE_UNCONFIRMED")
        result["unsettled_orders"] = len(set(plans) - set(bookings))
        return result
    require(s.progress["status"] == "CONFIRMED_CLOSED", "HOST_STATUS")
    seen = set()
    used = set()
    position = Decimal(0)
    total_fees = Decimal(0)
    history = []
    opening = None
    openings = {}
    transitions = []
    reversals = []
    for kind, oid, parent, record, rid, link in sequence(s, timeline):
        require(oid not in used, "REUSED_ORDER")
        used.add(oid)
        if kind == "entry":
            transitions.append((0, link["reconciliation"]["identity_digest"]))
        elif kind == "reversal":
            require(parent["sequence"] > transitions[-1][0], "REVERSAL_SEQUENCE")
            transitions.append((parent["sequence"], oid))
            reversals.append(record)
        item = dict(
            kind=kind, envelope=oid, cycle=parent["cycle"] if parent else None, confirmed=False
        )
        result["orders"].append(item)
        if oid not in bookings or not bookings[oid].get("fills"):
            s.gaps.add("MISSING_BOOKING_OR_FILL")
            position = None
            continue
        b = bookings[oid]
        require(b["kind"] == kind, "BOOKING_KIND")
        reads = [
            e
            for e in s.events
            if e["stage"]
            in ("booking_readback", "entry_booking_readback", "close_booking_readback")
            and e["envelope"] == oid
        ]
        if not reads:
            s.gaps.add("MISSING_BOOKING_READBACK")
            position = None
            continue
        read = one(reads, "DUPLICATE_BOOKING")
        require(all(read[k] == v for k, v in b.items()), "BOOKING_CHANGED")
        attempts = [
            e for e in s.events if e["stage"] == "transport_readback" and e["envelope"] == oid
        ]
        if not attempts:
            s.gaps.add("MISSING_TRANSPORT")
            position = None
            continue
        attempt = one(attempts, "DUPLICATE_TRANSPORT")
        try:
            proof, directory = proof_for(s, b, link, record, rid)
            ack = transport(s, plans[oid], attempt, directory)
            delta, fees = fills(s, proof, b, seen)
        except FileNotFoundError:
            s.gaps.add("MISSING_ORIGINAL")
            position = None
            continue
        receipts = [
            r
            for r in s.events
            if r["stage"] == "fills_get_received"
            and r["source_sha256"] == b["fills_sha256"]
            and r["received_utc"] == b["reconciliation_utc"]
        ]
        if len(receipts) != 1:
            s.gaps.add("FILL_GET_TIME_OPEN")
        else:
            receipt = receipts[0]
            ids = {
                r["trade_id"]
                for r in receipt["fills"]
                if r["client_order_id"] == b["client_order_id"] and r["order_id"] == b["order_id"]
            }
            require(ids == {f["tradeId"] for f in b["fills"]}, "FILL_GET_LINK")
            if receipt["process_clock"] == b["booking_process_clock"]:
                ns = b["booking_observed_monotonic_ns"] - receipt["monotonic_ns"]
                require(ns >= 0, "BOOKING_BEFORE_FILL_GET")
                item["fill_get_to_booking_readback_ms"] = ns / 1_000_000
        total_fees += fees
        if kind == "entry":
            require(
                abs(delta) == number(link["envelope"]["quantity"])
                and link["envelope"]["client_order_id"]
                == b["client_order_id"]
                == link["identity"]["clordid"]
                and link["envelope"]["side"] == b["fills"][0]["side"],
                "ENTRY_QUANTITY",
            )
        elif opening is not None:
            history.append(history_row(s, proof, kind, opening))
        if kind != "close":
            episode = transitions[-1][1]
            require(episode not in openings, "REUSED_EPISODE")
            openings[episode] = episode_opening_ms(b["fills"], record)
            item["episode_opening_ms"] = openings[episode]
        opening = b["full_fill_ms"]
        if position is not None:
            before = position
            position += delta
            if kind == "reversal":
                require(
                    before == number(record["current_contracts"])
                    and position == number(record["position_contracts"])
                    and before * position < 0
                    and (position > 0) == (parent["recorded"]["regime"] == "bull"),
                    "REVERSAL_QUANTITY",
                )
            if kind == "close":
                require(position == 0, "NON_FLAT_AFTER_CLOSE")
            item.update(contracts_before=str(before), contracts_after=str(position))
        same = attempt["process_clock"] == b["booking_process_clock"]
        elapsed = None
        if same and "socket_call_monotonic_ns" in attempt:
            elapsed = b["booking_observed_monotonic_ns"] - attempt["socket_call_monotonic_ns"]
            require(elapsed >= 0, "MONOTONIC_CLOCK")
        if parent is not None:
            if "timing" in parent:
                item.update(
                    booking_process_clock=b["booking_process_clock"],
                    booking_observed_monotonic_ns=b["booking_observed_monotonic_ns"],
                )
            for field in ("first_fill_ms", "full_fill_ms"):
                delta_ms = b[field] - parent["event_ms"]
                item["exchange_mark_to_" + field] = delta_ms if delta_ms >= 0 else None
                if delta_ms < 0:
                    s.gaps.add("EXCHANGE_TIME_INCONSISTENT")
        item.update(
            confirmed=True,
            transport=ack,
            socket_boundary_utc=attempt["socket_boundary_utc"],
            transport_completed_utc=attempt["transport_completed_utc"],
            client_id_digest=digest(b["client_order_id"]),
            order_id_digest=digest(b["order_id"]),
            fill_source=b["fills_sha256"],
            contracts_delta=str(delta),
            fills=[
                dict(
                    trade_id_digest=digest(f["tradeId"]),
                    ms=int(f["fillTime"]),
                    contracts=f["fillSz"],
                    price=f["fillPx"],
                    fee_usdc=f["fee"],
                )
                for f in b["fills"]
            ],
            first_fill_ms=b["first_fill_ms"],
            full_fill_ms=b["full_fill_ms"],
            exchange_fill_span_ms=b["full_fill_ms"] - b["first_fill_ms"],
            reconciliation_utc=b["reconciliation_utc"],
            booking_observed_unix=b["booking_observed_unix"],
            same_process=same,
            socket_to_booking_readback_ns=elapsed,
            socket_to_booking_readback_ms=elapsed / 1_000_000 if elapsed is not None else None,
        )
    check_opening_exclusions(timeline.get("opening_exclusions", []), transitions, openings, s.gaps)
    result["mark_timing"] = relate_marks_to_openings(timeline["marks"], openings, s.gaps)
    if set(plans) != used or set(bookings) != used:
        s.gaps.add("PLAN_OR_BOOKING_SET_OPEN")
    if s.gaps:
        return result
    receipt = s.control["close_receipt"]
    net = sum((number(x["net_result_usdc"]) for x in reversals), number(receipt["net_result_usdc"]))
    summary = s.progress["result"]["session_result"]
    require(
        summary["registration_digest"] == s.registration
        and summary["session_id"] == s.reg.session_id
        and summary["settlement_currency"] == "USDC"
        and summary["hold_released"] is True
        and summary["account_balance_or_return_claim"] is False
        and summary["reversal_count"] == len(reversals)
        and summary["close_receipt_digest"] == digest(receipt)
        and number(summary["initial_usdc"]) == 25
        and number(summary["booked_net_usdc"]) == net
        and number(summary["final_session_basis_usdc"]) == 25 + net
        and sum(number(r["realizedPnl"]) for r in history) == net
        and sum(number(r["fee"]) for r in history) == total_fees,
        "SETTLEMENT_MISMATCH",
    )
    result.update(
        net_usdc=str(net),
        fees_usdc=str(total_fees),
        funding_usdc=str(sum(number(r["fundingFee"]) for r in history)),
    )
    return result
