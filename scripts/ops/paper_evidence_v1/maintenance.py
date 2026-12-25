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
from scripts.ops.offline_flat_originals_v1 import workspace, digest, retain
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
        for path in (ctl.directory / "controller.lock", ctl.directory / "host-budget.lock", *paths):
            _file(path)
            handle = stack.enter_context(path.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(path.stat(), os.fstat(handle.fileno())), "LOCK")
        stopped()
        yield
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
    from scripts.ops.verify_scheduled_transition_i49_v1 import receiver_identity

    receiver = stage / "receiver_host.py"
    require(receiver_identity(_file(receiver), revision.encode()) == "PAPER", "ADAPTER")
    check_installation(receiver, host_root, revision, ctl.sha(_file(package / "receiver_host.py")))
    old = ins.snapshot(previous_controller)
    files = {p.name: _file(p) for p in stage.iterdir() if p.name != "setup.json"}
    require(
        ctl.fingerprint(old) == BEFORE
        and files.keys() == old.keys()
        and len(plan["files"]) == 9
        and ctl.slot_binding(files["active-slots.json"], revision) == [1, 2, 4, 5]
        and all(ctl.sha(files[Path(r["path"]).name]) == r["expected"] for r in plan["files"]),
        "MANIFEST",
    )
    return (
        dict(plan=plan, before=BEFORE, after=ctl.fingerprint(files), authority="NONE"),
        old,
        files,
    )


def _paths(controller):
    paths = dict(ctl.files())
    for label, _ in aufsicht.templates(controller):
        paths[label + ".plist"] = ctl.agents / (label + ".plist")
    return paths


def _exchange(paths, old, new, guard, *, rollback=False):
    require(paths.keys() == old.keys() == new.keys() and len(set(paths.values())) == 9, "PATHS")

    def check():
        guard()
        return {k: _file(p) for k, p in paths.items()}

    current = check()
    require(all(v == old[k] or (rollback and v == new[k]) for k, v in current.items()), "FOREIGN")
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
