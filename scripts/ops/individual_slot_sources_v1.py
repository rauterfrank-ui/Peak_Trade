"""I05. Derive time-bound development observations from verified simulated bookings."""

from decimal import Decimal as D
from hashlib import sha256
import json
import re

from scripts.ops.prepare_double_play_shadow_signal_v1 import inspect, raw
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
from scripts.ops.slot_economics_shadow_actions_v1 import ShadowActions
from src.experiments import double_play_individual_economics_v1 as trial
from src.experiments.double_play_comparison_lock_v1 import SLOTS, digest, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import ns
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import (
    _Archive,
    read_xperp_paper_episode_outcome_v1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)


def require(ok, reason):
    if not ok:
        raise ValueError("SLOT_SOURCE_" + reason)


def _episode(slot, identity, session, decision, opening, closing, start, end, known, confirmation):
    require(
        all(stamp(t) for t in (start, end, known))
        and start < end <= known
        and all(isinstance(v, str) and v.strip() for v in (session, decision, opening, closing))
        and opening != closing
        and pin(confirmation),
        "CLOSURE",
    )
    return dict(
        slot=slot,
        role=SLOTS[slot][1],
        kind="FLAT_ENTRY",
        identity=identity,
        session=session,
        decision=decision,
        episode=opening,
        closed_by=closing,
        open_ns=start,
        closed_ns=end,
        confirmed_ns=known,
        confirmation=confirmation,
    )


def paper_opening(root, *, manifest, confirmation):
    """Only the first position arose from flat. A combined fill ends it once."""
    require(
        root.resolve() == root and re.fullmatch(r"scheduled-[0-9]+-s[25]", root.name),
        "PAPER_SESSION",
    )
    require(pin(confirmation), "PAPER_CONFIRMATION")
    return _paper_evidence(root, manifest, confirmation)


@accounting_decimal_context_v1()
def _paper_evidence(root, manifest, confirmation):
    """Unregistered archive observations are diagnostics and have no development role."""
    ar = _Archive(root)
    require(sha256(ar.manifest_raw).hexdigest() == manifest, "MANIFEST")
    closed = ar.closed()
    require(closed, "PAPER_NOT_CLOSED")
    episode, (identity, _, booking) = next(iter(closed.items()))
    outcome = read_xperp_paper_episode_outcome_v1(
        root, episode, expected_lane_id=identity.lane_id, include_decision_evidence=True
    )
    opening, closing = outcome["fill_bindings"]
    first, last, plan = ar.opening["fill"], booking["fill"], booking["plan"]
    slot = {"LANE_2": 2, "LANE_5": 5}[identity.lane_id]
    side = first["side"]
    position = D(first["quantity"]) * (1 if side == "BUY" else -1)
    target = D(plan["target_contracts"])
    require(
        (
            root.name.endswith(f"-s{slot}")
            if confirmation is not None
            else not root.name.startswith("scheduled-")
        )
        and outcome["archive_manifest_sha256"] == manifest
        and outcome["authority"] == "NONE"
        and ar.opening["status"] == "FIRST_FILL_BOOKED"
        and opening["decision_id"] == ar.opening["decision_id"]
        and opening["decision_outcome"] == {"SELL": "enter_short", "BUY": "enter_long"}[side]
        and first["fill_id"] == opening["fill_id"]
        and last["fill_id"] == closing["fill_id"]
        and closing["decision_id"] == plan["decision_id"]
        and opening["episode_fill_role"] == "OPEN"
        and closing["episode_fill_role"] == "CLOSE"
        and abs(position) == D(opening["episode_contracts"]) == D(closing["episode_contracts"])
        and position == D(plan["current_contracts"])
        and position * target < 0
        and D(last["quantity"]) == abs(position - target)
        and first["side"] != last["side"],
        "PAPER_CHAIN",
    )
    path = root / "confirmations" / (canonical_digest_v1(dict(fill_id=last["fill_id"])) + ".json")
    ack = json.loads(raw(path))
    require(
        (confirmation is None or digest(ack) == confirmation)
        and ack["schema"] == "up_paper_confirmed.v1"
        and ack["session"] == root.name == outcome["session_id"]
        and ack["lane"] == identity.lane_id
        and ack["native_id"] == identity.venue_native_id
        and ack["binding_digest"]
        == ar.profile["instrument_binding"]["selection_integrity_digest"]
        == plan["binding_digest"]
        and ack["fill_id"] == last["fill_id"]
        and ack["decision_id"] == closing["decision_id"]
        and ack["cycle_id"] == closing["cycle_id"] == plan["cycle_id"]
        and ack["execution_mark_sha256"] == plan["source_hashes"]["mark"]
        and ar.manifest.read_bytes() == ar.manifest_raw,
        "PAPER_CONFIRMATION",
    )
    if confirmation is None:
        start, end = ns(first["event_time_unix"]), ns(last["event_time_unix"])
        require(stamp(ack["confirmed_ns"]) and start < end <= ack["confirmed_ns"], "CLOSURE")
        return dict(
            role="DIAGNOSTIC_ONLY",
            manifest=manifest,
            outcome=outcome["outcome_digest"],
            open_ns=start,
            closed_ns=end,
            unverified_ack_ns=ack["confirmed_ns"],
            unverified_ack_digest=digest(ack),
            switches=len(closed),
        )
    key = dict(
        mode="PAPER",
        lane=identity.lane_id,
        instrument=identity.instrument_id,
        native=identity.venue_native_id,
        currency=outcome["currency"],
        unit=str(ar.contract_size),
        side=side,
    )
    row = _episode(
        slot,
        key,
        root.name,
        opening["decision_id"],
        opening["fill_id"],
        closing["fill_id"],
        ns(first["event_time_unix"]),
        ns(last["event_time_unix"]),
        ack["confirmed_ns"],
        confirmation,
    )
    return dict(row, position_episode=episode, manifest=manifest, outcome=outcome["outcome_digest"])


def _shadow_rows(cycles, session, instrument, native):
    """Position lifetime on the simulated bridge return clock, never exchange time."""
    actions = ShadowActions(1, session, instrument)
    pending = None
    previous = 0
    rows = []
    for index, c in enumerate(cycles, 1):
        require(
            c["cycle_index"] == index
            and c["execution_eligible"] is False
            and c["portfolio_snapshot"]["orders_submitted"] is False
            and c["portfolio_snapshot"]["broker_writes"] is False,
            "SHADOW_SCOPE",
        )
        action = actions.observe(c)
        fill = c.get("fill")
        if not fill:
            continue
        timing = c["shadow_decision_timing"]
        when = ns(timing["bridge_return_ts_unix"])
        require(
            previous < when
            and ns(timing["mark_event_ts_unix"])
            <= ns(timing["mark_receive_ts_unix"])
            <= ns(timing["decision_input_available_ts_unix"])
            <= ns(timing["decision_cycle_ts_unix"])
            <= when,
            "SHADOW_CLOCK",
        )
        previous = when
        kind = action["kind"]
        if kind in ("ENTRY", "REENTRY"):
            require(pending is None and not D(action["before_contracts"]), "SHADOW_OPEN")
            key = dict(
                mode="RANKED_SHADOW",
                lane="LANE_1",
                instrument=instrument,
                native=native,
                side=fill["side"],
                currency=fill["quote_currency"],
                unit=str(actions.multiplier),
            )
            pending = (key, fill["decision_id"], fill["fill_id"], when)
        elif kind in ("CLOSE", "NET_REVERSAL") and pending is not None:
            key, decision, opening, start = pending
            require(
                opening == action["opening_fill_id"]
                and fill["side"] != key["side"]
                and key["currency"] == fill["quote_currency"],
                "SHADOW_CLOSE",
            )
            rows.append(
                _episode(
                    1,
                    key,
                    session,
                    decision,
                    opening,
                    fill["fill_id"],
                    start,
                    when,
                    when,
                    digest(c),
                )
            )
            pending = None
    return rows


def shadow_openings(folder, *, manifest, expected_profile):
    """Verify the original bundle before reading a single development outcome."""
    require(re.fullmatch(r"scheduled-[0-9]+-s1", folder.name), "SHADOW_SESSION")
    summary = inspect(folder, ())
    require(
        summary["status"] == "HISTORICAL_ONLY" and summary["manifest"] == manifest,
        "SHADOW_INCOMPLETE",
    )
    profile = raw(folder / "LANE_1/slot.json")
    require(
        sha256(profile).hexdigest() == summary["profile_sha256"] == expected_profile,
        "SHADOW_PROFILE",
    )
    instrument = json.loads(profile)["canonical_instrument_id"]
    evidence = shadow_evidence(folder, 1)
    pins = raw(evidence / "evidence_manifest.sha256")
    ledger = raw(evidence / "bridge_cycle_ledger.jsonl")
    require(
        sha256(pins).hexdigest() == manifest
        and dict(reversed(line.split(maxsplit=1)) for line in pins.decode().splitlines())[
            "bridge_cycle_ledger.jsonl"
        ]
        == sha256(ledger).hexdigest(),
        "SHADOW_LEDGER",
    )
    rows = _shadow_rows(
        map(json.loads, ledger.splitlines()), folder.name, instrument, summary["instrument"]
    )
    return [dict(row, manifest=manifest, profile=summary["profile_sha256"]) for row in rows]


def compare_entry(card, receiver, *, request, trusted_request, inventory, trusted_inventory):
    """The trusted inventory names source sessions, never self-reported durations."""
    req = read(request, trusted_request)
    refs = read(inventory, trusted_inventory)
    require(isinstance(refs, list) and receiver.resolve() == receiver, "INVENTORY")
    slot = req["slot"]
    require(type(slot) is int and slot in (1, 2), "SLOT")
    records = []
    seen = set()
    key = "confirmation" if slot == 2 else "profile"
    for ref in refs:
        session = ref["session"]
        require(
            re.fullmatch(rf"scheduled-[0-9]+-s{slot}", session)
            and session not in seen
            and set(ref) == {"session", "manifest", key}
            and pin(ref["manifest"])
            and pin(ref[key]),
            "SESSION",
        )
        seen.add(session)
    for ref in refs:
        folder = receiver / ref["session"]
        if slot == 2:
            records.append(
                paper_opening(folder, manifest=ref["manifest"], confirmation=ref["confirmation"])
            )
        else:
            records.extend(
                shadow_openings(folder, manifest=ref["manifest"], expected_profile=ref["profile"])
            )
    return _compare_records(card, req, records)


def _compare_records(card, req, records):
    """Use only the known prefix. No later result or inventory hash enters the trial."""
    require(
        set(req)
        == {
            "role",
            "slot",
            "decision",
            "decision_unix",
            "side",
            "quantity",
            "book",
            "mark",
            "selection",
            "budget",
        }
        and isinstance(req["quantity"], str),
        "REQUEST",
    )
    slot = req["slot"]
    now, side, quantity = req["decision_unix"], req["side"], D(req["quantity"])
    require(
        type(slot) is int
        and slot in (1, 2)
        and req["role"] == "DEVELOPMENT"
        and isinstance(req["decision"], str)
        and req["decision"].strip()
        and side in ("BUY", "SELL")
        and quantity.is_finite()
        and quantity > 0,
        "REQUEST",
    )
    at = ns(now)
    review, terms = trial.entry._entry_terms(card, now, side, quantity)
    identity = dict(
        mode=terms["mode"],
        lane=review["lane_id"],
        instrument=review["instrument_id"],
        native=review["venue_native_id"],
        currency=terms["quote"],
        unit=str(terms["unit"]),
        side=side,
    )
    observed = (
        card.body["observed_unix"]
        if terms["mode"] == "RANKED_SHADOW"
        else card.market.observed_unix
    )
    require(
        (slot, terms["mode"]) in ((1, "RANKED_SHADOW"), (1, "SHADOW"), (2, "PAPER"))
        and review["lane_id"] == f"LANE_{slot}"
        and req["book"] == review["book_digest"]
        and req["mark"] == review["mark_digest"]
        and req["selection"] == digest(review["binding"])
        and req["budget"] == review["budget_digest"]
        and max(ns(card.market.market_event_unix), ns(card.market.book_event_unix))
        <= ns(observed)
        <= at,
        "CARD",
    )
    prior = []
    seen = {req["decision"]}
    for row in records:
        require(stamp(row["confirmed_ns"]), "CLOCK")
        if row["confirmed_ns"] >= at:
            continue
        require(
            type(row["slot"]) is int
            and row["slot"] == slot
            and row["role"] == "DEVELOPMENT"
            and row["kind"] == "FLAT_ENTRY"
            and re.fullmatch(rf"scheduled-[0-9]+-s{slot}", row["session"]),
            "ROLE",
        )
        if row["identity"] != identity:
            continue
        require(
            pin(row["confirmation"])
            and pin(row["manifest"])
            and (
                pin(row["profile"])
                if slot == 1
                else pin(row["outcome"]) and row["position_episode"]
            ),
            "CONFIRMATION",
        )
        for key in ("episode", "closed_by", "confirmation", "decision"):
            value = row[key]
            require(isinstance(value, str) and value.strip() and value not in seen, "DUPLICATE")
            seen.add(value)
        prior.append(row)
    prior.sort(key=lambda r: r["open_ns"])
    require(all(a["confirmed_ns"] < b["open_ns"] for a, b in zip(prior, prior[1:])), "OVERLAP")
    packet = sealed(dict(req, kind="FLAT_ENTRY", identity=identity, episodes=prior))
    estimate = trial.entry_trial(
        card, now=now, side=side, quantity=quantity, evidence=packet, trusted=packet["sha256"]
    )
    return trial.result(
        estimate["body"]["status"], request=digest(req), evidence=packet, estimate=estimate
    )
