"""Settle only the first isolated Paper observation, never dispatch or train."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from scripts.ops.offline_flat_originals_v1 import (
    checked,
    digest,
    preview_outputs,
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


def _scope(record, claim):
    trust = record["trust"]
    require(
        rehearsal(trust)
        and trust["batch"]["key"] == trust["calendar"]["development"][0]
        and claim == dict(schedule=digest(record), generation=digest(trust), authority="NONE"),
        "ACK_SCOPE",
    )
    for key in ("series", "supervisor"):
        workspace(Path(trust[key]))


def acknowledge(record, claim, *, existing=None):
    """Recover only the service receipt of an already published four-slot report."""
    _scope(record, claim)
    trust = record["trust"]
    root = Path(trust["series"])
    supervisor_root = Path(trust["supervisor"])
    report = root / "review.json"
    result = supervisor_root / "service-result.json"
    intent = supervisor_root / "review-intent.json"
    schedule = digest(record)
    generation = digest(trust)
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
        plan = supervisor_root / "review-plan.json"
        published = supervisor_root / "review-published.json"
        draft = supervisor_root / "review-draft.json"
        if any(os.path.lexists(path) for path in (plan, draft, published)):
            expected = _plan(record, inventory, original, certificates)
            checked(plan, digest(expected))
            checked(draft, digest(_publication(expected, pin)))
            if os.path.lexists(published):
                checked(published, digest(_publication(expected, pin)))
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
            supervisor_root = Path(trust["supervisor"])
            require(not os.path.lexists(supervisor_root / "review-published.json"), "PUBLISHED")
            retain(supervisor_root / "review-plan.json", _plan(record, inventory, handoff, hosts))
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


def _plan(record, inventory, handoff, hosts):
    return dict(
        schema="solo.review.v1",
        schedule=digest(record),
        generation=digest(record["trust"]),
        inventory=digest(inventory),
        handoff=handoff,
        certificates=hosts,
        authority="NONE",
        automatic_followup=False,
    )


def _publication(plan, pin):
    return dict(plan=digest(plan), review=pin, authority="NONE")


def _outputs(trust, captures):
    for label in ("2", "5"):
        folder = captures[label]
        archive = folder.parents[1]
        name = f"scheduled-{trust['batch']['run']}-s{label}"
        yield folder / "end.json"
        yield archive / (name + ".start")
        yield archive / (name + ".observation")
        yield folder / "export.json"
    yield Path(trust["series"]) / "review.json"


def finish(record, claim, *, restart):
    """Complete only the immutable derivatives of the planned offline observation."""
    _scope(record, claim)
    trust = record["trust"]
    root = Path(trust["series"])
    directory = Path(trust["supervisor"])
    plan = directory / "review-plan.json"
    published = directory / "review-published.json"
    intent = directory / "review-intent.json"
    start = root / "review-started"
    report = root / "review.json"
    schedule = directory / "schedule.json"
    # The normal callback already holds the schedule lock in supervisor.serve.
    draft = directory / "review-draft.json"
    held = [schedule] if restart else []
    if os.path.lexists(intent):
        held.append(intent)
    with maintenance.locked(
        *held,
        plan,
        directory / "service-claim.json",
        directory / "handoff.json",
        root / "batch.json",
        root / "shutdown.json",
    ) as locks:

        def guard():
            locks()
            maintenance.stopped()
            maintenance.ctl.idle()
            require(
                not any(
                    os.path.lexists(p)
                    for p in (
                        root / "excluded.json",
                        directory / "recovery-blocked.json",
                        directory / "service-result.json",
                        published,
                        report,
                    )
                )
                and supervisor._schedule(directory, claim["schedule"]) == record,
                "REVIEW_BLOCKED",
            )
            checked(directory / "service-claim.json", digest(claim))
            with verify_existing():
                inventory, handoff, captures = _closed(record)
            require(
                study.read_v1(directory / "handoff.json")["schedule"] == claim["schedule"],
                "HANDOFF",
            )
            hosts = {k: digest(study.read_v1(p / "host.json")) for k, p in captures.items()}
            expected = _plan(record, inventory, handoff, hosts)
            checked(plan, digest(expected))
            return expected, tuple(_outputs(trust, captures))

        expected, paths = guard()
        witness = dict(generation=claim["generation"], authority="NONE")
        if not os.path.lexists(intent):
            # A crash can also precede the start directory or the second witness.
            require(
                restart and not any(os.path.lexists(p) for p in (*paths, draft)), "REVIEW_INTENT"
            )
            start.mkdir(mode=0o700, exist_ok=True)
            workspace(start)
            handover.ins._sync(root)
            retain(intent, witness)

        def check_start():
            workspace(start)
            checked(intent, digest(witness))

        def compute():
            return calendar.review(
                trust,
                expected["certificates"],
                anchors=trust["keys"],
                preview_pin=record["preflight"]["preview"],
            )

        check_start()
        with preview_outputs(paths) as outputs:
            pin = compute()
        require(tuple(outputs) == paths and pin == digest(outputs[report]), "REVIEW_OUTPUTS")
        # A previous attempt can only have published a contiguous prefix.
        count = 0
        for index, path in enumerate(paths):
            if os.path.lexists(path):
                require(index == count and path != report, "REVIEW_GAP")
                checked(path, digest(outputs[path]))
                count += 1
        require(guard() == (expected, paths), "REVIEW_CHANGED")
        check_start()
        seal = _publication(expected, pin)
        if count or os.path.lexists(draft):
            checked(draft, digest(seal))
        else:
            retain(draft, seal)
        for path in paths[count:-1]:
            retain(path, outputs[path])
        # Now require every file on disk except the report itself. A lost
        # input during publication must not be hidden by the in-memory draft.
        with preview_outputs([report]):
            require(compute() == pin, "REVIEW_CHANGED")
        require(guard() == (expected, paths), "REVIEW_CHANGED")
        check_start()
        checked(draft, digest(seal))
        retain(report, outputs[report])
        retain(published, seal)
        return pin
