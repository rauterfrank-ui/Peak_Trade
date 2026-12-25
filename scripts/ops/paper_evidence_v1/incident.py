"""One historical manual rejection. Rehearse on an in-memory journal only."""

from hashlib import sha256
import json
import os
import sqlite3
from time import time
from contextlib import closing

from scripts.ops.scheduled_test_slots_v1 import manual, paper_clock_prestart as clock
from scripts.ops.scheduled_test_slots_v1.journal import Journal, require

RUN = 7893756195912586
REV = "22b0421e1c8f2182854e26aebe24e4e98f2f411e"
PIN = "f8add6e2c8398213d5a20bd5b4857dc67db511fcc868a66505fddec29289598c"
REASON = clock.PREFIX + PIN


def inventory(root):
    require(root.resolve() == root and not os.path.lexists(root), "SESSION_PRESENT")
    folders = {
        root.with_name(root.name + suffix)
        for suffix in ("-inputs", "-funding-ws", "-entry", "-prestart")
    }
    require(set(root.parent.glob(root.name + "*")) == folders, "INVENTORY")
    files = {}
    for folder in folders:
        require(folder.resolve() == folder and folder.is_dir(), "FOLDER")
        for p in folder.rglob("*"):
            require(p.resolve() == p, "LINK")
            if p.is_dir():
                require(any(p.iterdir()), "EMPTY")
            else:
                require(p.is_file() and p.stat().st_nlink == 1, "FILE")
                files[str(p)] = sha256(p.read_bytes()).hexdigest()
    require(len(files) == 43, "INVENTORY")
    return files


def verify(root, run, original, binding):
    require(
        (run.id, run.sha, run.attempt) == (RUN, REV, 1)
        and run.manual
        and root.name == run.session(5),
        "SOURCE",
    )
    require(
        original == clock._original(original, 5) and binding == json.loads(original["binding"]),
        "ORIGINAL",
    )
    files = inventory(root)
    require(clock._digest(run, original, files) == PIN, "PROOF")
    detail = clock._verify(root, run, 5, original, binding)
    reject = json.loads(
        root.with_name(root.name + "-prestart").joinpath("rejection.json").read_bytes()
    )
    require(
        reject["reason"] == clock.clocks.MISMATCH
        and reject["session"] == root.name
        and reject["revision"] == REV
        and reject["authority"] == "NONE"
        and detail["receipts_sha256"] == reject["receipts_sha256"]
        and detail["checked"] == 136
        and files == inventory(root),
        "REPLAY",
    )
    return REASON


def _transition(db, root, confirmation):
    require(
        db.in_transaction and db.execute("pragma database_list").fetchall()[0][2] == "", "COPY_ONLY"
    )
    return _verified_transition(db, root, confirmation)


def _verified_transition(db, root, confirmation):
    require(db.in_transaction, "TRANSACTION")
    run = manual._read(db, RUN, REV)
    row = Journal._verify(db, run)[5]
    events = [
        dict(x)
        for x in db.execute(
            "SELECT state,reason,at FROM events WHERE run=? AND slot=5 ORDER BY rowid", (RUN,)
        )
    ]
    done = row["state"] == clock.FINAL
    if done:
        require(
            len(events) == 4
            and events[-1] == dict(state=clock.FINAL, reason=REASON, at=row["updated"])
            and row["reason"] == REASON
            and events[-2]["at"] <= row["updated"] <= time(),
            "HISTORY",
        )
        events = events[:-1]
        row.update(state=events[-1]["state"], reason=events[-1]["reason"], updated=events[-1]["at"])
    original = dict(row, events=events)
    deadline = db.execute("select deadline from runs where id=?", (RUN,)).fetchone()[0]
    require(
        time() > max(deadline, row["updated"] + row["seconds"])
        and not db.execute(
            "select 1 from jobs where (run<>? or slot<>5) and state in ('PREPARING','QUEUED','STARTING','UNCERTAIN')",
            (RUN,),
        ).fetchone(),
        "BUSY",
    )
    reason = verify(root, run, original, json.loads(row["binding"]))
    if confirmation is None:
        return PIN
    require(confirmation == PIN, "CONFIRM")
    if not done:
        now = time()
        require(
            db.execute(
                "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=5 AND state='UNCERTAIN' AND updated=?",
                (clock.FINAL, reason, now, RUN, row["updated"]),
            ).rowcount
            == 1,
            "CONFLICT",
        )
        db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (RUN, 5, clock.FINAL, reason, now))
    return clock.FINAL


def rehearse():
    base = manual.BASE / "receiver"
    path = base / "jobs.sqlite"
    require(path.resolve() == path and path.stat().st_nlink == 1, "JOURNAL")
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(":memory:")) as db,
    ):
        src.backup(db)
        db.row_factory = sqlite3.Row
        root = base / f"scheduled-{RUN}-s5"

        def apply(pin):
            with db:
                db.execute("BEGIN IMMEDIATE")
                return _transition(db, root, pin)

        before = db.total_changes
        pin = apply(None)
        try:
            apply("0" * 64)
        except ValueError as exc:
            require(str(exc) == "CONFIRM", "NEGATIVE")
        else:
            raise ValueError("FALSE_CONFIRMATION")
        require(
            before == db.total_changes
            and apply(pin) == apply(pin) == clock.FINAL
            and db.total_changes == before + 2
            and db.execute("pragma integrity_check").fetchone()[0] == "ok",
            "REHEARSAL",
        )
        read_terminal(db, base)
        return dict(proof=pin, state=clock.FINAL, training=False, authority="NONE", copy_only=True)


def read_terminal(db, base):
    from scripts.ops import verify_scheduled_transition_i49_v1 as audit
    from types import SimpleNamespace

    run = manual._read(db, RUN, REV)
    job = Journal._verify(db, run)[5]
    job["events"] = [
        dict(e)
        for e in db.execute(
            "SELECT state,reason,at FROM events WHERE run=? AND slot=5 ORDER BY rowid", (RUN,)
        )
    ]
    deadline = db.execute("select deadline from runs where id=?", (RUN,)).fetchone()[0]
    audit._terminal(SimpleNamespace(root=base), run, 5, job, deadline)
