"""Close a missing offline Paper certificate without awarding measurement credit."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study, workspace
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


def exclude(record):
    """Called after shutdown and before review intent. No signing or journal writes."""
    trust = record["trust"]
    receiver = manual.BASE / "receiver"
    if trust["receiver_sha256"] != rehearsal_receiver(receiver):
        return None
    batch = trust["batch"]
    root = Path(trust["series"])
    preview = record["preflight"]["preview"]
    require(
        batch["key"] == trust["calendar"]["development"][0]
        and not os.path.lexists(Path(trust["supervisor"]) / "review-intent.json")
        and not any(os.path.lexists(root / name) for name in ("review-started", "review.json")),
        "SETTLEMENT",
    )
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
