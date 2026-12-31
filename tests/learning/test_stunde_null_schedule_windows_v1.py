"""Private prospective windows, synthetic time and public responses only."""

from contextlib import contextmanager
from types import SimpleNamespace
from dataclasses import replace
import pytest
import pandas as pd

from scripts.ops import offline_schedule_windows_v1 as subject
from tests.learning import test_stunde_null_schedule_research_v1 as prior
from tests.learning.test_stunde_null_schedule_research_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    study as study,
    custody as custody,
    auto as auto,
    measured as measured,
    ready as ready,
    prepared as prepared,
    possible as possible,
    policy as policy,
)
from tests.ops import test_offline_trial_cycle_v1 as sample

s, h = subject.s, subject.h
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def minutes(t, monkeypatch):
    t.calls = []
    t.native = t.contract["native"]
    t.index = t.native.removesuffix("-SWAP")

    def page(endpoint, params, limiter):
        close = pd.Timestamp(int(params["after"]), unit="ms", tz="UTC")
        assert close <= h._now() < close + h.MINUTE
        start = t.second if close >= t.second else t.first
        i = int((close - start) // h.MINUTE)
        assert 0 <= i < 360
        (role,) = [k for k, (uri, _) in subject.market.SERIES.items() if uri == endpoint]
        assert params["instId"] == (t.index if role == "index" else t.native)
        assert params["limit"] == "100" and (
            params.get("bar") == "1m" if role != "funding" else "bar" not in params
        )
        t.calls.append((close, role))
        row = sample.minute(
            dict(native=t.native, underlying=t.index, first_close=h._z(start)),
            i,
            "moderate" if start == t.first else "flat",
        )
        return row["responses"][role]["body"].encode(), None

    monkeypatch.setattr(subject.market, "read_page", page)


@pytest.fixture
def registered(possible, monkeypatch):
    t = possible
    r = t.run_roles
    t.run_roles = subject.RoleWindows(t.handler, r.approval, r.policy_pin, r.context_source)
    assert (res := t.step())["status"] == "WAIT_READBACK", res
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert (res := t.step())["status"] == "WAIT_REVIEW", res
    prior._supply_context(t, monkeypatch)
    assert t.step()["status"] == "WAIT_REVIEW"
    t.clock.now += 58000
    result = t.step()
    assert result["status"] == "REGISTERED", result
    t.work = next(t.store.rglob("chain.json")).parent
    t.first = h._utc(result["wake"])
    t.second = t.first + 480 * h.MINUTE
    minutes(t, monkeypatch)
    return t


@contextmanager
def _substitute(path, **change):
    before = path.read_bytes()
    altered = dict(s.read_v1(path), **change)
    path.unlink()
    try:
        if change:
            s.publish_v1(path, altered)
        yield
    finally:
        path.write_bytes(before)


def test_reopen_at_first_close(registered):
    t = registered
    assert t.step()["status"] == "WAIT_CLOSE"
    t.clock.now = t.first.timestamp()
    t.run_roles = replace(t.run_roles)
    state = t.step()
    assert state["status"] == "RECEIVED", state
    assert t.step()["status"] == "WAIT_CLOSE" and len(t.calls) == 4
    with _substitute(t.work / "candidate-shadow/plan.json", native="ETH-USDT-SWAP"):
        with pytest.raises(ValueError, match="WINDOW_BINDING"):
            t.step()
    with _substitute(t.private / "window-A.json"):
        with pytest.raises(ValueError, match="WINDOW_MARKER_LOST"):
            t.step()
    t.clock.now += 120
    assert t.step()["status"] == "EXPIRED" and len(t.calls) == 4


def _middle_fixture(t, phase):
    """Simulate a restart just before the last minute, with 358 synthetic middle rows.

    The first and last minute, both registrations, the two settlements and the
    search must go through the public entry point. No result or verdict is seeded.
    """
    folder = t.work / "stunde-null-handoff"
    path = (t.work if phase == "A" else folder / "successor") / "candidate-shadow"
    plan = s.read_v1(path / "plan.json")
    first = h._utc(plan["first_close"])
    previous = s.read_v1(folder / phase / "0.json")
    with s.offline_copy(t.base, t.store):
        read = subject._public(lambda: False)
        for i in range(1, 359):
            close = first + i * h.MINUTE
            t.clock.now = close.timestamp()
            stamp = h._z(close)
            data = read(native=t.native, underlying=t.index, close=stamp)
            event = dict(
                close=stamp, plan=s.dg(plan), requested=stamp, received=stamp, responses=data
            )
            row = dict(event, recorded=stamp)
            parent = dict(parent=s.dg(previous), mandate=previous["mandate"])
            s.publish_v1(folder / (phase + "-intent") / f"{i}.json", dict(parent, event=event))
            s.publish_v1(path / f"observations/{close.value}.json", row)
            previous = dict(parent, minute=s.dg(row), number=i)
            s.publish_v1(folder / phase / f"{i}.json", previous)
    t.clock.now += 60
    t.run_roles = replace(t.run_roles)
    state = t.step()
    assert state["status"] == "WAIT_SETTLEMENT" and state["minutes"] == 360, state
    t.clock.now = h._utc(state["wake"]).timestamp()


def test_two_window_restart(registered):
    t = registered
    t.clock.now = t.first.timestamp()
    assert t.step()["status"] == "RECEIVED"
    _middle_fixture(t, "A")
    state = t.step()
    assert state["status"] == "WAIT_SEARCH", state
    assert len(t.calls) == 1440
    t.clock.now = h._utc(state["wake"]).timestamp()
    t.run_roles = replace(t.run_roles)
    state = t.step()
    assert state["status"] == "FOLLOWUP_REGISTERED" and h._utc(state["wake"]) == t.second, state
    root = t.work / "stunde-null-handoff"
    with (
        _substitute(root / "second.json", search="f" * 64),
        _substitute(root / "successor/candidate-shadow/plan.json", search="f" * 64),
        pytest.raises(ValueError, match="WINDOW_SECOND"),
    ):
        t.step()
    assert len(t.calls) == 1440
    t.clock.now = t.second.timestamp()
    assert t.step()["status"] == "RECEIVED"
    _middle_fixture(t, "B")
    final = t.step()
    assert final["status"] == "MEASURED", final
    assert final["windows"] == s.dg(s.read_v1(t.private / "windows.json"))
    body = final["cycle"]["body"]
    assert body["native"] == t.native and body["roles"] == s.dg(s.read_v1(t.jobs / "complete.json"))
    assert not body["economic_acceptance"] and not body["productive_apply_authorized"]
    t.run_roles = replace(t.run_roles)
    assert t.step() == final
    assert len(set(t.calls)) == len(t.calls) == 2880 and len(t.starts) == 4
    with _substitute(t.work / "s4-schedule/cycle.json", native="ETH-USDT-SWAP"):
        with pytest.raises(ValueError, match="WINDOW_CYCLE_CHANGED"):
            t.step()
    (t.work / "s4-schedule/cycle.json").unlink()
    with pytest.raises(ValueError, match="WINDOW_CYCLE_LOST"):
        t.step()


@pytest.mark.parametrize("reason", ["VETO", "WINDOW_RETRY_CLOCK", "COPY_STOP", "retry"])
def test_public_retry(tmp_path, monkeypatch, reason):
    okx = subject.market.okx
    transport = okx.fetch_with_retry
    receiver, learning = tmp_path.resolve() / "receiver", tmp_path.resolve() / "learning"
    receiver.mkdir()
    learning.mkdir()
    calls = []
    close = pd.Timestamp("2030-01-01T00:01:00Z")
    clock = SimpleNamespace(now=close, veto=False)

    def fake(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            if reason == "VETO":
                clock.veto = None
            if reason == "WINDOW_RETRY_CLOCK":
                clock.now += h.MINUTE
            if reason == "COPY_STOP":
                (learning / "PAUSE").touch()
            return 503, b"", {}
        return 200, b'{"code":"0","data":[1]}', {}

    monkeypatch.setattr(h, "_now", lambda: clock.now)
    monkeypatch.setattr(okx, "time", SimpleNamespace(monotonic=lambda: 10, sleep=lambda _: None))
    monkeypatch.setattr(
        okx, "fetch_with_retry", lambda url, **kw: transport(url, fetcher=fake, **kw)
    )
    with s.offline_copy(receiver, learning):
        reader = subject._public(lambda: clock.veto)
        args = dict(native="ADA-USDT-SWAP", underlying="ADA-USDT", close=h._z(close))
        if reason == "retry":
            assert set(reader(**args)) == set(subject.market.SERIES)
            assert len(calls) == 5 and calls[0] == calls[1]
        else:
            with pytest.raises(ValueError, match=reason):
                reader(**args)
            assert len(calls) == 1
