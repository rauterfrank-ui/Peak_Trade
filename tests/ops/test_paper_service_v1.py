"""Private state and a launchctl double. Never register or change a real service."""

from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import sys
import time
from threading import Event
from types import SimpleNamespace as NS

import pytest

from scripts.ops.paper_evidence_v1 import service as svc, scope, calendar
from scripts.ops.scheduled_test_slots_v1 import manual
from tests.ops.test_paper_delivery_v1 import generation

ctl, h, timer = svc.ctl, svc.h, svc.timer
LABELS = (*dict(svc.m.aufsicht.templates(Path.cwd())), *ctl.labels[:3], ctl.labels[4])


def wire(mp, base):
    assert base.is_absolute() and not base.is_relative_to(Path.home() / ".local")
    for field in ("receiver", "learning", "directory", "agents"):
        mp.setattr(ctl, field, base / field)
    mp.setattr(manual, "BASE", ctl.receiver)
    mp.setattr(ctl, "command", Launch(base))


class Launch:
    def __init__(self, base):
        self.base = base
        self.fail = set()
        self.change = {}
        self.actions = []
        self.pid = os.getpid()
        self.login = False

    def __call__(self, program, action, target=None, **kw):
        assert program == "launchctl"
        if action == "list":
            return "PID\tStatus\tLabel\n" + "\n".join(
                f"27\t0\t{label}" for label in LABELS if (self.base / label).exists()
            )
        if action == "print-disabled":
            return "\n".join(
                f'"{label}" => disabled'
                for label in LABELS
                if not (self.base / (label + ".on")).exists()
            )
        domain, label = target.rsplit("/", 1)
        assert domain == ctl.domain
        if action == "print":
            if label == svc.LABEL:
                path = self.base / "supervisor/service.plist"
                if self.login:
                    path = self.base / "agents" / (label + ".plist")
                pid = self.pid
            else:
                assert (self.base / label).is_file()
                path = ctl.agents / (label + ".plist")
                pid = 27 + ctl.labels.index(label) if label in ctl.labels[:3] else None
            job = plistlib.loads(path.read_bytes())
            args = job["ProgramArguments"]
            return self.change.get(
                label,
                "job = {\n"
                + f"\tpath = {path}\n"
                + (f"\tstate = running\n\tpid = {pid}\n" if pid else "")
                + f"\tprogram = {args[0]}\n\tworking directory = {job['WorkingDirectory']}\n"
                + "\targuments = {\n"
                + "".join(f"\t\t{x}\n" for x in args)
                + "\t}\n}",
            )
        assert label in LABELS and action in ("disable", "bootout")
        self.actions.append((action, label))
        if (action, label) in self.fail:
            raise subprocess.TimeoutExpired(action, 3)
        path = self.base / (label + (".on" if action == "disable" else ""))
        if path.exists():
            path.unlink()
        else:
            raise subprocess.CalledProcessError(3, action)


@pytest.fixture
def job(tmp_path, monkeypatch):
    return make_job(tmp_path, monkeypatch)


def make_job(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    wire(monkeypatch, base)
    for folder in (ctl.receiver, ctl.learning, ctl.directory, ctl.agents):
        folder.mkdir(mode=0o700)
    for lock in ("controller.lock", "host-budget.lock"):
        ctl.save(ctl.directory / lock, b"")
    svc._pause()
    j = manual.Journal(ctl.receiver / "receiver")
    with monkeypatch.context() as clock:
        clock.setattr(time, "time", lambda: 2)
        j.initialize(3600)
    with j.transaction() as db:
        db.execute(manual.SCHEMA)
    trust = generation(base, lambda body: body.update(checkout=str(Path.cwd())), short=False)
    return stage_job(base, monkeypatch, trust, b"receiver")


def stage_job(base, monkeypatch, trust, receiver_bytes):
    assert isinstance(ctl.command, Launch) and ctl.command.base == base
    assert (ctl.receiver, ctl.learning, ctl.directory, ctl.agents) == tuple(
        base / name for name in ("receiver", "learning", "directory", "agents")
    )
    assert ctl.sha(receiver_bytes) == trust["receiver_sha256"]
    pin = calendar.stage(base / "preview", trust, trust["package"], anchors=trust["keys"])
    ctl.save(ctl.receiver / "receiver_host.py", receiver_bytes)
    ctl.dump(
        ctl.receiver / "receiver/active-slots.json",
        dict(slots=[1, 2, 4, 5], revision=trust["revision"]),
    )
    for label in ctl.labels:
        raw = (
            ctl.disabled_demo()
            if label == ctl.labels[3]
            else plistlib.dumps(
                dict(
                    Label=label,
                    WorkingDirectory=str(base),
                    ProgramArguments=[str(base / "scripts/pt"), "-B", label],
                )
            )
        )
        ctl.save(ctl.agents / (label + ".plist"), raw)
    data = ctl.deployed()
    for name, value in svc.m.aufsicht.templates(base):
        ctl.save(ctl.agents / (name + ".plist"), value)
        data[name + ".plist"] = value
    accepted = dict(
        revision=trust["revision"],
        receiver_sha256=trust["receiver_sha256"],
        installed=ctl.fingerprint(data),
        transaction="b" * 64,
        journal="c" * 64,
    )
    check = dict(preview=pin, accepted=accepted, guard=h.timers(trust), authority="NONE")
    monkeypatch.setattr(h, "preflight", lambda *a, **kw: check)
    monkeypatch.setattr(h, "acceptance", lambda *a: accepted)
    schedule = timer.register(
        base / "preview",
        pin,
        trust["keys"],
        directory=base,
        confirmation=accepted["transaction"],
        controller=base,
        journal_pin=accepted["journal"],
    )
    root = base / "supervisor"
    assert list(root.iterdir()) == [root / "schedule.json"]
    raw = svc.template(root, schedule)
    assert list(root.iterdir()) == [root / "schedule.json"]
    ctl.save(root / "service.plist", raw)
    return NS(
        base=base,
        root=root,
        trust=trust,
        pin=pin,
        schedule=schedule,
        options=dict(anchors=trust["keys"], preview_pin=pin, schedule_pin=schedule),
        gen=h.digest(trust),
        folder=base / "series",
        spec=plistlib.loads(raw),
        launch=ctl.command,
    )


def activate_double(p):
    for d in (ctl.receiver, ctl.learning):
        (d / "PAUSE").unlink()
    for name in LABELS:
        (p.base / name).touch()
        (p.base / (name + ".on")).touch()
    for name, value in h.markers(p.trust).items():
        ctl.save(ctl.directory / name, value)


def claim(p):
    svc.retain(p.root / "service-claim.json", svc._claim(p.schedule, p.gen))
    activate_double(p)


def recover(p):
    return svc.run(p.root, p.schedule, p.gen, Event())


def login(p):
    path, raw = svc.login_agent(p.root, p.schedule)
    assert path == p.base / "agents" / (svc.LABEL + ".plist") and not path.exists()
    assert plistlib.loads(raw) == dict(
        p.spec, ProgramArguments=[*p.spec["ProgramArguments"], "--resume-only"]
    )
    ctl.save(path, raw)
    p.launch.login = True
    return path


def resume(p):
    return svc.run(p.root, p.schedule, p.gen, Event(), resume_only=True)


@pytest.mark.parametrize(
    "fault", ["none", "collision", "symlink", "generation", "used", "active", "path"]
)
def test_login_provisioning_is_explicit_and_exclusive(job, monkeypatch, fault):
    p = job
    target, raw = svc.login_agent(p.root, p.schedule)
    assert target.parent == p.base / "agents" and not target.exists()
    if fault == "collision":
        ctl.save(target, b"other")
    if fault == "symlink":
        target.symlink_to(p.base / "absent")
    if fault == "path":
        alias = p.base / "alias"
        alias.symlink_to(ctl.agents, target_is_directory=True)
        monkeypatch.setattr(ctl, "agents", alias)
    if fault == "used":
        ctl.save(p.root / "ready.json", b"earlier")
    if fault == "active":
        activate_double(p)

    def provision():
        return svc.provision_login(
            p.root, p.schedule, confirmation="0" * 64 if fault == "generation" else p.gen
        )

    if fault == "none":
        assert provision() == target
        assert svc._file(target) == raw
        before = target.stat()
        with pytest.raises(FileExistsError):
            provision()
        assert target.stat() == before and not p.launch.actions
    else:
        with pytest.raises((ValueError, FileExistsError)):
            provision()
        if fault == "collision":
            assert svc._file(target) == b"other"
        elif fault == "symlink":
            assert target.is_symlink() and not target.exists()
        else:
            assert not target.exists()
    assert not p.launch.actions and not (p.root / "service-claim.json").exists()


@pytest.mark.parametrize("restart", [recover, resume])
@pytest.mark.parametrize("loss", ["absent", "cut", "wrong_type"])
def test_loss_of_both_records_stops_without_new_claim(job, monkeypatch, restart, loss):
    p = job
    claim(p)
    if restart == resume:
        login(p)
    for name in ("service-claim.json", "owner.json"):
        path = p.root / name
        if loss == "absent":
            path.unlink(missing_ok=True)
        else:
            ctl.save(path, b"{" if loss == "cut" else b"null")
    for name in ("ready.json", "handoff.json"):
        ctl.save(p.root / name, b"prior")
    monkeypatch.setattr(timer, "_lease", pytest.fail)
    monkeypatch.setattr(svc, "_review", pytest.fail)
    assert restart(p) == "MANUAL_REVIEW"
    finished(p)
    assert len(p.launch.actions) == 12
    assert svc.study.read_v1(p.root / "recovery-blocked.json") == dict(
        svc._claim(p.schedule, p.gen), status="MANUAL_REVIEW"
    )
    assert not (p.root / "service-result.json").exists()
    assert not (p.folder / "review-started").exists()
    assert restart(p) == "MANUAL_REVIEW"
    assert len(p.launch.actions) == 12


@pytest.mark.parametrize("cut", [1, 2])
def test_interrupted_quarantine_resumes_archive_only(job, monkeypatch, cut):
    p = job
    activate_double(p)
    login(p)
    sync = h.ins._sync
    seen = []

    def interrupt(folder):
        sync(folder)
        if folder == ctl.directory:
            seen.append(folder)
            if len(seen) == cut:
                raise OSError("INTERRUPTED")

    monkeypatch.setattr(svc, "_review", pytest.fail)
    monkeypatch.setattr(h.ins, "_sync", interrupt)
    with pytest.raises(OSError, match="INTERRUPTED"):
        resume(p)
    svc.m.quiescent()
    assert not (p.folder / "shutdown.json").exists()
    assert resume(p) == "MANUAL_REVIEW"
    finished(p)


@pytest.mark.parametrize("interrupted", [False, True])
def test_review_intent_survives_loss_of_result_and_directory(job, monkeypatch, interrupted):
    p = job
    claim(p)
    calls = []

    def review(record):
        state = svc.study.read_v1(p.root / "review-intent.json")
        assert state == dict(generation=p.gen, authority="NONE")
        calls.append(record)
        if interrupted:
            raise RuntimeError("INTERRUPTED")

    monkeypatch.setattr(svc, "_review", review)
    if interrupted:
        with pytest.raises(RuntimeError, match="INTERRUPTED"):
            recover(p)
    else:
        assert recover(p) == "REVIEW_CALLED"
        (p.root / "service-result.json").unlink()
    (p.folder / "review-started").rmdir()
    login(p)
    count = len(p.launch.actions)
    assert resume(p) == resume(p) == "MANUAL_REVIEW"
    assert len(calls) == 1 and len(p.launch.actions) == count
    finished(p)


def test_sync_failure_prevents_review(job, monkeypatch):
    p = job
    claim(p)
    sync = h.ins._sync

    def fail(folder):
        if folder == p.folder and (folder / "review-started").is_dir():
            raise OSError("SYNC")
        sync(folder)

    monkeypatch.setattr(h.ins, "_sync", fail)
    monkeypatch.setattr(svc, "_review", pytest.fail)
    with pytest.raises(OSError, match="SYNC"):
        recover(p)
    assert recover(p) == "MANUAL_REVIEW"
    finished(p)


@pytest.mark.parametrize("stage", ["unused", "current", "partial", "pending", "terminal"])
def test_login_is_stop_only(job, monkeypatch, stage):
    p = job
    calls = []
    monkeypatch.setattr(timer, "_lease", pytest.fail)
    monkeypatch.setattr(svc, "_review", lambda record: calls.append(record))
    if stage != "unused":
        claim(p)
    if stage == "partial":
        (ctl.directory / "paper-evidence.json").unlink()
    if stage == "terminal":
        assert recover(p) == "REVIEW_CALLED"
    if stage == "pending":
        svc._pause()
        svc._halt()
        h.archive(p.trust, confirmation=p.gen)
    login(p)
    count = len(p.launch.actions)
    if stage == "unused":
        assert resume(p) == "MANUAL_REVIEW"
        assert not (p.root / "service-claim.json").exists()
        assert not calls
    else:
        assert resume(p) == resume(p) == "REVIEW_CALLED"
        assert len(calls) == 1
    assert len(p.launch.actions) == count + (12 if stage in ("current", "partial") else 0)
    assert not (p.root / "owner.json").exists()
    svc.m.stopped()


@pytest.mark.parametrize("fault", ["source", "pid", "bytes", "foreign", "other", "mode", "args"])
def test_login_rejects_wrong_binding_before_stop(job, fault):
    p = job
    claim(p)
    path = login(p)
    if fault == "source":
        p.launch.login = False
    if fault == "pid":
        p.launch.pid += 1
    if fault == "bytes":
        ctl.save(path, (p.root / "service.plist").read_bytes())
    if fault == "foreign":
        other = dict(p.trust, revision="e" * 40)
        assert h.digest(other) != p.gen
        ctl.dump(ctl.directory / "paper-evidence.json", other)
    if fault == "other":
        ctl.save(ctl.directory / "enabled.json", b"other")
    if fault == "mode":
        path.chmod(0o644)
    with pytest.raises(ValueError):
        (recover if fault == "args" else resume)(p)
    assert not p.launch.actions and not (ctl.receiver / "PAUSE").exists()


def finished(p):
    svc.m.stopped()
    for name, value in h.markers(p.trust).items():
        assert (p.folder / "shutdown" / name).read_bytes() == value
    assert (p.folder / "shutdown.json").is_file()
    assert not (p.folder / "paper-guard.json").exists()


def test_inert_template_and_owner(job):
    p = job
    assert p.spec["KeepAlive"] == dict(SuccessfulExit=False)
    assert p.spec["RunAtLoad"] and p.spec["Umask"] == 63
    assert p.spec["ProgramArguments"] == [
        str(Path.cwd() / "scripts/pt"),
        "-B",
        "-m",
        "scripts.ops.paper_evidence_v1.service",
        str(p.root),
        p.schedule,
        p.gen,
    ]
    assert p.spec["Label"] not in LABELS and len(set(LABELS)) == 6
    p.launch.pid += 1
    with pytest.raises(ValueError, match="SERVICE_OWNER"):
        recover(p)
    p.launch.pid -= 1
    with pytest.raises(ValueError, match="SERVICE_IDENTITY"):
        svc.run(p.root, p.schedule, "0" * 64, Event())
    assert not p.launch.actions and not (p.root / "service-claim.json").exists()


def test_bound_handoff(job, monkeypatch):
    p = job
    from scripts.ops import offline_paper_study_v1 as study

    monkeypatch.setattr(study, "check_installation", lambda *a: None)
    monkeypatch.setattr(ctl, "head", lambda: p.trust["revision"])
    monkeypatch.setattr(
        ctl, "host_plan", lambda rev: json.loads(h.markers(p.trust)["enabled.json"])
    )
    now = [3]
    for mod in (timer, time, scope, h):
        monkeypatch.setattr(mod, "time", lambda: now[0])
    record = timer._schedule(p.root, p.schedule)
    with timer._lease(p.root, p.schedule) as (owner, key):
        timer._publish(record, owner, key, 3)
        with pytest.raises(FileNotFoundError):
            timer.ready(p.trust, **p.options)
        svc.retain(p.root / "service-claim.json", svc._claim(p.schedule, p.gen))
        target = ctl.domain + "/" + svc.LABEL
        loaded = p.launch("launchctl", "print", target)
        p.launch.change[svc.LABEL] = loaded.replace("service.plist", "other.plist")
        with pytest.raises(ValueError, match="SERVICE_IDENTITY"):
            timer.ready(p.trust, **p.options)
        p.launch.change.clear()
        timer.ready(p.trust, **p.options)
        activate_double(p)
        now[0] = 6
        status = dict(
            state="POLL_OK",
            revision=p.trust["revision"],
            runs={},
            utc=datetime.fromtimestamp(5, timezone.utc).isoformat(),
        )
        for pid in (None, 28, True):
            ctl.dump(ctl.receiver / "status.json", dict(status, pid=pid))
            with pytest.raises(ValueError, match="POLL"):
                timer.handoff(p.trust, **p.options)
        ctl.dump(ctl.receiver / "status.json", dict(status, pid=27))
        for label in (svc.LABEL, *LABELS):
            p.launch.change[label] = "stale"
            with pytest.raises(ValueError, match="SERVICE_IDENTITY"):
                timer.handoff(p.trust, **p.options)
            p.launch.change.clear()
        assert not (p.root / "handoff.json").exists()
        assert timer.handoff(p.trust, **p.options)["authority"] == "NONE"
        ctl.idle()
        ctl.save(ctl.receiver / "receiver_host.py", b"changed")
        with pytest.raises(ValueError, match="INSTALLATION"):
            svc.confirm(p.trust, timer.read_heartbeat(p.trust), active=True)


@pytest.mark.parametrize(
    "failure", ["schedule", "archive", "journal", "pause", "partial", "foreign", "before_lease"]
)
def test_stop_first(job, monkeypatch, failure):
    p = job
    claim(p)
    if failure == "schedule":
        (p.root / "schedule.json").unlink()
    if failure == "archive":
        p.folder.rmdir()
    if failure == "journal":
        (ctl.receiver / "receiver/jobs.sqlite").unlink()
    if failure == "pause":
        (ctl.receiver / "PAUSE").mkdir()
    if failure == "partial":
        (p.base / LABELS[1]).unlink()
    if failure == "foreign":
        ctl.save(ctl.directory / "enabled.json", b"other")
    monkeypatch.setattr(timer, "_watch", lambda *a: pytest.fail("rearmed"))
    monkeypatch.setattr(svc, "_review", lambda rec: None)
    if failure in ("partial", "before_lease"):
        assert recover(p) == "REVIEW_CALLED"
        finished(p)
    else:
        with pytest.raises((ValueError, OSError)):
            recover(p)
        assert not (p.root / "service-result.json").exists()
        assert not (p.folder / "review-started").exists()
    assert p.launch.actions == [
        (action, name) for action in ("disable", "bootout") for name in LABELS
    ]
    assert (ctl.learning / "PAUSE").is_file()
    if failure == "foreign":
        assert (ctl.directory / "enabled.json").read_bytes() == b"other"


@pytest.mark.parametrize("action", ["disable", "bootout"])
@pytest.mark.parametrize("label", LABELS)
def test_retry_partial_shutdown(job, monkeypatch, action, label):
    p = job
    claim(p)
    p.launch.fail.add((action, label))
    with pytest.raises(ValueError, match="SERVICE"):
        recover(p)
    assert len(p.launch.actions) == 12 and not (p.folder / "shutdown.json").exists()
    p.launch.fail.clear()
    monkeypatch.setattr(svc, "_review", lambda rec: None)
    assert recover(p) == "REVIEW_CALLED"
    finished(p)
    count = len(p.launch.actions)
    assert recover(p) == "REVIEW_CALLED" and len(p.launch.actions) == count + 12


@pytest.mark.parametrize("lock", ["host-budget.lock", "controller.lock", "slot-2.lock"])
def test_busy_lock(job, lock):
    p = job
    claim(p)
    path = ctl.receiver / "receiver" / lock if lock.startswith("slot") else ctl.directory / lock
    with path.open("ab") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            recover(p)
        svc.m.quiescent()
        assert not (p.folder / "shutdown.json").exists()
    with pytest.raises(FileNotFoundError):
        recover(p)  # A missing certificate cannot pass review.
    assert recover(p) == "MANUAL_REVIEW"
    finished(p)


def isolated():
    """Run the actual entry point against a private GUI-domain double only."""
    base = Path(sys.argv[1]).parent
    with pytest.MonkeyPatch.context() as mp:
        wire(mp, base)
        spec = plistlib.loads((base / "supervisor/service.plist").read_bytes())
        assert spec["ProgramArguments"][4:] == sys.argv[1:]
        record = timer._schedule(base / "supervisor", sys.argv[2])
        mp.setattr(h, "preflight", lambda *a, **kw: record["preflight"])
        if not (base / "supervisor/service-claim.json").exists():
            mp.setattr(timer, "time", lambda: 3)
        else:
            mp.setattr(timer, "_watch", lambda *a: sys.exit(90))

            if (base / "interrupt-halt").exists():
                real = ctl.command

                def interrupt(*args, **kw):
                    result = real(*args, **kw)
                    if args[1] == "bootout":
                        (base / "interrupt-halt").unlink()
                        os.kill(os.getpid(), signal.SIGKILL)
                    return result

                mp.setattr(ctl, "command", interrupt)

            def review(rec):
                if (base / "interrupt-review").exists():
                    (base / "interrupt-review").unlink()
                    os.kill(os.getpid(), signal.SIGKILL)
                with (base / "review").open("xb") as f:
                    f.write(b"once")

            mp.setattr(svc, "_review", review)
        svc.main()


@pytest.mark.parametrize("extra", [None, "halt", "review"])
def test_sigkill_restart(job, extra):
    p = job
    argv = p.spec["ProgramArguments"]
    args = (
        argv[:2]
        + ["-c", "from tests.ops.test_paper_service_v1 import isolated; isolated()"]
        + argv[4:]
    )
    with subprocess.Popen(args) as child:
        try:
            limit = time.monotonic() + 45
            while not (p.folder / "paper-guard.json").exists():
                assert child.poll() is None and time.monotonic() < limit
                time.sleep(0.025)
            beat = timer.read_heartbeat(p.trust)
            h.guard(p.trust, beat, 4)
            assert (p.root / "service-claim.json").is_file()
            activate_double(p)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
        assert child.returncode == -signal.SIGKILL
    with pytest.raises((ProcessLookupError, ValueError)):
        h.guard(p.trust, beat, 4)
    if p.spec["KeepAlive"]["SuccessfulExit"] is False and child.returncode != 0:
        if extra:
            (p.base / ("interrupt-" + extra)).touch()
            assert subprocess.run(args, timeout=45).returncode == -signal.SIGKILL
            assert not (p.root / "service-result.json").exists()
            if extra == "halt":
                assert not (p.base / LABELS[0]).exists() and (p.base / LABELS[-1]).exists()
                assert not (p.folder / "shutdown.json").exists()
        subprocess.run(args, check=True, timeout=45)
    svc.m.stopped()
    assert timer.read_heartbeat(p.trust) == beat
    status = svc.study.read_v1(p.root / "service-result.json")["status"]
    if extra == "review":
        assert status == "MANUAL_REVIEW" and not (p.base / "review").exists()
    else:
        assert status == "REVIEW_CALLED" and (p.base / "review").read_bytes() == b"once"
    for name, value in h.markers(p.trust).items():
        assert (p.folder / "shutdown" / name).read_bytes() == value


@pytest.mark.parametrize("target", ["service-result.json", "service-claim.json"])
def test_broken_receipt_cannot_replace_stop(job, target):
    p = job
    claim(p)
    ctl.dump(p.root / "owner.json", dict(schedule=p.schedule))
    ctl.save(p.root / target, b"")
    with pytest.raises(ValueError):
        recover(p)
    svc.m.quiescent()
    assert len(p.launch.actions) == 12 and not (p.folder / "review-started").exists()


def test_review_connects_both_host_certificates(job, monkeypatch):
    p = job
    orders = {}
    expected = {}
    for slot in (2, 5):
        d = p.folder / f"slot-{slot}"
        d.mkdir(mode=0o700)
        svc.retain(d / "source.json", dict(slot=slot, run=p.trust["batch"]["run"]))
        order = dict(slot=slot)
        orders[slot] = (d, NS(order=order))
        folder = d / "capture" / h.digest(order)
        folder.mkdir(mode=0o700, parents=True)
        expected[str(slot)] = svc.retain(folder / "host.json", dict(slot=slot))

    def read(trust, facts, *, cold):
        assert cold and trust == p.trust
        return orders[facts["slot"]]

    monkeypatch.setattr(scope, "read_order", read)

    def review(trust, certificates, *, anchors, preview_pin):
        assert trust == p.trust and certificates == expected
        assert anchors == trust["keys"] and preview_pin == p.pin
        return "checked"

    monkeypatch.setattr(calendar, "review", review)
    assert svc._review(timer._schedule(p.root, p.schedule)) == "checked"


def test_non_solo_report_keeps_one_shot_review_guard(job, monkeypatch):
    """The same CLI must never acknowledge a report from another receiver type."""
    import runpy

    p = job
    claim(p)
    (p.folder / "review-started").mkdir(mode=0o700)
    svc.retain(p.root / "review-intent.json", dict(generation=p.gen, authority="NONE"))
    report = p.folder / "review.json"
    pin = svc.retain(report, dict(authority="NONE"))
    monkeypatch.setattr(timer, "_lease", pytest.fail)
    monkeypatch.setattr(timer, "_watch", pytest.fail)
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    monkeypatch.setattr(sys, "argv", p.spec["ProgramArguments"][3:])
    # Load a fresh entry point with the already isolated control module.
    monkeypatch.delitem(sys.modules, svc.__name__)
    runpy.run_module(svc.__name__, run_name="__main__")
    finished(p)
    assert svc.study.read_v1(p.root / "service-result.json") == dict(
        svc._claim(p.schedule, p.gen), status="MANUAL_REVIEW"
    )
    svc.checked(report, pin)
