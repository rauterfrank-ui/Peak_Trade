"""A freshly published isolated N5 pair, a real four-slot review and a paused successor."""

from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS

import pytest

from scripts.ops.paper_evidence_v1 import continuation, service, supervisor
from scripts.ops.solo_paper_v1 import followup as f
from tests.ops import test_solo_rehearsal_v1 as r
from tests.ops.test_solo_rehearsal_v1 import rehearsal as rehearsal

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def pair(rehearsal, monkeypatch):
    x = rehearsal
    start = x.start + 12000
    key = x.trust["calendar"]["development"][1]
    batch = dict(
        x.batch,
        key=key,
        run=r.calendar.reserved(key, x.trust["revision"]),
        opens=start,
        expires=start + 11000,
    )
    body = dict(x.trust, batch=batch, review_at=start + 11061, shutdown=start + 11060)
    body.pop("signatures")
    for field in ("preview", "series", "supervisor"):
        folder = x.root / ("next-" + field)
        folder.mkdir(mode=0o700)
        body[field] = str(folder)
    target = dict(body, signatures=r.archive.sign(x.keys, body))
    preview = Path(target["preview"])
    pin = r.calendar.stage(preview, target, target["package"], anchors=target["keys"])
    ranked = r.inputs.ranked
    with monkeypatch.context() as mp:
        mp.setattr(ranked, "clock", x.trust["review_at"])
        sources = ranked.publish(x.root / "next-sources", mp)
    profile = dict(
        x.roster, plan=f.plan(x.p.schedule, pin, sources), expires=target["review_at"] + 60
    )
    x.state_next = replace(x.state, plan=profile["plan"], active_pin=r.roles.fingerprint(profile))
    x.calls = []

    def signer(role):
        def sign(subject):
            assert subject["role"] == role and subject["authority"] == "NONE"
            assert subject["arm"] == "wait" and subject["action"] == "OBSERVE"
            assert subject["automatic_followup"] is False
            x.calls.append((subject["schema"], role))
            return r._signed(subject, x.keys[role])

        return sign

    x.next = f.Followup(
        profile,
        preview,
        pin,
        sources,
        lambda: replace(x.state_next, now=x.clock.wall),
        signer("mandate"),
        signer("reviewer"),
    )
    x.schedule = Path(target["supervisor"]) / "schedule.json"
    x.done = x.p.root / "next-result.json"
    x.target = target
    # Only the historical incident and the installation are stand-ins.
    # Keep the actual journal, timer locks, signature checks and N5 readers.
    monkeypatch.setattr(service.m.incident, "read_terminal", lambda *a: None)

    def acceptance(directory, confirmation, controller, journal_pin):
        assert directory == controller == x.root
        assert confirmation == "b" * 64 and journal_pin == r.handover.journal()
        return dict(
            revision=x.trust["revision"],
            receiver_sha256=x.trust["receiver_sha256"],
            installed=r.ctl.fingerprint(r.ctl.deployed()),
            transaction=confirmation,
            journal=journal_pin,
            authority="NONE",
        )

    def installed(trust, release, directory, confirmation, controller, journal_pin):
        assert trust == target and release == r.calendar.item(
            target, r.handover.markers(target)["paper-evidence.json"]
        )
        return acceptance(directory, confirmation, controller, journal_pin)

    monkeypatch.setattr(r.handover, "_installed", installed)
    original = r.handover.acceptance
    monkeypatch.setattr(
        r.handover, "acceptance", lambda *a: original(*a) if a[-1] == "c" * 64 else acceptance(*a)
    )
    return x


def complete(x, *, automatic=True, missing=False):
    p = x.p
    with r.ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(
            service.run, p.root, p.schedule, p.gen, x.clock, followup=x.next if automatic else None
        )
        try:
            r.handoff(x, task)
            r.slots.shadow(x, 1)
            left = r.slots.freeze(x, 2)
            r.slots.shadow(x, 4)
            right = r.slots.freeze(x, 5)
            r.run_until(x, task, x.start + 130, every_pulse=False)
            r.certify(x, left)
            if not missing:
                r.certify(x, right)
            x.clock.send(x.trust["shutdown"])
            x.clock.expect("stopped", task)
            r.assert_stopped(x)
            x.clock.send(x.trust["review_at"])
            return task.result(timeout=90)
        finally:
            x.clock.cancel.set()
            x.clock.send(x.trust["review_at"])


def retry(x):
    return f.advance(x.p.root, x.p.schedule, x.p.gen, x.next)


def test_automatic_successor(pair):
    x = pair
    assert complete(x) == "FOLLOWUP_REGISTERED"
    done = r.study.read_v1(x.done)
    schedule = supervisor._schedule(x.schedule.parent, done["schedule"])
    assert schedule["trust"] == x.target and schedule["authority"] == "NONE"
    assert x.calls == [
        (kind, role)
        for kind in (
            "paper.next_development_review.v1",
            "paper.paused_followup_handover.v1",
            "paper.followup_registration.v1",
        )
        for role in f.PAIR
    ]
    assert set(schedule["continuation"]["slots"]) == {"2", "5"}
    assert sorted(x.schedule.parent.iterdir()) == [x.schedule]
    assert not list(Path(x.target["series"]).iterdir())
    continuation.current(schedule)
    before = r.inputs.snapshot_files(x.root)
    x.clock.wall += 1
    assert retry(x) == "FOLLOWUP_REGISTERED"
    assert before == r.inputs.snapshot_files(x.root) and len(x.calls) == 6
    service.m.stopped()


def coordinate(x, abort):
    return f.coordinate(x.p.root, x.p.schedule, x.p.gen, x.next, abort)


def test_separate_coordinator_waits_for_unload(pair, monkeypatch):
    x = pair
    command = r.ctl.command
    loaded = True

    def listed(program, action, *args, **kw):
        output = command(program, action, *args, **kw)
        if loaded and action == "list":
            return output + "\n99 0 " + service.LABEL
        return output

    monkeypatch.setattr(r.ctl, "command", listed)
    assert complete(x) == "FOLLOWUP_PENDING"
    assert not x.schedule.exists() and len(x.calls) == 2
    event = Event()

    def wait(seconds):
        nonlocal loaded
        assert loaded and seconds == 30
        loaded = False
        x.clock.wall += 30

    monkeypatch.setattr(event, "wait", wait)
    assert coordinate(x, event) == "FOLLOWUP_REGISTERED"
    assert len(x.calls) == 6 and x.done.exists()
    assert x.clock.wall == x.trust["review_at"] + 30
    service.m.stopped()


def test_exclusion_and_cancel_never_sign(pair):
    x = pair
    event = Event()
    event.set()
    assert coordinate(x, event) == "FOLLOWUP_CANCELLED"
    assert complete(x, missing=True) == "EXCLUDED_INCOMPLETE"
    assert coordinate(x, Event()) == "FOLLOWUP_BLOCKED"
    x.clock.wall = x.target["batch"]["opens"]
    assert coordinate(x, Event()) == "FOLLOWUP_EXPIRED"
    assert not x.calls and not x.schedule.exists() and not x.done.exists()


def test_multiple_interruptions_and_readback(pair, monkeypatch):
    x = pair
    assert complete(x, automatic=False) == "REVIEW_CALLED"
    for module, step, expected in (
        (f, "next-review.json", 2),
        (f, "next-handover.json", 4),
        (f, "next-registration.json", 6),
        (continuation, "schedule.json", 6),
    ):
        save = module.retain

        def cut(path, value):
            pin = save(path, value)
            if path.name == step:
                raise InterruptedError(step)
            return pin

        with monkeypatch.context() as mp:
            mp.setattr(module, "retain", cut)
            with pytest.raises(InterruptedError, match=step):
                retry(x)
        assert not x.done.exists() and len(x.calls) == expected
        x.clock.wall += 1
    before = r.inputs.snapshot_files(x.root)
    assert (
        service.run(x.p.root, x.p.schedule, x.p.gen, Event(), followup=x.next)
        == "FOLLOWUP_REGISTERED"
    )
    after = r.inputs.snapshot_files(x.root)
    after.pop(x.done.relative_to(x.root))
    assert before == after and len(x.calls) == 6
    x.schedule.unlink()
    with pytest.raises(ValueError, match="LOST_SUCCESSOR"):
        retry(x)
    assert not x.schedule.exists() and len(x.calls) == 6


def test_foreign_mandate_and_conflicting_timer(pair):
    import fcntl

    x = pair
    assert complete(x, automatic=False) == "REVIEW_CALLED"
    before = r.inputs.snapshot_files(x.root)
    good = x.next
    x.next = replace(good, roster=x.roster)
    with pytest.raises(ValueError, match="FOLLOWUP_PROFILE"):
        retry(x)
    x.next = replace(good, snapshot=lambda: replace(x.state_next, active_pin=None))
    with pytest.raises(ValueError, match="WITHDRAWN"):
        retry(x)
    x.next = good
    with (x.p.root / "service-result.json").open("rb") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            retry(x)
    with pytest.raises(ValueError, match="PREDECESSOR"):
        f.advance(x.p.root, x.p.schedule, "a" * 64, good)
    assert not x.calls and before == r.inputs.snapshot_files(x.root)
    (x.p.root / "next-review.json").touch()
    with pytest.raises(ValueError, match="FOLLOWUP_GAP"):
        retry(x)
    assert not x.calls and not x.schedule.exists()


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("wrong_signer", "SIGNATURE"),
        ("withdraw", "WITHDRAWN"),
        ("loss", "export.json"),
        ("expires", "FOLLOWUP_CLOCK"),
        ("changed", "FOLLOWUP_CHANGED"),
        ("missing_selection", "SELECTION|RANK|TOPOLOGY|SOURCE|DIRECTORY"),
        ("revoked", "REVOKED|ORDER"),
        ("before_publish", "WITHDRAWN"),
    ],
)
def test_interrupt_before_registration(pair, monkeypatch, fault, reason):
    x = pair
    assert complete(x, automatic=False) == "REVIEW_CALLED"
    original = x.next
    if fault == "loss":
        next((x.root / "archive-5" / "capture").glob("*/export.json")).unlink()
    if fault == "missing_selection":
        path = original.sources["topology_root"]
        path.rename(path.with_name("lost-topology"))
    if fault == "before_publish":
        register = continuation.register

        def withdraw(*a, **kw):
            x.state_next = replace(x.state_next, active_pin=None)
            return register(*a, **kw)

        monkeypatch.setattr(continuation, "register", withdraw)

    def sign(body):
        if fault == "wrong_signer":
            return r._signed(body, x.keys["producer"])
        if fault == "withdraw":
            x.state_next = replace(x.state_next, active_pin=None)
        if fault == "expires":
            x.clock.wall = x.target["batch"]["opens"]
        if fault == "changed":
            (x.p.root / "recovery-blocked.json").touch()
        if fault == "revoked":
            order = r.study.read_v1(x.p.folder / "paper-order-2.json")["order"]
            (x.p.folder / (order + ".revoked")).touch()
        return original.reviewer_sign(body)

    x.next = replace(original, reviewer_sign=sign)
    with pytest.raises((ValueError, FileNotFoundError), match=reason):
        retry(x)
    assert not x.schedule.exists() and not x.done.exists()
    assert not list(Path(x.target["series"]).iterdir())
    service.m.stopped()
