"""Settle only the first isolated Paper observation, never dispatch or train."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from scripts.ops.offline_flat_originals_v1 import (
    checked,
    digest,
    retain,
    study,
    verify_existing,
    workspace,
)
from scripts.ops.paper_evidence_v1 import calendar, handover, maintenance, scope, supervisor
from scripts.ops.scheduled_test_slots_v1 import manual

from .common import require
from .issuance import rehearsal_receiver


@contextmanager
def publication_lock(root):
    """Serialize only the final file decisions, never the signer or the stop."""
    path = root / "batch.json"
    with path.open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(os.path.samestat(path.stat(), os.fstat(handle.fileno())), "LOCK")
        yield root / "excluded.json"


def rehearsal(trust):
    return trust["receiver_sha256"] == rehearsal_receiver(manual.BASE / "receiver")


def acknowledge(record, claim, *, existing=None):
    """Recover only the service receipt of an already published four-slot report."""
    trust = record["trust"]
    root = Path(trust["series"])
    supervisor_root = Path(trust["supervisor"])
    report = root / "review.json"
    result = supervisor_root / "service-result.json"
    intent = supervisor_root / "review-intent.json"
    schedule = digest(record)
    generation = digest(trust)
    require(
        rehearsal(trust)
        and trust["batch"]["key"] == trust["calendar"]["development"][0]
        and claim == dict(schedule=schedule, generation=generation, authority="NONE"),
        "ACK_SCOPE",
    )
    workspace(root)
    workspace(supervisor_root)
    # Take the timer's own lock plus the stop and publication locks. Neither
    # a new timer nor a concurrent finalization can supply missing originals.
    with maintenance.locked(
        supervisor_root / "schedule.json",
        supervisor_root / "service-claim.json",
        intent,
        supervisor_root / "handoff.json",
        root / "batch.json",
        root / "shutdown.json",
        report,
    ) as locks:

        def witnesses():
            locks()
            maintenance.stopped()
            maintenance.ctl.idle()
            workspace(root / "review-started")
            require(
                not os.path.lexists(root / "excluded.json")
                and not os.path.lexists(supervisor_root / "recovery-blocked.json")
                and supervisor._schedule(supervisor_root, schedule) == record,
                "ACK_BLOCKED",
            )
            checked(supervisor_root / "service-claim.json", digest(claim))
            checked(intent, digest(dict(generation=generation, authority="NONE")))
            handoff = study.read_v1(supervisor_root / "handoff.json")
            require(handoff["schedule"] == schedule, "ACK_HANDOFF")
            return digest(handoff)

        original = witnesses()
        saved = study.read_v1(report)
        pin = digest(saved)
        require(saved["handoff"] == original, "ACK_HANDOFF")
        certificates = {k: saved["slots"][k]["certificate"] for k in ("2", "5")}
        # Every retain in the calendar, both Paper replays and their exports
        # is a mandatory readback. Never run the publishing review callback.
        with verify_existing():
            actual = calendar.review(
                trust,
                certificates,
                anchors=trust["keys"],
                preview_pin=record["preflight"]["preview"],
            )
            # Reopen the bindings after the longer replay. In particular a
            # revocation of slot 2 during slot 5 must still prevent the receipt.
            inventory, handoff, captures = _closed(record)
            require(digest(inventory) == saved["inventory"] and handoff == original, "ACK_CHANGED")
            for label, folder in captures.items():
                checked(folder / "host.json", certificates[label])
        require(actual == pin and witnesses() == original, "ACK_CHANGED")
        checked(report, pin)
        receipt = dict(claim, status="REVIEW_CALLED", review=pin)
        if existing is not None:
            maintenance._file(result)
            # Stage 5 receipts did not carry a report pin. Read them only
            # after the same complete verification, without migrating them.
            require(
                study.read_v1(result) == existing
                and existing in (receipt, dict(claim, status="REVIEW_CALLED")),
                "ACK_RESULT",
            )
        else:
            require(not os.path.lexists(result), "ACK_RACE")
            retain(result, receipt)
        return receipt["status"]


def _closed(record):
    """Reconnect all terminal jobs, the handoff and the two bound archive paths."""
    trust = record["trust"]
    receiver = manual.BASE / "receiver"
    batch = trust["batch"]
    root = Path(trust["series"])
    preview = record["preflight"]["preview"]
    inventory = calendar.closed_inventory(trust, anchors=trust["keys"], preview_pin=preview)
    captures = {}
    with manual._reader(manual.Journal(receiver)) as db:
        run = manual._read(db, batch["run"], batch["revision"])
        calendar.require_series_window(trust, run.created)
        handoff = supervisor.audit_handoff(trust, run, preview)
        jobs = manual.Journal._verify(db, run)
        for label, pin in inventory["claims"].items():
            facts = checked(root / f"slot-{label}" / "source.json", pin)
            row = jobs[int(label)]
            require(row["session"] == facts["session"], "SESSION")
            handover.verify_dispatch(db, run, row, facts)
            if label in ("2", "5"):
                folder, release = scope.read_order(trust, facts, cold=True)
                name = digest(release.order)
                require(facts["paper_order"] == name, "ORDER")
                captures[label] = folder / "capture" / name
                workspace(captures[label])
    return inventory, handoff, captures


def exclude(record):
    """Called after shutdown and before review intent. No signing or journal writes."""
    trust = record["trust"]
    if not rehearsal(trust):
        return None
    batch = trust["batch"]
    root = Path(trust["series"])
    require(
        batch["key"] == trust["calendar"]["development"][0]
        and not os.path.lexists(Path(trust["supervisor"]) / "review-intent.json")
        and not any(os.path.lexists(root / name) for name in ("review-started", "review.json")),
        "SETTLEMENT",
    )
    inventory, handoff, captures = _closed(record)
    with publication_lock(root) as target:
        hosts = {}
        for label, folder in captures.items():
            path = folder / "host.json"
            try:
                hosts[label] = digest(study.read_v1(path))
            except FileNotFoundError:
                # A missing directory or a dangling link is not a missing certificate.
                workspace(folder)
                require(not os.path.lexists(path), "HOST")
                hosts[label] = None
        missing = sorted(label for label, pin in hosts.items() if pin is None)
        if not missing:
            require(not os.path.lexists(target), "EXCLUDED")
            return None
        maintenance.stopped()
        return retain(
            target,
            dict(
                schema="solo.exclusion.v1",
                generation=digest(trust),
                inventory=digest(inventory),
                handoff=handoff,
                hosts=hosts,
                missing=missing,
                reason="MISSING_CERTIFICATE_AT_REVIEW",
                authority="NONE",
                automatic_followup=False,
                learning=False,
            ),
        )
