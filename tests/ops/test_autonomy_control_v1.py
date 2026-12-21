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
