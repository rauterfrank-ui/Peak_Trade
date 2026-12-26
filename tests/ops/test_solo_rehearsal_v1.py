"""One private rehearsal with the original timer and a file-backed launchctl double."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Event
import time
from types import SimpleNamespace as NS

import pytest

from scripts.ops import offline_solo_roles_v1 as roles
from scripts.ops.offline_flat_originals_v1 import checked, digest, study
from scripts.ops.paper_evidence_v1 import calendar, handover, scope, service, supervisor
from scripts.ops.solo_paper_v1 import certification, common, issuance, settlement
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_paper_archive_v1 as archive
from tests.ops import test_paper_service_v1 as jobs
from tests.ops import test_solo_certification_v1 as slots
from tests.ops import test_solo_paper_services_v1 as inputs

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
ctl = service.ctl


class Clock:
    """Deliver virtual ticks to the real countdown, independent of the signer thread."""

    def __init__(self, wall):
        self.wall = wall
        self.tick = 100
        self.waits = Queue()
        self.ticks = Queue()
        self.cancel = Event()
        self.writer = Queue()
        self.pulses = 0

    def is_set(self):
        return self.cancel.is_set()

    def wait(self, timeout):
        assert 0 < timeout <= 1
        self.advance("watch")

    def sleep(self, timeout):
        assert 0 < timeout <= 30
        self.advance("stopped")

    def advance(self, phase):
        self.waits.put(phase)
        self.wall, self.tick = self.ticks.get(timeout=60)

    def send(self, wall, *, elapsed=None):
        self.ticks.put((wall, self.tick + (wall - self.wall if elapsed is None else elapsed)))

    def expect(self, phase, task):
        for _ in range(100):
            if task.done():
                pytest.fail(f"unexpected early exit: {task.result()}")
            try:
                assert self.waits.get(timeout=0.1) == phase
                return
            except Empty:
                pass
        pytest.fail(f"timer did not reach {phase}")

    def pulse(self, trust):
        self.next_wake.set()
        self.read_pulse(trust)

    def read_pulse(self, trust):
        self.next_wake = self.writer.get(timeout=10)
        assert supervisor.read_heartbeat(trust)["at"] == self.wall
        self.pulses += 1

    def event(self):
        return WriterEvent(self.writer)


class WriterEvent(Event):
    """Only substitute the 15-second sleep. The original writer signs and persists."""

    def __init__(self, writer):
        super().__init__()
        self.writer = writer
        self.wake = Event()

    def wait(self, timeout=None):
        assert timeout == 15
        self.writer.put(self.wake)
        assert self.wake.wait(timeout=60)
        self.wake.clear()
        return self.is_set()

    def set(self):
        super().set()
        self.wake.set()


@pytest.fixture
def rehearsal(tmp_path, monkeypatch):
    base = tmp_path / "rehearsal"
    base.mkdir(mode=0o700)
    inputs.block_network(monkeypatch)
    sources, start = inputs.publish_inputs(base, monkeypatch)
    # Reuse the prospectively registered plans only. Drop the archive fixture's
    # stand-ins for the stop, check_run and audit_handoff before testing the timer.
    with monkeypatch.context() as mp:
        _, keys, _ = archive.build(
            base, mp, completed=0, revision=inputs.ranked.revision, sources=sources
        )
    jobs.wire(monkeypatch, base)
    ctl.agents.mkdir(mode=0o700)
    for lock in ("controller.lock", "host-budget.lock"):
        ctl.save(ctl.directory / lock, b"")
    service._pause()
    receiver = ctl.receiver / "receiver"
    journal = archive.manual.Journal(receiver)
    with journal.transaction() as db:
        db.execute(archive.manual.SCHEMA)
    original = study.read_v1(base / "preview-0" / "preview.json")["trust"]
    body = dict(
        original,
        checkout=str(Path.cwd()),
        preview=str(base / "preview"),
        series=str(base / "series"),
        supervisor=str(base / "supervisor"),
        receiver_sha256=issuance.rehearsal_receiver(receiver),
    )
    body.pop("signatures")
    trust = dict(body, signatures=archive.sign(keys, body))
    stub = archive.manual.encode(
        dict(schema="solo.offline_receiver.v1", root=str(receiver), authority="NONE")
    ).encode()
    clock = Clock(start - 1)
    for module in (time, supervisor, scope, handover):
        monkeypatch.setattr(module, "time", lambda: clock.wall)
    monkeypatch.setattr(supervisor, "monotonic", lambda: clock.tick)
    monkeypatch.setattr(supervisor, "sleep", clock.sleep)
    monkeypatch.setattr(supervisor, "Event", clock.event)
    monkeypatch.setattr(ctl, "head", lambda: trust["revision"])
    monkeypatch.setattr(
        ctl, "host_plan", lambda rev: json.loads(handover.markers(trust)["enabled.json"])
    )

    def installation(path, checkout, revision, pin):
        assert path == ctl.receiver / "receiver_host.py" and path.read_bytes() == stub
        assert checkout == Path.cwd() and revision == trust["revision"] and pin == ctl.sha(stub)

    monkeypatch.setattr(archive.s, "check_installation", installation)
    monkeypatch.setattr(
        archive.manual.host,
        "read_completion",
        lambda lane, *args: slots.RETURN if lane in (2, 5) else "DONE",
    )
    monkeypatch.setattr(
        archive.shadow_evidence, "shadow_evidence", lambda path, slot: path / "shadow"
    )
    p = jobs.stage_job(base, monkeypatch, trust, stub)
    p.stops = []

    def launch(program, action, *args, **kw):
        if action in ("disable", "bootout"):
            assert all((d / "PAUSE").is_file() for d in (ctl.receiver, ctl.learning))
            p.stops.append((clock.wall, clock.tick))
        return p.launch(program, action, *args, **kw)

    monkeypatch.setattr(ctl, "command", launch)
    roster = roles.roster(
        owner="a" * 64,
        revision=trust["revision"],
        plan=common.plan(p.pin, 63, 63),
        keys=trust["keys"],
        programs={role: digest(role) for role in keys},
        starts=start - 100,
        expires=start + 12000,
    )
    state = roles.Snapshot(
        roles.fingerprint(roster), trust["revision"], roster["plan"], roster["programs"], start + 1
    )
    return NS(
        root=base,
        p=p,
        clock=clock,
        start=start,
        trust=trust,
        batch=trust["batch"],
        keys=keys,
        roster=roster,
        state=state,
        now=start + 1,
        journal=journal,
        receiver=receiver,
        preview=base / "preview",
        pin=p.pin,
        sources=sources,
        monkeypatch=monkeypatch,
    )


def handoff(x, task):
    clock, p = x.clock, x.p
    clock.expect("watch", task)
    clock.read_pulse(x.trust)
    possession = roles.rehearse(
        x.roster,
        snapshot=lambda: replace(x.state, now=clock.wall),
        respond=lambda role, pin, challenge: _signed(
            dict(
                schema="solo.possession.v1",
                authority="NONE",
                profile=pin,
                challenge=challenge,
                role=role,
            ),
            x.keys[role],
        )["signature"],
    )
    assert possession["profile"] == x.state.active_pin and possession["authority"] == "NONE"
    assert ctl.paused() and clock.wall < x.start
    supervisor.ready(x.trust, **p.options)
    jobs.activate_double(p)
    clock.send(x.now)
    clock.expect("watch", task)
    ctl.dump(
        ctl.receiver / "status.json",
        dict(
            state="POLL_OK",
            revision=x.trust["revision"],
            runs={},
            pid=27,
            utc=datetime.fromtimestamp(x.start, timezone.utc).isoformat(),
        ),
    )
    receipt = supervisor.handoff(x.trust, **p.options)
    assert receipt["authority"] == "NONE"
    request = receipt["request"]
    with x.journal.transaction() as db:
        archive.manual._request(db, x.journal, request["key"], request["revision"], True)
    x.run = archive.manual.checked(request["run"], request["revision"])
    assert scope.check_run(x.receiver, x.run) == x.trust
    assert supervisor.audit_handoff(x.trust, x.run, p.pin) == receipt["receipt"]
    return receipt["receipt"]


def certify(x, y, hook=lambda body: None):
    def signer(role):
        def sign(body):
            assert body["role"] == role
            y.calls.append(role)
            hook(body)
            return _signed(body, x.keys[role])

        return sign

    return certification.certify_once(
        y.case,
        y.capture,
        snapshot=lambda: replace(x.state, now=x.clock.wall),
        producer_sign=signer("producer"),
        reviewer_sign=signer("reviewer"),
    )


def run_until(x, task, deadline, *, every_pulse):
    clock = x.clock
    # In the complete run, visit every pulse up to the end of the signed window.
    # Fault cases jump over the uneventful middle after the first two minutes.
    for at in range(x.start - 1 + 15 * clock.pulses, min(x.batch["expires"], deadline + 1), 15):
        if not every_pulse and at > x.start + 150:
            break
        clock.send(at)
        clock.expect("watch", task)
        clock.pulse(x.trust)
    if deadline > clock.wall:
        clock.send(deadline)
        clock.expect("watch", task)


def assert_halted(x):
    p = x.p
    service.m.quiescent()
    assert p.stops == [(x.clock.wall, x.clock.tick)] * 12
    assert p.launch.actions == [
        (action, label) for action in ("disable", "bootout") for label in jobs.LABELS
    ]
    assert len(set(jobs.LABELS)) == 6 and ctl.labels[3] not in jobs.LABELS


def assert_stopped(x):
    p = x.p
    assert_halted(x)
    service.m.stopped()
    ctl.idle()
    for name, value in handover.markers(x.trust).items():
        assert not (ctl.directory / name).exists()
        assert (p.folder / "shutdown" / name).read_bytes() == value
    saved = study.read_v1(p.folder / "shutdown.json")
    inventory = checked(p.folder / "inventory.json", saved["inventory"])
    assert saved["series"] == p.gen and saved["automatic_followup"] is False
    assert inventory["all_claimed"] and set(inventory["claims"]) == {"1", "2", "4", "5"}
    assert not (p.folder / "review-started").exists()
    assert not (p.root / "review-intent.json").exists()


@contextmanager
def supervising(x):
    clock, p = x.clock, x.p
    release = Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        task = pool.submit(service.run, p.root, p.schedule, p.gen, clock)
        try:
            yield pool, task, release
        finally:
            release.set()
            clock.cancel.set()
            clock.send(x.trust["review_at"])


@pytest.mark.parametrize(
    "mode", ["complete", "missing", "failed", "blocked", "recovered", "interrupted"]
)
def test_timed_rehearsal(rehearsal, mode):
    x = rehearsal
    p, clock = x.p, x.clock
    blocked = Event()
    replies = []
    successful = mode in ("complete", "recovered")

    def fault(body):
        if body.get("schema") != "offline_paper_end.v1" or body["role"] != "reviewer":
            return
        replies.append(digest(body))
        if mode in ("failed", "interrupted"):
            raise ChildProcessError("REVIEWER_EXIT")
        if mode in ("blocked", "recovered") and len(replies) == 1:
            blocked.set()
            assert release.wait(timeout=45)
            if mode == "recovered":
                raise ChildProcessError("REVIEWER_EXIT")

    with supervising(x) as (pool, task, release):
        receipt = handoff(x, task)
        slots.shadow(x, 1)
        left = slots.freeze(x, 2)
        slots.shadow(x, 4)
        right = slots.freeze(x, 5)
        run_until(x, task, x.start + 130, every_pulse=True)
        first = certify(x, left)
        if mode == "missing":
            (right.archive / "closure-request.json").unlink()
        worker = pool.submit(certify, x, right, fault)
        if mode in ("blocked", "recovered"):
            assert blocked.wait(timeout=15) and not worker.done()
        elif mode in ("failed", "interrupted"):
            with pytest.raises(ChildProcessError, match="REVIEWER_EXIT"):
                worker.result(timeout=15)
            assert len(replies) == 2 and replies[0] == replies[1]
        elif mode == "missing":
            with pytest.raises(FileNotFoundError) as error:
                worker.result(timeout=15)
            assert Path(error.value.filename) == right.archive / "closure-request.json"
            assert not right.calls
        run_until(x, task, x.trust["shutdown"] - 1, every_pulse=mode == "complete")
        assert not ctl.paused() and not p.launch.actions
        assert not (p.folder / "shutdown.json").exists()
        if mode == "complete":
            assert clock.pulses == len(range(x.start - 1, x.batch["expires"], 15))
        # A frozen wall clock cannot postpone the independent monotonic limit.
        wall = x.trust["shutdown"] - int(mode == "blocked")
        clock.send(wall, elapsed=1)
        clock.expect("stopped", task)
        assert clock.wall == wall and clock.tick == 100 + x.trust["shutdown"] - (x.start - 1)
        assert_stopped(x)
        if mode in ("blocked", "recovered"):
            assert not worker.done() and not release.is_set()
        if mode == "recovered":
            release.set()
        if successful:
            second = worker.result(timeout=15)
            pins = certification.inspect_pair(
                {y.lane: (y.case, y.capture) for y in (left, right)},
                snapshot=lambda: replace(x.state, now=clock.wall),
            )
            assert pins == {"2": first["certificate"], "5": second["certificate"]}
            if mode == "recovered":
                assert len(replies) == 2 and replies[0] == replies[1]
                assert right.calls.count("producer") == 3 and right.calls.count("reviewer") == 4
        if mode == "interrupted":
            save = service.retain

            def interrupt(path, value):
                if path == p.root / "service-result.json":
                    raise InterruptedError
                return save(path, value)

            x.monkeypatch.setattr(service, "retain", interrupt)
        clock.send(x.trust["review_at"])
        if successful:
            assert task.result(timeout=30) == "REVIEW_CALLED"
            report = study.read_v1(p.folder / "review.json")
            assert report["handoff"] == receipt
            assert report["authority"] == "NONE" and report["automatic_followup"] is False
            assert set(report["slots"]) == {"1", "2", "4", "5"}
            for label, pin in pins.items():
                row = report["slots"][label]
                assert row["certificate"] == pin and row["terminal"] == slots.RETURN
                assert row["learning"]["status"] == "MEASURED" and not row["learning"]["trained"]
                assert row["measured_fills"] == 0 and not row["measured_open"]
            assert study.read_v1(p.root / "review-intent.json") == dict(
                generation=p.gen, authority="NONE"
            )
            assert not (p.folder / "excluded.json").exists()
            expected = "REVIEW_CALLED"
        else:
            expected = "EXCLUDED_INCOMPLETE"
            if mode == "interrupted":
                with pytest.raises(InterruptedError):
                    task.result(timeout=15)
                assert not (p.root / "service-result.json").exists()
                assert (p.folder / "excluded.json").is_file()
                x.monkeypatch.setattr(service, "retain", save)
                assert jobs.recover(p) == expected
            else:
                assert task.result(timeout=15) == expected
            if mode == "blocked":
                assert not worker.done()
                release.set()
                with pytest.raises(ValueError, match="SOLO_END"):
                    worker.result(timeout=15)
            assert not right.target.exists()
            assert not (p.folder / "review.json").exists()
            assert not (p.folder / "review-started").exists()
            assert not (p.root / "review-intent.json").exists()
            receipt_pin = study.read_v1(p.root / "service-result.json")["exclusion"]
            exclusion = checked(p.folder / "excluded.json", receipt_pin)
            assert exclusion["missing"] == ["5"] and exclusion["handoff"] == receipt
            assert exclusion["generation"] == p.gen and exclusion["authority"] == "NONE"
            assert exclusion["hosts"] == {"2": first["certificate"], "5": None}
            assert not exclusion["automatic_followup"] and not exclusion["learning"]
            with pytest.raises(ValueError, match="REVIEW"):
                calendar.review(
                    x.trust, exclusion["hosts"], anchors=x.trust["keys"], preview_pin=p.pin
                )
        result = study.read_v1(p.root / "service-result.json")
        assert result["generation"] == p.gen and result["schedule"] == p.schedule
        assert result["status"] == expected
        before = inputs.snapshot_files(x.root)
        assert jobs.recover(p) == expected
        assert before == inputs.snapshot_files(x.root)
        if mode == "failed":
            (p.folder / "excluded.json").unlink()
            with pytest.raises(FileNotFoundError):
                jobs.recover(p)
            assert not (p.folder / "excluded.json").exists()
        if mode == "blocked":
            service.retain(right.target, {"late": True})
            with pytest.raises(ValueError, match="SOLO_EXCLUDED"):
                jobs.recover(p)
            assert not (p.folder / "review.json").exists()
        service.m.stopped()


def test_uncertain_job_blocks_archive_but_not_halt(rehearsal):
    x = rehearsal
    with supervising(x) as (_, task, _release):
        handoff(x, task)
        slots.shadow(x, 1)
        slots.freeze(x, 2)
        slots.shadow(x, 4)
        x.journal.change(x.run, 5, "QUEUED", "PREPARING")
        x.journal.change(x.run, 5, "PREPARING", "STARTING")
        x.journal.change(x.run, 5, "STARTING", "UNCERTAIN", reason="SCHEDULER_HOLD")
        x.clock.send(x.trust["shutdown"])
        with pytest.raises(ValueError, match="OPEN_OR_UNCERTAIN"):
            task.result(timeout=10)
        assert_halted(x)
        assert x.journal.job(x.run, 5)["state"] == "UNCERTAIN"
        assert not (x.p.folder / "shutdown.json").exists()
        assert not (x.p.root / "review-intent.json").exists()
        assert not (x.p.root / "service-result.json").exists()


def test_lost_pulse_after_handoff_stops_early(rehearsal):
    x = rehearsal
    with supervising(x) as (_, task, _release):
        handoff(x, task)
        slots.shadow(x, 1)
        slots.freeze(x, 2)
        slots.shadow(x, 4)
        slots.freeze(x, 5)
        run_until(x, task, x.start + 130, every_pulse=True)
        last = supervisor.read_heartbeat(x.trust)
        x.clock.send(last["at"] + 89)
        x.clock.expect("watch", task)
        assert not x.p.launch.actions
        x.clock.send(last["at"] + 90)
        with pytest.raises(ValueError, match="HEARTBEAT_LOST"):
            task.result(timeout=10)
        assert_halted(x)
        assert x.clock.wall < x.trust["shutdown"]
        assert not (x.p.root / "review-intent.json").exists()
        assert not (x.p.folder / "review.json").exists()
        with pytest.raises(ValueError, match="PHASE_OWNER_GONE"):
            supervisor.verify_pulse(x.trust, last)


def test_other_receiver_cannot_enter_solo_settlement(rehearsal):
    x = rehearsal
    assert settlement.exclude(dict(trust=dict(x.trust, receiver_sha256="b" * 64))) is None


@pytest.mark.parametrize("fault", ["producer", "revoked", "withdrawn", "excluded"])
def test_no_unsafe_signer_retry(fault, rehearsal):
    x = rehearsal
    with supervising(x) as (_, task, _release):
        handoff(x, task)
        y = slots.freeze(x, 2)
        run_until(x, task, x.start + 130, every_pulse=True)

        def lost(body):
            if fault == "producer" and len(y.calls) == 3:
                raise BrokenPipeError("PRODUCER")
            if len(y.calls) == 6:
                if fault == "excluded":
                    service.retain(y.series / "excluded.json", {"authority": "NONE"})
                    return
                if fault == "revoked":
                    (y.series / (y.capture.order + ".revoked")).touch()
                else:
                    x.state = replace(x.state, active_pin=None)
                raise TimeoutError

        error = {
            "producer": (BrokenPipeError, "PRODUCER"),
            "revoked": (ValueError, "SOLO_REVOKED"),
            "withdrawn": (ValueError, "SOLO_WITHDRAWN"),
            "excluded": (ValueError, "SOLO_EXCLUDED"),
        }[fault]
        with pytest.raises(error[0], match=error[1]):
            certify(x, y, lost)
        assert not y.target.exists()
        assert len(y.calls) == (3 if fault == "producer" else 6)
        x.clock.send(x.trust["shutdown"])
        with pytest.raises(ValueError, match="OPEN_OR_UNCERTAIN"):
            task.result(timeout=15)
        assert_halted(x)


@pytest.fixture
def lost_receipt(rehearsal, monkeypatch):
    """Interrupt the real service only after the complete review is durable."""
    x = rehearsal
    p = x.p
    x.result = p.root / "service-result.json"
    x.report = p.folder / "review.json"
    x.intent = p.root / "review-intent.json"
    save = service.retain

    def interrupt(path, value):
        if path == x.result:
            x.expected = value
            assert value == dict(
                service._claim(p.schedule, p.gen),
                status="REVIEW_CALLED",
                review=digest(study.read_v1(x.report)),
            )
            raise InterruptedError("AFTER_REPORT")
        return save(path, value)

    return _interrupted(x, monkeypatch, service, interrupt)


def _interrupted(x, monkeypatch, module, interrupt):
    with supervising(x) as (_, task, _release):
        handoff(x, task)
        slots.shadow(x, 1)
        left = slots.freeze(x, 2)
        x.left = left
        slots.shadow(x, 4)
        x.right = slots.freeze(x, 5)
        run_until(x, task, x.start + 130, every_pulse=False)
        for observation in (left, x.right):
            certify(x, observation)
        x.clock.send(x.trust["shutdown"])
        x.clock.expect("stopped", task)
        assert_stopped(x)
        with monkeypatch.context() as mp:
            mp.setattr(module, "retain", interrupt)
            x.clock.send(x.trust["review_at"])
            with pytest.raises(InterruptedError, match="REVIEW_CUT|AFTER_REPORT"):
                task.result(timeout=30)

    assert not x.result.exists()
    monkeypatch.setattr(service, "_review", pytest.fail)
    monkeypatch.setattr(supervisor, "_lease", pytest.fail)
    monkeypatch.setattr(supervisor, "_watch", pytest.fail)
    return x


@pytest.mark.parametrize("restart", [jobs.recover, jobs.resume])
def test_restore_only_service_receipt(lost_receipt, restart, monkeypatch):
    x = lost_receipt
    if restart == jobs.resume:
        jobs.login(x.p)
    monkeypatch.setattr(handover, "archive", pytest.fail)
    before = inputs.snapshot_files(x.root)
    assert restart(x.p) == "REVIEW_CALLED"
    assert study.read_v1(x.result) == x.expected
    after = inputs.snapshot_files(x.root)
    assert restart(x.p) == "REVIEW_CALLED"
    assert inputs.snapshot_files(x.root) == after
    after.pop(x.result.relative_to(x.root))
    assert before == after
    service.m.stopped()


def test_receipt_recovery_interrupted_twice(lost_receipt, monkeypatch):
    x = lost_receipt
    before = inputs.snapshot_files(x.root)
    save = settlement.retain
    for published in (False, True):

        def interrupt(path, value):
            assert path == x.result and value == x.expected
            if published:
                save(path, value)
            raise InterruptedError("RECEIPT")

        with monkeypatch.context() as mp:
            mp.setattr(settlement, "retain", interrupt)
            with pytest.raises(InterruptedError, match="RECEIPT"):
                jobs.recover(x.p)
        if not published:
            assert before == inputs.snapshot_files(x.root)
    after = inputs.snapshot_files(x.root)
    assert jobs.recover(x.p) == "REVIEW_CALLED"
    assert after == inputs.snapshot_files(x.root)


def test_missing_report_never_reconstructed(lost_receipt):
    x = lost_receipt
    x.report.unlink()
    assert jobs.recover(x.p) == "MANUAL_REVIEW"
    assert not x.report.exists()
    assert study.read_v1(x.result)["status"] == "MANUAL_REVIEW"


def test_recheck_existing_and_legacy_receipts(lost_receipt):
    x = lost_receipt
    legacy = dict(service._claim(x.p.schedule, x.p.gen), status="REVIEW_CALLED")
    service.retain(x.result, legacy)
    before = inputs.snapshot_files(x.root)
    assert jobs.recover(x.p) == "REVIEW_CALLED"
    assert inputs.snapshot_files(x.root) == before
    slots.rewrite(x.result, dict(legacy, review="b" * 64))
    with pytest.raises(ValueError, match="SOLO_ACK_RESULT"):
        jobs.recover(x.p)
    slots.rewrite(x.result, x.expected)
    x.report.unlink()
    with pytest.raises(FileNotFoundError):
        jobs.recover(x.p)
    assert not x.report.exists()


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("foreign_intent", "ANCHOR"),
        ("handoff", "SOLO_ACK_HANDOFF"),
        ("altered_report", "ANCHOR"),
        ("excluded", "SOLO_ACK_BLOCKED"),
        ("missing_start", "review-started"),
        ("lost_shutdown", "shutdown.json"),
        ("lost_host", "host.json"),
        ("lost_export", "export.json"),
        ("lost_inventory", "inventory.json"),
        ("changed_at_return", "SOLO_ACK_BLOCKED"),
        ("concurrent_result", "SOLO_ACK_RACE"),
        ("revoked_during_replay", "ORDER"),
        ("missing_intent", "review-intent.json"),
    ],
)
def test_no_unproven_acknowledgement(lost_receipt, monkeypatch, fault, reason):
    x = lost_receipt
    p = x.p
    excluded = p.folder / "excluded.json"
    if fault == "foreign_intent":
        slots.rewrite(x.intent, dict(generation="c" * 64, authority="NONE"))
    elif fault == "handoff":
        slots.rewrite(x.report, dict(study.read_v1(x.report), handoff="a" * 64))
    elif fault == "altered_report":
        body = study.read_v1(x.report)
        body["slots"]["5"]["measured_fills"] = 1
        slots.rewrite(x.report, body)
    elif fault == "excluded":
        service.retain(excluded, dict(authority="NONE"))
    elif fault == "missing_start":
        (p.folder / "review-started").rmdir()
    elif fault == "missing_intent":
        x.intent.unlink()
    elif fault == "lost_shutdown":
        (p.folder / "shutdown.json").unlink()
    elif fault == "lost_host":
        x.right.target.unlink()
    elif fault == "lost_export":
        (x.right.archive / "export.json").unlink()
    elif fault == "lost_inventory":
        (p.folder / "inventory.json").unlink()
    else:
        replay = calendar.review
        if fault == "revoked_during_replay":
            target = p.folder / (
                study.read_v1(p.folder / "paper-order-2.json")["order"] + ".revoked"
            )
        else:
            target = excluded if fault == "changed_at_return" else x.result

        def change(*args, **kwargs):
            pin = replay(*args, **kwargs)
            study.publish_v1(target, dict(authority="NONE"))
            return pin

        monkeypatch.setattr(calendar, "review", change)
    before = inputs.snapshot_files(x.root)
    with pytest.raises((ValueError, FileNotFoundError), match=reason):
        jobs.recover(p)
    after = inputs.snapshot_files(x.root)
    if fault in ("changed_at_return", "concurrent_result", "revoked_during_replay"):
        assert study.read_v1(target) == dict(authority="NONE")
        after.pop(target.relative_to(x.root))
    assert before == after
    service.m.stopped()


def test_receipt_requires_same_generation_and_exclusive_timer(lost_receipt):
    import fcntl

    x = lost_receipt
    p = x.p
    record = supervisor._schedule(p.root, p.schedule)
    before = inputs.snapshot_files(x.root)
    with pytest.raises(ValueError, match="SOLO_ACK_SCOPE"):
        settlement.acknowledge(record, service._claim(p.schedule, "c" * 64))
    with (p.root / "schedule.json").open("rb") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            jobs.recover(p)
    assert inputs.snapshot_files(x.root) == before
    assert jobs.recover(p) == "REVIEW_CALLED"


def interrupt_review(x, monkeypatch, at):
    x.result = x.p.root / "service-result.json"
    x.intent = x.p.root / "review-intent.json"
    x.report = x.p.folder / "review.json"
    x.plan = x.p.root / "review-plan.json"
    x.draft = x.p.root / "review-draft.json"
    x.published = x.p.root / "review-published.json"
    module = calendar if at == "compute" else settlement
    save = module.retain

    def interrupt(path, value):
        if at == "compute" and path == x.report:
            x.pin = digest(value)
            raise InterruptedError("REVIEW_CUT")
        pin = save(path, value)
        if path.name == at:
            raise InterruptedError("REVIEW_CUT")
        return pin

    _interrupted(x, monkeypatch, module, interrupt)
    assert x.plan.exists()
    monkeypatch.setattr(handover, "archive", pytest.fail)
    monkeypatch.setattr(certification, "certify_once", pytest.fail)
    return x


@pytest.mark.parametrize("cut", ["review-plan.json", "compute", "export.json", "review.json"])
def test_finish_interrupted_review(rehearsal, monkeypatch, cut):
    x = interrupt_review(rehearsal, monkeypatch, cut)
    assert x.intent.exists() == (cut != "review-plan.json")
    assert x.draft.exists() == (cut in ("export.json", "review.json"))
    assert x.report.exists() == (cut == "review.json")
    assert not x.published.exists()
    restart = jobs.recover
    if cut == "compute":
        jobs.login(x.p)
        restart = jobs.resume
    before = inputs.snapshot_files(x.root)
    assert restart(x.p) == "REVIEW_CALLED"
    result = study.read_v1(x.result)
    assert result == dict(
        service._claim(x.p.schedule, x.p.gen),
        status="REVIEW_CALLED",
        review=study.read_v1(x.draft)["review"],
    )
    if cut == "compute":
        assert x.pin == result["review"]
    report = checked(x.report, result["review"])
    assert report["authority"] == "NONE" and not report["automatic_followup"]
    for lane in ("2", "5"):
        assert not report["slots"][lane]["learning"]["trained"]
    after = inputs.snapshot_files(x.root)
    assert before.items() <= after.items()
    assert restart(x.p) == "REVIEW_CALLED"
    assert inputs.snapshot_files(x.root) == after
    service.m.stopped()


def test_finish_across_repeated_interruptions(rehearsal, monkeypatch):
    x = interrupt_review(rehearsal, monkeypatch, "compute")
    save = settlement.retain
    for target in (x.draft, x.left.archive / "end.json", x.right.archive / "export.json"):

        def cut(path, value):
            pin = save(path, value)
            if path == target:
                raise InterruptedError("CUT")
            return pin

        with monkeypatch.context() as mp:
            mp.setattr(settlement, "retain", cut)
            with pytest.raises(InterruptedError, match="CUT"):
                jobs.recover(x.p)
        assert target.exists() and not x.report.exists() and not x.result.exists()
    assert jobs.recover(x.p) == "REVIEW_CALLED"
    checked(x.report, x.pin)


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("plan", "ANCHOR"),
        ("draft", "ANCHOR"),
        ("missing_plan", "review-plan.json"),
        ("gap", "REVIEW_GAP"),
        ("conflict", "ANCHOR"),
        ("decision", "decision.json"),
        ("missing_intent", "REVIEW_INTENT"),
        ("revoked", "ORDER"),
        ("late_loss", "0.packet"),
        ("excluded", "REVIEW_BLOCKED"),
        ("busy", "temporarily unavailable"),
    ],
)
def test_interrupted_review_fails_closed(rehearsal, monkeypatch, fault, reason):
    import fcntl
    from contextlib import ExitStack

    x = interrupt_review(rehearsal, monkeypatch, "export.json")
    with ExitStack() as stack:
        if fault in ("plan", "draft"):
            slots.rewrite(getattr(x, fault), dict(authority="NONE"))
        elif fault == "missing_plan":
            x.plan.unlink()
        elif fault == "gap":
            (x.left.archive / "end.json").unlink()
        elif fault == "conflict":
            slots.rewrite(x.left.archive / "export.json", dict(authority="NONE"))
        elif fault == "decision":
            (x.right.archive / "decision.json").unlink()
        elif fault == "missing_intent":
            x.intent.unlink()
        elif fault == "revoked":
            service.retain(x.p.folder / (x.left.archive.name + ".revoked"), dict(authority="NONE"))
        elif fault == "excluded":
            service.retain(x.p.folder / "excluded.json", dict(authority="NONE"))
        elif fault == "busy":
            lock = stack.enter_context((x.p.root / "schedule.json").open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            save = settlement.retain

            def lose(path, value):
                pin = save(path, value)
                if path == x.right.archive / "export.json":
                    (x.left.archive / "0.packet").unlink()
                return pin

            monkeypatch.setattr(settlement, "retain", lose)
        before = inputs.snapshot_files(x.root)
        with pytest.raises((ValueError, FileNotFoundError, BlockingIOError), match=reason):
            jobs.recover(x.p)
        assert not x.result.exists() and not x.report.exists() and not x.published.exists()
        if fault != "late_loss":
            assert before == inputs.snapshot_files(x.root)
        else:
            assert not (x.left.archive / "0.packet").exists()
        service.m.stopped()


def test_preview_is_local_and_never_relaxes_readback(tmp_path):
    from scripts.ops import offline_flat_originals_v1 as originals

    path = tmp_path / "export.json"
    body = dict(authority="NONE")
    with originals.preview_outputs([path]) as outputs:
        pin = originals.retain(path, body)
        assert checked(path, pin) == body and outputs == {path: body}
        with pytest.raises(ValueError, match="DUPLICATE_OUTPUT"):
            originals.retain(path, body)
        with pytest.raises(FileNotFoundError):
            originals.retain(tmp_path / "host.json", body)
        with originals.verify_existing():
            with pytest.raises(FileNotFoundError):
                checked(path, pin)
            with pytest.raises(FileNotFoundError):
                originals.retain(path, body)
            with pytest.raises(ValueError, match="PREVIEW"), originals.preview_outputs([path]):
                pytest.fail()
    assert not path.exists()
    with pytest.raises(FileNotFoundError):
        checked(path, pin)


@pytest.mark.parametrize("complete", [True, False])
def test_preplan_legacy_review(lost_receipt, complete):
    """Old series have neither a plan nor the two publication witnesses."""
    x = lost_receipt
    for name in ("review-plan.json", "review-draft.json", "review-published.json"):
        (x.p.root / name).unlink()
    if not complete:
        x.report.unlink()
    before = inputs.snapshot_files(x.root)
    expected = "REVIEW_CALLED" if complete else "MANUAL_REVIEW"
    assert jobs.recover(x.p) == expected
    assert study.read_v1(x.result)["status"] == expected
    after = inputs.snapshot_files(x.root)
    after.pop(x.result.relative_to(x.root))
    assert before == after
