"""One local, revision-bound request for the deployed four-slot receiver.

Only the existing receiver may prepare N5 and dispatch. No GitHub writes,
caller-supplied markets, time overrides, venue credentials or Testnet jobs.
"""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from . import host
from .journal import (
    DURATION,
    MANUAL_BASE,
    MANUAL_LIMIT,
    PROJECT,
    RECEIVER_MAX_AGE_S,
    SURFACES,
    Journal,
    Run,
    encode,
    require,
)

BASE = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1"
SCHEMA = """CREATE TABLE IF NOT EXISTS manual_requests_v1(
    request_key TEXT PRIMARY KEY NOT NULL,
    run INTEGER UNIQUE NOT NULL REFERENCES runs(id) DEFERRABLE INITIALLY DEFERRED,
    revision TEXT NOT NULL, created INTEGER NOT NULL, receipt TEXT NOT NULL)"""


def _approval():
    from scripts.ops.admit_scheduled_learning_v1 import APPROVAL

    return APPROVAL


def _receipt(key, revision, created):
    require(
        type(key) is str
        and (
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{7,63}", key)
            or re.fullmatch(r"study:[a-zA-Z0-9._-]{16,56}", key)
        )
        and type(created) is int
        and created > 0
        and re.fullmatch("[0-9a-f]{40}", revision),
        "MANUAL_REQUEST_FIELDS",
    )
    local = _approval()
    receipt = encode(
        dict(
            action="REQUEST_LOCAL_TEST_SERIES_V1",
            project=PROJECT,
            root=str(BASE / "receiver"),
            scope=host.SCOPE,
            request_key=key,
            revision=revision,
            created=created,
            seconds=DURATION,
            surfaces=SURFACES,
            operator=local.operator,
            approval=local.approval,
            authority="NONE",
        )
    )
    # Stay below 2**53 so the numeric job key survives JSON through all clients.
    rid = MANUAL_BASE + int(sha256(receipt.encode()).hexdigest()[:13], 16)
    if key.startswith("study:"):
        from scripts.ops.paper_evidence_v1.calendar import reserved

        rid = reserved(key, revision)
    return Run(rid, revision, created, 1), receipt


@contextmanager
def _reader(journal):
    require(
        journal.root == BASE / "receiver"
        and journal.db.resolve(strict=True) == journal.db
        and journal.db.stat().st_nlink == 1,
        "MANUAL_RECEIVER",
    )
    with closing(sqlite3.connect(journal.db.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def _owner(db):
    rows = db.execute("SELECT * FROM host").fetchall()
    require(
        len(rows) == 1
        and rows[0]["root"] == str(BASE / "receiver")
        and rows[0]["max_age"] == RECEIVER_MAX_AGE_S
        and DURATION == 7200
        and set(SURFACES) == {1, 2, 4, 5},
        "MANUAL_RECEIVER",
    )
    return rows[0]


def verify_source(db, run):
    """Cold verification also applies to learning, forecasts and recovery."""
    owner = _owner(db)
    row = db.execute(
        """SELECT m.*,r.first_attempt,r.deadline FROM manual_requests_v1 m
                   JOIN runs r ON r.id=m.run WHERE m.run=?""",
        (run.id,),
    ).fetchone()
    require(
        row
        and row["first_attempt"] == 1
        and owner["activated"] <= run.created <= time.time()
        and row["deadline"] == run.created + owner["max_age"]
        and _receipt(row["request_key"], row["revision"], row["created"]) == (run, row["receipt"]),
        "MANUAL_SOURCE_CHANGED",
    )


def _read(db, rid, revision):
    require(type(rid) is int and MANUAL_BASE <= rid < MANUAL_LIMIT, "MANUAL_ID")
    row = db.execute(
        "SELECT revision,created FROM manual_requests_v1 WHERE run=?", (rid,)
    ).fetchone()
    require(row and row["revision"] == revision, "MANUAL_REVISION")
    run = Run(rid, revision, row["created"], 1)
    Journal._verify(db, run)
    return run


def checked(rid, revision):
    with _reader(Journal(BASE / "receiver")) as db:
        return _read(db, rid, revision)


def _unpaused():
    require(
        all(
            not os.path.lexists(p / "PAUSE") for p in (BASE, BASE.parent / "scheduled-learning-v1")
        ),
        "MANUAL_PAUSED",
    )


def before_start(journal, run, provider):
    _unpaused()
    from scripts.ops.paper_evidence_v1.scope import check_run, require_study

    require_study(journal, run, check_run(journal.root, run))
    require(
        journal.root == BASE / "receiver"
        and checked(run.id, run.sha) == run
        and host.LocalApproval(provider.operator, provider.approval) == _approval(),
        "MANUAL_APPROVAL",
    )


def pending(journal, revision):
    """No migration on poll. Never redispatch a completed job."""
    with _reader(journal) as db:
        rows = db.execute(
            """SELECT DISTINCT r.id FROM runs r JOIN jobs j ON j.run=r.id
            WHERE r.id>=? AND r.deadline>? AND j.state IN ('QUEUED','PREPARING','STARTING')""",
            (MANUAL_BASE, time.time()),
        ).fetchall()
        if not rows:
            return []
        _unpaused()
        require(len(rows) == 1, "MANUAL_CONCURRENT_REQUESTS")
        return [_read(db, rows[0][0], revision)]


def _check_idle(db, owner, now):
    require(
        owner["activated"] <= now
        and not db.execute("""SELECT 1 FROM jobs
            WHERE state IN ('QUEUED','PREPARING','STARTING','UNCERTAIN') LIMIT 1""").fetchone(),
        "MANUAL_RECEIVER_BUSY",
    )
    # Keep the existing 16:23 UTC cron and its original admission window clear.
    daily = datetime.fromtimestamp(now, timezone.utc).replace(
        hour=16, minute=23, second=0, microsecond=0
    )
    delta = (now - daily.timestamp()) % 86400
    require(
        owner["max_age"] <= delta and delta + owner["max_age"] + DURATION < 86400,
        "MANUAL_SCHEDULE_OVERLAP",
    )


def _request(db, journal, key, revision, start):
    owner = _owner(db)
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_requests_v1'"
    ).fetchone():
        prior = db.execute(
            "SELECT run FROM manual_requests_v1 WHERE request_key=?", (key,)
        ).fetchone()
        if prior:
            run = _read(db, prior[0], revision)
            return dict(
                status="EXISTING",
                run_id=run.id,
                created=run.created,
                deadline=run.created + owner["max_age"],
            )
    now = int(time.time())
    run, raw = _receipt(key, revision, now)
    from scripts.ops.paper_evidence_v1.scope import check_run

    trust = check_run(journal.root, run)
    if trust or key.startswith("study:"):
        require(trust and trust["batch"]["key"] == key, "STUDY_REQUIRED")
    _check_idle(db, owner, now)
    if not start:
        return dict(
            status="PREVIEW_ONLY", revision=revision, slots=sorted(SURFACES), seconds=DURATION
        )
    deadline = now + owner["max_age"]
    db.execute(SCHEMA)
    db.execute(
        "INSERT INTO manual_requests_v1 VALUES(?,?,?,?,?)", (key, run.id, revision, now, raw)
    )
    require(journal._enqueue(db, run, deadline), "MANUAL_RUN_CONFLICT")
    return dict(status="QUEUED", run_id=run.id, created=now, deadline=deadline)


def request(key, revision, operator, approval, *, start=False):
    from scripts.ops.admit_scheduled_learning_v1 import _require_current_receiver

    require(
        type(start) is bool and host.LocalApproval(operator, approval) == _approval(),
        "MANUAL_APPROVAL",
    )
    _unpaused()
    host.preflight()
    _require_current_receiver(revision)
    journal = Journal(BASE / "receiver")
    with _reader(journal) as db:
        preview = _request(db, journal, key, revision, False)
    if not start or preview["status"] == "EXISTING":
        return preview
    with journal.transaction() as db:
        _unpaused()
        return _request(db, journal, key, revision, True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--request-key", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument(
        "--start", action="store_true", help="Queue once. Omit for read-only preflight."
    )
    args = parser.parse_args(argv)
    print(
        json.dumps(
            request(
                args.request_key,
                args.approved_sha,
                args.operator,
                args.freigabe_identitaet,
                start=args.start,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
