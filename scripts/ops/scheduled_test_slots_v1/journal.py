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
RECEIVER_MAX_AGE_S = 3600
PROJECT = "rauterfrank-ui/Peak_Trade"
WORKFLOW = ".github/workflows/scheduled-offline-research.yml"
WORKFLOW_ID = 434233593
FIVE_SLOT_TITLE = "PeakTrade v1 | Shadow 1 | Paper 2 | Testnet 3 | Shadow 4 | Paper 5"
ALL_SLOTS = (1, 2, 3, 4, 5)
ROLES = {
    1: "DECISION",
    2: "SIMULATED_ECONOMICS",
    3: "TESTNET_DIAGNOSTICS",
    4: "INDEPENDENT_DECISION",
    5: "INDEPENDENT_SIMULATED_ECONOMICS",
}
# Keep the four existing job identities, CHECK constraint and authority intact.
# Only a new scheduled run may add this fifth, separately owned handoff.
PLAN = """CREATE TABLE IF NOT EXISTS slot_plans_v1(
    run INTEGER PRIMARY KEY REFERENCES runs(id),
    source TEXT NOT NULL, requested TEXT NOT NULL, session TEXT UNIQUE NOT NULL,
    state TEXT NOT NULL, binding TEXT, result TEXT, updated REAL NOT NULL)"""
# Disjoint, exactly representable JSON integers. Consumers keep their existing numeric
# session format and the original source is explicit in every journal identity.
RESEARCH_BASE = 1 << 51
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
    "QUEUED": {"QUEUED", "PREPARING", "EXPIRED", "NOT_REQUESTED"},
    "PREPARING": {"PREPARING", "STARTING", "BLOCKED", "EXPIRED"},
    "STARTING": {"RETURNED", "UNCERTAIN"},
    "UNCERTAIN": {"STARTING", "RECONCILED"},
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def selection(slots):
    require(
        type(slots) is list
        and slots
        and all(type(s) is int and s in ALL_SLOTS for s in slots)
        and sorted(set(slots)) == sorted(slots),
        "INVALID_SLOT_SELECTION",
    )
    return sorted(slots)


def assignments(slots):
    return [
        dict(
            slot=s,
            lane=f"LANE_{s}",
            surface=SURFACES.get(s, "TESTNET"),
            role=ROLES[s],
            seconds=DURATION,
            enabled=s in slots,
            selection="DEMO_RANKED" if s == 3 else "N5",
            gate="OPERATOR_START" if s == 3 else "LOCAL_TEST",
            authority="NONE",
        )
        for s in ALL_SLOTS
    ]


def has_plans(db):
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='slot_plans_v1'"
        ).fetchone()
        is not None
    )


def recovery_check(slot, state, reason):
    """Diagnostics only. All decisions stay with the original guarded consumers."""
    if state == "EXPIRED":
        return "NEXT_SCHEDULE_ONLY"
    if reason in ("SCHEDULER_HOLD", "LOCAL_PAUSE"):
        return "WAIT_FOR_CLEAR_STOP_AND_PREFLIGHT"
    if reason in (
        "SLOT_PLAN_CHANGED",
        "SLOT3_SOURCE_CHANGED",
        "PREPARATION_CHANGED",
        "PAPER_APPROVAL_CHANGED",
    ):
        return "VERIFY_ORIGINAL_SELECTION_AND_APPROVAL"
    if reason in ("PRIOR_SESSION_UNRESOLVED", "SLOT3_UNRESOLVED", "BUSY"):
        return "WAIT_FOR_PRIOR_SESSION_RELEASE"
    if slot == 4 and reason == "RANKED_SLOT_CAP23_OUTSIDE_SELECTION_WINDOW":
        return "REQUIRE_N5_THROUGH_SLOT4_END"
    if reason == "WAIT_REGISTERED_RECOVERY":
        return "WAIT_FOR_ORIGINAL_START_TO_EXPIRE"
    if slot == 3:
        if state == "STARTING":
            if reason == "SLOT3_RECOVERY_WINDOW_ENDED":
                return "VERIFY_TERMINAL_EVIDENCE_ONLY"
            return "VERIFY_ORIGINAL_REGISTRATION_OR_TERMINAL_EVIDENCE"
        if state == "WAIT_START":
            return "VERIFY_PREPARATION_AND_FRESH_LOCAL_START"
        return "VERIFY_PUBLIC_INPUT_AND_RANKED_NOMINATION"
    if state in ("QUEUED", "PREPARING"):
        return "RECHECK_N5_AND_PREPARATION_BEFORE_DEADLINE"
    if slot in (1, 4):
        return "VERIFY_SHADOW_COMPLETION_OR_SEALED_ABORT"
    if reason == "PAPER_ORIGINAL_WINDOW_REQUIRED":
        return "VERIFY_ORIGINAL_WINDOW_OR_CLOSEOUT"
    return "VERIFY_PAPER_CLOSEOUT_OR_RESUME_ORIGINAL_WINDOW"


def _plan_source(run, slots, tick=None):
    if run.research:
        from src.experiments.double_play_comparison_lock_v1 import digest

        require(tick is not None, "STUDY_TICK_MISSING")
        return encode([run.identity(), "study_clock.v1", assignments(slots), digest(tick)])
    return encode([run.identity(), FIVE_SLOT_TITLE, assignments(slots)])


def plan_for(db, run):
    if not has_plans(db):
        require(not run.research, "STUDY_TICK_PLAN")
        return None
    row = db.execute("SELECT * FROM slot_plans_v1 WHERE run=?", (run.id,)).fetchone()
    if row is None:
        require(not run.research, "STUDY_TICK_PLAN")
        return None
    slots = selection(json.loads(row["requested"]))
    tick = None
    if run.research:
        from scripts.ops.autonomy_control_v1.forschungszeit import verify

        tick = verify(db, run, slots)
    require(
        not run.manual
        and row["source"] == _plan_source(run, slots, tick)
        and row["session"] == run.session(3)
        and row["state"]
        in {"NOT_REQUESTED", "QUEUED", "WAIT_START", "STARTING", "RETURNED", "EXPIRED"}
        and (row["state"] == "NOT_REQUESTED") == (3 not in slots),
        "SLOT_PLAN_CHANGED",
    )
    return dict(row, requested=slots)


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
            and data["id"] < RESEARCH_BASE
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

    @property
    def research(self):
        return RESEARCH_BASE <= self.id < MANUAL_BASE

    def identity(self):
        if self.research:
            require(self.attempt == 1, "STUDY_ATTEMPT")
            return encode(
                [
                    PROJECT,
                    "study_clock.v1",
                    None,
                    "pinned",
                    "research",
                    self.id,
                    self.sha,
                    self.created,
                ]
            )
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
        if slot == 3:
            # The existing Testnet archive scanner recognizes this namespace.
            return f"slot3-demo-scheduled-{self.id}"
        return f"scheduled-{self.id}-s{slot}"


def paper_end(root, started, duration, revision, *, pending_at=None):
    """Credit only paired exits and resumes from this scheduled lane's journal."""
    end = started + duration
    match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s([25])", root.name)
    if not match or int(match[1]) >= MANUAL_BASE:
        return end
    queue = Journal(root.parent)
    require(
        queue.db.is_file() and not queue.db.is_symlink() and root.resolve() == root,
        "PAPER_CLOCK_JOURNAL_REQUIRED",
    )
    number, slot = map(int, match.groups())
    with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not has_plans(db):
            return end
        source = db.execute(
            "SELECT source,first_attempt FROM runs WHERE id=?", (number,)
        ).fetchone()
        require(source is not None, "PAPER_CLOCK_RUN")
        run = Run(number, revision, json.loads(source["source"])[-1], source["first_attempt"])
        plan = plan_for(db, run)
        if not plan:
            return end
        job = queue._verify(db, run)[slot]
        binding = json.loads(job["binding"])
        cfg = binding["config"]
        require(
            slot in plan["requested"]
            and duration == DURATION
            and db.execute("SELECT root FROM host").fetchone()[0] == str(root.parent)
            and cfg["session_id"] == root.name
            and cfg["lane"] == f"LANE_{slot}"
            and cfg["n5_source"]["repository_sha"] == revision
            and binding["dispatch_at"] <= started,
            "PAPER_CLOCK_SCOPE",
        )
        events = db.execute(
            "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
            (number, slot),
        ).fetchall()
    require(
        events and tuple(events[-1]) == (job["state"], job["reason"], job["updated"]),
        "PAPER_CLOCK_HEAD",
    )
    if pending_at is not None:
        require(job["state"] == "UNCERTAIN", "PAPER_CLOCK_NOT_INTERRUPTED")
        events.append(("STARTING", "PAPER_RESUME", pending_at))
    state, previous, active, cause = "QUEUED", run.created, False, None
    for target, reason, at in events:
        require(
            target in TRANSITIONS[state] and previous <= at < float("inf"), "PAPER_CLOCK_HISTORY"
        )
        if target == "STARTING":
            if active:
                require(
                    reason == "PAPER_RESUME"
                    and started <= previous < end
                    and (
                        cause == "INTERRUPTED"
                        or cause == f"SLOT_{slot}_EXIT_2"
                        or re.fullmatch(rf"SLOT_{slot}_EXIT_-[1-9][0-9]*", cause or "")
                    ),
                    "PAPER_CLOCK_UNPROVEN",
                )
                end += at - previous
            else:
                require(
                    reason is None and binding["dispatch_at"] <= at <= started, "PAPER_CLOCK_START"
                )
                active = True
        state, cause, previous = target, reason, at
    require(active, "PAPER_CLOCK_START")
    return end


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
            if has_plans(db):
                db.execute(
                    """UPDATE slot_plans_v1 SET state='EXPIRED', updated=?
                        WHERE state IN ('QUEUED','WAIT_START') AND run IN
                        (SELECT id FROM runs WHERE deadline<=?)""",
                    (now, now),
                )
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

    def enqueue(self, run, *, requested=None, study=None, tick=None):
        require(0 < run.id < MANUAL_BASE, "GITHUB_RUN_ID_REQUIRED")
        require(run.research == (tick is not None), "STUDY_SIGNAL_SOURCE")
        if run.research:
            require(study is not None and requested == [study["slot"]], "STUDY_SIGNAL_SCOPE")
        deadline = self.deadline(run)
        with self.transaction() as db:
            if study is not None:
                from scripts.ops.autonomy_control_v1.studien import reserve

                require(time.time() < deadline, "STUDY_DEADLINE")
                if not reserve(db, run, study, requested):
                    return None
            if run.research:
                from scripts.ops.autonomy_control_v1.forschungszeit import record

                record(db, run, study, tick)
            new = self._enqueue(db, run, deadline)
            if requested is not None:
                slots = selection(requested)
                if new:
                    db.execute(PLAN)
                    db.execute(
                        "INSERT INTO slot_plans_v1 VALUES(?,?,?,?,?,NULL,NULL,?)",
                        (
                            run.id,
                            _plan_source(run, slots, tick),
                            encode(slots),
                            run.session(3),
                            "QUEUED" if 3 in slots else "NOT_REQUESTED",
                            time.time(),
                        ),
                    )
                if run.research:
                    # Never submit the other lanes, even briefly, or wait on their locks.
                    at = time.time()
                    for slot in SURFACES.keys() - set(slots):
                        db.execute(
                            "UPDATE jobs SET state='NOT_REQUESTED',updated=? WHERE run=? AND slot=?",
                            (at, run.id, slot),
                        )
                        db.execute(
                            "INSERT INTO events VALUES(?,?, 'NOT_REQUESTED',NULL,?)",
                            (run.id, slot, at),
                        )
                bound = plan_for(db, run)
                require(bound and bound["requested"] == slots, "SLOT_PLAN_CHANGED")
            else:
                require(plan_for(db, run) is None, "SLOT_PLAN_REQUIRED")
            return new

    def plan(self, run):
        with self.transaction() as db:
            self._verify(db, run)
            return plan_for(db, run)

    def pending_recovery(self, revision):
        with self.transaction() as db:
            if not has_plans(db):
                return set()
            return {
                r[0]
                for r in db.execute(
                    """SELECT j.run FROM jobs j JOIN slot_plans_v1 p
                ON p.run=j.run JOIN runs r ON r.id=j.run
                WHERE json_extract(r.source,'$[6]')=? AND
                (j.state IN ('STARTING','UNCERTAIN') OR
                 (j.state='PREPARING' AND r.deadline<=?))""",
                    (revision, time.time()),
                )
            }

    def unfinished_preparation(self, run, slot):
        """A missing PID or empty directory is never proof of a missed start."""
        with self.transaction() as db:
            row = self._verify(db, run)[slot]
            plan = plan_for(db, run)
            events = db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
                (run.id, slot),
            ).fetchall()
            require(
                plan
                and slot in plan["requested"]
                and row["state"] == "PREPARING"
                and events
                and events[-1]["at"] == row["updated"]
                and events[-1]["reason"] == row["reason"]
                and all(
                    e["state"] in ("QUEUED", "PREPARING") and run.created <= e["at"] <= time.time()
                    for e in events
                )
                and events[-1]["state"] == "PREPARING",
                "PREPARATION_HISTORY",
            )
            return json.loads(row["binding"])

    def _enqueue(self, db, run, deadline):
        """One transaction covers the source and all four jobs."""
        existing = db.execute("SELECT source FROM runs WHERE id=?", (run.id,)).fetchone()
        if existing is None:
            from scripts.ops.paper_evidence_v1.scope import check_run

            check_run(self.root, run)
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
            if run.research and new == "STARTING":
                from scripts.ops.autonomy_control_v1.forschungszeit import verify

                tick = verify(db, run, [slot])
                if "timing" in tick:
                    from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp

                    permit = binding.get("study_start") if isinstance(binding, dict) else None
                    body = permit.get("body") if isinstance(permit, dict) else None
                    bounds = tick["timing"]
                    require(
                        old == "PREPARING"
                        and isinstance(body, dict)
                        and permit.get("sha256") == digest(body)
                        and body.get("tick") == digest(tick)
                        and body.get("schema") == bounds["schema"]
                        and body.get("study") == tick["study"]
                        and pin(body.get("head"))
                        and pin(body.get("selection"))
                        and stamp(body.get("checked_ns"))
                        and stamp(body.get("latest_ns"))
                        and max(tick["at_ns"], bounds["selection_by_ns"] or 0)
                        <= body["checked_ns"]
                        <= body["latest_ns"]
                        <= bounds["latest_ns"],
                        "STUDY_START_RECEIPT",
                    )
                    check_study_start(run, slot, permit)
            db.execute(
                """UPDATE jobs SET state=?,reason=?,updated=?,binding=coalesce(?,binding)
                          WHERE run=? AND slot=?""",
                (new, reason, now, encode(binding) if binding is not None else None, run.id, slot),
            )
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run.id, slot, new, reason, now))

    def note_hold(self, run, slot, reason):
        # A check cannot alter the session or reset its clock. A later state
        # transition supersedes the diagnostic without changing evidence.
        with self.transaction() as db:
            plan = plan_for(db, run)
            if not plan or slot not in plan["requested"]:
                return
            row = plan if slot == 3 else self._verify(db, run)[slot]
            if row["state"] not in ("QUEUED", "PREPARING", "STARTING", "WAIT_START", "UNCERTAIN"):
                return
            db.execute("""CREATE TABLE IF NOT EXISTS slot_rechecks_v1(
                run INTEGER, slot INTEGER, state TEXT, updated REAL, reason TEXT,
                checked REAL, PRIMARY KEY(run,slot))""")
            db.execute(
                "INSERT OR REPLACE INTO slot_rechecks_v1 VALUES(?,?,?,?,?,?)",
                (run.id, slot, row["state"], row["updated"], reason, time.time()),
            )

    def status(self):
        with self.transaction() as db:
            jobs = [dict(j) for j in db.execute("SELECT * FROM jobs ORDER BY run,slot")]
            if not has_plans(db):
                return jobs
            plans = {}
            for record in db.execute("SELECT r.* FROM runs r JOIN slot_plans_v1 p ON p.run=r.id"):
                source = json.loads(record["source"])
                run = Run(record["id"], source[-2], source[-1], record["first_attempt"])
                plan = plan_for(db, run)
                plans[run.id] = plan["requested"]
                jobs.append(
                    dict(
                        run=run.id,
                        slot=3,
                        session=plan["session"],
                        surface="TESTNET",
                        seconds=DURATION,
                        state=plan["state"],
                        binding=None,
                        reason=None,
                        updated=plan["updated"],
                    )
                )
            checks = {}
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='slot_rechecks_v1'"
            ).fetchone():
                checks = {
                    (r["run"], r["slot"], r["state"], r["updated"]): r
                    for r in db.execute("SELECT * FROM slot_rechecks_v1")
                }
            for job in jobs:
                if job["run"] in plans and job["slot"] not in plans[job["run"]]:
                    job.update(state="NOT_REQUESTED", reason=None)
                elif job["run"] in plans and job["state"] in (
                    "QUEUED",
                    "PREPARING",
                    "WAIT_START",
                    "UNCERTAIN",
                    "STARTING",
                    "EXPIRED",
                ):
                    check = checks.get((job["run"], job["slot"], job["state"], job["updated"]))
                    cause = check["reason"] if check else job["reason"]
                    if cause or job["state"] in ("EXPIRED", "WAIT_START", "UNCERTAIN"):
                        job["recovery"] = dict(
                            reason=cause or job["state"],
                            checked_at=check["checked"] if check else job["updated"],
                            next_check=recovery_check(job["slot"], job["state"], cause),
                        )
            return sorted(jobs, key=lambda job: (job["run"], job["slot"]))


def check_study_start(run, slot, permit):
    from src.experiments.double_play_comparison_lock_v1 import read
    from scripts.ops.autonomy_control_v1 import steuerung

    value = read(permit, permit["sha256"])
    require(
        run.research
        and slot in (4, 5)
        and value["authority"] == "NONE"
        and value["session"] == run.session(slot)
        and not steuerung.paused()
        and value["checked_ns"] <= time.time_ns() <= value["latest_ns"],
        "STUDY_START_EXPIRED",
    )
