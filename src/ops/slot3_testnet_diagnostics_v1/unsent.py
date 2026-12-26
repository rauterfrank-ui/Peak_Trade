"""Reconcile released, pre-transport cancellations without deleting journal history."""

from .sources import require, one


def verified_unsent(s, plans, bookings):
    from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
        FinalOrderEnvelopeV1,
        assert_envelope_unmodified_v1,
    )

    holds = s.state["reservations"]
    links = s.state["execution_links"]
    ids = {h["reservation_id"] for h in holds}
    require(len(ids) == len(holds) and ids == set(links), "ENTRY_RESERVATION_SET")
    released = [h for h in holds if h["terminal_reason"] == "VERIFIED_UNSENT_DEMO_ENTRY"]
    if not released:
        return set()
    cancelled = [
        r for r in s.rows(s.root / "host-events") if r["status"] == "UNSENT_ENTRY_CANCELLED"
    ]
    require(len(cancelled) == len(released), "UNSENT_COUNT")
    seen = set()
    for hold in released:
        rid = hold["reservation_id"]
        link = links[rid]
        envelope = FinalOrderEnvelopeV1(**link["envelope"])
        assert_envelope_unmodified_v1(envelope)
        oid = envelope.envelope_digest
        require(
            hold["state"] == "RELEASED"
            and hold["slot_id"] == "LANE_3"
            and hold["transition_trace"] == ["REQUESTED", "RESERVED", "COMMITTED", "RELEASED"]
            and link["phase"] == "PLAN_BOUND"
            and link["identity"] is None
            and link["reconciliation"] is None
            and not envelope.reduce_only
            and envelope.instrument_id == s.reg.native_id
            and oid not in bookings
            and oid not in seen
            and (oid not in plans or plans[oid]["client_order_id"] == envelope.client_order_id),
            "UNSENT_BINDING",
        )
        event = one(
            [e for e in s.events if e["stage"] == "entry_plan_bound" and e["reservation"] == rid],
            "UNSENT_PLAN",
        )
        require(
            event["envelope"] == oid and hold["cycle_id"] == event["cycle"] + ":LANE_3",
            "UNSENT_CYCLE",
        )
        row = one([r for r in cancelled if r["result"]["reservation_id"] == rid], "UNSENT_EVENT")
        require(
            row["registration_digest"] == s.registration
            and row["session_id"] == s.root.name
            and row["result"]
            == dict(status="UNSENT_ENTRY_CANCELLED", reservation_id=rid, envelope_digest=oid),
            "UNSENT_SCOPE",
        )
        folder = s.lane / "entry-submit" / oid
        require(folder.resolve() == folder and folder.is_dir(), "UNSENT_ROOT")
        require(
            all(
                p.name in ("quantity-sources.json", "opening-g17.json")
                and p.is_file()
                and not p.is_symlink()
                for p in folder.iterdir()
            ),
            "UNSENT_CONSUMPTION",
        )
        for p in s.paths(folder):
            s.read(p)
        seen.add(oid)
    return seen
