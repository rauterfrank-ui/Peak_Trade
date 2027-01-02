"""End the bounded session while retaining its unresolved Demo execution attempt."""

from datetime import timedelta
from copy import deepcopy
import json

from src.ops.btc_demo_session_control_v1 import CLOSE_CONFIRMATION_TIMEOUT_SECONDS, utc_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

# This phase records the outcome at session end. Later exchange evidence belongs
# to the original execution link, including any subsequent fill or release.
ENDED_PENDING = "ENDED_PENDING_RECONCILIATION"


def _pending_attempt(state):
    active = [
        hold
        for hold in state["reservations"]
        if hold["state"] in {"REQUESTED", "RESERVED", "COMMITTED"}
    ]
    if len(active) != 1 or active[0]["state"] != "COMMITTED" or active[0]["slot_id"] != "LANE_3":
        return None
    rid = active[0]["reservation_id"]
    link = state["execution_links"].get(rid, {})
    reconciliation = link.get("reconciliation") or {}
    if (
        link.get("phase") != "SUBMIT_MAY_HAVE_OCCURRED"
        or reconciliation.get("matched") is not False
        or reconciliation.get("local_submit_outcome") != "TRANSPORT_UNKNOWN"
        or reconciliation.get("reservation_released") is not False
        or reconciliation.get("confirmed_filled_qty_floor") != "0"
    ):
        return None
    return rid, digest(link["identity"])


def validate_pending_end_v1(owner, registration, receipt):
    if (
        type(receipt) is not dict
        or set(receipt)
        != {"sequence", "journal_digest", "host_progress", "reservation_id", "identity_digest"}
        or type(receipt["sequence"]) is not int
        or receipt["sequence"] < 1
    ):
        raise ValueError("BTC_DEMO_PENDING_END_EVIDENCE_MISMATCH")
    prior = owner._store.read_revision_v1(receipt["sequence"], receipt["journal_digest"])["state"]
    progress = receipt["host_progress"]
    control = prior["bounded_demo_session_control"]
    rid = receipt["reservation_id"]
    current = owner._execution_links.get(rid, {})
    if (
        type(progress) is not dict
        or set(progress) - {"observation_losses"}
        != {
            "schema",
            "session_id",
            "registration_digest",
            "operator_start_digest",
            "status",
            "observed_at_utc",
            "detail",
            "result",
        }
        or control["phase"] != "RUNNING"
        or control["registration_digest"] != registration.digest_v1()
        or progress["schema"] != "btc_demo_bounded_host_progress.v1"
        or progress["session_id"] != registration.session_id
        or progress["registration_digest"] != registration.digest_v1()
        or progress["operator_start_digest"] != registration.operator_start_digest
        or progress["status"] != "CLOSE_UNCONFIRMED_HOLD_RETAINED"
        or progress["result"] is not None
        or utc_v1(progress["observed_at_utc"])
        < utc_v1(registration.deadline_utc) + timedelta(seconds=CLOSE_CONFIRMATION_TIMEOUT_SECONDS)
        or _pending_attempt(prior) != (rid, receipt["identity_digest"])
        or current.get("identity") != prior["execution_links"][rid]["identity"]
    ):
        raise ValueError("BTC_DEMO_PENDING_END_EVIDENCE_MISMATCH")


def pending_session_result_v1(owner):
    """Report the retained end receipt and the current original execution separately."""
    with owner._lock:
        control = owner._bounded_demo_session_control
        if control["phase"] != ENDED_PENDING:
            raise ValueError("BTC_DEMO_PENDING_SESSION_REQUIRED")
        rid = control["pending_end_receipt"]["reservation_id"]
        evidence = owner._execution_links[rid]["reconciliation"]
        return dict(
            status=ENDED_PENDING,
            session_id=control["registration"]["session_id"],
            reservation_id=rid,
            reconciliation_outcome=evidence["decision"]["outcome"],
            reconciliation_matched=evidence["matched"],
            hold_retained=owner._by_key[owner._by_id[rid]].counts_against_budget,
        )


def end_pending_session_v1(owner, registration, progress, *, now_utc):
    """Apply one journal transition under the owner lock. No transport or release."""
    with owner._lock:
        control = owner._bounded_demo_session_control
        if owner._closed_owner or owner._storage_failed or owner._store is None:
            raise ValueError("BTC_DEMO_PENDING_END_WRITER_REQUIRED")
        if control["registration_digest"] != registration.digest_v1():
            raise ValueError("BTC_DEMO_PENDING_END_REGISTRATION_CHANGED")
        if utc_v1(progress["observed_at_utc"]) > utc_v1(now_utc):
            raise ValueError("BTC_DEMO_PENDING_END_FUTURE_RECEIPT")
        if control["phase"] == ENDED_PENDING:
            if control["pending_end_receipt"]["host_progress"] != progress:
                raise ValueError("BTC_DEMO_PENDING_END_RECEIPT_CHANGED")
            return pending_session_result_v1(owner)
        store = owner._store
        revision = store.read_revision_v1(store.sequence, store.head)
        attempt = _pending_attempt(revision["state"])
        if control["phase"] != "RUNNING" or attempt is None:
            raise ValueError("BTC_DEMO_UNRESOLVED_COMMITTED_ENTRY_REQUIRED")
        receipt = dict(
            sequence=store.sequence,
            journal_digest=store.head,
            host_progress=deepcopy(progress),
            reservation_id=attempt[0],
            identity_digest=attempt[1],
        )
        validate_pending_end_v1(owner, registration, receipt)
        events = owner._store.root.parents[2] / "host-events"
        if events.resolve() != events or not any(
            x.is_file()
            and not x.is_symlink()
            and digest(json.loads(x.read_bytes())) == digest(progress)
            for x in events.glob("*.json")
        ):
            raise ValueError("BTC_DEMO_PENDING_ORIGINAL_EVENT_REQUIRED")
        owner._bounded_demo_session_control = dict(
            control, phase=ENDED_PENDING, pending_end_receipt=receipt
        )
        owner._persist_locked()
        return pending_session_result_v1(owner)
