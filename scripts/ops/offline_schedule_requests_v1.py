"""One private, process-shared HTTP queue per registered offline research programme."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from hashlib import sha256
import os
import secrets
import sqlite3
import stat
import time

from scripts.ops import scheduled_research_market_data_v1 as market

_PERIOD = 2_000_000_000
_LIMIT = market.okx.REQUESTS_PER_TWO_SECONDS
_STEP = (_PERIOD + _LIMIT - 1) // _LIMIT
# Reserve a bounded hand-off after committing. Never consume a delayed grant in a burst.
_HANDOFF = 5_000_000
_POLL = 25_000_000
_FILE = "research-requests.sqlite"
_KEY = "research-requests-v1"
_scope = ContextVar("offline_schedule_requests", default=None)


def _identity(path):
    info = path.lstat()
    if (
        path.resolve() != path
        or not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise ValueError("REQUEST_FILE")
    return info.st_dev, info.st_ino


def _pin(trusted, identity, generation):
    return sha256(f"{_KEY}:{trusted}:{identity}:{generation}".encode()).hexdigest()


def _open(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0))


def register(office, trusted, keeper):
    """Create once under the programme registration lock. Never initialise on poll."""
    path = office / _FILE
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    identity = _identity(path)
    generation = secrets.token_hex(32)
    with _open(path) as db, db:
        db.execute("CREATE TABLE pacing (generation TEXT NOT NULL, last_ns INTEGER NOT NULL)")
        db.execute("INSERT INTO pacing VALUES (?, -1)", (generation,))
        db.execute(
            "CREATE TABLE totals (opening INTEGER, role TEXT, channel TEXT, "
            "grants INTEGER, transport_retries INTEGER, wait_ns INTEGER, "
            "PRIMARY KEY(opening,role,channel))"
        )
        db.execute(
            "CREATE TABLE queue (ticket INTEGER PRIMARY KEY AUTOINCREMENT, "
            "deadline INTEGER NOT NULL, heartbeat INTEGER NOT NULL)"
        )
    pin = _pin(trusted, identity, generation)
    keeper.keep(_KEY, pin)
    if keeper.lookup(_KEY) != pin:
        raise ValueError("REQUEST_CUSTODY")


@contextmanager
def programme(office, trusted, keeper, observation_before_ns, *, opening, role):
    """Scope synchronous readers only. Replay never needs to acquire a slot."""
    if _scope.get() is not None:
        raise ValueError("REQUEST_NESTED")
    token = _scope.set((office / _FILE, trusted, keeper, observation_before_ns, opening, role))
    try:
        yield
    finally:
        _scope.reset(token)


def _time_left(deadline, clock):
    left = deadline - clock()
    if left <= 0:
        raise ValueError("REQUEST_LATE")
    return left


def _turn(db, pin, trusted, identity, ticket, deadline, clock, meter=None):
    """One short transaction. No sleep, network I/O or external callback except the clock."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        [(generation, last)] = db.execute("SELECT generation, last_ns FROM pacing")
        if _pin(trusted, identity, generation) != pin:
            raise ValueError("REQUEST_CUSTODY")
        mono = time.monotonic_ns()
        if not -1 <= last <= mono:
            raise ValueError("REQUEST_CLOCK")
        now = clock()
        if now >= deadline:
            raise ValueError("REQUEST_LATE")
        # A stopped or crashed process cannot reserve a turn. A returning owner must rejoin.
        db.execute("DELETE FROM queue WHERE deadline<=? OR heartbeat<=?", (now, mono - _PERIOD))
        if (
            ticket is None
            or not db.execute(
                "UPDATE queue SET heartbeat=? WHERE ticket=?", (mono, ticket)
            ).rowcount
        ):
            ticket = db.execute(
                "INSERT INTO queue(deadline,heartbeat) VALUES (?,?)", (deadline, mono)
            ).lastrowid
        (first,) = db.execute(
            "SELECT ticket FROM queue ORDER BY deadline,ticket LIMIT 1"
        ).fetchone()
        delay = 0 if last == -1 else max(0, last + _STEP + _HANDOFF - mono)
        if ticket != first or delay:
            return ticket, min(delay or _POLL, _POLL), None
        db.execute("DELETE FROM queue WHERE ticket=?", (ticket,))
        if meter is not None:
            opening, role, channel, retry, started = meter
            db.execute(
                "INSERT INTO totals VALUES (?,?,?,1,?,?) "
                "ON CONFLICT(opening,role,channel) DO UPDATE SET "
                "grants=grants+1, transport_retries=transport_retries+excluded.transport_retries, "
                "wait_ns=wait_ns+excluded.wait_ns",
                (opening, role, channel, int(retry), mono - started),
            )
        granted = time.monotonic_ns()
        db.execute("UPDATE pacing SET last_ns=?", (granted,))
        return None, 0, granted


def _busy(exc):
    code = getattr(exc, "sqlite_errorcode", None)
    if code is None:  # Python 3.10 does not expose SQLite error codes.
        return str(exc) in {"database is locked", "database table is locked"}
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _budget(deadline, guard, clock):
    def pause(seconds):
        guard()
        delay = int(seconds * 1_000_000_000)
        if delay >= _time_left(deadline, clock):
            raise ValueError("REQUEST_BACKOFF")
        time.sleep(seconds)
        guard()
        _time_left(deadline, clock)

    return market.okx.AttemptBudget(_time_left(deadline, clock) / 1_000_000_000, pause)


def wait(deadline, guard, clock, *, channel="http", retry=False):
    """Admit one HTTP attempt, earliest exclusive UTC deadline first, FIFO on ties."""
    scope = _scope.get()
    if scope is None:
        return
    path, trusted, keeper, observation, opening, role = scope
    meter = opening, role, channel, retry, time.monotonic_ns()
    if deadline is None:
        deadline = observation
    _time_left(deadline, clock)
    identity = _identity(path)
    ticket = None
    with _open(path) as db:
        try:
            while True:
                guard()
                pin = keeper.lookup(_KEY)
                _time_left(deadline, clock)
                if _identity(path) != identity:
                    raise ValueError("REQUEST_REPLACED")
                try:
                    ticket, delay, granted = _turn(
                        db, pin, trusted, identity, ticket, deadline, clock, meter
                    )
                except sqlite3.OperationalError as exc:
                    if not _busy(exc):
                        raise
                    delay = _POLL
                left = _time_left(deadline, clock)
                if not delay:
                    if time.monotonic_ns() <= granted + _HANDOFF:
                        return _budget(deadline, guard, clock)
                    continue
                time.sleep(min(left, delay) / 1_000_000_000)
        finally:
            if ticket is not None:
                try:
                    with db:
                        db.execute("DELETE FROM queue WHERE ticket=?", (ticket,))
                except sqlite3.OperationalError as exc:
                    if not _busy(exc):
                        raise
                    # A concurrent writer holds the database. The heartbeat will expire.


def verify(office, trusted, keeper, *, unused=False):
    """Reopen the original queue, never re-create it after an uncertain registration."""
    path = office / _FILE
    identity = _identity(path)
    pin = keeper.lookup(_KEY)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        [(generation, last)] = db.execute("SELECT generation, last_ns FROM pacing")
        if _pin(trusted, identity, generation) != pin or _identity(path) != identity:
            raise ValueError("REQUEST_CUSTODY")
        if unused and (
            last != -1
            or db.execute("SELECT 1 FROM totals LIMIT 1").fetchone()
            or db.execute("SELECT 1 FROM queue LIMIT 1").fetchone()
        ):
            raise ValueError("REQUEST_ALREADY_USED")
