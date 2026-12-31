"""Private queue and fixture transports only. No service, live data or acceptance."""

from types import SimpleNamespace
import sqlite3

import pytest

from scripts.ops import offline_schedule_requests_v1 as q
from scripts.ops import offline_schedule_windows_v1 as windows
from scripts.ops import offline_schedule_preparation_v1 as prep
from scripts.ops import offline_schedule_external_v1 as external
from scripts.ops import offline_schedule_funding_v2 as funding

NS = 1_000_000_000


def allow():
    pass


@pytest.fixture
def office(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    pins = {}
    keeper = SimpleNamespace(lookup=pins.get, keep=pins.__setitem__)
    t = SimpleNamespace(now=0, folder=folder, keeper=keeper, pins=pins, path=folder / q._FILE)
    t.clock = lambda: t.now
    t.pause = lambda seconds: setattr(t, "now", t.now + round(seconds * NS))
    monkeypatch.setattr(q, "time", SimpleNamespace(monotonic_ns=t.clock, sleep=t.pause))
    q.register(folder, "study", keeper)
    t.scope = lambda: q.programme(folder, "study", keeper, 60 * NS, opening=1, role="author")
    t.request = lambda stop=60 * NS: q.wait(stop, allow, t.clock)
    return t


def test_restart_and_rolling_bound(office):
    t = office
    stamps = []
    for _ in range(70):
        with t.scope():
            t.request()
            stamps.append(t.now)
    assert q._LIMIT == 18
    assert all(b - a >= 2 * NS for a, b in zip(stamps, stamps[18:]))
    assert stamps[-1] < 9 * NS
    assert q._scope.get() is None
    with pytest.raises(FileExistsError):
        q.register(t.folder, "study", t.keeper)


@pytest.mark.parametrize("earlier", [True, False])
def test_waiting_priority_and_fifo(office, earlier):
    t = office

    def turn(connection, ticket, stop):
        return q._turn(
            connection, t.pins[q._KEY], "study", q._identity(t.path), ticket, stop, t.clock
        )

    with t.scope(), q._open(t.path) as first, q._open(t.path) as other:
        t.request()
        a, _, _ = turn(first, None, 60 * NS)
        short = (9 if earlier else 60) * NS
        b, _, _ = turn(other, None, short)
        t.pause(0.2)
        assert bool(turn(first, a, 60 * NS)[1]) == earlier
        assert bool(turn(other, b, short)[1]) != earlier
        t.pause(0.2)
        assert (turn(first, a, 60 * NS) if earlier else turn(other, b, short))[1] == 0


def test_abandoned_and_expired(office):
    t = office
    with t.scope(), q._open(t.path) as db:
        with db:
            db.executemany(
                "INSERT INTO queue(deadline,heartbeat) VALUES (?,?)", [(NS, 0), (9 * NS, 0)]
            )
        t.pause(2)
        t.request()
        assert db.execute("SELECT COUNT(*) FROM queue").fetchone() == (0,)


@pytest.mark.parametrize(
    "cause", ["deadline", "veto", "lock", "pin", "clock", "replaced", "missing"]
)
def test_fail_closed(office, cause):
    t = office
    with t.scope(), q._open(t.path) as db:
        t.pause(1)
        t.request()
        stop = t.now + 50_000_000

        def veto():
            if cause == "veto" and t.now > NS:
                raise RuntimeError("veto")

        if cause == "lock":
            db.execute("BEGIN EXCLUSIVE")
        if cause == "pin":
            t.pins.clear()
        if cause == "clock":
            t.now -= 1
        if cause == "replaced":
            t.path.rename(t.folder / "other")
            t.path.touch(mode=0o600)
        if cause == "missing":
            t.path.unlink()
        with pytest.raises((ValueError, RuntimeError, FileNotFoundError, sqlite3.DatabaseError)):
            q.wait(stop, veto, t.clock)
        if cause in ("deadline", "lock"):
            assert t.now == stop
        if cause == "missing":
            assert not t.path.exists()
        if cause in ("veto", "deadline"):
            assert db.execute("SELECT COUNT(*) FROM queue").fetchone() == (0,)
    assert q._scope.get() is None


def test_lost_grant_and_foreign_programme(office, monkeypatch):
    t = office
    with (
        q.programme(t.folder, "unrelated", t.keeper, NS, opening=1, role="witness"),
        pytest.raises(ValueError, match="CUSTODY"),
    ):
        t.request()
    orig = q._turn

    def slow(*args):
        reply = orig(*args)
        if not t.now:
            t.pause(0.01)
        return reply

    monkeypatch.setattr(q, "_turn", slow)
    with t.scope():
        t.request()
        assert t.now >= q._STEP


def test_transport_retry_then_final_and_late(office, monkeypatch):
    t = office
    monkeypatch.setattr(
        windows.h, "_now", lambda: external.pd.Timestamp(t.now, unit="ns", tz="UTC")
    )
    monkeypatch.setattr(windows.s, "_guard", lambda veto: None)
    monkeypatch.setattr(q.market.okx.RateLimiter, "wait", lambda self: None)
    monkeypatch.setattr(q.market.okx, "time", q.time)
    attempts = []

    def fetch(*args, **kwargs):
        attempts.append(t.now)
        return (429 if len(attempts) == 1 else 200, b"ok", {})

    with t.scope():
        limiter = windows._MinuteLimiter(windows.h._now(), lambda: False)
        status, _, _ = q.market.okx.fetch_with_retry(
            "fixture", timeout_seconds=1, max_response_bytes=20, rate_limiter=limiter, fetcher=fetch
        )
        assert status == 200 and len(attempts) == 2 and limiter.sent == attempts[-1]
        final = external._Limiter(allow, final=True)
        final.wait()
        assert final.sent.value - attempts[-1] >= q._STEP
        with q._open(t.path) as db:
            assert db.execute(
                "SELECT channel,grants,transport_retries FROM totals ORDER BY channel"
            ).fetchall() == [("final", 1, 0), ("window", 2, 1)]
        t.now = 60 * NS
        with pytest.raises(ValueError, match="REQUEST_LATE"):
            final.wait()
        with pytest.raises(ValueError, match="WINDOW_RETRY_CLOCK"):
            limiter.wait()


def test_funding_retry_and_first_valid(office, monkeypatch):
    t = office
    calls = []

    class Response:
        status = 200

        def __init__(self, host, timeout):
            assert host == "fixture" and 0 < timeout <= NS

        def request(self, *args):
            calls.append(t.now)

        def getresponse(self):
            return self

        def read(self, limit):
            return b"fixture"

        def close(self):
            pass

    monkeypatch.setattr(prep, "HTTPSConnection", Response)
    monkeypatch.setattr(funding, "_retry_ns", lambda *a, **kw: 10_000_000)
    monkeypatch.setattr(funding, "_pending", lambda *a: len(calls) == 1)
    monkeypatch.setattr(prep.fresh, "time", q.time)
    query = dict(host="fixture", path="/", query=dict(instId="fixture"))
    with t.scope():
        result = funding._fresh_page(
            query, allow, t.clock, NS, dict(attempts=3), 1, True, None, allow
        )
        assert len(result["rejected"]) == 1 and len(calls) == 2
        assert result["sent_ns"] == calls[1] >= q._STEP
        with pytest.raises(ValueError, match="REQUEST_LATE"):
            funding._capture(query, allow, t.clock, t.now + 1)
        assert len(calls) == 2


def test_book_stream_does_not_consume_http(office, monkeypatch):
    t = office
    seen = []

    def page(request, sent, until):
        seen.append((request[0], sent, until))
        return {}

    monkeypatch.setattr(prep, "clock", t.clock)
    monkeypatch.setattr(prep.streams, "enabled", lambda *a: True)
    monkeypatch.setattr(prep.streams, "Reader", lambda *a: SimpleNamespace(page=page, close=allow))
    monkeypatch.setattr(prep.streams, "route", lambda req: req)
    monkeypatch.setattr(prep, "_requests", lambda *a: [("mark",), ("book",), ("mark",)])
    monkeypatch.setattr(prep, "_page", page)
    case = dict(at=23, day=dict(window=dict(native="fixture"), opening_ns=120 * NS))
    with t.scope():
        prep._capture(case, dict(samples=1), allow, limiter=SimpleNamespace(wait=allow))
    assert seen[:2] == [("mark", 0, 23 * NS), ("book", 0, 23 * NS)]
    assert seen[2][1] == q._STEP + q._HANDOFF
    with q._open(t.path) as db:
        assert db.execute("SELECT channel,grants FROM totals").fetchall() == [("mark", 2)]


def test_backoff_cannot_cross_close(office, monkeypatch):
    t = office
    t.now = 60 * NS - 1_000_000
    monkeypatch.setattr(
        windows.h, "_now", lambda: external.pd.Timestamp(t.now, unit="ns", tz="UTC")
    )
    monkeypatch.setattr(windows.s, "_guard", lambda veto: None)
    calls = []

    def fail(url, *, timeout_seconds, max_response_bytes):
        calls.append(timeout_seconds)
        return 503, b"", {}

    with t.scope(), pytest.raises(ValueError, match="REQUEST_BACKOFF"):
        q.market.okx.fetch_with_retry(
            "fixture",
            timeout_seconds=15,
            max_response_bytes=20,
            rate_limiter=windows._MinuteLimiter(external.pd.Timestamp(0, tz="UTC"), lambda: False),
            fetcher=fail,
        )
    assert calls == [0.001]
    assert t.now == 60 * NS - 1_000_000


def test_damaged_and_busy_are_distinct():
    assert q._busy(sqlite3.OperationalError("database is locked"))
    assert not q._busy(sqlite3.OperationalError("database disk image is malformed"))


def test_veto_during_backoff(office):
    t = office

    def stop():
        if t.now:
            raise RuntimeError("veto")

    with t.scope():
        budget = q.wait(NS, stop, t.clock)
        with pytest.raises(RuntimeError, match="veto"):
            budget.pause(0.1)
    with q._open(t.path) as db:
        assert db.execute("SELECT grants FROM totals").fetchall() == [(1,)]
        assert db.execute("SELECT * FROM queue").fetchall() == []
