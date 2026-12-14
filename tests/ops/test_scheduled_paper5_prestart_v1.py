"""Paper 5 pre-session proof. No public calls or real scheduler writes."""

from dataclasses import replace
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from scripts.ops import admit_scheduled_learning_v1 as a, admit_slot_economics_v1 as b
from scripts.ops.scheduled_test_slots_v1 import host, journal, paper5_prestart as recovery
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops.test_slot5_paper_v1 import _matched_slots


@pytest.fixture
def case(tmp_path, monkeypatch):
    q = journal.Journal(tmp_path.resolve() / "receiver")
    now = int(time.time())
    with monkeypatch.context() as m:
        m.setattr(journal, "time", SimpleNamespace(time=lambda: now - 100))
        q.initialize(3600)
    run = journal.Run(503, "a" * 40, now - 30, 1)
    q.enqueue(run)
    for slot in (1, 4, 5):
        q.change(run, slot, "QUEUED", "PREPARING")
        q.change(run, slot, "PREPARING", "STARTING", binding={"slot": slot})
        q.change(run, slot, "STARTING", "UNCERTAIN", reason=f"SLOT_{slot}_EXIT_2")
    root = q.root / run.session(5)
    entry = host.profile_path(root).parent
    inputs = root.with_name(root.name + "-inputs")
    entry.mkdir(parents=True)
    inputs.mkdir()
    locks = [q.root / "slot-5.lock", entry / "prepare-entry.lock"]
    for path in locks:
        path.touch()
    proof = inputs / "funding.json"
    proof.write_text("original")
    # Exercise the transition with controlled validation. The market binder
    # and receipt rejection are independently exercised below.
    monkeypatch.setattr(
        recovery.review, "_binding", lambda base, r, i, row, *args: json.loads(row["binding"])
    )
    monkeypatch.setattr(recovery, "_source", lambda r: None)

    def verified(path, r, row, binding):
        assert path == root and row["slot"] == binding["slot"] == 5

    monkeypatch.setattr(recovery, "_verify", verified)
    monkeypatch.setattr(host, "call_starter", lambda *a: pytest.fail("starter invoked"))
    return SimpleNamespace(
        q=q,
        run=run,
        root=root,
        proof=proof,
        locks=locks,
        resolve=lambda confirm=None: recovery.resolve(q, run, None, confirm=confirm),
    )


def test_only_five_is_released_once_for_another_run(case):
    q, r = case.q, case.run
    before = q.status()
    preview = case.resolve()
    assert preview["state"] == "UNCERTAIN" and q.status() == before
    later = replace(r, id=504)
    q.enqueue(later)
    with pytest.raises(sqlite3.IntegrityError):
        q.change(later, 5, "QUEUED", "PREPARING")
    for _ in range(2):
        assert case.resolve(preview["proof_sha256"])["state"] == recovery.FINAL
    q.change(later, 5, "QUEUED", "PREPARING")
    assert host.drive(q, r, 5, None) == recovery.FINAL
    assert [q.job(r, i) for i in (1, 2, 4)] == before[:3]
    for slot in (1, 4):
        with pytest.raises(sqlite3.IntegrityError):
            q.change(later, slot, "QUEUED", "PREPARING")
    rows, deadline = recovery.review._snapshot(journal.Journal(q.root), r)
    row = rows[5]
    assert [e["state"] for e in row["events"]] == [
        "PREPARING",
        "STARTING",
        "UNCERTAIN",
        recovery.FINAL,
    ]
    assert row["events"][-2]["reason"] == "SLOT_5_EXIT_2"
    assert row["binding"] == before[3]["binding"]
    assert row["reason"] == recovery.PREFIX + preview["proof_sha256"]
    status = recovery.review._inspect(q.root.parent, r, 5, row, deadline, None, time.time())
    assert a._slot(r, 5, status)[0]["status"] == "NO_CONFIRMED_RETURN"
    assert b._collect(r, 5, row, deadline, time.time()) == dict(
        status="NO_CONFIRMED_RETURN", job_state=recovery.FINAL, admitted=False
    )


@pytest.mark.parametrize(
    "issue",
    [
        "session",
        "dangling",
        "wrong_digest",
        "changed",
        "hardlink",
        "slot_lock",
        "entry_lock",
        "late_root",
        "late_change",
        "rollback",
        "prior_resume",
        "exit",
        "history",
    ],
)
def test_no_release_on_conflict(case, monkeypatch, issue):
    q, r = case.q, case.run
    proof = case.resolve()["proof_sha256"]
    if issue == "session":
        case.root.mkdir()
    if issue == "dangling":
        case.root.symlink_to(case.root.parent / "missing")
    if issue == "wrong_digest":
        proof = "0" * 64
    if issue == "changed":
        case.proof.write_text("changed")
    if issue == "hardlink":
        (case.root.parent / "alias").hardlink_to(case.proof)
    if issue in ("late_root", "late_change"):
        record = recovery._record

        def race(*args):
            if issue == "late_root":
                case.root.mkdir()
            else:
                case.proof.write_text("replaced")
            record(*args)

        monkeypatch.setattr(recovery, "_record", race)
    if issue == "prior_resume":
        q.change(r, 5, "UNCERTAIN", "STARTING", reason="PAPER_RESUME")
        q.change(r, 5, "STARTING", "UNCERTAIN", reason="SLOT_5_EXIT_2")
    if issue == "exit":
        with q.transaction() as db:
            db.execute("UPDATE jobs SET reason='INTERRUPTED' WHERE slot=5")
    if issue == "rollback":
        with q.transaction() as db:
            db.execute(
                "CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END"
            )
    if issue == "history":
        case.resolve(proof)
        with q.transaction() as db:
            db.execute("UPDATE jobs SET reason='tampered' WHERE slot=5")
    before = q.status()
    with case.locks[int(issue == "entry_lock")].open("rb") as lock:
        if issue.endswith("_lock"):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises((ValueError, BlockingIOError, sqlite3.IntegrityError)):
            case.resolve(proof)
    assert q.status() == before


@pytest.mark.parametrize(
    "issue",
    [
        "expired",
        "fresh",
        "foreign",
        "wrong_label",
        "wrong_time",
        "wrong_hash",
        "missing",
        "bad_capture",
        "future",
    ],
)
def test_replay_only_original_expired_funding(tmp_path, issue):
    slot = _matched_slots()[1]
    obs, policy, now = markets._observations(slot=slot)
    folder = tmp_path.resolve()
    label = "scheduled-503-s5:0"
    records = {}
    from dataclasses import asdict

    for name, r in obs.items():
        meta = asdict(r)
        body = meta.pop("payload")
        if name == "funding":
            body["data"][0]["ts"] = str(int((now - (1 if issue == "fresh" else 350)) * 1000))
        path = folder / (name + ".json")
        raw = json.dumps(body).encode()
        path.write_bytes(raw)
        records[name] = dict(
            meta,
            file=str(path),
            pretrade_decision_id=label + ":" + name,
            body_sha256=sha256(raw).hexdigest(),
            transport_class="FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
            data_safety_source_kind="real",
        )
    f = records["funding"]
    if issue == "foreign":
        f["pretrade_decision_id"] = "scheduled-503-s2:0:funding"
    if issue == "wrong_label":
        f["pretrade_decision_id"] = label + ":mark"
    if issue == "wrong_hash":
        f["body_sha256"] = "0" * 64
    if issue == "wrong_time":
        f["acquired_at_utc"] = datetime.fromtimestamp(
            now - 500, datetime.fromisoformat(f["acquired_at_utc"]).tzinfo
        ).isoformat()
    if issue == "missing":
        del records["index"]
    if issue == "bad_capture":
        records["book"]["http_status"] = 503
    (folder / "receipts.json").write_text(json.dumps(records))

    def check():
        receipts, bodies, last = recovery._capture(
            folder, label, slot, policy, now - 1, now if issue != "future" else now - 0.5
        )
        recovery._replay(receipts, bodies, slot, policy, "scheduled-503-s5", last, now)

    if issue == "expired":
        check()
    else:
        with pytest.raises(ValueError):
            check()
