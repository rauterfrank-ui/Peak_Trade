"""Durable fan-out for scheduled runs and explicitly requested local test series."""

from contextlib import contextmanager, closing
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import time

from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

REPO = Path(__file__).resolve().parents[3]
SURFACES = {1: "SHADOW", 2: "PAPER_EXCHANGE", 4: "SHADOW", 5: "PAPER_EXCHANGE"}
DURATION = 7200
PROJECT = "rauterfrank-ui/Peak_Trade"
WORKFLOW = ".github/workflows/scheduled-offline-research.yml"
WORKFLOW_ID = 434233593
# Disjoint, exactly representable JSON integers. Consumers keep their existing numeric
# session format and the original source is explicit in every journal identity.
MANUAL_BASE = 1 << 52
MANUAL_LIMIT = 1 << 53
SCHEMA = """
CREATE TABLE host(root TEXT PRIMARY KEY, activated REAL NOT NULL, max_age INTEGER NOT NULL);
CREATE TABLE runs(id INTEGER PRIMARY KEY, source TEXT NOT NULL, first_attempt INTEGER NOT NULL, deadline REAL NOT NULL);
CREATE TABLE jobs(
    run INTEGER REFERENCES runs(id), slot INTEGER CHECK(slot IN (1,2,4,5)),
    session TEXT UNIQUE NOT NULL, surface TEXT NOT NULL, seconds INTEGER NOT NULL,
    state TEXT NOT NULL, binding TEXT, reason TEXT, updated REAL NOT NULL,
    PRIMARY KEY(run,slot)
);
CREATE UNIQUE INDEX occupied ON jobs(slot) WHERE state IN ('PREPARING','STARTING','UNCERTAIN');
CREATE TABLE events(run INTEGER, slot INTEGER, state TEXT, reason TEXT, at REAL);
"""
TRANSITIONS = {
    "QUEUED": {"QUEUED", "PREPARING", "EXPIRED"},
    "PREPARING": {"STARTING", "BLOCKED"},
    "STARTING": {"RETURNED", "UNCERTAIN"},
    "UNCERTAIN": {"STARTING", "RECONCILED"},
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Run:
    id: int
    sha: str
    created: int
    attempt: int

    @classmethod
    def from_github(cls, data, revision):
        require(
            data["repository"]["full_name"] == data["head_repository"]["full_name"] == PROJECT
            and data["path"] == WORKFLOW
            and type(data["workflow_id"]) is int
            and data["workflow_id"] == WORKFLOW_ID
            and data["event"] == "schedule"
            and type(data["id"]) is int
            and data["id"] < MANUAL_BASE
            and data["head_branch"] == "main"
            and data["status"] == "completed"
            and data["conclusion"] == "success"
            and data["head_sha"] == revision
            and re.fullmatch("[a-f0-9]{40}", revision)
            and all(type(data[k]) is int and data[k] > 0 for k in ("id", "run_attempt")),
            "SCHEDULED_TEST_SOURCE_REJECTED",
        )
        created = datetime.strptime(data["created_at"], "%Y-%m-%dT%H:%M:%S%z")
        return cls(data["id"], revision, int(created.timestamp()), data["run_attempt"])

    @property
    def manual(self):
        return MANUAL_BASE <= self.id < MANUAL_LIMIT

    def identity(self):
        if self.manual:
            require(self.attempt == 1, "MANUAL_ATTEMPT")
            return encode(
                [
                    PROJECT,
                    "local_test_request.v1",
                    None,
                    "main",
                    "manual",
                    self.id,
                    self.sha,
                    self.created,
                ]
            )
        return encode(
            [PROJECT, WORKFLOW, WORKFLOW_ID, "main", "schedule", self.id, self.sha, self.created]
        )

    def session(self, slot):
        return f"scheduled-{self.id}-s{slot}"


class Journal:
    def __init__(self, root: Path):
        require(
            root.is_absolute()
            and root == root.resolve()
            and not root.is_relative_to(REPO)
            and not REPO.is_relative_to(root),
            "ISOLATED_TEST_ROOT_REQUIRED",
        )
        self.root = root
        self.db = root / "jobs.sqlite"

    def initialize(self, max_age):
        require(type(max_age) is int and 0 < max_age <= 86400, "INVALID_START_AGE")
        require_nonlive_write_paths_v1(self.root)
        self.root.mkdir(mode=0o700, exist_ok=False)
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO host VALUES(?,?,?)", (str(self.root), time.time(), max_age))
            db.commit()

    @contextmanager
    def transaction(self):
        require(self.root.resolve() == self.root and self.db.is_file(), "TEST_HOST_NOT_INITIALIZED")
        rollback = Path(str(self.db) + "-journal")
        # A concurrent SQLite commit can unlink the rollback journal between
        # two metadata reads. Repeat the entire check before opening SQLite.
        for attempt in range(3):
            try:
                require_nonlive_write_paths_v1(
                    self.db, rollback, Path(str(self.db) + "-wal"), Path(str(self.db) + "-shm")
                )
                break
            except FileNotFoundError as exc:
                if exc.filename != str(rollback) or attempt == 2:
                    raise
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            host = db.execute("SELECT * FROM host").fetchall()
            require(len(host) == 1 and host[0]["root"] == str(self.root), "TEST_HOST_MISMATCH")
            yield db
            db.commit()

    def sweep(self):
        with self.transaction() as db:
            now = time.time()
            db.execute(
                """UPDATE jobs SET state='EXPIRED',updated=?,reason='TEST_START_WINDOW_ENDED'
                WHERE state='QUEUED' AND run IN (SELECT id FROM runs WHERE deadline<=?)""",
                (now, now),
            )
            return db.execute("SELECT activated FROM host").fetchone()[0]

    def deadline(self, run):
        with self.transaction() as db:
            host = db.execute("SELECT * FROM host").fetchone()
            require(host["activated"] <= run.created <= time.time(), "OUTSIDE_TEST_SERIES")
            return run.created + host["max_age"]

    def enqueue(self, run):
        require(0 < run.id < MANUAL_BASE, "GITHUB_RUN_ID_REQUIRED")
        deadline = self.deadline(run)
        with self.transaction() as db:
            return self._enqueue(db, run, deadline)

    def _enqueue(self, db, run, deadline):
        """One transaction covers the source and all four jobs."""
        existing = db.execute("SELECT source FROM runs WHERE id=?", (run.id,)).fetchone()
        if existing is None:
            require(time.time() < deadline, "STALE_TEST_RUN")
            db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)",
                (run.id, run.identity(), run.attempt, deadline),
            )
            for slot, surface in SURFACES.items():
                db.execute(
                    "INSERT INTO jobs VALUES(?,?,?,?,?,'QUEUED',NULL,NULL,?)",
                    (run.id, slot, run.session(slot), surface, DURATION, time.time()),
                )
        self._verify(db, run)
        return existing is None

    @staticmethod
    def _verify(db, run):
        row = db.execute("SELECT source FROM runs WHERE id=?", (run.id,)).fetchone()
        jobs = db.execute("SELECT * FROM jobs WHERE run=? ORDER BY slot", (run.id,)).fetchall()
        require(
            row
            and row["source"] == run.identity()
            and [(j["slot"], j["session"], j["surface"], j["seconds"]) for j in jobs]
            == [(s, run.session(s), m, DURATION) for s, m in SURFACES.items()],
            "JOB_BINDING_CHANGED",
        )
        if run.manual:
            from .manual import verify_source

            verify_source(db, run)
        return {j["slot"]: dict(j) for j in jobs}

    def job(self, run, slot):
        with self.transaction() as db:
            return self._verify(db, run)[slot]

    def change(self, run, slot, old, new, *, reason=None, binding=None):
        require(new in TRANSITIONS[old], "INVALID_TEST_TRANSITION")
        with self.transaction() as db:
            job = self._verify(db, run)[slot]
            require(job["state"] == old, "TEST_JOB_CONFLICT")
            if new == old and job["reason"] == reason:
                return
            now = time.time()
            db.execute(
                """UPDATE jobs SET state=?,reason=?,updated=?,binding=coalesce(?,binding)
                          WHERE run=? AND slot=?""",
                (new, reason, now, encode(binding) if binding is not None else None, run.id, slot),
            )
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run.id, slot, new, reason, now))

    def status(self):
        with self.transaction() as db:
            return [dict(j) for j in db.execute("SELECT * FROM jobs ORDER BY run,slot")]
