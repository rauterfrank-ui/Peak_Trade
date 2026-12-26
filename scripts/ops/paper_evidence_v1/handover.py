"""One generation, cold inspection and shutdown. Does not launch or unpause anything."""

from datetime import datetime
from math import isfinite
import json
import os
from pathlib import Path
from time import time
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, workspace
from scripts.ops.offline_paper_study_v1 import check_installation
from scripts.ops.scheduled_test_slots_v1 import manual
from . import calendar, maintenance as m
from .maintenance import ctl, require, ins


def journal():
    base = manual.BASE / "receiver"
    path = base / "jobs.sqlite"
    require(base == ctl.receiver / "receiver" and not any(base.glob("jobs.sqlite-*")), "JOURNAL")
    pin = ctl.sha(m._file(path))
    with manual._reader(manual.Journal(base)) as db:
        m._integrity(db)
        m.incident.read_terminal(db, base)
        manual._owner(db)
    ctl.idle()
    require(pin == ctl.sha(m._file(path)) and not any(base.glob("jobs.sqlite-*")), "CHANGED")
    return pin


def _readback(directory, confirmation, controller, journal_pin):
    workspace(directory)
    m.require_no_rollback(directory)
    m.stopped()
    manifest = checked(directory / "complete.json", confirmation)
    plan = manifest["plan"]

    def files(name):
        folder = directory / name
        workspace(folder)
        return {p.name: m._file(p) for p in folder.iterdir()}

    previous, new = files("backup"), files("candidate")
    require(
        manifest == json.loads(m._file(directory / "manifest.json"))
        # Bind the monitor path before reading the referenced package.
        and ctl.fingerprint(new) == manifest["after"]
        and manifest == m.projection(previous, new, plan["revision"], plan["package"], controller)
        and journal() == journal_pin
        and ins.snapshot(controller) == new,
        "INSTALLATION",
    )
    return manifest, previous, new


def acceptance(directory, confirmation, controller, journal_pin):
    """Cold readback in the target checkout, before making a preview."""
    args = directory, confirmation, controller, journal_pin
    manifest, previous, new = _readback(*args)
    rev = manifest["plan"]["revision"]
    receiver = ctl.sha(new["receiver_host.py"])
    check_installation(ctl.receiver / "receiver_host.py", Path.cwd(), rev, receiver)
    # The checkout inspection can take time. Re-read all inputs before reporting.
    require(_readback(*args) == (manifest, previous, new), "INSTALLATION_CHANGED")
    m.stopped()
    m.require_no_rollback(directory)
    return dict(
        revision=rev,
        receiver_sha256=receiver,
        transaction=confirmation,
        journal=journal_pin,
        installed=manifest["after"],
        package=manifest["plan"]["package"],
        predecessor=ctl.fingerprint({k: previous[k] for k in ctl.files()}),
        authority="NONE",
    )


def markers(trust):
    def raw(obj):
        return json.dumps(obj, sort_keys=True, indent=2).encode()

    evidence = raw(trust)
    gate = dict(
        scope="LOCAL_SCHEDULED_TEST_SERVICES_V1",
        expires=trust["shutdown"],
        releases={trust["revision"]: calendar.item(trust, evidence)},
    )
    return {"enabled.json": raw(gate), "paper-evidence.json": evidence}


def preflight(preview, pin, anchors, *, directory, confirmation, controller, journal_pin):
    """Read-only. Require operator-pinned preview and independent role keys."""
    workspace(preview)
    packet = checked(preview / "preview.json", pin)
    trust = packet["trust"]
    batch = calendar.verify(trust)
    release = packet["release"]
    require(
        Path(trust["preview"]) == preview
        and trust["keys"] == anchors
        and packet["authority"] == "NONE"
        and Path(trust["checkout"]) == Path.cwd()
        and release == calendar.item(trust, markers(trust)["paper-evidence.json"])
        and batch["key"] == trust["calendar"]["development"][0]
        and not any(Path(trust["series"]).iterdir())
        and not os.path.lexists(ctl.directory / "transaction.json"),
        "SCOPE",
    )
    accepted = _installed(trust, release, directory, confirmation, controller, journal_pin)
    with manual._reader(manual.Journal(manual.BASE / "receiver")) as db:
        manual._check_idle(db, manual._owner(db), batch["opens"])
        require(
            not db.execute(
                "SELECT 1 FROM manual_requests_v1 WHERE request_key=? OR run=?",
                (batch["key"], batch["run"]),
            ).fetchone(),
            "REUSED",
        )
    return dict(preview=pin, accepted=accepted, guard=timers(trust), authority="NONE")


def _installed(trust, release, directory, confirmation, controller, journal_pin):
    """Common read-only installation check. Neither selection nor service admission."""
    batch = trust["batch"]
    accepted = acceptance(directory, confirmation, controller, journal_pin)
    rev = trust["revision"]
    data = ctl.validate(Path(release["path"]), rev, release["digest"])
    manager = ctl.Launch()
    manager.configure(release, data, rev)
    require(
        accepted["revision"] == rev
        and accepted["receiver_sha256"] == trust["receiver_sha256"]
        and release["from"] == accepted["predecessor"]
        and release["digest"] == accepted["package"]
        and time() < batch["opens"]
        and ctl.labels[3] not in manager.active
        and ctl.deployed() == {k: data[k] for k in ctl.files()}
        and ctl.head() == rev,
        "PACKAGE",
    )
    require(time() < batch["opens"], "PACKAGE")
    return accepted


def timers(trust):
    return dict(
        series=digest(trust),
        stop=trust["shutdown"],
        review=trust["review_at"],
        automatic_followup=False,
        authority="NONE",
    )


def _armed(trust, heartbeat, now):
    """The independent timer must carry the operator's reviewed preview and role pins."""
    packet = checked(Path(trust["preview"]) / "preview.json", heartbeat["preview"])
    require(packet["trust"] == trust and heartbeat["anchors"] == trust["keys"], "ANCHORS")
    require(
        heartbeat["state"] == "ARMED"
        and heartbeat["timers"] == timers(trust)
        and all(type(v) in (int, float) and isfinite(v) and v > 0 for v in (now, heartbeat["at"]))
        and 0 <= now - heartbeat["at"] < 90
        and now < trust["batch"]["expires"],
        "GUARD",
    )

    from .supervisor import verify_pulse

    verify_pulse(trust, heartbeat)


def guard(trust, heartbeat, now):
    _armed(trust, heartbeat, now)
    require(now >= trust["batch"]["opens"], "GUARD")


def poll_ready(rev, now, *, receiver=None):
    status = json.loads(m._file(ctl.receiver / "status.json"))
    stamp = datetime.fromisoformat(status["utc"])
    require(
        status["state"] == "POLL_OK"
        and status["revision"] == rev
        and status["runs"] == {}
        and (receiver is None or (type(status.get("pid")) is int and status["pid"] == receiver))
        and stamp.tzinfo is not None
        and 0 <= now - stamp.timestamp() <= 180,
        "POLL",
    )
    return stamp.timestamp()


def admission(trust, heartbeat, *, anchors, preview_pin):
    """Final checks for an operator. Never enqueue a job."""
    from .scope import enrolled

    batch = calendar.verify(trust)
    rev = trust["revision"]
    packet = checked(Path(trust["preview"]) / "preview.json", preview_pin)
    require(
        packet["trust"] == trust
        and trust["keys"] == anchors
        and heartbeat["preview"] == preview_pin
        and ctl.head() == rev
        and ctl.host_plan(rev) == json.loads(markers(trust)["enabled.json"])
        and enrolled(rev) == trust,
        "SCOPE",
    )
    if trust["calendar"]["development"][0] != batch["key"]:
        from . import continuation, supervisor

        record = supervisor._schedule(Path(trust["supervisor"]), heartbeat["schedule"])
        require(record["trust"] == trust and record["preflight"]["preview"] == preview_pin, "SCOPE")
        continuation.current(record)
    now = time()
    guard(trust, heartbeat, now)
    # manual._request timestamps the receiver deadline in whole Unix seconds.
    calendar.require_series_window(trust, int(now))
    poll_ready(rev, now)
    with manual._reader(manual.Journal(manual.BASE / "receiver")) as db:
        manual._check_idle(db, manual._owner(db), now)
        require(
            not db.execute(
                "SELECT 1 FROM manual_requests_v1 WHERE request_key=? OR run=?",
                (batch["key"], batch["run"]),
            ).fetchone(),
            "REUSED",
        )
    return dict(key=batch["key"], revision=rev, run=batch["run"], authority="NONE")


def archive(trust, *, confirmation):
    """After both pauses and service shutdown. Resume even between the two removals."""
    require(digest(trust) == confirmation, "CONFIRM")
    batch = trust["batch"]
    root = Path(trust["series"])
    workspace(root)
    m.quiescent()
    retain(root / "batch.json", batch)
    from . import series

    series.stop(root, batch)
    expected = markers(trust)
    destination = root / "shutdown"
    destination.mkdir(mode=0o700, exist_ok=True)
    workspace(destination)
    saved = {}
    for name, value in expected.items():
        src = ctl.directory / name
        dst = destination / name
        if os.path.lexists(src):
            require(m._file(src) == value, "FOREIGN")
            if not os.path.lexists(dst):
                from tempfile import NamedTemporaryFile

                with NamedTemporaryFile(dir=destination) as f:
                    f.write(value)
                    f.flush()
                    os.fsync(f.fileno())
                    os.link(f.name, dst)
                ins._sync(destination)
        if os.path.lexists(dst):
            require(m._file(dst) == value, "ARCHIVE")
            saved[name] = ctl.sha(value)
    for name in expected:
        src = ctl.directory / name
        if os.path.lexists(src):
            m.quiescent()
            require(
                name in saved and m._file(src) == m._file(destination / name) == expected[name],
                "RACE",
            )
            src.unlink()
            ins._sync(ctl.directory)
    m.stopped()
    inventory = calendar.close(root, batch)
    return retain(
        root / "shutdown.json",
        dict(
            inventory=inventory,
            markers=saved,
            series=confirmation,
            authority="NONE",
            automatic_followup=False,
        ),
    )


class GenerationStop:
    """One external supervisor's callbacks. A restarted supervisor reasserts the stop."""

    def __init__(self, confirmation, *, block_starts, halt, verify):
        self.confirmation = confirmation
        self.block_starts = block_starts
        self.halt = halt
        self.verify = verify
        self.requested = False
        self.confirmed = False

    def __call__(self):
        self.requested = True
        if self.confirmed:
            try:
                require(self.verify(self.confirmation) is True, "STOP_UNCONFIRMED")
                m.quiescent()
                return
            except Exception:
                self.confirmed = False
        # A failed pause writer must not suppress the independent shutdown attempt.
        try:
            require(self.block_starts(self.confirmation) is not False, "START_BLOCK_FAILED")
        finally:
            require(self.halt(self.confirmation) is not False, "HALT_FAILED")
        require(self.verify(self.confirmation) is True, "STOP_UNCONFIRMED")
        m.quiescent()
        self.confirmed = True


def deadline(trust, *, confirmation, now, stop, review, aborted=False, exclude=None):
    """Stop or reassert quiescence on every due tick, before any archive access."""
    require(digest(trust) == confirmation, "CONFIRM")
    require(type(stop) is GenerationStop and stop.confirmation == confirmation, "GENERATION")
    valid_clock = (type(now) is int or (type(now) is float and isfinite(now))) and now > 0
    if valid_clock and not aborted and not stop.requested and now < trust["shutdown"]:
        return "WAIT"
    stop()
    require(valid_clock, "CLOCK")
    m.quiescent()
    root = Path(trust["series"])
    workspace(root)
    # Rebuild and compare the immutable receipt even on retry. Its existence alone
    # never proves the services stopped or the marker archive is complete.
    archive(trust, confirmation=confirmation)
    m.stopped()
    if now < trust["review_at"]:
        return "STOPPED"
    # Keep a second pre-call witness outside the series. A missing result
    # never proves that an interrupted review had no effect.
    supervisor = Path(trust["supervisor"])
    workspace(supervisor)
    intent = supervisor / "review-intent.json"
    if os.path.lexists(intent):
        return "MANUAL_REVIEW"
    if not os.path.lexists(root / "review-started") and exclude is not None and exclude():
        return "EXCLUDED_INCOMPLETE"
    try:
        (root / "review-started").mkdir(mode=0o700)
    except FileExistsError:
        return "MANUAL_REVIEW"
    ins._sync(root)
    retain(intent, dict(generation=confirmation, authority="NONE"))
    review()
    return "REVIEW_CALLED"


def verify_dispatch(db, run, row, facts):
    """Reconnect each claimed STARTING row to the terminal job and its original events."""
    events = db.execute(
        "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
        (run.id, row["slot"]),
    ).fetchall()
    require(
        len(events) >= 2
        and events[-2]["state"] == "STARTING"
        and tuple(events[-1]) == (row["state"], row["reason"], row["updated"])
        and row["state"] == "RETURNED",
        "TERMINAL",
    )
    start = events[-2]
    original = dict(row, state="STARTING", reason=start["reason"], updated=start["at"])
    require(
        facts["job"] == ctl.sha(manual.encode(original).encode())
        and facts["source"] == ctl.sha(run.identity().encode())
        and run.created <= facts["dispatch"] <= start["at"] <= row["updated"]
        and row["seconds"] == facts["seconds"] == 7200
        and row["surface"] == facts["surface"],
        "DISPATCH",
    )
