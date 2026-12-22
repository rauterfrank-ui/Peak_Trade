"""Independent acceptance cases, only private scratch state and simulated service calls."""

import json
from pathlib import Path
import pytest
from scripts.ops.autonomy_control_v1 import steuerung as ctl


def test_role_and_interval_guard(tmp_path):
    rev = "d" * 40
    args = [
        "launcher",
        "-B",
        "-m",
        "scripts.ops.admit_scheduled_learning_v1",
        "--approved-sha",
        rev,
        "--serve",
    ]
    ctl.agent_role(ctl.labels[1], args, rev, tmp_path)
    with pytest.raises(ValueError, match="AGENT_ROLE"):
        ctl.agent_role(ctl.labels[2], args, rev, tmp_path)
    with pytest.raises(ValueError, match="AGENT_ROLE"):
        ctl.agent_role(ctl.labels[1], args[:-1] + ["--research", "--serve"], rev, tmp_path)
    ctl.agent_role(ctl.labels[2], args[:-1] + ["--research", "--serve"], rev, tmp_path)


def test_pause_between_two_role_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(ctl, "receiver", tmp_path)
    monkeypatch.setattr(ctl, "learning", tmp_path)
    runner = ctl.Launch()
    runner.active = ctl.labels[:3] + ctl.labels[-1:]
    calls = []

    def first(*args):
        calls.append(args)
        (tmp_path / "PAUSE").touch()

    monkeypatch.setattr(ctl, "command", first)
    with pytest.raises(ValueError, match="PAUSED"):
        runner.start(check_release=lambda: None)
    assert len(calls) == 1 and ctl.labels[-1] in calls[0][-1]


def test_withdraw_in_middle_of_install(tmp_path, monkeypatch):
    from tests.ops import test_autonomy_control_v1 as existing

    mgr = existing.rig.__wrapped__(tmp_path, monkeypatch)
    assert ctl.cycle(mgr) == "WAIT_HEALTH"
    (ctl.directory / "enabled.json").unlink()
    assert ctl.cycle(mgr) == "ROLLED_BACK_STOPPED"
    assert ctl.cycle(mgr) == "REVIEW_REQUIRED"
    assert set(ctl.deployed().values()) == {b"old"}
    assert mgr.events == ["drain", "stop", "start", "stop"]


@pytest.mark.parametrize("prepared", [False, True])
def test_one_unused_daily_replacement_preserves_first(tmp_path, monkeypatch, prepared):
    from scripts.ops.autonomy_control_v1 import studien
    from scripts.ops.scheduled_test_slots_v1 import journal

    now = [100000 - 1]
    monkeypatch.setattr(journal.time, "time", lambda: now[0])
    q = journal.Journal(tmp_path / "journal")
    q.initialize(3600)
    cfg = studien.Campaign.__new__(studien.Campaign)
    cfg.key = "4" * 64
    cfg.cfg = {"revision": "e" * 40}
    w = dict(start_ns=100000 * 10**9, end_ns=300000 * 10**9)
    cfg.p = dict(calendar=[dict(shadow=w)])
    ack = dict(task=dict(due=True, step="SHADOW_BIND", block=0, slot=4, window=w))

    def offer(index):
        run = journal.Run(index + 701, "e" * 40, 100000 + index * 86400, 1)
        now[0] = run.created + 120
        q.sweep()
        record = cfg.choose(ack, run, now[0] * 10**9, q.deadline(run))
        return run, record, q.enqueue(run, requested=[4], study=record)

    first, original, inserted = offer(0)
    assert inserted
    if prepared:
        q.change(first, 4, "QUEUED", "PREPARING", binding=dict(started=True))
        q.change(first, 4, "PREPARING", "EXPIRED", reason="TEST_START_WINDOW_ENDED")
    next_run, record, accepted = offer(1)
    if prepared:
        assert accepted is None
        return
    assert accepted is True
    again = journal.Journal(q.root)
    assert again.enqueue(next_run, requested=[4], study=record) is False
    assert studien.reservation(again, next_run) == record
    assert studien.reservation(again, first) == original
    assert again.job(first, 4)["state"] == "EXPIRED"
    assert offer(2)[2] is None


def test_funding_cannot_fall_beyond_counted_end():
    from scripts.ops.autonomy_control_v1 import studien
    from scripts.ops.scheduled_test_slots_v1 import journal

    cfg = studien.Campaign.__new__(studien.Campaign)
    cfg.cfg = dict(revision="e" * 40)
    cfg.key = "5" * 64
    w = dict(start_ns=100000 * 10**9, end_ns=108000 * 10**9)
    cfg.p = dict(calendar=[dict(end=107220, funding_due=107221)], request=dict(windows=[w]))
    ack = dict(task=dict(due=True, step="PAPER_BIND", block=0, slot=5, window=w))
    with pytest.raises(ValueError, match="STUDY_FUNDING"):
        cfg.choose(ack, journal.Run(900, "e" * 40, 100000, 1), 100001 * 10**9, 103600)


def test_no_competing_review_while_slot_is_in_flight(tmp_path, monkeypatch):
    import fcntl
    from types import SimpleNamespace
    from scripts.ops.autonomy_control_v1 import studien, pruefung

    c = studien.Campaign.__new__(studien.Campaign)
    c.cfg = {}
    c.directory = SimpleNamespace(receiver=tmp_path)
    state = dict(head="4" * 64, task=dict(due=True), step="REVIEW", witness_before_ns=None)
    c.snapshot = lambda: state
    calls = []

    def transition(head):
        calls.append(head)
        return dict(state, step="REGISTER", head="7" * 64, task=None)

    c.advance = transition
    monkeypatch.setattr(pruefung, "Bridge", lambda c: SimpleNamespace(notify=lambda *a: None))
    with (tmp_path / "slot-5.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert c.progress() == state
        assert not calls
    assert c.progress()["step"] == "REGISTER"
    assert calls == [state["head"]]


def test_revocation_during_external_signing(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tests.ops import test_double_play_study_paper_v1 as fixture
    from scripts.ops.autonomy_control_v1.pruefung import Bridge

    s = fixture.SignedSeries(tmp_path, monkeypatch)
    run = fixture.study.prior.Run(monkeypatch, fixture.study.native.proof.__wrapped__())
    run.shadow()
    run.account()
    s.start(run)
    run.clock[0] = 301
    assert s.tick()["step"] == "SHADOW_BIND"
    folder = tmp_path / "mail"
    (folder / "selection").mkdir(parents=True)
    (folder / "RECEIVE").mkdir()
    c = SimpleNamespace(
        cfg=dict(timeout=3, requests=folder), key=s.key, root=s.root, p=s.p, directory=s.d
    )
    bridge = Bridge(c)
    bridge.request("selection", s.head, dict(study=s.key))
    sample = fixture.sealed(
        dict(
            study=s.key,
            rule=s.p["rule"],
            producer=s.p["producer"],
            parent=s.head,
            known_ns=301 * 10**9,
            data={},
        )
    )

    def revoke(body):
        packet = s.sign("producer")(body)
        status = dict(s.status, state="REVOKED", known_ns=301 * 10**9)
        s.issue("status", s.key, status)
        s.latest = fixture.digest(status)
        return packet

    with pytest.raises(ValueError, match="REVOCATION"):
        bridge.supply_once(lambda *a: sample, revoke)
    assert not (s.d.inbox / (s.head + ".json")).exists()
    assert not list((folder / "RECEIVE").iterdir())
    assert s.tick()["step"] == "STOP"


def test_simultaneous_discovery_keeps_read_only_transactions(tmp_path):
    import sqlite3
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    from src.experiments import double_play_study_store_v1 as store

    root = tmp_path.resolve()
    with store.locked(root):
        pass
    start = Event()

    def probe():
        start.wait(2)
        for _ in range(25):
            with store.reader(root) as db:
                db.execute("SELECT COUNT(*) FROM used_v1").fetchone()
                with pytest.raises(sqlite3.OperationalError, match="readonly"):
                    db.execute("DELETE FROM used_v1")

    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(probe) for _ in range(2)]
        start.set()
        for i in range(25):
            with store.locked(root) as db:
                store.claim(db, "study", "event", str(i))
        for worker in workers:
            worker.result(timeout=15)
    with store.reader(root) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT COUNT(*) FROM used_v1").fetchone()[0] == 25


def test_generation_and_impossible_funding():
    from scripts.ops.autonomy_control_v1 import studien, folge

    def w(start):
        return dict(start_ns=start * 10**9, end_ns=(start + 8100) * 10**9)

    draft = dict(
        request=dict(issued_ns=1000000000, windows=[w(12000)]),
        calendar=[dict(shadow=w(20), funding_due=13000, end=19500)],
    )
    studien.fresh_measurements(draft, 1000000000)
    with pytest.raises(ValueError, match="OLD_GENERATION"):
        studien.fresh_measurements(draft, 1000000001)
    folge.feasible(draft)
    draft["calendar"][0]["funding_due"] = 12300
    with pytest.raises(ValueError, match="STUDY_FUNDING"):
        folge.feasible(draft)


@pytest.mark.parametrize("cut", ["before_commit", "after_commit"])
def test_crash_during_reservation_retains_one_binding(tmp_path, cut, monkeypatch):
    from scripts.ops.autonomy_control_v1 import studien
    from scripts.ops.scheduled_test_slots_v1 import journal
    import subprocess
    import signal

    monkeypatch.setattr(journal.time, "time", lambda: 25000)
    q = journal.Journal(tmp_path.resolve() / "isolated")
    q.initialize(3600)
    run = journal.Run(701, "a" * 40, 25000, 1)
    data = dict(
        study="b" * 64,
        block=1,
        slot=5,
        window="c" * 64,
        revision=run.sha,
        identity=run.identity(),
        end_ns=42000 * 10**9,
    )
    child = """
import sys,json,signal,os
from pathlib import Path
from scripts.ops.scheduled_test_slots_v1 import journal
q=journal.Journal(Path(sys.argv[1]))
assert q.root.name=="isolated"
journal.time.time=lambda:25000
run=journal.Run(701,"a"*40,25000,1)
original=q._enqueue
def event(db,*args):
    value=original(db,*args)
    os.kill(os.getpid(),signal.SIGKILL)
if sys.argv[2]=="before_commit":
    q._enqueue=event
assert q.enqueue(run,requested=[5],study=json.loads(sys.argv[3]))
os.kill(os.getpid(),signal.SIGKILL)
"""
    result = subprocess.run(
        ["./scripts/pt", "-B", "-c", child, str(q.root), cut, json.dumps(data)],
        capture_output=True,
        timeout=30,
    )
    assert result.returncode in (-signal.SIGKILL, 128 + signal.SIGKILL), result.stderr
    restored = journal.Journal(q.root)
    assert studien.reservation(restored, run) == (None if cut == "before_commit" else data)
    assert restored.enqueue(run, requested=[5], study=data) == (cut == "before_commit")
    assert restored.enqueue(run, requested=[5], study=data) is False
    assert studien.reservation(restored, run) == data
    with restored.transaction() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM study_slots_v1").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == len(journal.SURFACES)


def test_scheduled_child_drives_own_paper_window(tmp_path, monkeypatch):
    """Start the offline Slot 5 driver once. The parent never feeds decisions to the child."""
    from types import SimpleNamespace
    import subprocess
    from scripts.ops.autonomy_control_v1 import studien
    from scripts.ops.scheduled_test_slots_v1 import host
    from src.experiments.double_play_study_paper_v1 import PaperSession
    from src.experiments.double_play_comparison_lock_v1 import digest

    root = tmp_path.resolve() / "paper" / "ake-session"
    events = []

    class Listener(PaperSession):
        def __init__(self):
            self.ack = self.failure = None
            self.done = False
            self.head = digest("head")
            self.key = digest("program")
            self.directory = SimpleNamespace(receiver=root.parent)

        def begin(self, path, revision, instrument):
            assert path == root and instrument == "AKE-USDT-SWAP" and len(revision) == 40
            events.append("BEGIN")

        def market(self, capture, market):
            assert market.source_hashes and market.mark
            events.append("MARKET")

        def before(self, kind, decision, target):
            assert decision and target
            events.append(kind)

        def after(self, path):
            assert path.is_relative_to(root)
            funding = path.with_name("funding-result.json")
            if funding.is_file():
                receipt = json.loads(funding.read_bytes())
                assert receipt["status"] == "FUNDING_BOOKED"
                events.append("FUNDING_SETTLED")
            events.append(json.loads(path.read_bytes())["status"])

        def finish(self):
            self.done = True
            events.append("END")

    script = """
from pathlib import Path
from types import SimpleNamespace
from contextlib import redirect_stderr
from io import StringIO
import sys,pytest
from tests.ops.test_slot5_paper_v1 import test_independent_slot5_booking_funding_resume_reversal
messages=StringIO()
capture=SimpleNamespace(readouterr=lambda:SimpleNamespace(err=messages.getvalue()))
with pytest.MonkeyPatch.context() as patch, redirect_stderr(messages):
    test_independent_slot5_booking_funding_resume_reversal(Path(sys.argv[1]),patch,capture,1,False,True,False)
"""
    calls = []

    def child(command, **kwargs):
        assert len(kwargs["pass_fds"]) == 2 and kwargs["stdin"] == subprocess.DEVNULL
        assert command[2] == "scripts.ops.slot5_paper_v1"
        calls.append(command[3])
        kwargs["stderr"] = subprocess.PIPE
        result = subprocess.run(
            [command[0], "-B", "-c", script, str(tmp_path)], timeout=70, **kwargs
        )
        assert result.returncode == 0, result.stderr.decode()
        return result

    monkeypatch.setattr(host, "preflight", lambda: None)
    monkeypatch.setattr(host, "subprocess", SimpleNamespace(run=child, DEVNULL=subprocess.DEVNULL))
    observer = Listener()
    responses = []
    bridge = SimpleNamespace(timeout=15, request=lambda *args: responses.append(args))
    with (tmp_path / "slot-5.lock").open("ab") as lock:
        studien.dispatch(
            (observer, bridge),
            root,
            lambda: host.call_starter(5, ["start", "--run-root", root], lock),
        )
    assert calls == ["start"] and root not in host._paper_channels
    assert len(responses) == 1 and responses[0][2]["completed"] and not observer.failure
    assert events[0] == "BEGIN" and events[-1] == "END"
    assert events.count("OPEN") == events.count("EXIT") == 1
    assert events.index("OPEN") + 1 == events.index("FIRST_FILL_BOOKED")
    assert events.index("EXIT") + 1 == events.index("NET_REVERSAL_BOOKED")
    assert (
        events.index("FIRST_FILL_BOOKED") < events.index("FUNDING_SETTLED") < events.index("EXIT")
    )


def test_read_only_disk_warning_and_worker_deadlines(tmp_path, monkeypatch):
    from src.experiments import double_play_study_peer_v1 as peer
    from src.experiments import double_play_study_sources_v1 as sources
    from threading import current_thread
    from types import SimpleNamespace

    snap = dict(
        status="WARN",
        load_per_cpu=[0.15] * 3,
        cpu_busy=False,
        memory_pressure="NORMAL",
        reserve_bytes=10,
        warning_bytes=20,
        free_bytes=15,
    )
    monkeypatch.setattr(peer.store, "capacity", lambda *a, **kw: snap)
    monkeypatch.setattr(sources.os, "cpu_count", lambda: 8)
    assert sources._readers(tmp_path, 4018) == 2
    for extra in [
        dict(cpu_busy=True),
        dict(memory_pressure="WARN"),
        dict(free_bytes=10),
        dict(load_per_cpu=None),
        dict(status="STOP"),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(peer.store, "capacity", lambda *a, **kw: dict(snap, **extra))
            assert sources._readers(tmp_path, 4018) == 1
    session = "example"
    root = tmp_path.resolve()
    (root / session).mkdir()
    (root / session / "paper-profile.json").write_bytes(b"{}")
    refs = [dict(capture="0", session=session, profile="untrusted")] * 4018
    original = current_thread()
    monkeypatch.setattr(peer, "monotonic", lambda: 1 if current_thread() is original else 3)
    with pytest.raises(ValueError, match="PEER_TIMEOUT"), peer.budget(2):
        sources._originals(root, session, refs)
