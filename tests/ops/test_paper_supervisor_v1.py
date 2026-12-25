"""Private temporary journals, clocks and shutdown callbacks. No launchd or dispatch."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace as NS

import pytest

from scripts.ops.paper_evidence_v1 import supervisor as timer, calendar, handover as h
from scripts.ops.scheduled_test_slots_v1 import manual
from tests.ops.test_paper_delivery_v1 import generation


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    def edit(trust):
        trust["checkout"] = str(Path.cwd())

    trust = generation(tmp_path, edit, short=False)
    preview, folder, root = (tmp_path / k for k in ("preview", "series", "supervisor"))
    pin = calendar.stage(preview, trust, trust["package"], anchors=trust["keys"])
    ctl = h.ctl
    monkeypatch.setattr(ctl, "directory", tmp_path)
    monkeypatch.setattr(ctl, "receiver", tmp_path / "local")
    monkeypatch.setattr(manual, "BASE", ctl.receiver)
    monkeypatch.setattr(h.m, "quiescent", lambda: None)
    monkeypatch.setattr(h, "time", lambda: 2)
    monkeypatch.setattr(manual.time, "time", lambda: 2)
    ctl.receiver.mkdir(mode=0o700)
    j = manual.Journal(ctl.receiver / "receiver")
    j.initialize(3600)
    with j.transaction() as db:
        db.execute(manual.SCHEMA)
    accepted = dict(
        receiver_sha256=trust["receiver_sha256"],
        revision=trust["revision"],
        transaction="b" * 64,
        journal="c" * 64,
        predecessor=trust["package"]["from"],
        package=trust["package"]["digest"],
        authority="NONE",
    )
    monkeypatch.setattr(h, "acceptance", lambda *a: accepted)
    monkeypatch.setattr(ctl, "head", lambda: trust["revision"])
    monkeypatch.setattr(ctl, "validate", lambda *a: {})
    monkeypatch.setattr(ctl, "deployed", lambda: {})
    monkeypatch.setattr(ctl, "files", lambda: {})
    monkeypatch.setattr(ctl, "Launch", lambda: NS(active=[], configure=lambda *a: None))
    options = dict(
        directory=tmp_path,
        confirmation=accepted["transaction"],
        controller=tmp_path,
        journal_pin=accepted["journal"],
    )
    schedule = timer.register(preview, pin, trust["keys"], **options)
    calls = []

    def action(name):
        def step(key):
            assert key == h.digest(trust)
            calls.append(name)
            return True

        return step

    stop = h.GenerationStop(
        h.digest(trust), block_starts=action("pause"), halt=action("halt"), verify=action("verify")
    )

    def review():
        assert timer.time() >= trust["review_at"]
        calls.append("review")

    return NS(
        root=root,
        trust=trust,
        folder=folder,
        preview=preview,
        pin=pin,
        schedule=schedule,
        calls=calls,
        stop=stop,
        review=review,
        options=options,
        accepted=accepted,
    )


def run(p, abort):
    return timer.serve(p.root, p.schedule, stop=p.stop, review=p.review, abort=abort)


def test_clock_and_single_review(prepared, monkeypatch):
    p = prepared
    assert not list(p.folder.iterdir())
    wall = [3]
    tick = [101]
    monkeypatch.setattr(timer, "time", lambda: wall[0])
    monkeypatch.setattr(timer, "monotonic", lambda: tick[0])

    def advance(timeout):
        assert 0 < timeout <= 1
        limit = monotonic() + 5
        while not (p.folder / "paper-guard.json").exists():
            assert monotonic() < limit
            sleep(0.01)
        beat = timer.read_heartbeat(p.trust)
        h.guard(p.trust, beat, 4)
        assert not p.stop.requested
        wall[0] = p.trust["shutdown"]
        tick[0] += 1

    def after(timeout):
        assert timeout == 1 and p.stop.confirmed
        assert (p.folder / "shutdown.json").exists()
        wall[0] += timeout

    monkeypatch.setattr(timer, "sleep", after)
    assert run(p, NS(is_set=lambda: False, wait=advance)) == "REVIEW_CALLED"
    assert p.calls.index("pause") < p.calls.index("halt") < p.calls.index("review")
    assert run(p, Event()) == "MANUAL_REVIEW"
    assert p.calls.count("review") == 1
    with pytest.raises(ValueError, match="PHASE_OWNER_GONE"):
        h.guard(p.trust, timer.read_heartbeat(p.trust), 4)


@pytest.mark.parametrize(
    "reason", ["abort", "late", "backwards", "invalid", "mono", "missing", "invalid_receipt"]
)
def test_stop_first(prepared, monkeypatch, reason):
    p = prepared
    wall = [3]
    tick = [100]
    abort = Event()
    monkeypatch.setattr(timer, "time", lambda: wall[0])
    monkeypatch.setattr(timer, "monotonic", lambda: tick[0])

    def advance(timeout):
        limit = monotonic() + 5
        while not (p.folder / "paper-guard.json").exists():
            assert monotonic() < limit
            sleep(0.01)
        if reason == "missing":
            (p.folder / "paper-guard.json").unlink()
            p.folder.rmdir()
        if reason == "invalid_receipt":
            (p.folder / "shutdown.json").write_bytes(b"")
        if reason == "abort":
            abort.set()
        elif reason == "mono":
            tick[0] += p.trust["shutdown"]
        elif reason == "backwards":
            wall[0] = 2
        elif reason == "invalid":
            wall[0] = float("nan")
        else:
            wall[0] = p.trust["review_at"] + 50

    def after(timeout):
        assert p.stop.confirmed
        wall[0] = p.trust["review_at"]

    monkeypatch.setattr(timer, "sleep", after)
    signal = NS(is_set=abort.is_set, wait=advance)
    if reason in ("backwards", "invalid", "missing", "invalid_receipt"):
        with pytest.raises((ValueError, FileNotFoundError)):
            run(p, signal)
        assert "review" not in p.calls
    else:
        assert run(p, signal) == "REVIEW_CALLED"
    assert p.stop.confirmed and p.calls.index("pause") < p.calls.index("halt")


@pytest.mark.parametrize("mode", ["write", "blocked", "readback"])
def test_independent_of_writer(prepared, monkeypatch, mode):
    p = prepared
    started, release = Event(), Event()
    tick = [100]
    monkeypatch.setattr(timer, "time", lambda: 3)
    monkeypatch.setattr(timer, "monotonic", lambda: tick[0])

    def failure(*args):
        started.set()
        if mode == "write":
            raise OSError("disk")
        if mode == "blocked":
            release.wait(5)

    monkeypatch.setattr(h.ctl, "dump", failure)

    def advance(timeout):
        assert started.wait(5)
        if mode == "blocked":
            tick[0] += 90
        else:
            sleep(0.01)

    try:
        with pytest.raises((ValueError, RuntimeError), match="HEARTBEAT"):
            run(p, NS(wait=advance, is_set=lambda: False))
        assert p.stop.confirmed and "review" not in p.calls
    finally:
        release.set()


@pytest.mark.parametrize(
    "fault", ["changed", "dirty", "unconfirmed", "wrong_stop", "wrong_pin", "busy"]
)
def test_no_arm_on_drift(prepared, monkeypatch, fault):
    p = prepared
    if fault == "changed":
        p.accepted["journal"] = "0" * 64
    elif fault == "dirty":
        (p.folder / "unexpected").touch()
    elif fault == "unconfirmed":
        p.stop.verify = lambda k: False
    elif fault == "wrong_stop":
        p.stop.confirmation = "0" * 64
    elif fault == "wrong_pin":
        p.schedule = "e" * 64
    with (p.root / "schedule.json").open("rb") as file:
        if fault == "busy":
            timer.fcntl.flock(file, timer.fcntl.LOCK_EX | timer.fcntl.LOCK_NB)
        with pytest.raises((ValueError, BlockingIOError)):
            run(p, Event())
    assert not (p.folder / "paper-guard.json").exists()
    assert not (p.root / "owner.json").exists()
    assert not p.stop.requested


def test_pulse_integrity(prepared, monkeypatch):
    p = prepared
    bare = dict(
        at=5, state="ARMED", timers=h.timers(p.trust), preview=p.pin, anchors=p.trust["keys"]
    )
    with pytest.raises(ValueError, match="TIMER_PROOF"):
        h.guard(p.trust, bare, 6)
    with timer._lease(p.root, p.schedule) as (owner, key):
        record = timer._schedule(p.root, p.schedule)
        for t in (5, 20, 35):
            beat = timer._publish(record, owner, key, t)
            h.guard(p.trust, beat, t + 1)
            assert timer.read_heartbeat(p.trust) == beat
        assert set(p.folder.iterdir()) == {p.folder / "paper-guard.json"}
        for change in (
            dict(at=36),
            dict(signature="0" * 128),
            dict(owner="0" * 64),
            dict(anchors={}),
            dict(timers=dict(beat["timers"], review=55)),
            dict(schedule="a" * 64),
        ):
            with pytest.raises(ValueError):
                h.guard(p.trust, dict(beat, **change), 37)
        monkeypatch.setattr(h.ctl, "boot_session", lambda: "different")
        with pytest.raises(ValueError, match="OWNER"):
            h.guard(p.trust, beat, 37)
    assert not (p.root / "handoff.json").exists()


@pytest.mark.parametrize("target", ["preview", "series", "2", "5"])
def test_separate_protected_directory(tmp_path, target):
    trust = generation(
        tmp_path, lambda obj: obj.update(supervisor=str(tmp_path / target)), short=False
    )
    with pytest.raises(ValueError, match="OVERLAP"):
        calendar.verify(trust)


@pytest.mark.parametrize("age,valid", [(0, True), (180, True), (180.001, False), (-0.01, False)])
def test_poll_age(prepared, age, valid):
    rev = prepared.trust["revision"]
    path = h.ctl.receiver / "status.json"
    h.ctl.dump(
        path,
        dict(
            revision=rev,
            state="POLL_OK",
            runs={},
            utc=datetime.fromtimestamp(300 - age, timezone.utc).isoformat(),
        ),
    )
    if valid:
        assert h.poll_ready(rev, 300) == 300 - age
    else:
        with pytest.raises(ValueError, match="POLL"):
            h.poll_ready(rev, 300)


def isolated_process():
    """Only the disposable test owner exits. No real stop adapters are loaded."""
    root = Path(sys.argv[1])
    pin = sys.argv[2]
    record = timer._schedule(root, pin)
    h.preflight = lambda *args, **kw: record["preflight"]
    h.ctl.directory = root.parent
    h.m.quiescent = lambda: None
    timer.time = lambda: 3
    stop = h.GenerationStop(
        h.digest(record["trust"]),
        block_starts=lambda k: None,
        halt=lambda k: None,
        verify=lambda k: True,
    )

    def disconnect(timeout):
        if sys.stdin.readline() == "exit\n":
            os._exit(23)
        raise AssertionError

    timer.serve(
        root, pin, stop=stop, review=lambda: None, abort=NS(is_set=lambda: False, wait=disconnect)
    )


def test_dead_supervisor_never_rearms(prepared, monkeypatch):
    p = prepared
    args = [
        "./scripts/pt",
        "-B",
        "-c",
        "from tests.ops.test_paper_supervisor_v1 import isolated_process; isolated_process()",
        str(p.root),
        p.schedule,
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE, text=True) as child:
        try:
            limit = monotonic() + 45
            while not (p.folder / "paper-guard.json").exists():
                assert child.poll() is None and monotonic() < limit
                sleep(0.02)
            beat = timer.read_heartbeat(p.trust)
            h.guard(p.trust, beat, 4)
            with pytest.raises(BlockingIOError):
                run(p, Event())
            child.communicate("exit\n", timeout=10)
            assert child.returncode == 23
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    with pytest.raises((ProcessLookupError, ValueError)):
        h.guard(p.trust, beat, 4)
    monkeypatch.setattr(timer, "time", lambda: p.trust["review_at"])
    monkeypatch.setattr(timer, "_watch", lambda *args: pytest.fail("rearmed"))
    assert run(p, Event()) == "REVIEW_CALLED"
    assert p.stop.confirmed


def test_paused_readback(prepared, monkeypatch):
    from scripts.ops.paper_evidence_v1 import service

    monkeypatch.setattr(service, "confirm", lambda *a, **kw: None)
    p = prepared
    opts = dict(anchors=p.trust["keys"], preview_pin=p.pin, schedule_pin=p.schedule)
    monkeypatch.setattr(timer, "time", lambda: 3)
    with pytest.raises(FileNotFoundError):
        timer.ready(p.trust, **opts)
    with timer._lease(p.root, p.schedule) as (owner, key):
        record = timer._schedule(p.root, p.schedule)
        beat = timer._publish(record, owner, key, 3)
        with pytest.raises(FileNotFoundError):
            timer.require_ready(p.trust, beat)
        for change in (dict(anchors={}), dict(preview_pin="a" * 64), dict(schedule_pin="f" * 64)):
            with pytest.raises(ValueError):
                timer.ready(p.trust, **dict(opts, **change))
        assert not (p.root / "ready.json").exists()
        pin = timer.ready(p.trust, **opts)
        assert timer.ready(p.trust, **opts) == pin
        timer.require_ready(p.trust, beat)
        with pytest.raises(ValueError, match="GUARD"):
            h.guard(p.trust, beat, 3)
        monkeypatch.setattr(timer, "time", lambda: 4)
        with pytest.raises(ValueError, match="ARM_TIME"):
            timer.ready(p.trust, **opts)
        assert not (p.root / "handoff.json").exists()
        assert not any((h.ctl.directory / name).exists() for name in h.markers(p.trust))
