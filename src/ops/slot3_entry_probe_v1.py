"""One explicitly authorized independent demo session only."""

from dataclasses import replace
from datetime import datetime, timezone

from src.ops.btc_demo_session_control_v1 import validate_session_control_v1, utc_v1


def require_probe(card, bound, lane, budget):
    from src.ops.btc_demo_entry_card_v1 import BtcEntryCardReviewV1
    from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1

    rt = card.runtime
    reg = rt.registration
    if not (
        type(card) is BtcEntryCardReviewV1
        and lane == reg.lane_id == "LANE_3"
        and reg.execution_environment == rt.transport.execution_environment == "TESTNET"
        and reg.single_signal_probe
        and reg.first_booking_utc is None
        and isinstance(bound, RankedDemoBoundV1)
        and bound == rt.bound
        and budget.session_id == reg.session_id
        and reg.native_id == bound.venue_native_id
        and reg == rt.owner.require_bounded_demo_risk_window_v1()
    ):
        raise ValueError("SLOT3_PROBE_SCOPE")


def bind_first_booking(runtime, proof, rid):
    from src.ops.execution_reconciliation_proof_store_v1 import (
        read_authenticated_execution_reconciliation_source_v1,
    )

    owner = runtime.owner
    reg = runtime.registration
    source = read_authenticated_execution_reconciliation_source_v1(
        root=runtime.proof_root,
        budget_owner_root=owner._store.root,
        account=reg.account_identity,
        session_id=reg.session_id,
        reservation_id=rid,
        revision_ref=proof.revision_ref,
    )
    with owner._lock:
        control = owner._bounded_demo_session_control
        if not (
            reg.single_signal_probe
            and reg.first_booking_utc is None
            and control["phase"] == "RUNNING"
            and validate_session_control_v1(owner, control) == reg
            and source.proof == proof
            and proof.quantity_incident is None
            and owner.execution_links_v1(active_only=True)[rid]["envelope"]["envelope_digest"]
            == source.identity.envelope_digest
            and owner.read_authenticated_net_reversal_v1(rid) is None
        ):
            raise ValueError("SLOT3_PROBE_ENTRY_PROOF")
        confirmed = datetime.fromtimestamp(runtime.clock(), timezone.utc)
        if confirmed >= utc_v1(reg.deadline_utc):
            raise ValueError("SLOT3_PROBE_SEARCH_ENDED")
        new = replace(
            reg, first_booking_utc=confirmed.isoformat(), first_booking_source=proof.snapshot_digest
        )
        new = replace(new, clock_digest=new._clock_digest())
        record = dict(control, registration=new.record_v1())
        validate_session_control_v1(owner, record)
        owner._bounded_demo_session_control = record
        owner._persist_locked()
        runtime.registration = runtime.post_owner.registration = new
