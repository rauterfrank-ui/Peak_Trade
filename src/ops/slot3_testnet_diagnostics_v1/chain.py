"""Join the occupied N1 decision to the retained net order, never to a later cursor."""

from src.ops.current_mf_n5_full_autonomy_occupied_lane_governed_cycle_n1_consumer_join_v1.invoke_join_v1 import (
    _occupied_close_attempt_root_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
    DirectDoublePlayReversalV1,
    DIRECT_DOUBLE_PLAY_REVERSAL,
)
from types import SimpleNamespace
from src.ops.btc_demo_entry_c1_source_v1 import read_original_entry_g17_for_c1_v1
from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
    FinalOrderEnvelopeV1,
    assert_envelope_unmodified_v1,
)

from .sources import digest, number, require, token


def opening_source(s, rid, link):
    path = s.root / "original-entry-g17-c1.json"
    if path.exists() and s.read(path)["reservation_id"] != rid:
        path = (
            s.lane
            / "entry-submit"
            / token(link["envelope"]["envelope_digest"])
            / "opening-g17.json"
        )
    if not path.exists():
        s.gaps.add("OPENING_CURSOR_MISSING")
        return None
    data = s.read(path)
    require(data["purpose"] == "HISTORICAL_FIRST_FILL_C1_PUBLICATION_ONLY", "OPENING_PURPOSE")
    # Use the original pure historical C1 reader with the read-only, already checked links.
    view = SimpleNamespace(
        root=s.root, owner=SimpleNamespace(execution_links_v1=lambda: s.state["execution_links"])
    )
    producer = read_original_entry_g17_for_c1_v1(view, rid)
    history = producer.history
    records = history.trailing_window_records_v1()
    require(
        history.venue_instrument_id == s.reg.native_id
        and history.canonical_instrument_id == s.reg.instrument_id
        and len(records) == 61
        and all(r.is_final for r in records),
        "OPENING_HISTORY",
    )
    return dict(
        cursor_digest=link["plan_origin"]["core_cursor_source"]["source_cursor_digest"],
        entry_side_state=data["original_cursor"]["side_state"],
        history_digest=history.history_digest,
        as_of=producer.output_port_v1().as_of_event_time.isoformat(),
    )


def bind_cycle(s, mark):
    folder = _occupied_close_attempt_root_v1(
        s.lane / "cursor/LANE_3/governed_cycle_evidence",
        cycle_id=mark["scope_cycle"],
        lane_id="LANE_3",
        authenticated=True,
    )
    file = folder / "governed_cycle_orchestrator_ledger_v1.json"
    if not file.exists():
        s.gaps.add("N1_LEDGER_MISSING")
        return
    row = s.read(file)
    require(
        row["state"] == "COMPLETED"
        and row["native_id"] == s.reg.native_id
        and row["occupied_scope_mark_event_unix"] == mark["event_ms"] / 1000
        and row["POST_COUNT"] == "0"
        and row["PERMIT_CREATED"] == "false",
        "N1_LEDGER_SCOPE",
    )
    mark["n1_terminal"] = row["terminal_class"]
    mark["n1_reason"] = row["reason_code"]
    mark["n1_ledger_digest"] = digest(row)
    if not row.get("direct_reversal"):
        require(not row.get("direct_reversal_order"), "ORDER_WITHOUT_PLAN")
        if mark["recorded"]["switched"]:
            s.gaps.add("SIGNAL_WITHOUT_ASSESSED_PLAN")
        return
    plan = DirectDoublePlayReversalV1.from_dict_v1(row["direct_reversal"])
    order = row["direct_reversal_order"]
    envelope = FinalOrderEnvelopeV1(**order["envelope"])
    assert_envelope_unmodified_v1(envelope)
    episode = plan.episode
    scope = mark["recorded"]
    require(
        scope["switched"]
        and row["terminal_class"] == "POSITION_MANAGEMENT_REVERSAL_ASSESSED"
        and row["reason_code"] == "DIRECT_REVERSAL_EXECUTION_ADMISSION_REQUIRED"
        and episode.episode_id == mark["episode"]
        and episode.lane_id == "LANE_3"
        and episode.instrument_id == s.reg.instrument_id
        and episode.account_scope.execution_environment == "TESTNET"
        and episode.account_scope.account_identity == s.reg.account_identity
        and episode.venue_native_id == s.reg.native_id
        and plan.selection_digest == s.identity["selection_digest"]
        and plan.scope_distance == number(scope["distance"])
        and plan.reference_mark == number(mark["mark"])
        and plan.current_contracts * plan.target_contracts < 0
        and (plan.target_contracts > 0) == (scope["regime"] == "bull")
        and (plan.current_contracts > 0) == (episode.position_side == "long"),
        "N1_PLAN",
    )
    require(
        row["direct_reversal_digest"] == plan.digest_v1() == envelope.provenance_ref
        and envelope.path_kind == DIRECT_DOUBLE_PLAY_REVERSAL
        and envelope.creation_epoch == plan.decision_epoch
        and envelope.instrument_id == s.reg.native_id
        and envelope.pos_side == "net"
        and not envelope.reduce_only
        and envelope.order_type == "market"
        and not envelope.price
        and envelope.quantity_unit == "CONTRACTS"
        and envelope.admission_ref
        == f"direct-reversal:LANE_3:portfolio-reservation:{plan.old_reservation_id}"
        and number(envelope.quantity) == abs(plan.signed_order_contracts)
        and envelope.side == ("buy" if plan.signed_order_contracts > 0 else "sell")
        and order["venue_quantity_admission"]["allowed"] is True,
        "N1_ENVELOPE",
    )
    mark["assessed"] = dict(
        plan_digest=plan.digest_v1(),
        scope_digest=token(plan.scope_digest),
        envelope=envelope.envelope_digest,
        client_digest=digest(envelope.client_order_id),
        reservation_digest=digest(plan.old_reservation_id),
        current=str(plan.current_contracts),
        target=str(plan.target_contracts),
        delta=str(plan.signed_order_contracts),
        slot_basis_usdc=str(plan.slot_capital_basis_usdc),
        reference_mark=str(plan.reference_mark),
        reference_for_sizing=str(plan.protective_stop),
        plan_epoch=plan.decision_epoch,
        submission_authorized=False,
    )
