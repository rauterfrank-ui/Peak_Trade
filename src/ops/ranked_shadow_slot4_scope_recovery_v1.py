"""Checked continuation of a prepared Slot 4 Shadow position. No execution authority."""

import json
from decimal import Decimal
from hashlib import sha256

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
    AppendOnlyDdoLedgerV0,
    LEDGER_FILENAME_DEFAULT,
)


def prepared_position(slot):
    return bool(slot.lane_id == "LANE_4" and slot.global_assignment and slot.prepared_slot4_session)


def successor_profile(config, session):
    from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1

    slot = read_ranked_run_slot_v1(config)
    if not prepared_position(slot) or session == config["session_id"]:
        raise ValueError("SLOT4_RESTART_PROFILE_MISMATCH")
    return dict(
        config,
        session_id=session,
        slot4_position_binding=dict(session_id=session, assignment=slot.reference()),
    )


def verify_scope_step(cycle, opening, previous, before):
    """Use the actual account before this decision, never the proposed direction."""
    from src.ops.shadow_slot1_net_reversal_v1 import occupied_switch
    from trading.master_v2.golden_geometry_engine_v1 import (
        compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1,
    )

    scope = cycle["ranked_shadow_position_scope"]
    basis = cycle["price_basis"]
    mark = cycle["feature_regime"]["mark_price"]
    instrument = cycle["instrument_id"]
    hot = cycle["canonical_volatility_hot_path_evidence"]
    binding = cycle["canonical_volatility_typed_binding"]
    if not (
        cycle["session_id"] == opening["session_id"]
        and instrument == opening["instrument_id"]
        and basis["price_field"] == "markPx"
        and basis["mid_price"] == mark
        and binding["estimate_present"] is True
        and binding["source_digest"] == hot["volatility_source_digest"]
        and hot["volatility_status"] == "VALID"
    ):
        return False
    geometry = compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1(
        instrument_id=instrument, mark_price=mark, volatility_estimate=hot["volatility_value"]
    )
    if not geometry.ok or geometry.output.magnitude != scope["distance"]:
        return False
    if opening is cycle:
        return (
            scope["anchor_before"] is None
            and scope["anchor_used"] is None
            and scope["anchor_after"] == mark
        )
    signed = Decimal(before["state"]["positions"][instrument]["quantity"])
    anchor = previous["ranked_shadow_position_scope"]["anchor_after"]
    if not signed or not anchor or anchor != scope["anchor_before"]:
        return False
    switch = occupied_switch(instrument, signed, anchor, mark, scope["distance"])
    used = anchor if switch.switch_condition_met else switch.persisted_r_t
    if scope["anchor_used"] != used:
        return False
    reversal = cycle.get("ranked_shadow_reversal")
    if reversal and not switch.switch_condition_met:
        return False
    if cycle.get("fill"):
        if reversal:
            return scope["anchor_after"] == mark
        closed = cycle["ranked_shadow_exit"]
        if Decimal(closed["position_after_contracts"]) == 0:
            return scope["anchor_after"] is None
    # If depth or risk blocked a switch, the old position still owns its reference.
    return scope["anchor_after"] == used


def logical_cycle(cycle):
    """Compare portable fields only after independent Cap24 verification in both trees."""
    if not cycle.get("ranked_shadow_first_purchase") or not cycle.get("shadow_entry_selection"):
        return cycle
    selection = cycle["shadow_entry_selection"]
    if selection.get("configured_cap24") or "shadow_cap24" not in selection:
        return cycle
    pointer = selection["shadow_cap24"]
    selection = dict(selection, shadow_cap24=dict(evidence_sha256=pointer["evidence_sha256"]))
    return dict(
        cycle,
        shadow_entry_selection=selection,
        ranked_shadow_first_purchase=dict(
            cycle["ranked_shadow_first_purchase"], selection=selection
        ),
    )


def _rows(root, name):
    path = root / name
    if path != path.resolve():
        raise ValueError("SLOT4_RESTART_PATH_CHANGED")
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                raise ValueError("SLOT4_RESTART_PARTIAL_RECORD")
            yield json.loads(line)


def position_prefix(root, slot, session):
    """Check all marks, intermediate references, bookings and their native inventory."""
    from src.ops.ranked_shadow_first_purchase_v1 import _verified_ranked_swap_sources
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.full_economic_reconstruction_verifier_v2 import (
        verify_full_economic_reconstruction_v2,
    )

    manifest = json.loads((root / "session_manifest.json").read_bytes())
    if not (
        prepared_position(slot)
        and manifest["session_id"] == session == slot.prepared_slot4_session
        and manifest["n5_assignment"] == slot.reference()
    ):
        raise ValueError("SLOT4_RESTART_ASSIGNMENT_CHANGED")
    cycles = list(_rows(root, "bridge_cycle_ledger.jsonl"))
    fills = list(_rows(root, "bridge_fill_ledger.jsonl"))
    if (
        not cycles
        or not fills
        or fills != list(_rows(root, "simulated_fills.jsonl"))
        or fills != [c["fill"] for c in cycles if c.get("fill")]
    ):
        raise ValueError("SLOT4_RESTART_BOOKINGS_CHANGED")
    final = cycles[-1]
    result = verify_full_economic_reconstruction_v2(
        cycle_ledger=cycles, fill_ledger=fills, final_portfolio_snapshot=final["portfolio_snapshot"]
    )
    if not result.ok:
        raise ValueError("SLOT4_RESTART_ECONOMICS:" + ",".join(result.blockers[:3]))
    marks = list(_rows(root, "market_data_sequence.jsonl"))
    native = slot.instrument.venue_native_inst_id
    inst = slot.instrument.canonical_instrument_id
    sequences = [c["shadow_decision_timing"]["market_sequence"] for c in cycles]
    if (
        not marks
        or sequences != sorted(set(sequences))
        or sequences[0] < 1
        or any(type(t["sequence"]) is not int or t["sequence"] != i for i, t in enumerate(marks, 1))
    ):
        raise ValueError("SLOT4_RESTART_SEQUENCE_CHANGED")
    for tick in marks:
        if (tick["canonical_instrument_id"], tick["venue_instrument_id"]) != (inst, native):
            raise ValueError("SLOT4_RESTART_INSTRUMENT_CHANGED")
        _verified_ranked_swap_sources(root, slot, session, tick)
    positions = final["portfolio_snapshot"]["state"]["positions"]
    if (
        set(positions) != {inst}
        or not Decimal(positions[inst]["quantity"])
        or not final["ranked_shadow_position_scope"]["anchor_after"]
        or final["shadow_decision_timing"]["market_sequence"] != marks[-1]["sequence"]
    ):
        raise ValueError("SLOT4_RESTART_OPEN_POSITION_REQUIRED")
    from src.ops.ranked_shadow_first_purchase_v1 import (
        _reentry_opening_proof,
        _verified_ranked_cycle_card,
    )
    from src.ops.ranked_shadow_entry_selection_v1 import ranked_shadow_positions_from_snapshot_v1

    by_seq = {m["sequence"]: m for m in marks}
    openings = []
    bookings = []
    entry = None
    for c in cycles:
        if c["session_id"] != session or c["instrument_id"] != inst:
            raise ValueError("SLOT4_RESTART_CYCLE_CHANGED")
        timing = c["shadow_decision_timing"]
        tick = by_seq[timing["market_sequence"]]
        if (
            tick["mark_px"] != c["feature_regime"]["mark_price"]
            or tick["event_ts_unix"] != timing["mark_event_ts_unix"]
        ):
            raise ValueError("SLOT4_RESTART_MARK_CHANGED")
        if c.get("instrument_card_entry_review") and c.get("ranked_card_inputs"):
            _verified_ranked_cycle_card(root, slot, session, tick, c)
        if not c["fill"]:
            continue
        if c.get("ranked_shadow_first_purchase"):
            if not c["shadow_entry_selection"].get("configured_cap24"):
                openings.append(_reentry_opening_proof(root, slot, session, tick, c))
            entry = c["ranked_shadow_first_purchase"]["entry"]
            if (
                entry["slot4_position_session"] != session
                or entry["n5_assignment"] != slot.reference()
            ):
                raise ValueError("SLOT4_RESTART_ENTRY_CHANGED")
        path = root / "shadow_booking_reconciliation" / str(c["cycle_index"]) / "booked.json"
        if path != path.resolve() or entry is None:
            raise ValueError("SLOT4_RESTART_BOOKING_REQUIRED")

        booked = json.loads(path.read_bytes())
        expected = ranked_shadow_positions_from_snapshot_v1(
            c["portfolio_snapshot"],
            slot,
            session_id=session,
            now=c["shadow_decision_timing"]["decision_cycle_ts_unix"],
            entry_budget=entry,
        )
        if booked != expected.to_dict():
            raise ValueError("SLOT4_RESTART_INVENTORY_CHANGED")
        bookings.append(booked)
    ledger = root / LEDGER_FILENAME_DEFAULT
    if ledger != ledger.resolve() or not ledger.is_file():
        raise ValueError("SLOT4_RESTART_DDO_LEDGER_UNSAFE")
    return dict(
        ddo_prefix_sha256=sha256(ledger.read_bytes()).hexdigest(),
        count=len(cycles),
        last_fill=fills[-1]["fill_id"],
        prefix_sha256=canonical_digest_v1(
            dict(
                marks=marks,
                cycles=list(map(logical_cycle, cycles)),
                bookings=bookings,
                openings=openings,
            )
        ),
    )


def cycle_boundary(cycle, last_fill):
    return dict(
        cycle=cycle["cycle_index"],
        fill=last_fill,
        signature=canonical_digest_v1(logical_cycle(cycle)),
    )


def idle_key(key):
    return key in ("mono", "wall") or (
        isinstance(key, list) and len(key) == 2 and key[0] == "sleep"
    )


def restart_originals(root, preparation):
    """Return only the checked inputs of the logical session, never its active grant."""
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
        parse_preregistration_contract_v1,
    )

    expected = {**preparation["origin"]["originals"], "prereg.json": preparation["prereg_sha256"]}
    originals = {}
    for name in (
        "authorization_consumption.json",
        "authorization_consumption_record.json",
        "repo_sha.txt",
        "prereg.json",
    ):
        path = root / name
        if path != path.resolve() or not path.is_file():
            raise ValueError("SLOT4_RESTART_ORIGIN_UNSAFE")
        data = path.read_bytes()
        if sha256(data).hexdigest() != expected[name] or not data.endswith(b"\n"):
            raise ValueError("SLOT4_RESTART_ORIGIN_CHANGED")
        originals[name] = data.decode("utf-8")
    prereg = parse_preregistration_contract_v1(json.loads(originals["prereg.json"]))
    used = json.loads(originals["authorization_consumption_record.json"])
    if not (
        prereg.session_id == used["session_id"] == preparation["session_id"]
        and prereg.evidence_root == preparation["original_evidence_root"] == str(root)
        and prereg.scope_digest() == used["scope_digest"]
        and used["consumption_id"] == preparation["consumption_id"]
        and prereg.expected_repository_sha == preparation["origin"]["repository_sha"]
        and preparation["assignment"]["lane_id"] == "LANE_4"
        and tuple(prereg.instrument_allowlist) == (preparation["assignment"]["venue_native_id"],)
    ):
        raise ValueError("SLOT4_RESTART_ORIGIN_MISMATCH")
    return originals


def prepare_position(root, slot, session, checkpoint, execution):
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        immutable_json_v1,
    )

    prefix = position_prefix(root, slot, session)
    # Check before consuming the single-use successor. The replay then compares
    # the complete original byte prefix, including records between captures.
    try:
        ids = {
            row["record_id"]
            for row in AppendOnlyDdoLedgerV0(root / LEDGER_FILENAME_DEFAULT).read_all()
        }
    except DdoError as exc:
        raise ValueError("SLOT4_RESTART_DDO_LEDGER_INVALID") from exc
    if not ids or any(
        ref not in ids
        for cycle in _rows(root, "bridge_cycle_ledger.jsonl")
        for ref in cycle.get("ddo_capture", {}).get("record_ids", [])
    ):
        raise ValueError("SLOT4_RESTART_DDO_CAPTURE_MISSING")
    journal = root / "shadow_restart_inputs.jsonl"
    digest = sha256()
    last = None
    cycles = _rows(root, "bridge_cycle_ledger.jsonl")
    last_fill = None
    for key, value in _rows(root, journal.name):
        if key == "slot4-cycle":
            cycle = next(cycles, None)
            if not cycle:
                raise ValueError("SLOT4_RESTART_EXTRA_CYCLE")
            last_fill = cycle["fill_id"] or last_fill
            if value != cycle_boundary(cycle, last_fill):
                raise ValueError("SLOT4_RESTART_BOUNDARY_CHANGED")
            last = value
        elif not idle_key(key):
            last = None
    if not last or last["cycle"] != prefix["count"] or last["fill"] != prefix["last_fill"]:
        raise ValueError("SLOT4_RESTART_INCOMPLETE_STEP")
    with journal.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    prep = dict(
        schema="slot4_occupied_restart_v1",
        session_id=session,
        assignment=slot.reference(),
        origin=checkpoint["origin"],
        consumption_id=execution["consumption_id"],
        original_evidence_root=str(root),
        runtime_authorization_effect="NONE",
        inputs_sha256=digest.hexdigest(),
        prereg_sha256=sha256((root / "prereg.json").read_bytes()).hexdigest(),
        **prefix,
    )
    restart_originals(root, prep)
    immutable_json_v1(root / "ranked_shadow_restart_preparation_v1.json", prep)
    return prep
