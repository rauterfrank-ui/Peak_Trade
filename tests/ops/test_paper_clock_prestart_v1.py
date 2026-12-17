"""Both lanes, transaction rollback, immutable replay and dry-run conflicts."""

import fcntl
import json
import sqlite3
import time
from types import SimpleNamespace
import pytest
from scripts.ops.scheduled_test_slots_v1 import journal, paper_clock_prestart as recovery


@pytest.fixture(params=[2, 5])
def case(request, tmp_path, monkeypatch):
    slot = request.param
    q = journal.Journal(tmp_path.resolve() / "receiver")
    now = int(time.time())
    with monkeypatch.context() as m:
        m.setattr(journal, "time", SimpleNamespace(time=lambda: now - 20000))
        q.initialize(3600)
    run = journal.Run(recovery.INCIDENT, recovery.SOURCE, now - 17000, 1)
    with monkeypatch.context() as m:
        m.setattr(journal, "time", SimpleNamespace(time=lambda: now - 16900))
        q.enqueue(run)
        for i in [2, 5]:
            q.change(run, i, "QUEUED", "PREPARING")
            q.change(run, i, "PREPARING", "STARTING", binding={"slot": i})
            q.change(run, i, "STARTING", "UNCERTAIN", reason=f"SLOT_{i}_EXIT_2")
    root = q.root / run.session(slot)
    entry = recovery.host.profile_path(root).parent
    entry.mkdir(parents=True)
    (entry / "prepare-entry.lock").touch()
    lock = q.root / f"slot-{slot}.lock"
    lock.touch()
    inputs = root.with_name(root.name + "-inputs")
    inputs.mkdir()
    root.with_name(root.name + "-funding-ws").mkdir()
    file = inputs / "receipts.json"
    file.write_text("test")
    before, _ = recovery.review._snapshot(q, run)
    pin = recovery._digest(run, before[slot], recovery._inventory(root))
    monkeypatch.setitem(recovery.PINS, slot, pin)
    monkeypatch.setattr(
        recovery.review, "_binding", lambda base, r, i, row, *a: json.loads(row["binding"])
    )
    monkeypatch.setattr(recovery, "_verify", lambda *a: {})

    def apply(confirm=None):
        return recovery.resolve(q, run, slot, None, confirm=confirm)

    return SimpleNamespace(**locals())


def test_release_is_scoped_atomic_and_idempotent(case):
    c = case
    assert c.apply()["state"] == "UNCERTAIN"
    assert recovery.review._snapshot(c.q, c.run)[0] == c.before
    assert c.apply(c.pin)["state"] == recovery.FINAL
    assert c.apply(c.pin)["state"] == recovery.FINAL
    after, _ = recovery.review._snapshot(c.q, c.run)
    assert [i for i in after if after[i] != c.before[i]] == [c.slot]
    assert recovery._original(after[c.slot], c.slot) == c.before[c.slot]
    assert after[c.slot]["reason"] == recovery.PREFIX + c.pin


@pytest.mark.parametrize(
    "fault", ["changed", "link", "session", "lock", "pin", "race", "rollback", "replay", "window"]
)
def test_deny_on_any_uncertainty(case, monkeypatch, fault, request):
    c = case
    pin = c.pin
    if fault == "changed":
        c.file.write_text("other")
    if fault == "link":
        c.root.symlink_to(c.file)
    if fault == "session":
        c.root.mkdir()
    if fault == "lock":
        handle = c.lock.open("rb")
        request.addfinalizer(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)
    if fault == "pin":
        pin = "0" * 64
    if fault == "race":
        monkeypatch.setattr(recovery, "_verify", lambda *a: c.file.write_text("raced"))
    if fault == "rollback":
        with c.q.transaction() as db:
            db.execute(
                "CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'rollback'); END"
            )
    if fault == "replay":

        def fail(*a):
            raise ValueError("unproven")

        monkeypatch.setattr(recovery, "_verify", fail)
    if fault == "window":
        monkeypatch.setattr(recovery, "time", SimpleNamespace(time=lambda: c.now - 16000))
    with pytest.raises((ValueError, BlockingIOError, sqlite3.IntegrityError)):
        c.apply(pin)
    assert recovery.review._snapshot(c.q, c.run)[0] == c.before
