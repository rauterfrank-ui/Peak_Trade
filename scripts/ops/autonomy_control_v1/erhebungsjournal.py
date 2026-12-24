"""Finite collection ledger. All state belongs to the receiver's journal transaction."""

import json
import os
import fcntl
import time
from pathlib import Path
from contextlib import contextmanager, closing
import sqlite3

from scripts.ops.scheduled_test_slots_v1.journal import Run, encode
from src.experiments.double_play_comparison_lock_v1 import digest, pin
from .entwicklungsakte import check


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collection_orders_v2(
        id INTEGER PRIMARY KEY, mandate TEXT UNIQUE NOT NULL, generation TEXT NOT NULL,
        body TEXT NOT NULL, accepted_ns INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_revoked_v2(
        generation TEXT PRIMARY KEY, observed_ns INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_skip_v2(
        run INTEGER PRIMARY KEY, identity TEXT NOT NULL, mandate TEXT NOT NULL,
        instrument TEXT NOT NULL, selection TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_refusal_v2(
        run INTEGER PRIMARY KEY, binding TEXT NOT NULL, reason TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_dispatch_v1(
        run INTEGER PRIMARY KEY,study TEXT NOT NULL)""")


def withdraw(journal, generation):
    """A later copy of a withdrawn status cannot restore the generation."""
    check(pin(generation), "GENERATION")
    with journal.transaction() as db:
        schema(db)
        db.execute(
            "INSERT OR IGNORE INTO collection_revoked_v2 VALUES (?,?)", (generation, time.time_ns())
        )


def head(db):
    last = None
    for i, row in enumerate(
        db.execute("SELECT id,mandate,generation,body FROM collection_orders_v2 ORDER BY id"), 1
    ):
        cfg = json.loads(row[3])
        check(
            row[0] == i
            and digest(cfg) == row[1]
            and cfg["previous"] == last
            and row[2] == cfg["generation"],
            "HISTORY",
        )
        last = row[1]
    return last


def valid(db, key):
    check(head(db) == key, "OLD_ORDER")
    row = db.execute(
        "SELECT generation,body FROM collection_orders_v2 WHERE mandate=?", (key,)
    ).fetchone()
    check(
        row
        and not db.execute(
            "SELECT 1 FROM collection_revoked_v2 WHERE generation=?", (row[0],)
        ).fetchone(),
        "WITHDRAWN",
    )
    return json.loads(row[1])


def exists(db, name):
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        is not None
    )


def reservations(db):
    if not exists(db, "study_slots_v1"):
        return []
    rows = []
    for (
        number,
        study,
        binding,
        source,
        attempt,
        state,
    ) in db.execute("""SELECT s.run,s.study,s.binding,r.source,r.first_attempt,j.state
        FROM study_slots_v1 s LEFT JOIN runs r ON r.id=s.run
        LEFT JOIN jobs j ON j.run=s.run AND j.slot=s.slot WHERE s.slot=2 ORDER BY s.run"""):
        held = json.loads(binding)
        if held.get("signal") != "collection_v1":
            continue
        check(
            source == held["identity"]
            and study == held["study"]
            and state
            and held["block"] == number
            and attempt == 1,
            "ACCOUNT",
        )
        rows.append((number, held, state))
    if exists(db, "collection_dispatch_v1"):
        charged = {(n, h["study"]) for n, h, _ in rows}
        check(
            all(
                tuple(row) in charged
                for row in db.execute("SELECT run,study FROM collection_dispatch_v1")
            ),
            "ORPHAN_DISPATCH",
        )
    return rows


def spent(db):
    # A reservation stays charged unless a proven non-start was closed.
    total = 0
    for number, held, state in reservations(db):
        dispatched = db.execute(
            "SELECT study FROM collection_dispatch_v1 WHERE run=?", (number,)
        ).fetchone()
        check(not dispatched or dispatched[0] == held["study"], "ACCOUNT")
        if not dispatched and state in ("EXPIRED", "BLOCKED"):
            # A swept QUEUED row has no binding. A prepared row requires its terminal event.
            binding, reason, updated = db.execute(
                "SELECT binding,reason,updated FROM jobs WHERE run=? AND slot=2", (number,)
            ).fetchone()
            if binding is not None:
                last = db.execute(
                    "SELECT state,reason,at FROM events WHERE run=? AND slot=2 ORDER BY rowid DESC LIMIT 1",
                    (number,),
                ).fetchone()
                check(
                    "dispatch_at" not in json.loads(binding)
                    and last
                    and tuple(last) == (state, reason, updated),
                    "NONSTART_HISTORY",
                )
            if not db.execute(
                "SELECT 1 FROM events WHERE run=? AND slot=2 AND state IN ('STARTING','UNCERTAIN')",
                (number,),
            ).fetchone():
                continue
        if (
            not dispatched
            and state == "COLLECTION_NOT_STARTED"
            and db.execute(
                """SELECT 1 FROM collection_refusal_v2 r JOIN jobs j ON j.run=r.run AND j.slot=2
                JOIN events e ON e.run=j.run AND e.slot=j.slot AND e.state=j.state AND e.at=j.updated
                WHERE r.run=? AND r.binding=j.binding AND r.reason=j.reason AND e.reason=j.reason""",
                (number,),
            ).fetchone()
        ):
            continue
        total += 1
    return total


def accept(journal, c):
    with journal.transaction() as db:
        schema(db)
        previous = head(db)
        if previous != c.key:
            check(
                c.cfg["previous"] == previous and c.cfg["max_sessions"] >= spent(db), "PREDECESSOR"
            )
            db.execute(
                "INSERT INTO collection_orders_v2(mandate,generation,body,accepted_ns) VALUES(?,?,?,?)",
                (c.key, c.cfg["generation"], encode(c.cfg), time.time_ns()),
            )
        valid(db, c.key)


def skip(journal, run, c, pair, selection):
    with journal.transaction() as db:
        valid(db, c.key)
        check(not db.execute("SELECT 1 FROM runs WHERE id=?", (run.id,)).fetchone(), "REUSE")
        db.execute(
            "INSERT OR IGNORE INTO collection_skip_v2 VALUES(?,?,?,?,?)",
            (run.id, run.identity(), c.key, encode(pair), selection),
        )


def available(db, key, number):
    cfg = valid(db, key)
    if db.execute("SELECT 1 FROM collection_skip_v2 WHERE run=?", (number,)).fetchone():
        return False
    if db.execute(
        """SELECT 1 FROM jobs WHERE slot=2 AND state IN ('QUEUED','PREPARING','STARTING','UNCERTAIN')"""
    ).fetchone():
        return False
    return spent(db) < cfg["max_sessions"]


def reserve(db, run, held):
    cfg = valid(db, held["study"])
    check(
        held["block"] == run.id
        and run.attempt == 1
        and run.sha == cfg["revision"]
        and held["limit"] == cfg["max_sessions"]
        and held["instrument"] in cfg["instruments"]
        and pin(held["selection"]),
        "RESERVATION",
    )
    return available(db, held["study"], run.id)


def outstanding(journal):
    with journal.transaction() as db:
        schema(db)
        pending = []
        for number, held, state in reservations(db):
            if state not in ("QUEUED", "PREPARING", "STARTING", "UNCERTAIN"):
                continue
            run = Run(number, held["revision"], json.loads(held["identity"])[-1], 1)
            check(run.identity() == held["identity"], "SOURCE")
            pending.append((run, held, state))
        return pending


@contextmanager
def lane(journal):
    with (journal.root / "slot-2.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def refusal(journal, run, reason):
    """Only callable on a synchronous rejection before the starter is handed control."""
    with journal.transaction() as db:
        schema(db)
        job = journal._verify(db, run)[2]
        if (
            job["state"] != "STARTING"
            or db.execute("SELECT 1 FROM collection_dispatch_v1 WHERE run=?", (run.id,)).fetchone()
        ):
            return
        db.execute(
            "INSERT OR IGNORE INTO collection_refusal_v2 VALUES(?,?,?)",
            (run.id, job["binding"], reason),
        )


def retire(journal, run):
    """Require positive non-dispatch evidence. A crash or missing result alone never suffices."""
    with lane(journal), journal.transaction() as db:
        row = journal._verify(db, run)[2]
        proof = db.execute(
            "SELECT binding,reason FROM collection_refusal_v2 WHERE run=?", (run.id,)
        ).fetchone()
        if not (
            proof
            and row["state"] == "UNCERTAIN"
            and tuple(proof) == (row["binding"], row["reason"])
        ):
            return False
        events = list(
            db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=2 ORDER BY rowid",
                (run.id,),
            )
        )
        check(
            [x[0] for x in events if x[0] not in ("QUEUED", "PREPARING")]
            == ["STARTING", "UNCERTAIN"]
            and tuple(events[-1]) == ("UNCERTAIN", row["reason"], row["updated"])
            and not db.execute(
                "SELECT 1 FROM collection_dispatch_v1 WHERE run=?", (run.id,)
            ).fetchone()
            and not os.path.lexists(journal.root / run.session(2)),
            "NONSTART",
        )
        now = time.time()
        db.execute(
            "UPDATE jobs SET state='COLLECTION_NOT_STARTED',updated=? WHERE run=? AND slot=2",
            (now, run.id),
        )
        db.execute(
            "INSERT INTO events VALUES(?,2,'COLLECTION_NOT_STARTED',?,?)",
            (run.id, row["reason"], now),
        )
        return True


def inventory(path, revision):
    """Read-only roster of returned sessions, partitioned by exact exchange contract."""
    path = Path(path)
    check(path.resolve() == path and path.is_file(), "JOURNAL")
    groups = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        check(db.execute("SELECT root FROM host").fetchone() == (str(path.parent),), "HOST")
        if not exists(db, "collection_orders_v2"):
            return dict(head=None, spent=len(reservations(db)), groups=[])
        key = head(db)
        for number, held, state in reservations(db):
            if (
                held["revision"] != revision
                or state not in ("RETURNED", "RECONCILED")
                or "instrument" not in held
            ):
                continue
            row = db.execute(
                "SELECT binding FROM jobs WHERE run=? AND slot=2", (number,)
            ).fetchone()
            cfg = json.loads(row[0])["config"]
            pair = held["instrument"]
            check(
                cfg["canonical_instrument_id"] == pair["canonical"]
                and cfg["native_instrument_id"] == pair["native"]
                and cfg["session_id"] == f"scheduled-{number}-s2"
                and digest(cfg) == held["selection"]
                and db.execute(
                    "SELECT 1 FROM collection_dispatch_v1 WHERE run=? AND study=?",
                    (number, held["study"]),
                ).fetchone(),
                "INVENTORY",
            )
            groups.setdefault((pair["canonical"], pair["native"]), []).append(
                (json.loads(held["identity"])[-1], cfg["session_id"])
            )
        return dict(
            head=key,
            spent=spent(db),
            groups=[
                dict(canonical=k[0], native=k[1], sessions=[s for _, s in sorted(v)])
                for k, v in sorted(groups.items())
            ],
        )


def balance(path, revision):
    """Read the whole account, including skipped and unfinished deliveries, without initialization."""
    path = Path(path)
    roster = inventory(path, revision)
    rows = {}
    orders = {}
    revoked = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if exists(db, "collection_orders_v2"):
            check(head(db) == roster["head"] and spent(db) == roster["spent"], "ACCOUNT_CHANGED")
            orders = {
                k: json.loads(v)
                for k, v in db.execute("SELECT mandate,body FROM collection_orders_v2 ORDER BY id")
            }
            revoked = [
                r[0]
                for r in db.execute(
                    "SELECT generation FROM collection_revoked_v2 ORDER BY generation"
                )
            ]
            for n, identity, key, pair, selection in db.execute(
                "SELECT * FROM collection_skip_v2 ORDER BY run"
            ):
                cfg = orders[key]
                run = Run(n, cfg["revision"], json.loads(identity)[-1], 1)
                check(
                    run.identity() == identity
                    and json.loads(pair) not in cfg["instruments"]
                    and pin(selection),
                    "SKIP",
                )
                rows[run.session(2)] = dict(
                    order=key,
                    state="SKIPPED",
                    instrument=json.loads(pair),
                    created=run.created,
                    selection=selection,
                )
            for n, h, state in reservations(db):
                key = h["study"]
                cfg = orders[key]
                run = Run(n, h["revision"], json.loads(h["identity"])[-1], 1)
                name = run.session(2)
                check(
                    name not in rows
                    and run.identity() == h["identity"]
                    and not run.manual
                    and not run.research
                    and cfg["revision"] == run.sha
                    and h["instrument"] in cfg["instruments"]
                    and cfg["max_sessions"] == h["limit"]
                    and pin(h["selection"]),
                    "ACCOUNT",
                )
                rows[name] = dict(
                    order=key,
                    state=state,
                    instrument=h["instrument"],
                    created=run.created,
                    selection=h["selection"],
                )
        else:
            check(not roster["spent"] and roster["head"] is None, "HISTORY")
    check(inventory(path, revision) == roster, "INVENTORY_CHANGED")
    return dict(**roster, orders=orders, revoked=revoked, rows=rows)


def preflight(path, candidate):
    """Check predecessor, revocation and remaining capacity without accepting an order."""
    cfg = candidate.cfg
    state = balance(path, cfg["revision"])
    return account(state, candidate)


def account(state, candidate):
    cfg = candidate.cfg
    check(cfg["generation"] not in state["revoked"], "WITHDRAWN")
    check(state["head"] == candidate.key or cfg["previous"] == state["head"], "PREDECESSOR")
    remaining = cfg["max_sessions"] - state["spent"]
    check(remaining > 0, "EXHAUSTED")
    check(
        not any(
            r["state"] in ("QUEUED", "PREPARING", "STARTING", "UNCERTAIN")
            for r in state["rows"].values()
        ),
        "OUTSTANDING",
    )
    return dict(
        collection=candidate.key, journal=digest(state), remaining=remaining, authority="NONE"
    )
