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
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    with sqlite3.connect(s.receiver / "receiver/jobs.sqlite") as db:
        db.execute("create table runs(id integer, source text, first_attempt integer)")
        for run in (Run(123, "a" * 40, 500, 1), Run(124, rev, 700, 1)):
            db.execute("insert into runs values(?,?,1)", (run.id, run.identity()))
    reports = {
        role: {
            "revision": rev,
            "runs": {"123": {"status": "BLOCKED", "reason": "SCHEDULED_TEST_SOURCE_REJECTED"}},
        }
        for role in ("learning", "research")
    }
    monkeypatch.setattr(s, "latest", reports.get)
    assert s.processing_status(rev) == "PROCESSING_UNVERIFIED"
    learning = reports["learning"]["runs"]
    research = reports["research"]["runs"]
    finished = {k: [dict(status="NOT_REQUESTED")] for k in "1245"}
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
    learning.clear()
    research.clear()
    assert s.processing_status(rev) == "PROCESSING_FINISHED"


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
