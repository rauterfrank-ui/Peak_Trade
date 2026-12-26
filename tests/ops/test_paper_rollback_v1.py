"""Private nine-file transaction, SQLite journal and fake launchctl only."""

import fcntl
import json
import plistlib
from types import SimpleNamespace as NS

import pytest

from tests.ops import test_paper_service_v1 as sandbox

ctl, m, h = sandbox.ctl, sandbox.svc.m, sandbox.h


def prepare(base, mp, *, study=None):
    with mp.context() as setup:
        p = sandbox.make_job(base, setup)
    # Keep the actual handover checks, only rewire the private test controls.
    sandbox.wire(mp, base)
    directory = base / "transaction"
    directory.mkdir(mode=0o700)
    previous = base
    controller = base / "next"
    controller.mkdir()
    paths = m._paths(controller)
    assert all(path.is_relative_to(base) for path in paths.values())
    old = m.ins.snapshot(previous)
    new = dict(old)
    revision = "b" * 40
    new["active-slots.json"] = json.dumps(dict(revision=revision, slots=[1, 2, 4, 5])).encode()
    new["receiver_host.py"] = b"next receiver"
    for label in (*ctl.labels[:3], ctl.labels[4]):
        name = label + ".plist"
        job = plistlib.loads(new[name])
        if study is not None and label == ctl.labels[0]:
            job["EnvironmentVariables"] = {"PEAK_TRADE_PAPER_ONLY": "1"}
        new[name] = plistlib.dumps(dict(job, WorkingDirectory=str(controller)))
    for label, raw in m.aufsicht.templates(controller):
        new[label + ".plist"] = raw
    assert len(old) == len(new) == 9 and sum(old[k] != new[k] for k in old) == 8
    mp.setattr(m, "BEFORE", ctl.fingerprint(old))
    rows = [
        dict(path=str(path), current=ctl.sha(old[k]), expected=ctl.sha(new[k]))
        for k, path in paths.items()
    ]
    plan = dict(files=rows, revision=revision, stopped=True, authority="NONE", package="c" * 64)
    if study is not None:
        # The study fixture later switches to its own journal and receiver root.
        # Bind the actual target paths before generating the signed schedule.
        from scripts.ops import verify_scheduled_transition_i49_v1 as audit

        package = study / "package"
        for label in (*ctl.labels[:3], ctl.labels[4]):
            name = label + ".plist"
            spec = plistlib.loads(new[name])
            spec["WorkingDirectory"] = str(study / "checkout")
            if label == ctl.labels[4]:
                spec["ProgramArguments"][2] = str(package / "lieferkontrolle.py")
            new[name] = plistlib.dumps(spec)
        payload = {k: new[k] for k in ctl.files()}
        payload.update({"lieferkontrolle.py": b"monitor", "testnet-v2.json": b"{}"})
        m.ins._copy(package, payload)
        mp.setattr(
            audit,
            "receiver_identity",
            lambda raw, rev: "PAPER" if raw == b"next receiver" else None,
        )
        with mp.context() as target:
            target.setattr(ctl, "receiver", study / "receiver")
            for row, (name, path) in zip(rows, m._paths(controller).items(), strict=True):
                row.update(
                    path=str(path),
                    expected=ctl.sha(new[name]),
                    action="MATCH" if old[name] == new[name] else "DIFFERENT",
                )
        plan.update(
            package=ctl.fingerprint(payload),
            roles=[*ctl.labels[:3], ctl.labels[4], *dict(m.aufsicht.templates(controller))],
        )
    manifest = dict(before=m.BEFORE, after=ctl.fingerprint(new), authority="NONE", plan=plan)
    transaction = m.digest(manifest)
    with mp.context() as patch:
        # Only package build and remote revision checks are replaced here.
        patch.setattr(m, "candidate", lambda **kw: (manifest, old, new))
        patch.setattr(ctl, "head", lambda: revision)
        patch.setattr(ctl, "validate", lambda *args: new)
        assert (
            m.install(
                directory,
                confirmation=transaction,
                controller=controller,
                package=base,
                revision=revision,
                expected=plan["package"],
            )
            == transaction
        )
    assert m.ins.snapshot(controller) == new
    db = ctl.receiver / "receiver/jobs.sqlite"
    options = dict(
        controller=controller,
        previous_controller=previous,
        transaction=transaction,
        journal_pin=ctl.sha(db.read_bytes()),
    )
    request = m.rollback_plan(directory, **options) if study is None else None
    return NS(
        base=p.base,
        launch=ctl.command,
        directory=directory,
        old=old,
        new=new,
        paths=paths,
        db=db,
        options=options,
        request=request,
        confirmation=m.digest(request) if request else None,
        package=plan["package"],
    )


@pytest.fixture
def installed(tmp_path, monkeypatch):
    return prepare(tmp_path.resolve(), monkeypatch)


def reverse(p):
    return m.rollback_committed(p.directory, confirmation=p.confirmation, **p.options)


def read(p):
    return {k: m._file(path) for k, path in p.paths.items()}


def refused(p):
    with pytest.raises(ValueError, match="ROLLBACK"):
        h.acceptance(
            p.directory, p.options["transaction"], p.options["controller"], p.options["journal_pin"]
        )


@pytest.mark.parametrize("cut", range(9))
def test_every_committed_boundary(installed, monkeypatch, cut):
    p = installed
    source = (p.directory / "complete.json").read_bytes()
    writes = []
    original = ctl.save

    def save(path, data):
        assert path in p.paths.values()
        if len(writes) == cut:
            raise OSError("CUT")
        original(path, data)
        writes.append(path)

    def retain(path, data):
        assert path.parent == p.directory
        if path.name == "rolled-back.json":
            raise OSError("CUT")
        return original_retain(path, data)

    original_retain = m.retain
    with monkeypatch.context() as patch:
        patch.setattr(ctl, "save", save)
        patch.setattr(m, "retain", retain)
        with pytest.raises(OSError, match="CUT"):
            reverse(p)
    assert len(writes) == cut and not (p.directory / "rolled-back.json").exists()
    assert m.checked(p.directory / "rollback-started.json", p.confirmation) == p.request
    refused(p)
    assert reverse(p) == p.confirmation
    assert m.ins.snapshot(p.options["previous_controller"]) == p.old
    assert m.checked(p.directory / "rolled-back.json", p.confirmation) == p.request
    before = {
        f: (f.stat().st_ino, f.stat().st_mtime_ns)
        for f in (*p.paths.values(), *p.directory.iterdir())
    }
    assert reverse(p) == p.confirmation
    assert all((f.stat().st_ino, f.stat().st_mtime_ns) == stamp for f, stamp in before.items())
    refused(p)
    assert ctl.sha(p.db.read_bytes()) == p.options["journal_pin"]
    assert (p.directory / "complete.json").read_bytes() == source and not p.launch.actions


@pytest.mark.parametrize(
    "fault",
    [
        "confirmation",
        "transaction",
        "journal",
        "backup",
        "candidate",
        "commit",
        "manifest",
        "symlink",
        "restored",
        "previous",
        "controller",
        "foreign",
        "partial",
        "order",
        "intent",
        "receipt",
        "pause",
        "enabled",
        "loaded",
        "armed",
        "agent",
        "sidecar",
    ],
)
def test_refuse_before_changes(installed, fault, monkeypatch):
    p = installed
    d = p.directory
    changed = [k for k in sorted(p.paths) if p.old[k] != p.new[k]]
    name = changed[-1]
    if fault == "confirmation":
        p.confirmation = p.options["transaction"]
    if fault in ("transaction", "journal"):
        p.options["journal_pin" if fault == "journal" else fault] = "0" * 64
    if fault in ("backup", "candidate"):
        ctl.save(d / fault / name, b"other")
    if fault == "commit":
        (d / "complete.json").unlink()
    if fault == "manifest":
        ctl.save(d / "manifest.json", b"{}")
    if fault == "symlink":
        (d / "backup" / name).unlink()
        (d / "backup" / name).symlink_to(p.paths[name])
    if fault == "restored":
        ctl.save(d / "restored.json", b"x")
    if fault in ("previous", "controller"):
        p.options["previous_controller" if fault == "previous" else fault] = p.base / "other"
    if fault == "foreign":
        ctl.save(p.paths[name], b"other")
    if fault in ("order", "partial"):
        ctl.save(p.paths[name], p.old[name])
    if fault == "order":
        m.retain(d / "rollback-started.json", p.request)
    if fault == "intent":
        ctl.save(d / "rollback-started.json", b"{")
    if fault == "receipt":
        m.retain(d / "rolled-back.json", p.request)
    if fault == "pause":
        (ctl.learning / "PAUSE").unlink()
    if fault == "enabled":
        ctl.save(ctl.directory / "enabled.json", b"active")
    if fault == "loaded":
        (p.base / sandbox.LABELS[0]).touch()
    if fault == "armed":
        command = ctl.command

        def armed(program, action, *args, **kw):
            out = command(program, action, *args, **kw)
            return out + "\n" + sandbox.svc.LABEL if action == "list" else out

        monkeypatch.setattr(ctl, "command", armed)
    if fault == "agent":
        ctl.save(ctl.agents / (sandbox.svc.LABEL + ".plist"), b"timer")
    if fault == "sidecar":
        (p.db.parent / "jobs.sqlite-pending").touch()
    before = read(p)
    with pytest.raises((OSError, ValueError)):
        reverse(p)
    assert read(p) == before and not p.launch.actions


@pytest.mark.parametrize("name", ["controller.lock", "host-budget.lock", "slot-2.lock"])
def test_locked(installed, name):
    p = installed
    folder = p.db.parent if name.startswith("slot") else ctl.directory
    with (folder / name).open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            reverse(p)
    assert read(p) == p.new and not (p.directory / "rollback-started.json").exists()


def test_completed_replay_cannot_reapply(installed):
    p = installed
    with pytest.raises(ValueError, match="COMMITTED"):
        m.restore(p.directory, p.options["transaction"])
    assert reverse(p) == p.confirmation
    for name in p.paths:
        ctl.save(p.paths[name], p.new[name])
    with pytest.raises(ValueError):
        reverse(p)
    assert read(p) == p.new


@pytest.mark.parametrize(
    "fault", ["lock", "backup", "commit", "sidecar", "pause", "foreign", "intent"]
)
def test_drift_between_writes(installed, monkeypatch, fault):
    p = installed
    writes = []
    original = ctl.save
    last = sorted(k for k in p.paths if p.old[k] != p.new[k])[-1]

    def drift(path, data):
        original(path, data)
        writes.append(path)
        if fault == "lock":
            original(ctl.directory / "controller.lock", b"")
        if fault == "backup":
            original(p.directory / "backup" / last, b"other")
        if fault == "commit":
            (p.directory / "complete.json").unlink()
        if fault == "sidecar":
            (p.db.parent / "jobs.sqlite-pending").touch()
        if fault == "pause":
            (ctl.learning / "PAUSE").unlink()
        if fault == "foreign":
            original(p.paths[last], b"other")
        if fault == "intent":
            original(p.directory / "rollback-started.json", b"{}")

    monkeypatch.setattr(ctl, "save", drift)
    with pytest.raises((ValueError, OSError)):
        reverse(p)
    assert len(writes) == 1 and (p.directory / "rollback-started.json").is_file()
    assert not (p.directory / "rolled-back.json").exists()
    assert p.paths[last].read_bytes() == (b"other" if fault == "foreign" else p.new[last])
    refused(p)
