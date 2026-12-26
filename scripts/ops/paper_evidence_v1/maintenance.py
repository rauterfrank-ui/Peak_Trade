"""Cold maintenance only. Never load services, remove pauses or create a release."""

from contextlib import contextmanager, ExitStack, closing
import fcntl
import json
import os
from pathlib import Path
import plistlib
import sqlite3

from . import installation as ins, incident
from .installation import ctl, aufsicht, require, betrieb
from scripts.ops.offline_flat_originals_v1 import workspace, digest, retain, checked
from scripts.ops.scheduled_test_slots_v1 import host, manual

BEFORE = "15bcfcefe1bdcf04b9cec2cfe79996ecffc612e3004e8aa59b37c743f8072178"
JOURNAL = "b7ff49eed9a78e09e099b563c564913ef888f67dac321de4a9f470857e6f8142"


def _file(p):
    require(p.lstat().st_nlink == 1, "LINK")
    return ctl.private(p)


def stopped():
    for name in ("enabled.json", "paper-evidence.json"):
        require(not os.path.lexists(ctl.directory / name), "ACTIVE")
    quiescent()


def quiescent():
    for p in (ctl.receiver, ctl.learning):
        require(_file(p / "PAUSE"), "PAUSE")
    listing = ctl.command("launchctl", "list")
    disabled = ctl.command("launchctl", "print-disabled", f"gui/{os.getuid()}")
    for label in [*ctl.labels, *dict(aufsicht.templates(Path.cwd()))]:
        require(
            label not in listing
            and (label == ctl.labels[3] or f'"{label}" => disabled' in disabled),
            "SERVICE",
        )


@contextmanager
def locked(*paths):
    with ExitStack() as stack:
        held = []
        for path in (ctl.directory / "controller.lock", ctl.directory / "host-budget.lock", *paths):
            _file(path)
            handle = stack.enter_context(path.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(path.stat(), os.fstat(handle.fileno())), "LOCK")
            held.append((path, handle))

        def verify_locks():
            for path, handle in held:
                require(os.path.samestat(path.lstat(), os.fstat(handle.fileno())), "LOCK")

        stopped()
        yield verify_locks
        stopped()


def _connect(path, mode):
    _file(path)
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=0)
    db.row_factory = sqlite3.Row
    return closing(db)


def _integrity(db):
    require(
        [tuple(r) for r in db.execute("pragma integrity_check")] == [("ok",)]
        and not db.execute("pragma foreign_key_check").fetchone(),
        "DATABASE",
    )


def _commit(db, root, confirmation, guard):
    with db:
        db.execute("BEGIN IMMEDIATE")
        _integrity(db)
        guard()
        before = db.total_changes
        require(confirmation == incident.PIN, "CONFIRM")
        result = incident._verified_transition(db, root, confirmation)
        require(db.total_changes - before in (0, 2), "DELTA")
        count = db.total_changes
        require(
            incident._verified_transition(db, root, confirmation) == result
            and db.total_changes == count,
            "REPEAT",
        )
        _integrity(db)
        guard()
    return result


def resolve_original(destination, *, confirmation):
    """Explicit, single-incident commit. A retry verifies an already terminal row."""
    workspace(destination)
    base = manual.BASE / "receiver"
    path = base / "jobs.sqlite"
    root = base / f"scheduled-{incident.RUN}-s5"
    require(confirmation == incident.PIN and base == ctl.receiver / "receiver", "CONFIRM")
    with locked(base / "slot-5.lock", host.profile_path(root).parent / "prepare-entry.lock"):

        def guard():
            stopped()
            require(not os.path.lexists(root), "SESSION")

        backup = destination / "original.sqlite"
        with _connect(path, "ro") as src:
            _integrity(src)
            row = src.execute(
                "SELECT state FROM jobs WHERE run=? AND slot=5", (incident.RUN,)
            ).fetchone()
            require(row and row[0] in ("UNCERTAIN", incident.clock.FINAL), "STATE")
            if row[0] == "UNCERTAIN":
                require(
                    ctl.sha(_file(path)) == JOURNAL and not any(base.glob("jobs.sqlite-*")), "DRIFT"
                )
                if not os.path.lexists(backup):
                    with backup.open("xb") as f:
                        os.fchmod(f.fileno(), 0o600)
                        f.write(_file(path))
                        f.flush()
                        os.fsync(f.fileno())
                    ins._sync(destination)
            require(backup.stat().st_nlink == 1 and ctl.sha(_file(backup)) == JOURNAL, "BACKUP")
            with _connect(backup, "ro") as saved:
                _integrity(saved)
        with _connect(path, "rw") as db:

            def stable():
                guard()
                if row[0] == "UNCERTAIN":
                    require(ctl.sha(_file(path)) == JOURNAL, "RACE")

            result = _commit(db, root, confirmation, stable)
        with _connect(path, "ro") as db:
            _integrity(db)
            incident.read_terminal(db, base)
        guard()
    ctl.idle()
    return result


def candidate(package, revision, expected, controller, previous_controller, stage):
    workspace(stage)
    plan = betrieb.setup_plan(package, revision, expected, controller)
    require(plan["stopped"] and json.loads(_file(stage / "setup.json")) == plan, "PLAN")
    host_root = Path(plistlib.loads(_file(stage / (ctl.labels[0] + ".plist")))["WorkingDirectory"])
    require(
        host_root != controller
        and controller.resolve() == controller
        and host_root == Path.cwd()
        and ctl.command("./scripts/pt", "runtime-check", cwd=host_root),
        "HOST",
    )
    from scripts.ops.offline_paper_study_v1 import check_installation

    receiver = stage / "receiver_host.py"
    check_installation(receiver, host_root, revision, ctl.sha(_file(package / "receiver_host.py")))
    old = ins.snapshot(previous_controller)
    files = {p.name: _file(p) for p in stage.iterdir() if p.name != "setup.json"}
    monitor = ctl.labels[-1] + ".plist"
    require(files[monitor] == _file(package / monitor), "MONITOR")
    manifest = projection(old, files, revision, expected, controller)
    require(manifest["plan"] == plan, "MANIFEST")
    return manifest, old, files


def projection(old, new, revision, package, controller):
    """Independently reconstruct the paused four-slot manifest from both file sets."""
    from scripts.ops.verify_scheduled_transition_i49_v1 import receiver_identity

    paths = _paths(controller)
    templates = dict(aufsicht.templates(controller))
    require(
        len(paths) == len(set(paths.values())) == 9
        and paths.keys() == old.keys() == new.keys()
        and ctl.fingerprint(old) == BEFORE
        and sum(old[k] != new[k] for k in paths) == 8
        and old[ctl.labels[3] + ".plist"] == new[ctl.labels[3] + ".plist"] == ctl.disabled_demo()
        and all(new[label + ".plist"] == raw for label, raw in templates.items())
        and ctl.slot_binding(new["active-slots.json"], revision) == [1, 2, 4, 5],
        "PROJECTION",
    )
    receiver = plistlib.loads(new[ctl.labels[0] + ".plist"])
    require(
        receiver["WorkingDirectory"] == str(Path.cwd()) and controller != Path.cwd(),
        "HOST",
    )
    monitor = plistlib.loads(new[ctl.labels[-1] + ".plist"])
    folder = Path(monitor["ProgramArguments"][2]).parent
    require(
        monitor["ProgramArguments"][2:] == [str(folder / "lieferkontrolle.py")]
        and receiver_identity(new["receiver_host.py"], revision.encode()) == "PAPER",
        "ADAPTER",
    )
    payload = ctl.payload(folder)
    require(
        ctl.fingerprint(payload) == package and all(payload[k] == new[k] for k in ctl.files()),
        "PACKAGE",
    )
    manager = ctl.Launch()
    manager.configure(dict(paper_only=True, path=str(folder)), new, revision)
    rows = [
        dict(
            path=str(path),
            current=ctl.sha(old[name]),
            expected=ctl.sha(new[name]),
            action="MATCH" if old[name] == new[name] else "DIFFERENT",
        )
        for name, path in paths.items()
    ]
    plan = dict(
        revision=revision,
        package=package,
        files=rows,
        roles=[*manager.active, *templates],
        stopped=True,
        authority="NONE",
    )
    return dict(plan=plan, before=BEFORE, after=ctl.fingerprint(new), authority="NONE")


def _paths(controller):
    paths = dict(ctl.files())
    for label, _ in aufsicht.templates(controller):
        paths[label + ".plist"] = ctl.agents / (label + ".plist")
    return paths


def _exchange(paths, old, new, guard, *, rollback=False, committed=False):
    require(paths.keys() == old.keys() == new.keys() and len(set(paths.values())) == 9, "PATHS")

    def check():
        guard()
        return {k: _file(p) for k, p in paths.items()}

    current = check()
    require(all(v == old[k] or (rollback and v == new[k]) for k, v in current.items()), "FOREIGN")
    if committed:
        # A partial reversal must be a prefix of our deterministic write order.
        pending = False
        for k in sorted(paths):
            if old[k] != new[k]:
                require(not pending or current[k] == new[k], "ROLLBACK_ORDER")
                pending = current[k] == new[k]
    target = old if rollback else new
    for name in sorted(paths):
        require(check() == current, "RACE")
        if current[name] != target[name]:
            ctl.save(paths[name], target[name])
            current[name] = target[name]
    require(check() == target, "READBACK")


def _idle():
    stopped()
    ctl.idle()


def restore(directory, confirmation):
    workspace(directory)
    with locked():
        require_no_rollback(directory)
        manifest = json.loads(_file(directory / "manifest.json"))
        require(digest(manifest) == confirmation and manifest["before"] == BEFORE, "CONFIRM")
        old, new = (ins._read(directory / p) for p in ("backup", "candidate"))
        require(
            ctl.fingerprint(old) == BEFORE and ctl.fingerprint(new) == manifest["after"], "BACKUP"
        )
        require(
            not os.path.lexists(directory / "complete.json")
            and not os.path.lexists(directory / "restored.json"),
            "COMMITTED",
        )
        _exchange(_paths(Path.cwd()), old, new, _idle, rollback=True)
        return retain(directory / "restored.json", manifest)


def require_no_rollback(directory):
    for name in ("rollback-started.json", "rolled-back.json"):
        require(not os.path.lexists(directory / name), "ROLLBACK")


def _rollback_guard(journal_pin):
    from .service import LABEL

    _idle()
    db = ctl.receiver / "receiver/jobs.sqlite"
    require(
        not any(db.parent.glob("jobs.sqlite-*")) and ctl.sha(_file(db)) == journal_pin,
        "JOURNAL_CHANGED",
    )
    require(
        not os.path.lexists(ctl.agents / (LABEL + ".plist"))
        and LABEL not in ctl.command("launchctl", "list"),
        "TIMER",
    )


def _rollback_inputs(directory, *, transaction, controller, previous_controller, journal_pin):
    workspace(directory)
    workspace(directory / "backup")
    workspace(directory / "candidate")
    _rollback_guard(journal_pin)
    require(not os.path.lexists(directory / "restored.json"), "RESTORED")
    manifest = json.loads(_file(directory / "manifest.json"))
    _file(directory / "complete.json")
    require(checked(directory / "complete.json", transaction) == manifest, "COMMIT")
    plan = manifest["plan"]
    paths = _paths(controller)
    old, new = (
        {p.name: _file(p) for p in (directory / name).iterdir()} for name in ("backup", "candidate")
    )
    require(
        manifest["authority"] == plan["authority"] == "NONE"
        and plan["stopped"] is True
        and len(paths) == len(plan["files"]) == 9
        and old.keys() == new.keys() == paths.keys()
        and ctl.fingerprint(old) == manifest["before"] == BEFORE
        and ctl.fingerprint(new) == manifest["after"] != BEFORE
        and new[ctl.labels[3] + ".plist"] == ctl.disabled_demo()
        and ctl.slot_binding(new["active-slots.json"], plan["revision"]) == [1, 2, 4, 5],
        "ROLLBACK_MANIFEST",
    )
    for root, data in ((controller, new), (previous_controller, old)):
        for label, raw in aufsicht.templates(root):
            require(data[label + ".plist"] == raw, "CONTROLLER")
    expected = {str(path): (ctl.sha(old[k]), ctl.sha(new[k])) for k, path in paths.items()}
    require(
        len(expected) == 9
        and {r["path"]: (r["current"], r["expected"]) for r in plan["files"]} == expected,
        "ROLLBACK_PATHS",
    )
    request = dict(
        operation="ROLLBACK_COMMITTED",
        directory=str(directory),
        transaction=transaction,
        journal=journal_pin,
        source=manifest["after"],
        target=BEFORE,
        authority="NONE",
    )
    return request, paths, old, new


def rollback_plan(directory, **options):
    """Read-only proposal. The installation pin alone cannot authorize a reversal."""
    with locked():
        request, _, _, new = _rollback_inputs(directory, **options)
        require_no_rollback(directory)
        require(ins.snapshot(options["controller"]) == new, "SOURCE")
        return request


def rollback_committed(directory, *, confirmation, **options):
    """Reverse only the confirmed nine-file transaction. Never unpause or restart."""
    with locked() as verify_locks:
        request, paths, old, new = _rollback_inputs(directory, **options)
        verify_locks()
        require(digest(request) == confirmation, "ROLLBACK_CONFIRM")
        started = directory / "rollback-started.json"
        done = directory / "rolled-back.json"
        if os.path.lexists(done):
            # A replay can only read back the old installation, never rewrite it.
            _file(started)
            _file(done)
            require(
                checked(started, confirmation) == checked(done, confirmation) == request
                and ins.snapshot(options["previous_controller"]) == old,
                "ROLLBACK_READBACK",
            )
            return confirmation
        if not os.path.lexists(started):
            require(ins.snapshot(options["controller"]) == new, "SOURCE")
            retain(started, request)

        def guard():
            _file(started)
            require(
                checked(started, confirmation) == request and not os.path.lexists(done),
                "ROLLBACK_STATE",
            )
            require(_rollback_inputs(directory, **options)[0] == request, "ROLLBACK_DRIFT")
            verify_locks()

        _exchange(paths, old, new, guard, rollback=True, committed=True)
        require(ins.snapshot(options["previous_controller"]) == old, "ROLLBACK_READBACK")
        guard()
        return retain(done, request)


def install(directory, *, confirmation, **options):
    workspace(directory)
    with locked():
        _idle()
        manifest, old, new = candidate(**options)
        require(confirmation == digest(manifest) and not any(directory.iterdir()), "CONFIRM")
        for name, data in (("backup", old), ("candidate", new)):
            ins._copy(directory / name, data)
            require(ins._read(directory / name) == data, "BACKUP")
        ctl.dump(directory / "manifest.json", manifest)
        require(json.loads(_file(directory / "manifest.json")) == manifest, "READBACK")
        paths = _paths(options["controller"])

        def guard():
            _idle()
            require(ctl.head() == manifest["plan"]["revision"], "STALE")

        try:
            _exchange(paths, old, new, guard)
            require(ins.snapshot(options["controller"]) == new, "READBACK")
            ctl.validate(options["package"], options["revision"], options["expected"])
            guard()
        except BaseException:
            _exchange(paths, old, new, _idle, rollback=True)
            raise
        return retain(directory / "complete.json", manifest)
