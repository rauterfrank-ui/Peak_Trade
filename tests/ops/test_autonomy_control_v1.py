import sqlite3
import json
import subprocess
import pytest
from scripts.ops.autonomy_control_v1 import steuerung as s


class Local:
    def __init__(self):
        self.events = []
        self.ok = True
        self.live = {l: str(i + 20) for i, l in enumerate(s.labels)}

    def drain(self):
        self.events.append("drain")

    def start(self):
        self.events.append("start")

    def stop(self):
        self.events.append("stop")

    def health(self, rev):
        return self.ok

    def listing(self):
        return self.live

    def repair(self, label):
        self.events.append(("repair", label))


rev = "9" * 40


@pytest.fixture
def rig(tmp_path, monkeypatch):
    for k in ("receiver", "learning", "agents", "directory"):
        path = tmp_path / k
        path.mkdir()
        monkeypatch.setattr(s, k, path)
    db = s.receiver / "receiver"
    db.mkdir()
    with sqlite3.connect(db / "jobs.sqlite") as conn:
        conn.execute("create table jobs(slot integer, state text)")
        conn.executemany(
            "insert into jobs values (?,?)",
            [
                (1, "RETURNED"),
                (2, "PAPER_CLOCK_PRESTART_REJECTION_VERIFIED"),
                (4, "SHADOW4_ABORT_VERIFIED"),
            ],
        )
    new = tmp_path / "new"
    new.mkdir()
    for name in s.names:
        f = new / name
        f.write_bytes(b"new")
        f.chmod(0o600)
    for target in s.files().values():
        s.save(target, b"old")
    monkeypatch.setattr(s, "head", lambda: rev)
    monkeypatch.setattr(s, "validate", lambda folder, *a: s.payload(folder))
    monkeypatch.setattr(s.time, "time", lambda: 10000)
    item = {
        "path": str(new),
        "digest": s.fingerprint(s.payload(new)),
        "from": s.fingerprint(s.deployed()),
    }
    s.dump(
        s.directory / "enabled.json",
        dict(scope="LOCAL_SCHEDULED_TEST_SERVICES_V1", expires=50000, releases={rev: item}),
    )
    return Local()


def test_change(rig):
    assert s.cycle(rig) == "WAIT_HEALTH"
    assert s.cycle(rig) == "ACCEPTED"
    assert s.cycle(rig) == "RECEIVER_OK"
    assert rig.events == ["drain", "stop", "start"]
    assert set(s.deployed().values()) == {b"new"}


@pytest.mark.parametrize(
    "fault",
    [
        "unknown",
        "pause",
        "expiry",
        "damaged",
        "uncertain",
        "pending_demo",
        "not_enabled",
        "changed_main",
    ],
)
def test_block(rig, fault, monkeypatch):
    control = s.directory / "enabled.json"
    if fault == "unknown":
        monkeypatch.setattr(s, "head", lambda: "f" * 40)
    if fault == "expiry":
        monkeypatch.setattr(s.time, "time", lambda: 50000)
    if fault == "pause":
        (s.receiver / "PAUSE").touch()
    if fault == "not_enabled":
        control.unlink()
    if fault == "damaged":
        (s.receiver.parent / "new" / "receiver_host.py").write_bytes(b"drift")
    if fault == "changed_main":
        rig.drain = lambda: monkeypatch.setattr(s, "head", lambda: "f" * 40)
    with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as c:
        if fault == "uncertain":
            c.execute("update jobs set state='UNCERTAIN' where rowid=(select min(rowid) from jobs)")
        if fault == "pending_demo":
            c.execute("create table slot_plans_v1(state text)")
            c.execute("insert into slot_plans_v1 values ('WAIT_START')")
    if fault in ("pause", "not_enabled"):
        assert s.cycle(rig) in ("OPERATOR_PAUSE", "NOT_ENABLED")
    else:
        with pytest.raises(ValueError):
            s.cycle(rig)
    assert not rig.events and set(s.deployed().values()) == {b"old"}


@pytest.mark.parametrize("fault", ["start", "timeout", "crash"])
def test_revert(rig, fault, monkeypatch):
    before = s.sha((s.receiver / "receiver/jobs.sqlite").read_bytes())
    if fault == "start":
        rig.start = lambda: 1 / 0
    elif fault == "timeout":
        rig.ok = False
        assert s.cycle(rig) == "WAIT_HEALTH"
        monkeypatch.setattr(s.time, "time", lambda: 10301)
    else:
        save = s.save

        def die(p, data):
            save(p, data)
            if p.name == "active-slots.json":
                raise SystemExit(73)

        monkeypatch.setattr(s, "save", die)
        with pytest.raises(SystemExit):
            s.cycle(rig)
        monkeypatch.setattr(s, "save", save)
    assert s.cycle(rig) == "ROLLED_BACK_STOPPED"
    assert s.cycle(rig) == "REVIEW_REQUIRED"
    assert set(s.deployed().values()) == {b"old"}
    assert s.sha((s.receiver / "receiver/jobs.sqlite").read_bytes()) == before


def test_bounded_repair(rig, monkeypatch):
    s.cycle(rig)
    s.cycle(rig)
    rig.live[s.labels[1]] = "-"
    s.cycle(rig)
    for n in range(1, 5):
        monkeypatch.setattr(s.time, "time", lambda: 10000 + n * 121)
        if n == 4:
            with pytest.raises(ValueError, match="RESTART_LIMIT"):
                s.cycle(rig)
        else:
            s.cycle(rig)
    assert rig.events.count(("repair", s.labels[1])) == 3


def test_relaunch_resumes_persisted_task(tmp_path, rig, monkeypatch):
    # A committed input survives a crash. Only cycle() may request the second process.
    s.cycle(rig)
    s.cycle(rig)
    worker = """import sqlite3,os,sys
c=sqlite3.connect(sys.argv[1])
c.execute('create table if not exists pending(id integer primary key)')
c.execute('create table if not exists results(id integer primary key)')
if sys.argv[2]=='first':
 c.execute('insert into pending values(1)')
 c.commit()
c.execute('insert into results select * from pending')
if sys.argv[2]=='first':os._exit(73)
c.execute('delete from pending')
c.commit()
"""
    file = tmp_path / "worker.sqlite"

    def run(arg):
        return subprocess.run(["./scripts/pt", "-B", "-c", worker, str(file), arg]).returncode

    assert run("first") == 73
    label = s.labels[2]
    rig.live[label] = "-"

    def restart(l):
        assert l == label and run("retry") == 0
        rig.live[l] = "12345"

    rig.repair = restart
    rig.health = lambda rev: rig.live[label] != "-"
    assert s.cycle(rig) == "CHECK_SERVICES"
    monkeypatch.setattr(s.time, "time", lambda: 10121)
    assert s.cycle(rig) == "RECEIVER_OK"
    assert s.cycle(rig) == "RECEIVER_OK"
    with sqlite3.connect(file) as db:
        assert db.execute("select * from results").fetchall() == [(1,)]
        assert db.execute("select * from pending").fetchall() == []


def test_refuse_repair_for_unloaded_service(rig):
    s.cycle(rig)
    s.cycle(rig)
    del rig.live[s.labels[0]]
    with pytest.raises(ValueError, match="SERVICE_UNLOADED"):
        s.cycle(rig)
    assert rig.events == ["drain", "stop", "start"]


@pytest.mark.parametrize("fault", ["limit", "kick_error"])
def test_restart_isolation(rig, monkeypatch, fault):
    s.cycle(rig)
    s.cycle(rig)
    first, other = s.labels[0], s.labels[2]
    rig.live[first] = rig.live[other] = "-"
    s.cycle(rig)
    if fault == "limit":
        for tick in (10121, 10242, 10363):
            rig.live[other] = "42"
            monkeypatch.setattr(s.time, "time", lambda: tick)
            s.cycle(rig)
        rig.live[other] = "-"
    else:

        def repair(label):
            if label == first:
                raise subprocess.CalledProcessError(1, "kickstart")
            rig.events.append(("repair", label))

        rig.repair = repair
    monkeypatch.setattr(s.time, "time", lambda: 10484)
    with pytest.raises(ValueError, match="RESTART_LIMIT" if fault == "limit" else "RESTART_FAILED"):
        s.cycle(rig)
    assert rig.events[-1] == ("repair", other)
    assert rig.events.count(("repair", first)) == (3 if fault == "limit" else 0)


@pytest.mark.parametrize(
    "fault", ["missing", "damaged", "expired", "replaced", "during_health", "uncertain", "paused"]
)
def test_withdrawal_during_probation(rig, monkeypatch, fault):
    assert s.cycle(rig) == "WAIT_HEALTH"
    gate = s.directory / "enabled.json"
    journal = s.directory / "transaction.json"
    plan = json.loads(gate.read_bytes())
    if fault == "during_health":
        rig.health = lambda rev: gate.unlink() is None
    elif fault == "expired":
        plan["expires"] = 10000
        s.dump(gate, plan)
    elif fault == "damaged":
        gate.write_text("{")
    elif fault == "replaced":
        plan["releases"][rev]["digest"] = "0" * 64
        s.dump(gate, plan)
    else:
        gate.unlink()
    if fault == "paused":
        marker = s.learning / "PAUSE"
        marker.touch()
        assert s.cycle(rig) == "OPERATOR_PAUSE"
        marker.unlink()
    if fault == "uncertain":
        with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
            db.execute("update jobs set state='UNCERTAIN' where slot=1")
        with pytest.raises(ValueError, match="OPEN_OR_UNCERTAIN"):
            s.cycle(rig)
        assert json.loads(journal.read_bytes())["phase"] == "ROLLBACK_PENDING"
        assert rig.events == ["drain", "stop", "start"]
        assert set(s.deployed().values()) == {b"new"}
        s.dump(gate, plan)
        with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
            db.execute("update jobs set state='RECONCILED' where slot=1")
    if fault != "during_health":
        monkeypatch.setattr(s, "head", lambda: pytest.fail("remote required after withdrawal"))
    assert s.cycle(rig) == "ROLLED_BACK_STOPPED"
    assert s.cycle(rig) == "REVIEW_REQUIRED"
    assert set(s.deployed().values()) == {b"old"}
    assert rig.events == ["drain", "stop", "start", "stop"]


def test_processing_requires_positive_readback(rig, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run

    queue = Journal(s.receiver / "receiver")
    queue.db.unlink()
    (queue.root / "active-slots.json").unlink()
    queue.root.rmdir()
    clock = [400]
    monkeypatch.setattr(s.time, "time", lambda: clock[0])
    queue.initialize(20000)
    clock[0] = 10000
    for run in (Run(123, "a" * 40, 500, 1), Run(124, rev, 700, 1)):
        queue.enqueue(run, requested=[1])
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET state='RETURNED' WHERE slot=1")
    reports = {
        role: {
            "revision": rev,
            "runs": {"123": {"status": "BLOCKED", "reason": "SCHEDULED_TEST_SOURCE_REJECTED"}},
        }
        for role in ("learning", "research")
    }
    monkeypatch.setattr(s, "latest", reports.get)
    assert s.processing_status(rev) == "PROCESSING_UNVERIFIED"
    reports["learning"]["runs"]["123"]["reason"] = "TimeoutError"
    assert s.processing_status(rev) == "PROCESSING_BLOCKED"
    reports["learning"]["runs"]["123"]["reason"] = "SCHEDULED_TEST_SOURCE_REJECTED"
    assert s.processing_status(rev) == "PROCESSING_UNVERIFIED"
    learning = reports["learning"]["runs"]
    research = reports["research"]["runs"]
    finished = {k: [dict(status="NOT_REQUESTED")] for k in "12345"}
    learning["124"] = {**finished, "1": [dict(status="ADMITTED_OFFLINE_ONLY")]}
    research["124"] = dict(status="BLOCKED", reason="SCHEDULED_TEST_SOURCE_REJECTED")
    assert s.processing_status(rev) == "PROCESSING_BLOCKED"
    del research["124"]
    assert s.processing_status(rev) == "PROCESSING_BLOCKED"
    research["124"] = {"2": [dict(status="NO_FILL")]}
    assert s.processing_status(rev) == "PROCESSING_UNVERIFIED"
    row = dict(status="RESEARCH_VERIFIED", economics_study=dict(status="UNAVAILABLE"))
    research["124"] = {**finished, "1": [row]}
    assert s.processing_status(rev) == "PROCESSING_BLOCKED"
    row["economics_study"]["status"] = "OFFLINE_VERIFIED"
    assert s.processing_status(rev) == "PROCESSING_FINISHED"
    for role, report in reports.items():
        s.record_poll(role, report)
    learning.clear()
    research.clear()
    # No final log record or controller cache survives this observation gap.
    (s.directory / "processing.json").unlink()
    assert s.processing_status(rev) == "PROCESSING_FINISHED"
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET updated=updated+1 WHERE slot=1")
    assert s.processing_status(rev) == "PROCESSING_UNVERIFIED"


@pytest.mark.parametrize(
    "status,expected",
    [
        (dict(status="O4_PENDING", due="1970-01-01T03:00:00Z"), "WAITING"),
        (dict(status="O4_PENDING", due="1970-01-01T02:00:00Z"), "BLOCKED"),
        (dict(status="WAITING_FOR_ADMISSION"), "WAITING"),
        (dict(status="SOURCE_REVIEW_BLOCKED"), "BLOCKED"),
        (dict(status="NO_CONFIRMED_RETURN", reason="UNCERTAIN"), "BLOCKED"),
        (dict(status="NO_CONFIRMED_RETURN", reason="SHADOW1_ABORT_VERIFIED:reason"), "FINISHED"),
    ],
)
def test_processing_outcomes(rig, status, expected):
    assert s.outcome({"1": [status]}, True) == expected


def _watch_setup(rig, monkeypatch, role):
    s.cycle(rig)
    s.cycle(rig)
    label = s.labels[s.roles.index(role)]
    rig.live[label] = str(s.os.getpid())
    rig.bound = lambda label: True
    rig.replace = lambda label: rig.events.append(("replace", label))
    clock = [10000]
    monkeypatch.setattr(s.time, "time", lambda: clock[0])
    output = {
        "test-slots": s.receiver / "status.json",
        "testnet": s.receiver / "log/slot3.log",
    }.get(role, s.learning / "log" / (role + ".log"))
    output.parent.mkdir(exist_ok=True)
    output.write_text("{}\n")
    s.os.utime(output, (10000, 10000))
    with s.work_section(s.receiver, role, rev):
        pass
    return clock, label, output


@pytest.mark.parametrize("role", s.roles[:4])
def test_watchdog_needs_stale_output_same_process_and_new_proof(rig, monkeypatch, role):
    clock, label, output = _watch_setup(rig, monkeypatch, role)
    for elapsed, expected in [
        (0, "RECEIVER_OK"),
        (61, "RECEIVER_OK"),
        (181, "WATCH_STALLED"),
        (300, "WATCH_STALLED"),
        (600, "WAIT_RESTART_PROOF"),
    ]:
        clock[0] = 10000 + elapsed
        assert s.cycle(rig) == expected
    assert rig.events[3:] == [("replace", label)]
    rig.live[label] = "987654"
    assert s.cycle(rig) == "WAIT_RESTART_PROOF"
    marker = s.watch_paths(s.receiver, role)[1]
    pulse = json.loads(marker.read_bytes())
    pulse.update(pid=987654, at=clock[0])
    s.dump(marker, pulse)
    assert s.cycle(rig) == "WAIT_RESTART_PROOF"
    s.os.utime(output, (clock[0], clock[0]))
    assert s.cycle(rig) == "RECEIVER_OK"


@pytest.mark.parametrize(
    "fault",
    [
        "recovered",
        "output",
        "pid",
        "pause",
        "gate",
        "changed",
        "uncertain",
        "demo",
        "active",
        "lock",
        "missing",
        "limit",
        "revoked_late",
    ],
)
def test_stall_veto(rig, monkeypatch, fault):
    role = "research"
    clock, label, output = _watch_setup(rig, monkeypatch, role)
    clock[0] += 180
    assert s.cycle(rig) == "WATCH_STALLED"
    clock[0] += 120
    marker = s.watch_paths(s.receiver, role)[1]
    gate = s.directory / "enabled.json"
    if fault == "recovered":
        with s.work_section(s.receiver, role, rev):
            pass
    if fault == "output":
        s.os.utime(output, (clock[0], clock[0]))
    if fault == "pid":
        rig.live[label] = "99999"
    if fault == "pause":
        (s.learning / "PAUSE").touch()
    if fault == "gate":
        gate.unlink()
    if fault == "revoked_late":
        rig.bound = lambda label: gate.unlink() is None
    if fault == "changed":
        rig.bound = lambda label: False
    if fault in ("uncertain", "demo"):
        with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
            if fault == "uncertain":
                db.execute("update jobs set state='UNCERTAIN' where slot=1")
            else:
                db.execute("create table slot_plans_v1(state text)")
                db.execute("insert into slot_plans_v1 values ('STARTING')")
    if fault == "active":
        with s.work_section(s.receiver, role, rev, safe=lambda: False):
            assert not marker.exists()
            s.cycle(rig)
        assert not marker.exists()
    if fault == "lock":
        with s.watch_paths(s.receiver, role)[0].open("rb") as handle:
            s.fcntl.flock(handle, s.fcntl.LOCK_EX)
            with pytest.raises(ValueError, match="WATCH_UNVERIFIED"):
                s.cycle(rig)
        assert rig.events[3:] == []
        return
    if fault == "missing":
        marker.unlink()
    if fault == "limit":
        path = s.directory / "retries.json"
        state = json.loads(path.read_bytes())
        state[label]["attempts"] = [9600, 9800, 9950]
        s.dump(path, state)
    if fault in ("changed", "uncertain", "demo", "limit", "revoked_late"):
        with pytest.raises(
            ValueError,
            match={
                "changed": "WORKER_CHANGED",
                "uncertain": "OPEN_OR_UNCERTAIN",
                "demo": "DEMO_UNFINISHED",
                "limit": "RESTART_LIMIT",
                "revoked_late": "WATCH_UNVERIFIED",
            }[fault],
        ):
            s.cycle(rig)
    else:
        s.cycle(rig)
    assert rig.events[3:] == []


def test_stopped_research_process_recovers_pending_input(rig, monkeypatch):
    import signal
    import time
    from types import SimpleNamespace
    from contextlib import ExitStack

    s.cycle(rig)
    s.cycle(rig)
    label = s.labels[2]
    base = s.receiver
    output = s.learning / "log/research.log"
    output.parent.mkdir()
    child_code = """
import sys,sqlite3,time,os
from pathlib import Path
from scripts.ops import admit_scheduled_learning_v1 as a
from scripts.ops.autonomy_control_v1 import steuerung
from types import SimpleNamespace
stamp=int(sys.argv[3])
steuerung.time=SimpleNamespace(time=lambda:stamp)
a.BASE=Path(sys.argv[1])
a._require_current_receiver=lambda rev:None
a.review.prepare=lambda *args:dict(available_run_ids=[124])
def consume(*args,**kwargs):
    with sqlite3.connect(a.BASE/'probe.sqlite') as db:
        db.execute('insert into results select id from inputs')
        db.execute('delete from inputs')
    return {}
a._series=consume
a.poll(sys.argv[2],research=True,supervised=True)
print(os.getpid(),flush=True)
os.utime(1,(stamp,stamp))
time.sleep(60)
"""
    with sqlite3.connect(base / "probe.sqlite") as db, ExitStack() as stack:
        db.execute("create table inputs(id integer)")
        db.execute("create table results(id integer)")
        children = []

        def start():
            child = subprocess.Popen(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    child_code,
                    str(base),
                    rev,
                    "10301" if children else "10000",
                ],
                stdout=stack.enter_context(output.open("a")),
            )
            stack.callback(child.wait, timeout=10)
            stack.callback(child.kill)
            children.append(child)
            rig.live[label] = str(child.pid)

        def ready():
            until = time.monotonic() + 15
            while (
                str(children[-1].pid) not in output.read_text().splitlines()
                or output.stat().st_mtime > 10301
            ):
                assert children[-1].poll() is None and time.monotonic() < until
                time.sleep(0.02)

        start()
        ready()
        first = children[0]
        first.send_signal(signal.SIGSTOP)
        assert s.os.WIFSTOPPED(s.os.waitpid(first.pid, s.os.WUNTRACED)[1])
        db.execute("insert into inputs values(73)")
        db.commit()
        now = 10000
        clock = [now + 181]
        monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda: clock[0]))
        rig.bound = lambda l: l == label

        def adapter(*args):
            assert args == ("launchctl", "kickstart", "-k", "-p", s.domain + "/" + label)
            first.kill()
            first.wait(timeout=10)
            start()

        monkeypatch.setattr(s, "command", adapter)
        rig.replace = s.Launch().replace
        assert s.cycle(rig) == "WATCH_STALLED"
        clock[0] = now + 301
        assert s.cycle(rig) == "WAIT_RESTART_PROOF"
        ready()
        assert len(children) == 2 and children[1].pid != first.pid
        assert db.execute("select * from results").fetchall() == [(73,)]
        assert db.execute("select * from inputs").fetchall() == []
        clock[0] = now + 302
        assert s.cycle(rig) == "RECEIVER_OK"
        assert s.cycle(rig) == "RECEIVER_OK"
        assert len(children) == 2


def test_queue_does_not_authorize_switch_but_can_resume(rig, monkeypatch):
    clock, label, _ = _watch_setup(rig, monkeypatch, "test-slots")
    with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
        db.execute("update jobs set state='QUEUED' where slot=1")
        db.execute("create table slot_plans_v1(state text)")
        db.execute("insert into slot_plans_v1 values ('QUEUED')")
    with pytest.raises(ValueError, match="OPEN_OR_UNCERTAIN"):
        s.idle()
    clock[0] += 181
    assert s.cycle(rig) == "WATCH_STALLED"
    clock[0] += 121
    assert s.cycle(rig) == "WAIT_RESTART_PROOF"
    assert rig.events[3:] == [("replace", label)]
    with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
        assert db.execute("select state from slot_plans_v1").fetchone() == ("QUEUED",)
        assert db.execute("select state from jobs where slot=1").fetchone() == ("QUEUED",)


@pytest.mark.parametrize(
    "role,phase",
    [
        *((role, "preflight") for role in s.roles[:4]),
        ("test-slots", "enqueue"),
        ("test-slots", "committed"),
        ("learning", "review"),
        ("research", "review"),
        ("testnet", "plan_scan"),
        ("testnet", "handoff_readback"),
        ("research", "study_compute"),
        ("research", "study_readback"),
        ("research", "ols_training"),
    ],
)
def test_stop_inside_section(rig, monkeypatch, role, phase):
    import signal
    import time
    from contextlib import ExitStack
    from scripts.ops.scheduled_test_slots_v1 import journal

    clock, label, output = _watch_setup(rig, monkeypatch, role)
    queue = s.receiver / "receiver"
    db = queue / "jobs.sqlite"
    db.unlink()
    with sqlite3.connect(db) as c:
        c.executescript(journal.SCHEMA)
        c.execute("insert into host values(?,?,?)", (str(queue), 9000, 3600))
    code = """
import sys,os,signal,time,json
from pathlib import Path
from types import SimpleNamespace
from scripts.ops.autonomy_control_v1 import steuerung as s
from scripts.ops.scheduled_test_slots_v1 import journal,testnet,manual,__main__ as cli
from scripts.ops import admit_scheduled_learning_v1 as a
base,role,phase,rev,out,attempt=sys.argv[1:]
base=Path(base)
stamp=10000 if attempt=='0' else 10301
s.time=journal.time=cli.time=SimpleNamespace(time=lambda:stamp)
q=journal.Journal(base/'receiver')
def freeze():
    if attempt=='0':
        os.kill(os.getpid(),signal.SIGSTOP)
if role=='test-slots':
    run=journal.Run(124,rev,9500,1)
    original=q._enqueue if phase=='enqueue' else q.enqueue
    def intercepted(*args,**kwargs):
        result=original(*args,**kwargs)
        freeze()
        return result
    if phase=='enqueue':q._enqueue=intercepted
    else:q.enqueue=intercepted
    journal.Run.from_github=lambda *args:run
    cli.checked_run=lambda *args,**kwargs:run
    cli.requested_slots=lambda *args:list(journal.ALL_SLOTS)
    cli.clean_revision=lambda *args:freeze() if phase=="preflight" else None
    cli.github=lambda path:dict(commit=dict(sha=rev),workflow_runs=[dict(head_sha=rev,display_title=journal.FIVE_SLOT_TITLE)])
    manual.BASE=base
    manual.pending=lambda *args:[]
    with cli.BackgroundSlots() as pool:
        workers=SimpleNamespace(workers=pool,schedule=lambda *args:{})
        cli.poll(q,rev,workers=workers)
elif phase=='handoff_readback':
    run=journal.Run(124,rev,9500,1)
    testnet.time=s.time
    if attempt=='0':
        q.enqueue(run,requested=[3])
        row=testnet._transition(q,run,q.plan(run),"WAIT_START")
        testnet._transition(q,run,row,"STARTING",binding=dict(start="a"*64))
    def no_host(*args):
        (base/"forbidden-host").touch()
        raise AssertionError
    testnet._run_host=no_host
    original=testnet.archive.read
    def read(path):
        freeze()
        return original(path)
    testnet.archive.read=read
    with s.work_section(base,role,rev):
        result=testnet.tick(q,rev,base/'unused')
        assert result[124]["status"]=="BLOCKED" and q.plan(run)["state"]=="STARTING"
        assert not (base/"forbidden-host").exists()
elif phase in ("study_compute","study_readback"):
    from scripts.ops import scheduled_learning_economics_v1 as bridge
    run=journal.Run(124,rev,9500,1)
    store=base/'study-store'
    store.mkdir(exist_ok=True)
    bridge._paths=lambda *a:None
    bridge._batch=lambda *a:dict(slot=1,session=run.session(1),revision=rev,attempt=1,keys=["0"],
        created=9500,completed=9550,instrument="test",rows=[dict(case=run.session(1),
        experiment="a"*64,learning_digest="b"*64,source="one",scope=dict(config="same",currency="USDT"),
        label=dict(age_seconds=1,correct=1))])
    original=bridge._result if phase=="study_compute" else bridge.verify_receipt
    def interrupted(*args,**kwargs):
        freeze()
        return original(*args,**kwargs)
    if phase=="study_compute":bridge._result=interrupted
    else:bridge.verify_receipt=interrupted
    path=store/run.session(1)/bridge.NAME
    prior=path.read_bytes() if path.exists() else None
    with s.work_section(base,role,rev):
        result=bridge.supplement(base,store,None,run,1,dict(review_key="0"),[dict(status="RESEARCH_VERIFIED")])
        assert result["status"]=="OFFLINE_VERIFIED"
        assert (prior is not None)==(phase=="study_readback")
        assert prior is None or prior==path.read_bytes()
elif phase=="ols_training":
    import pytest
    from tests.ops.test_scheduled_shadow_original_v1 import _case,future
    mp=pytest.MonkeyPatch()
    root=base/"forecast"
    model_root=root/"market-research-v1"
    fit=base/"fit.json"
    if attempt=="0":
        original=future._train
        def train(base,request,key,at):
            fit.write_text(json.dumps([request,key,at]))
            return original(base,request,key,at)
        future._train=train
        append=future.ols._append
        def interrupt(path,value):
            if path.name=="model_receipt.json":freeze()
            append(path,value)
        future.ols._append=interrupt
        with s.work_section(base,role,rev):
            for day in range(1,7):future._settle(*_case(root,mp,day))
    else:
        saved=list((model_root/'models/models').glob("*.json"))
        assert len(saved)==1
        before=saved[0].read_bytes()
        with s.work_section(base,role,rev):
            ref=future._train(model_root,*json.loads(fit.read_text()))
        assert ref==saved[0].stem and before==saved[0].read_bytes()
        assert len(list((model_root/"versions").glob("*.json")))==1
        assert future._settle(*_case(root,mp,7,4))["model"]==ref
elif role=='testnet':
    if phase=="preflight":testnet.require_nonlive_write_paths_v1=lambda *args:freeze()
    testnet.has_plans=lambda db:freeze() or False
    with s.work_section(base,role,rev):
        assert testnet.tick(q,rev,base/'unused')=={}
else:
    a.BASE=base
    a._require_current_receiver=lambda *args:freeze() if phase=="preflight" else None
    a.checked_run=lambda *args:freeze() or 124
    def review(*args):
        return dict(available_run_ids=[124],slots={str(k):dict(status='NOT_REQUESTED') for k in (1,2,4,5)})
    a.review.prepare=review
    result=a.poll(rev,supervised=True,research=role=='research')
    assert set(result['runs'][124])==set('1245'),result
Path(out).write_text(str(os.getpid()))
os.utime(out,(stamp,stamp))
time.sleep(60)
"""
    with ExitStack() as stack:
        children = []

        def start():
            child = subprocess.Popen(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    code,
                    str(s.receiver),
                    role,
                    phase,
                    rev,
                    str(output),
                    str(len(children)),
                ]
            )
            stack.callback(child.wait, timeout=10)
            stack.callback(child.kill)
            children.append(child)
            rig.live[label] = str(child.pid)

        start()
        first = children[0]
        deadline = time.monotonic() + 25
        while True:
            pid, status = s.os.waitpid(first.pid, s.os.WNOHANG | s.os.WUNTRACED)
            if pid:
                assert s.os.WIFSTOPPED(status)
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        marker = s.watch_paths(s.receiver, role)[1]
        assert json.loads(marker.read_bytes())["phase"] == (
            "enqueue" if phase == "committed" else phase
        )
        with sqlite3.connect(db) as c:
            assert c.execute("select count(*) from runs").fetchone() == (
                int(phase in ("committed", "handoff_readback")),
            )

        def replace(target):
            assert target == label
            assert json.loads(marker.read_bytes())["withdrawn"]
            first.kill()
            first.wait(timeout=10)
            start()

        rig.replace = replace
        clock[0] = 10181
        assert s.cycle(rig) == "WATCH_STALLED"
        clock[0] = 10301
        assert s.cycle(rig) == "WAIT_RESTART_PROOF"
        deadline = time.monotonic() + 25
        while output.read_text() != str(children[-1].pid) or output.stat().st_mtime != 10301:
            assert children[-1].poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        assert len(children) == 2
        clock[0] += 1
        assert s.cycle(rig) == (
            "WAIT_HANDOFF_RECONCILIATION" if phase == "handoff_readback" else "RECEIVER_OK"
        )
        assert "phase" not in json.loads(marker.read_bytes())
        with sqlite3.connect(db) as c:
            assert c.execute("pragma integrity_check").fetchall() == [("ok",)]
            if role == "test-slots":
                assert c.execute("select run,state from slot_plans_v1").fetchall() == [
                    (124, "QUEUED")
                ]
                assert c.execute("select id from runs").fetchall() == [(124,)]
                assert c.execute("select slot,state from jobs order by slot").fetchall() == [
                    (i, "QUEUED") for i in (1, 2, 4, 5)
                ]
            elif phase == "handoff_readback":
                assert c.execute("select state from slot_plans_v1").fetchall() == [("STARTING",)]
                assert not (s.receiver / "forbidden-host").exists()
            else:
                assert c.execute("select count(*) from jobs").fetchone() == (0,)


def test_late_worker_cannot_write_after_transport_timeout(rig, monkeypatch):
    clock, label, _ = _watch_setup(rig, monkeypatch, "research")

    def timeout(target):
        assert target == label
        raise subprocess.TimeoutExpired("launchctl", 30)

    rig.replace = timeout
    with pytest.raises(s.PhaseOwnershipLost):
        with s.work_section(s.receiver, "research", rev):
            with s.replay_point("review"):
                clock[0] += 181
                assert s.cycle(rig) == "WATCH_STALLED"
                clock[0] += 121
                with pytest.raises(ValueError, match="WATCH_UNVERIFIED"):
                    s.cycle(rig)
            pytest.fail("late worker entered a write")
    assert s.cycle(rig) == "WAIT_RESTART_PROOF"


@pytest.mark.parametrize(
    "fault",
    ["pause", "active", "changed_pid", "revoked", "other_slot", "uncertain", "demo", "resumed"],
)
def test_protected_restart_veto(rig, monkeypatch, fault):
    clock, label, _ = _watch_setup(rig, monkeypatch, "test-slots")
    marker = s.watch_paths(s.receiver, "test-slots")[1]
    with s.work_section(s.receiver, "test-slots", rev, safe=lambda: fault != "active"):
        with s.replay_point("enqueue"):
            assert marker.exists() == (fault != "active")
            clock[0] += 181
            s.cycle(rig)
            if fault == "pause":
                (s.receiver / "PAUSE").touch()
            if fault == "changed_pid":
                rig.live[label] = "987654"
            if fault == "revoked":
                (s.directory / "enabled.json").unlink()
            if fault in ("uncertain", "demo"):
                with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
                    if fault == "uncertain":
                        db.execute("update jobs set state='UNCERTAIN' where slot=1")
                    else:
                        db.execute("create table slot_plans_v1(state text)")
                        db.execute("insert into slot_plans_v1 values ('STARTING')")
            clock[0] += 121
            if fault == "other_slot":
                with (s.receiver / "receiver/slot-1.lock").open("ab") as slot:
                    s.fcntl.flock(slot, s.fcntl.LOCK_EX)
                    with pytest.raises(ValueError, match="WATCH_UNVERIFIED"):
                        s.cycle(rig)
            elif fault in ("uncertain", "demo"):
                with pytest.raises(ValueError, match="OPEN_OR_UNCERTAIN|DEMO_UNFINISHED"):
                    s.cycle(rig)
            elif fault != "resumed":
                s.cycle(rig)
        assert not marker.exists()
        if fault == "resumed":
            s.cycle(rig)
    assert rig.events[3:] == []


def test_unlisted_write_and_stale_owner_never_allow_restart(rig, monkeypatch):
    clock, _, _ = _watch_setup(rig, monkeypatch, "learning")
    marker = s.watch_paths(s.receiver, "learning")[1]
    with s.work_section(s.receiver, "learning", rev):
        with pytest.raises(ValueError, match="UNSAFE_PHASE"):
            with s.replay_point("handoff"):
                pytest.fail()
        with s.replay_point("admission_readback"):
            stale = marker.read_bytes()
    s.save(marker, stale)
    clock[0] += 181
    assert s.cycle(rig) == "WATCH_STALLED"
    clock[0] += 120
    with pytest.raises(ValueError, match="PHASE_OWNER_GONE"):
        s.cycle(rig)
    assert rig.events[3:] == []


@pytest.mark.parametrize("change", ["binding", "source", "state", "duplicate"])
def test_handoff_requires_original_still_pending(rig, monkeypatch, change):
    from scripts.ops.scheduled_test_slots_v1 import journal

    clock, label, _ = _watch_setup(rig, monkeypatch, "testnet")
    root = s.receiver / "receiver"
    db = root / "jobs.sqlite"
    db.unlink()
    with sqlite3.connect(db) as c:
        c.executescript(journal.SCHEMA)
        c.execute("insert into host values(?,?,?)", (str(root), 9000, 3600))
    run = journal.Run(124, rev, 9500, 1)
    q = journal.Journal(root)
    q.enqueue(run, requested=[3])
    with q.transaction() as c:
        c.execute(
            "update slot_plans_v1 set state='STARTING',binding=?",
            (json.dumps(dict(start="a" * 64)),),
        )
    row = q.plan(run)
    with (root / "slot-3.lock").open("ab") as lock, s.work_section(s.receiver, "testnet", rev):
        s.fcntl.flock(lock, s.fcntl.LOCK_EX)
        with s.replay_point("handoff_readback", demo_lock=lock, handoff=(run, row)):
            clock[0] += 181
            assert s.cycle(rig) == "WATCH_STALLED"
            if change == "duplicate":
                q.enqueue(journal.Run(125, rev, 9501, 1), requested=[3])
            with q.transaction() as c:
                if change == "binding":
                    c.execute(
                        "update slot_plans_v1 set binding=?", (json.dumps(dict(start="b" * 64)),)
                    )
                if change == "source":
                    c.execute(
                        "update runs set source=?",
                        (journal.Run(124, "a" * 40, 9500, 1).identity(),),
                    )
                if change == "state":
                    c.execute("update slot_plans_v1 set state='RETURNED'")
                if change == "duplicate":
                    c.execute("update slot_plans_v1 set state='STARTING'")
            clock[0] += 121
            with pytest.raises(ValueError, match="HANDOFF_COUNT|HANDOFF_CHANGED"):
                s.cycle(rig)
    assert ("replace", label) not in rig.events


def test_boot_requires_new_worker_and_output_per_role(rig, monkeypatch):
    clock, label, _ = _watch_setup(rig, monkeypatch, "research")
    assert s.cycle(rig) == "RECEIVER_OK"
    retries = s.directory / "retries.json"
    old = json.loads(s.private(retries))
    old[label].update(attempts=[clock[0]], suspect={"at": 1}, replacing={"pid": rig.live[label]})
    s.dump(retries, old)
    monkeypatch.setattr(s, "boot_session", lambda: "new-test-boot")
    clock[0] += 200
    assert s.cycle(rig) == "WAIT_BOOT_PROOF"
    state = json.loads(s.private(retries))
    assert state[label]["attempts"] == [10000]
    assert "replacing" not in state[label] and "suspect" not in state[label]
    assert all(state[l]["cold"] for l in s.labels[:4])
    rig.live[label] = "-"
    clock[0] += 119
    assert s.cycle(rig) == "WAIT_BOOT_PROOF"
    assert not rig.events[3:]
    clock[0] += 2
    assert s.cycle(rig) == "WAIT_BOOT_PROOF"
    assert rig.events[3:] == [("repair", label)]
    for role, service in zip(s.roles[:4], s.labels[:4]):
        rig.live[service] = str(s.os.getpid())
        output = {
            "test-slots": s.receiver / "status.json",
            "testnet": s.receiver / "log/slot3.log",
        }.get(role, s.learning / "log" / (role + ".log"))
        output.parent.mkdir(exist_ok=True)
        output.write_text("prior boot")
        s.os.utime(output, (clock[0] - 70, clock[0] - 70))
        with s.work_section(s.receiver, role, rev):
            pass
        assert s.cycle(rig) == "WAIT_BOOT_PROOF"
        assert json.loads(s.private(retries))[service]["cold"]
        output.write_text("new")
        s.os.utime(output, (10000, 10000))
        assert s.cycle(rig) == "WAIT_BOOT_PROOF"
        s.os.utime(output, (clock[0], clock[0]))
    assert s.cycle(rig) == "RECEIVER_OK"
    assert rig.events[3:] == [("repair", label)]


@pytest.mark.parametrize("event", ["pause", "disabled", "expired", "broken", "multiple"])
def test_cold_start_preserves_veto_and_journal(rig, monkeypatch, event):
    _, label, _ = _watch_setup(rig, monkeypatch, "learning")
    assert s.cycle(rig) == "RECEIVER_OK"
    monkeypatch.setattr(s, "boot_session", lambda: "new-test-boot")
    db = s.receiver / "receiver/jobs.sqlite"
    path = s.directory / "retries.json"
    before = path.read_bytes()
    if event == "pause":
        (s.learning / "PAUSE").touch()
    if event == "disabled":
        del rig.live[label]
    if event == "expired":
        monkeypatch.setattr(s.time, "time", lambda: 50100)
    if event == "broken":
        db.write_bytes(b"not sqlite")
    if event == "multiple":
        with sqlite3.connect(db) as conn:
            conn.execute("create table slot_plans_v1(run integer,state text)")
            conn.executemany("insert into slot_plans_v1 values(?,'STARTING')", [(123,), (124,)])
    original = db.read_bytes()
    if event == "pause":
        assert s.cycle(rig) == "OPERATOR_PAUSE"
    elif event == "broken":
        with pytest.raises(sqlite3.DatabaseError):
            s.cycle(rig)
    else:
        with pytest.raises(
            ValueError,
            match={
                "multiple": "HANDOFF_COUNT",
                "disabled": "SERVICE_UNLOADED",
                "expired": "NO_CURRENT_APPROVAL",
            }[event],
        ):
            s.cycle(rig)
    assert db.read_bytes() == original and path.read_bytes() == before
    assert not rig.events[3:]


def test_unconfirmed_worker_exit_never_starts_a_second_writer(rig, monkeypatch):
    clock, label, output = _watch_setup(rig, monkeypatch, "research")
    with pytest.raises(s.PhaseOwnershipLost):
        with s.work_section(s.receiver, "research", rev):
            with s.replay_point("review"):
                clock[0] += 181
                assert s.cycle(rig) == "WATCH_STALLED"
                clock[0] += 121
                assert s.cycle(rig) == "WAIT_RESTART_PROOF"
                for delta in (181, 121, 3601):
                    clock[0] += delta
                    assert s.cycle(rig) == "WAIT_RESTART_PROOF"
                assert rig.events[3:] == [("replace", label)]
    rig.live[label] = "99887"
    marker = s.watch_paths(s.receiver, "research")[1]
    s.dump(marker, dict(s.pulse("research", rev), pid=99887))
    assert s.cycle(rig) == "WAIT_RESTART_PROOF"
    s.os.utime(output, (clock[0], clock[0]))
    assert s.cycle(rig) == "RECEIVER_OK"


@pytest.mark.parametrize("role", ["learning", "research"])
def test_claim_cannot_override_requested_demo_or_original_session(rig, role):
    fact = dict(states={"3": ("WAIT_START", "slot3-demo-scheduled-124")})
    for status in ("NOT_REQUESTED", "TESTNET_DIAGNOSTIC", "EXPIRED"):
        assert s.bound_outcome(fact, {"3": [dict(status=status)]}, role == "research") == "BLOCKED"
    fact["states"]["3"] = ("EXPIRED", "slot3-demo-scheduled-124")
    assert (
        s.bound_outcome(
            fact, {"3": [dict(status="EXPIRED", session="foreign")]}, role == "research"
        )
        == "BLOCKED"
    )
    assert s.bound_outcome(fact, {"3": [dict(status="EXPIRED")]}, role == "research") == "FINISHED"


@pytest.mark.parametrize("progress", ["PROCESSING_ACTIVE", "PROCESSING_WAITING"])
def test_start_accepts_verified_work_and_keeps_supervising(rig, monkeypatch, progress):
    assert s.cycle(rig) == "WAIT_HEALTH"
    rig.processing = progress
    assert s.cycle(rig) == "ACCEPTED"
    rig.live[s.labels[2]] = "-"
    rig.ok = False
    monkeypatch.setattr(s.time, "time", lambda: 10401)
    assert s.cycle(rig) == "CHECK_SERVICES"
    assert rig.events[3:] == [("repair", s.labels[2])]
    assert json.loads(s.private(s.directory / "transaction.json"))["phase"] == "ACCEPTED"


def test_contended_host_budget_preserves_both_reservations(rig, monkeypatch):
    s.cycle(rig)
    assert s.cycle(rig) == "ACCEPTED"
    rig.live[s.labels[2]] = "-"
    path = s.directory / "retries.json"
    with (s.directory / "host-budget.lock").open("ab") as lock:
        s.fcntl.flock(lock, s.fcntl.LOCK_EX)
        before = json.loads(s.private(path))
        monkeypatch.setattr(s.time, "time", lambda: 10121)
        assert s.cycle(rig) == "HOST_BUDGET_BUSY"
        assert rig.events[3:] == [("repair", s.labels[2])]
        assert json.loads(s.private(path)) == before
        before[s.labels[3]]["attempts"] = [10121]
        s.dump(path, before)
    rig.live[s.labels[2]] = "26"
    assert s.cycle(rig) == "RECEIVER_OK"
    restored = json.loads(s.private(path))
    assert all(restored[label]["attempts"] == [10121] for label in s.labels[2:4])
    assert not (s.directory / "independent-retries.json").exists()


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("started", [False, True, "legacy_core"])
def test_transfer_to_native_research(rig, monkeypatch, started):
    from types import SimpleNamespace
    from scripts.ops.scheduled_test_slots_v1 import journal
    from tests.ops import test_scheduled_learning_research_v1 as native
    from scripts.ops import admit_scheduled_learning_v1 as a
    from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1
    from src.experiments import research_public_spread_return_v1 as public
    import time

    run = native.inputs.RUN
    q = journal.Journal(s.receiver / "receiver")
    q.db.unlink()
    with sqlite3.connect(q.db) as db:
        db.executescript(journal.SCHEMA)
        db.execute("INSERT INTO host VALUES(?,?,?)", (str(q.root), run.created - 1, 3600))
    monkeypatch.setattr(journal, "time", SimpleNamespace(time=lambda: run.created + 1))
    q.enqueue(run, requested=[1])
    with q.transaction() as db:
        db.execute(
            "UPDATE jobs SET state=CASE WHEN slot=1 THEN 'RETURNED' ELSE 'NOT_REQUESTED' END"
        )
    monkeypatch.setattr(a, "BASE", s.receiver)
    monkeypatch.setattr(a, "STORE", s.learning)
    now = [a._stamp(native.inputs.END) - 600]
    monkeypatch.setattr(a, "time", SimpleNamespace(time=lambda: now[0]))

    def source(number, sha):
        assert number == run.id and sha == run.sha
        return run

    monkeypatch.setattr(a, "checked_run", source)
    row = native.inputs.shadow_case(1, monkeypatch)
    row["status"] = "O4_PENDING"

    def prepare(base, revision, approval, original=None):
        if original is None:
            return dict(available_run_ids=[run.id])
        assert original == run and revision == run.sha
        return dict(slots={**{k: dict(status="NOT_REQUESTED") for k in "2345"}, "1": row})

    monkeypatch.setattr(a.review, "prepare", prepare)
    checks = []
    monkeypatch.setattr(a, "_require_current_receiver", checks.append)
    report = a.poll(run.sha, supervised=True)
    assert report["runs"][run.id]["1"][0]["status"] == "O4_PENDING"
    if started:
        now[0] += 630
        monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda: 10060))
        monkeypatch.setattr(time, "time", lambda: time.time_ns() / 1e9)
        row, root = native.prepare(1, monkeypatch)
        store = native.research.publish_v1

        class Interrupt(BaseException):
            pass

        def stop_after_job(path, value):
            store(path, value)
            if path.parent.name == "jobs":
                raise Interrupt()

        with monkeypatch.context() as fault:
            if started == "legacy_core":

                def stop_before_job(*args):
                    raise Interrupt()

                fault.setattr(native.research, "_dataset", stop_before_job)
            else:
                fault.setattr(native.research, "publish_v1", stop_after_job)
            with s.work_section(s.receiver, "research", run.sha), pytest.raises(Interrupt):
                a._slot(run, 1, row, research=True)
        if started == "legacy_core":
            assert not list((root / "research/jobs").glob("*.json"))
            (root / "research/experiment-origin.json").unlink()
        else:
            (job,) = (root / "research/jobs").glob("*.json")
            before = job.read_bytes()
    rig.drain = lambda: s.transfer(
        run.sha,
        {
            run.id: dict(
                revision=run.sha,
                states={k: ("RETURNED" if k == "1" else "NOT_REQUESTED") for k in "12345"},
            )
        },
    )
    assert s.cycle(rig) == "WAIT_HEALTH"
    assert s.cycle(rig) == "ACCEPTED"
    if not started:
        assert a.poll(rev, supervised=True)["runs"] == report["runs"]
        now[0] += 630
        with s.work_section(s.receiver, "learning", rev):
            row, root = native.prepare(1, monkeypatch)
    monkeypatch.setattr(a, "_require_current_receiver", checks.append)
    monkeypatch.setattr(
        native.research.scheduled,
        "inspect_code_provenance_v1",
        lambda root: CanonicalCodeProvenanceV1(rev, "CLEAN"),
    )
    monkeypatch.setattr(time, "time", lambda: time.time_ns() / 1e9)
    monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda: 10060))
    completed = set()
    with monkeypatch.context() as interrupted:

        def fail_receipt(*args):
            raise OSError("interrupted receipt")

        interrupted.setattr(s, "record_poll", fail_receipt)
        with pytest.raises(OSError, match="interrupted receipt"):
            a.poll(rev, supervised=True, completed=completed)
        assert not completed
    for _ in range(2):
        result = a.poll(rev, supervised=True, completed=completed)["runs"][run.id]["1"][0]
        assert result["status"] == "ADMITTED_OFFLINE_ONLY", result
        with s.work_section(s.receiver, "research", rev):
            (result,) = a._slot(run, 1, row, research=True)
        assert result["status"] == "RESEARCH_VERIFIED", result
        monkeypatch.setattr(public, "_fetch_quote", lambda *args: pytest.fail("second quote"))
        completed.clear()
    assert checks[0] == run.sha and set(checks[1:]) == {rev}
    (job,) = (root / "research/jobs").glob("*.json")
    assert a.read_v1(job)["code_sha"] == (run.sha if started else rev)
    if started:
        if started is True:
            assert job.read_bytes() == before
        assert (
            len(list((root / "research/core").glob("*/canonical_experiment_memory_record_v1.json")))
            == 1
        )
        resume = a.read_v1(root / "research/resumptions" / (rev + ".json"))
        assert resume["experiment"] == run.sha and resume["executor"] == rev
        from src.experiments.scheduled_learning_continuation_v1 import _sample

        sample = _sample(root / "research")
        with s.work_section(s.receiver, "research", rev):
            assert a._review_origin(root / "research", run, sample)
            with pytest.raises(ValueError, match="RESEARCH_ORIGIN_CHANGED"):
                s.verified_origin(s.receiver, run, "8" * 40)
            resume_file = root / "research/resumptions" / (rev + ".json")
            saved = resume_file.read_bytes()
            resume_file.unlink()
            a.publish_v1(resume_file, dict(resume, job="0" * 64))
            with pytest.raises(ValueError, match="RESEARCH_RESUME_CHANGED"):
                a._review_origin(root / "research", run, sample)
            resume_file.write_bytes(saved)
        # A relabelled old job must fail before a second memory can be created.
        with monkeypatch.context() as drift:
            read = native.research.read_v1

            def relabel(path):
                data = read(path)
                return dict(data, code_sha=rev) if path == job else data

            drift.setattr(native.research, "read_v1", relabel)
            with s.work_section(s.receiver, "research", rev):
                (result,) = a._slot(run, 1, row, research=True)
            assert result["reason"] == "RESEARCH_ORIGIN_CHANGED"
            assert (
                len(
                    list(
                        (root / "research/core").glob(
                            "*/canonical_experiment_memory_record_v1.json"
                        )
                    )
                )
                == 1
            )
    assert a.read_v1(root / "admitted.json")["binding"]["run"] == run.identity()
    assert len(list((root / "research/completed").glob("*.json"))) == 1
    assert not a.read_v1(root / "research/chain.json")["productive_apply_authorized"]
    with q.transaction() as db:
        db.execute("UPDATE jobs SET updated=updated+1 WHERE slot=1")
    with pytest.raises(ValueError, match="CONTINUATION_CHANGED"):
        a.poll(rev, supervised=True)

    # A bad inherited binding must not veto an unrelated current run.
    other = journal.Run(run.id + 1, rev, run.created, 1)
    q.enqueue(other, requested=[3])
    monkeypatch.setattr(
        a.review, "prepare", lambda *args: dict(available_run_ids=[run.id, other.id])
    )
    calls = []

    def series(sha, number, **kwargs):
        calls.append((sha, number))
        return {"3": [dict(status="WAIT_START")]}

    monkeypatch.setattr(a, "_series", series)
    out = a.poll(rev, supervised=True)["runs"]
    assert out[run.id]["reason"] == "CONTINUATION_CHANGED"
    assert calls == [(rev, other.id)]


def test_stale_receiver_expires_only_unstarted_work(rig, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1 import __main__ as cli, journal

    q = journal.Journal(s.receiver / "receiver")
    q.db.unlink()
    with sqlite3.connect(q.db) as db:
        db.executescript(journal.SCHEMA)
        db.execute("INSERT INTO host VALUES(?,?,?)", (str(q.root), 9999, 60))
    run = journal.Run(123, rev, 10000, 1)
    q.enqueue(run, requested=[1, 2, 3])
    with q.transaction() as db:
        db.execute("UPDATE jobs SET state='PREPARING' WHERE slot=2")
        db.execute("UPDATE slot_plans_v1 SET state='STARTING'")
    monkeypatch.setattr(cli.manual, "BASE", s.receiver)
    monkeypatch.setattr(cli, "clean_revision", lambda _: None)
    monkeypatch.setattr(cli, "github", lambda _: dict(commit=dict(sha="a" * 40)))
    with cli.BackgroundSlots() as pool:
        for tick, expected in [(10059, "QUEUED"), (10060, "EXPIRED")]:
            monkeypatch.setattr(s.time, "time", lambda: tick)
            with pytest.raises(ValueError, match="MAIN_REVISION_MISMATCH"):
                cli.poll(q, rev, workers=pool)
            assert q.job(run, 1)["state"] == expected
            assert q.job(run, 2)["state"] == "PREPARING"
            with q.transaction() as db:
                assert db.execute("select state from slot_plans_v1").fetchone()[0] == "STARTING"


def test_delivery_gap_survives_new_release_and_failed_readback(tmp_path, monkeypatch):
    from datetime import datetime, timezone, timedelta
    from types import SimpleNamespace
    from scripts.ops.autonomy_control_v1 import lieferkontrolle as monitor

    home = tmp_path / "scheduled-test-slots-v1"
    start = datetime(2026, 1, 1, 19, tzinfo=timezone.utc)
    now = start
    response = {}

    def check(command, **kwargs):
        assert command[command.index("--since") + 1] == str(now.date() - timedelta(days=30))
        return SimpleNamespace(returncode=0, stdout=json.dumps(response))

    monkeypatch.setattr(monitor, "subprocess", SimpleNamespace(run=check))
    monkeypatch.setattr(monitor, "datetime", SimpleNamespace(now=lambda tz: now))
    monkeypatch.setattr(monitor, "read_logs", lambda out: None)

    def observe(revision, *, outage=False):
        root = home / "verification" / revision
        root.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(monitor, "ROOT", root)
        monkeypatch.setattr(monitor, "REV", revision)
        days = {
            str(now.date() - timedelta(days=i)): dict(status="JOURNALLED", runs=[])
            for i in range(31)
        }
        if now == start:
            days[str(start.date())]["status"] = "NO_GITHUB_RUN_OBSERVED"
        response.update(
            main=revision,
            approved=revision,
            checkout=revision,
            pending=[],
            blockers=[],
            days={} if outage else days,
        )
        result = monitor.observe(home)
        report = json.loads((root / "Lieferstatus.json").read_bytes())
        assert result == (2 if report["attention"] else 0)
        return report

    original = observe("a")
    history = home / "delivery-history.json"
    before = history.read_bytes()
    now += timedelta(days=1)
    assert observe("b", outage=True)["history"] == original["history"]
    assert history.read_bytes() == before
    now += timedelta(days=40)
    report = observe("c")
    assert report["history"]["gaps"] == original["history"]["gaps"]
    assert report["history"]["unobserved"] == [["2026-01-02", "2026-01-11"]]
    assert "2026-01-01 UNRESOLVED_DELIVERY" in report["attention"]
    assert "UNOBSERVED_INTERVAL" in report["attention"]
    before = history.read_bytes()
    now = start
    assert "READBACK_INCOMPLETE ValueError" in observe("d")["attention"]
    assert history.read_bytes() == before


def test_output_identity_and_large_complete_line(rig):
    import os

    path = s.learning / "log/research.log"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{}\n" + json.dumps(dict(output_id="old", large="x" * 1145944)) + "\n")
    os.utime(path, (10000, 10000))
    assert not s.publication_matches("research", dict(output_id="new"))
    assert s.publication_matches("research", dict(output_id="old"))
    with path.open("ab") as f:
        f.write(b'{"output_id":"new"')
    os.utime(path, (10000, 10000))
    assert not s.publication_matches("research", dict(output_id="new"))
