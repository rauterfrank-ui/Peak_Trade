"""Only synthetic sources, clocks and role executors in private temporary roots."""

from dataclasses import replace
from types import SimpleNamespace
import pytest

from scripts.ops import offline_schedule_supervision_v1 as watch
from tests.learning.test_stunde_null_schedule_windows_v1 import (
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
    registered as registered,
    _middle_fixture,
)
from tests.learning.test_stunde_null_schedule_execution_v1 import source

s, h = watch.s, watch.h
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def _poll(t, **kw):
    packet = t.packet()
    supervisor = watch.ScheduleSupervisor(replace(t.run_roles))
    method = supervisor.drive if kw else supervisor.poll
    return method(packet, trusted=packet["sha256"], copy_pin=t.pin, **kw)


@pytest.fixture
def pair(inbox, policy, custody):
    t = inbox
    t.a.plan["days"].append(dict(t.a.plan["days"][0], slot=1))
    t.create()
    handoff = watch.execution.public.PublicHandoff(t.box, t.witness, lambda *_: None)
    t.run_roles = watch.windows.RoleWindows(
        handoff,
        watch.execution.host.LocalApproval("fixture", "synthetic"),
        policy["pin"],
        lambda *_: None,
    )
    t.start = t.clock.now
    return t


def _states(result):
    return [r["status"] for r in result["days"]]


def test_two_days(pair):
    t = pair
    first = _poll(t)
    assert _states(first) == ["WAIT_SIGNAL", "SCHEDULED"], first
    assert first["wake_ns"] <= watch._now() + s.MIN
    t.clock.now = t.start + 86400
    second = _poll(t)
    assert _states(second) == ["WAIT_SIGNAL", "WAIT_SIGNAL"], second
    assert len(t.a.calls) == 2
    t.clock.now = source.NOW + 1
    third = _poll(t)
    assert _states(third) == ["WAIT_PUBLIC", "WAIT_SIGNAL"], third
    original = third["days"][0]
    assert original["attempt"] == t.run.attempt and original["run"] == t.run.id
    assert original["pending"] == ["generation"]
    t.clock.now += 86400
    current = _poll(t)
    assert _states(current) == ["EXPIRED", "WAIT_CAPACITY"], current
    assert current["days"][0]["phase"] == "PUBLIC"
    assert (
        current["days"][0]["deadline_ns"]
        == (t.run.created + s.journal.RECEIVER_MAX_AGE_S) * watch._NS
    )
    assert current["days"][0]["delivery"] == original["delivery"]
    t.clock.now += 86400
    current = _poll(t)
    assert _states(current) == ["EXPIRED", "MISSED_SIGNAL"]
    assert current["status"] == "SERIES_ENDED" and current["wake_ns"] is None
    assert _poll(t)["days"] == current["days"]
    assert len(t.a.calls) == 2 and watch.intake.review._snapshot(t.db, None) == [t.run.id]


def test_fault_is_local(pair):
    t = pair
    _poll(t)
    t.clock.now = t.start + 86400
    original = t.a.entries.pop(t.a.opening)
    state = _poll(t)
    assert _states(state) == ["FAULT", "WAIT_SIGNAL"], state
    assert state["alerts"][0]["reason"] == "S4_SCHEDULE_CONFIRMATION_LOST"
    t.a.entries[t.a.opening] = original
    assert _states(_poll(t)) == ["WAIT_SIGNAL", "WAIT_SIGNAL"]
    assert len(t.a.calls) == 2


def test_supervised_windows(registered):
    t = registered

    def step():
        report = _poll(t)
        row = report["days"][0]
        if row.get("wake_ns"):
            return dict(row, wake=watch.signals.service._utc(row["wake_ns"]))
        return row

    t.step = step
    assert t.step()["status"] == "WAIT_CLOSE"
    t.clock.now = t.first.timestamp()
    assert (res := t.step())["status"] == "RECEIVED", res
    _middle_fixture(t, "A")
    state = t.step()
    assert state["status"] == "WAIT_SEARCH", state
    t.clock.now = state["wake_ns"] / watch._NS
    assert t.step()["status"] == "FOLLOWUP_REGISTERED"
    t.clock.now = t.second.timestamp()
    assert t.step()["status"] == "RECEIVED"
    _middle_fixture(t, "B")
    final = _poll(t)
    assert final["status"] == "SERIES_ENDED" and _states(final) == ["MEASURED"], final
    assert t.step() == final["days"][0] and len(t.calls) == 2880 and len(t.starts) == 4
    (t.work / "s4-schedule/cycle.json").unlink()
    assert t.step()["status"] == "FAULT"


def test_drive_next_signal_after_missed_first_day(pair):
    t = pair
    t.a.pending = True
    raw = dict(
        t.a.day.raw,
        id=t.run.id + 1,
        created_at=watch.signals.service._utc((source.NOW + 86400) * watch._NS),
    )

    def read(path):
        if path.startswith("actions/workflows/"):
            return dict(total_count=1, workflow_runs=[raw])
        if path == f"actions/runs/{raw['id']}":
            return raw
        return t.original(path)

    t.read = read

    def wait(seconds):
        assert 0 < seconds <= 60
        with watch.intake.exclusive_v1(t.vault / "s4-watch.lock"):
            receipt = watch.intake.review._read(t.root / "s4-watch/status.json")
            prior = s.read_v1(t.vault / f"s4-watch/{receipt['number']}.json")
            states = _states(prior)
            if states == ["WAIT_CALENDAR", "SCHEDULED"]:
                t.a.pending = False
                t.clock.now = t.start + 86400
            elif states == ["MISSED", "WAIT_SIGNAL"]:
                t.clock.now = source.NOW + 86401
            else:
                assert states == ["MISSED", "WAIT_PUBLIC"], prior
                t.clock.now += 1
                t.a.day.stop = True
        return True

    result = _poll(t, event=SimpleNamespace(clear=lambda: None, wait=wait))
    assert result["status"] == "VETO"
    assert result["days"][1]["run"] == raw["id"]
    assert watch.intake.review._snapshot(t.db, None) == [raw["id"]]
    assert len(t.a.calls) == 2


def test_interrupted_poll_after_booking(pair, monkeypatch):
    t = pair

    class Interrupted(BaseException):
        pass

    original = watch._one

    def interrupt(*args):
        original(*args)
        raise Interrupted

    with monkeypatch.context() as mp:
        mp.setattr(watch, "_one", interrupt)
        with pytest.raises(Interrupted):
            _poll(t)
    state = _poll(t)
    assert state["resumed"] == t.a.opening and len(t.a.calls) == 1
    assert _states(state) == ["WAIT_SIGNAL", "SCHEDULED"]


def test_after_record_before_mirror(pair, monkeypatch):
    t = pair
    original = watch._History.mirror_row

    def interrupt(self, row):
        if row["status"] == "PENDING":
            raise RuntimeError("interrupted")
        original(self, row)

    with monkeypatch.context() as mp:
        mp.setattr(watch._History, "mirror_row", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            _poll(t)
    assert _poll(t)["number"] == 4 and len(t.a.calls) == 1


@pytest.mark.parametrize("reason", ["hole", "drift", "clock", "competing", "policy", "mirror"])
def test_cold_guard(pair, reason):
    t = pair
    state = _poll(t)
    path = t.vault / "s4-watch/1.json"
    if reason == "hole":
        path.unlink()
    elif reason == "drift":
        row = s.read_v1(path)
        path.unlink()
        s.publish_v1(path, dict(row, status="SERIES_ENDED"))
    elif reason == "clock":
        t.clock.now -= 0.5
    elif reason == "competing":
        with watch.intake.exclusive_v1(t.vault / "s4-watch.lock"):
            with pytest.raises(ValueError, match="RETENTION_WRITER_BUSY"):
                _poll(t)
        return
    elif reason == "mirror":
        watch.signals.service._write_status(
            t.root / "s4-watch", dict(number=state["number"], proof="0" * 64)
        )
    else:
        t.run_roles = replace(t.run_roles, policy_pin=s.dg("foreign"))
    with pytest.raises(ValueError, match="WATCH_"):
        _poll(t)
    assert len(t.a.calls) == 1


def test_heartbeat_and_stop(pair):
    t = pair
    state = _poll(t)
    monitor = watch.ScheduleSupervisor(t.run_roles)
    packet = t.packet()

    def inspect():
        return monitor.inspect(packet, trusted=packet["sha256"], copy_pin=t.pin)

    assert inspect()["report"] == state and not inspect()["stale"]
    t.clock.now += 89
    assert not inspect()["stale"] and inspect()["overdue"]
    t.clock.now += 1
    assert inspect()["stale"] and inspect()["overdue"]
    (t.vault / "PAUSE").touch()
    assert inspect()["veto"]
    result = _poll(t)
    assert (
        result["status"] == "VETO"
        and result["stale_parent"]
        and result["late_ns"] == 30 * watch._NS
    )
    assert not t.reads and len(t.a.calls) == 1


def test_lost_attempt_never_rebound(pair):
    t = pair
    _poll(t)
    t.clock.now = t.start + 86400
    _poll(t)
    t.clock.now = source.NOW + 1
    row = _poll(t)["days"][0]
    path = t.base / f"s4-calendar/{row['pins']['term']}/delivery.json"
    body = s.read_v1(path)
    path.unlink()
    s.publish_v1(path, dict(body, attempt=body["attempt"] + 1))
    state = _poll(t)
    assert _states(state) == ["FAULT", "WAIT_SIGNAL"]
    assert state["days"][0]["reason"] == "S4_SCHEDULE_WATCH_DELIVERY"
    assert watch.intake.review._snapshot(t.db, None) == [t.run.id]


def test_witness_pause_midround(pair):
    t = pair
    t.a.pending = True
    _poll(t)
    t.clock.now = t.start + 86400
    original = t.box.attest

    def pause(design):
        (t.vault / "PAUSE").touch()
        return original(design)

    t.a.pending = False
    box = replace(t.box, attest=pause)
    handoff = replace(t.run_roles.handoff, inbox=box, read_pin=replace(t.witness, inbox=box))
    t.run_roles = replace(t.run_roles, handoff=handoff)
    state = _poll(t)
    assert state["status"] == "VETO" and not t.reads
    assert not (t.base / "s4-calendar").exists()


def test_heartbeat_waiting_for_real_roles(measured, policy):
    t = measured
    t.run_roles = watch.windows.RoleWindows(
        t.handler, t.run_roles.approval, policy["pin"], lambda *_: None
    )
    current = _poll(t)
    assert _states(current) == ["WAIT_ROLES"], current
    assert current["days"][0]["received_roles"] == [] and len(t.starts) == 4
    t.clock.now = source.NOW + 7300
    t.done.update((2, 1, 4))
    state = _poll(t)
    assert state["days"][0]["received_roles"] == ["2"]
    assert state["days"][0]["attempt"] == current["days"][0]["attempt"]
    assert len(t.starts) == 4
    t.clock.now = source.NOW + 13502
    final = _poll(t)
    assert final["status"] == "PENDING" and set(t.captured) == {1, 4}
    assert "5" not in final["days"][0]["received_roles"] and len(t.starts) == 4


def test_hold_is_terminal(prepared):
    t = prepared
    t.run_roles = watch.windows.RoleWindows(
        t.handler, t.run_roles.approval, t.run_roles.policy_pin, t.run_roles.context_source
    )
    report = _poll(t)
    assert _states(report) == ["WAIT_READBACK"], report
    t.clock.now = report["days"][0]["wake_ns"] / watch._NS
    final = _poll(t)
    assert _states(final) == ["HOLD_RESEARCH"] and final["status"] == "SERIES_ENDED", final
    assert _poll(t)["days"] == final["days"]
    assert not list(t.store.rglob("candidate-shadow/plan.json"))
    assert len(t.starts) == 4


def test_kill_while_waiting(pair, monkeypatch):
    t = pair

    def wait(seconds):
        assert seconds == 60
        monkeypatch.setattr(watch.execution.host, "kill_switch_should_block_trading", lambda: True)
        return True

    result = _poll(t, event=SimpleNamespace(clear=lambda: None, wait=wait))
    assert result["status"] == "VETO" and not t.reads
    assert [a["open_ns"] for a in result["alerts"] if a["status"] == "VETO"] == [
        t.a.opening,
        t.a.opening + s.DAY,
    ]


def test_interrupted_after_effect_before_delivery(pair, monkeypatch):
    t = pair
    _poll(t)
    t.clock.now = t.start + 86400
    _poll(t)
    t.clock.now = source.NOW + 1
    original = s.journal.Journal.change

    class Interrupted(BaseException):
        pass

    def stop(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if args[1] == 2:
            raise Interrupted

    with monkeypatch.context() as mp:
        mp.setattr(s.journal.Journal, "change", stop)
        with pytest.raises(Interrupted):
            _poll(t)
    t.clock.now += 3
    report = _poll(t)
    assert report["resumed"] == t.a.opening and _states(report) == ["WAIT_PUBLIC", "WAIT_SIGNAL"]
    rows, _ = watch.intake.review._snapshot(t.db, t.run, exact_attempt=True)
    assert all(len(rows[k]["events"]) == 1 for k in s.journal.SURFACES)
    assert len({rows[k]["events"][0]["at"] for k in s.journal.SURFACES}) == 2


@pytest.mark.parametrize("old_status", ["WAIT_CLOSE", "WAIT_SEARCH", "HOLD_RESEARCH"])
def test_other_day_gets_signal_while_previous_case_waits(pair, monkeypatch, old_status):
    """Only the old case state is injected. Real calendar and private receiver for the next day."""
    t = pair
    _poll(t)
    t.clock.now = t.start + 86400
    first = _poll(t)["days"][0]
    t.clock.now = source.NOW + 86401
    raw = dict(
        t.a.day.raw,
        id=t.run.id + 1,
        created_at=watch.signals.service._utc((source.NOW + 86400) * watch._NS),
    )

    def read(path):
        if path.startswith("actions/workflows/"):
            return dict(total_count=1, workflow_runs=[raw])
        if path == f"actions/runs/{raw['id']}":
            return raw
        return t.original(path)

    t.read = read
    one = watch._one

    def advance(runner, packet, pin, case):
        if case["open_ns"] == t.a.opening:
            return dict(
                first,
                status=old_status,
                wake_ns=None if old_status == "HOLD_RESEARCH" else watch._now() + 7 * watch._NS,
            )
        return one(runner, packet, pin, case)

    monkeypatch.setattr(watch, "_one", advance)
    state = _poll(t)
    assert _states(state) == [old_status, "WAIT_PUBLIC"]
    assert state["days"][1]["run"] == raw["id"] and state["days"][1]["slot"] == 1
    assert (state["wake_ns"] - watch._now()) / watch._NS == (
        60 if old_status == "HOLD_RESEARCH" else 7
    )
    assert state["status"] == "PENDING" and watch.intake.review._snapshot(t.db, None) == [raw["id"]]


def test_missing_signal_is_terminal_without_a_run(pair):
    t = pair
    _poll(t)
    t.clock.now = t.start + 86400
    _poll(t)
    t.clock.now = source.NOW + 2 * 86400
    done = _poll(t)
    assert _states(done) == ["MISSED_SIGNAL", "MISSED_SIGNAL"]
    assert done["status"] == "SERIES_ENDED" and done["wake_ns"] is None
    assert not t.reads
    (t.base / "s4-calendar" / done["days"][0]["pins"]["term"] / "missed.json").unlink()
    state = _poll(t)
    assert _states(state) == ["FAULT", "MISSED_SIGNAL"] and not t.reads


def test_obstruction_scope():
    import json

    d = dict(open_ns=0, end_ns=s.DAY, family=[5, 20, 30])

    def classify(reason, source, **kw):
        return s._disposition(s.family.StudyIssue(reason, source, **kw).detail, d)

    reference = json.loads(s.CONFIG.read_bytes())["engine"]["economic_evaluation_v1"][
        "strategy_params"
    ]
    for part in ("FULL", "TRAIN", "VALIDATION", "HOLDOUT"):
        reason = "SCHEDULED_CORE_ZERO_VOLUME_EXECUTION_" + part
        assert (
            classify(reason, "ohlcv", close_ns=s.MIN, receipt=dict(parameters=reference))
            == "RESEARCH_UNMEASURABLE"
        )
        with pytest.raises(ValueError, match="ISSUE_CANDLE"):
            classify(reason, "index", close_ns=s.MIN, receipt=dict(parameters=reference))
        with pytest.raises(ValueError, match="ISSUE_VARIANT"):
            classify(
                reason,
                "ohlcv",
                close_ns=s.MIN,
                receipt=dict(parameters=dict(reference, fast_window=999)),
            )
    assert (
        classify("SCHEDULED_CORE_UNEXERCISED_STRESS", "stress", receipt=dict(parameters=reference))
        == "RESEARCH_UNMEASURABLE"
    )
    for close in (0, 1, s.DAY + s.MIN):
        with pytest.raises(ValueError, match="ISSUE_CANDLE"):
            classify("SCHEDULED_FAMILY_VOLUME_MISSING", "ohlcv", close_ns=close)
    with pytest.raises(ValueError, match="ISSUE_CODE"):
        classify("ARBITRARY_SECRET", "worker")


def test_source_retry_budget(monkeypatch):
    from scripts.ops import scheduled_learning_research_v1 as reader

    clock = [1700000000000000000]
    deadline = clock[0] + s.MIN

    def now():
        return reader.pd.Timestamp(clock[0], tz="UTC").isoformat()

    monkeypatch.setattr(reader.scheduled, "now", now)
    token = s.family._deadline.set(deadline)
    active = s.family._active.set((None, None, None, lambda: False))
    attempts = []

    def transient(endpoint, params, limiter):
        attempts.append(limiter.wait().remaining_seconds)
        raise reader.public.okx.IngestionError("retry_exhausted:http_429")

    try:
        monkeypatch.setattr(reader.public, "read_page", transient)
        for channel in reader.public.SERIES:
            with pytest.raises(s.family.StudyIssue, match="RESEARCH_PAGE_UNAVAILABLE") as e:
                reader._fresh_page(channel, "/history", {}, SimpleNamespace(wait=lambda: None))
            assert e.value.detail["source"] == channel
            assert s.pin(e.value.detail["request"])
        assert attempts == [60] * 4
        clock[0] = deadline
        with pytest.raises(s.family.StudyIssue, match="RESEARCH_PAGE_DEADLINE"):
            reader._fresh_page("index", "/history", {}, None)
        assert len(attempts) == 4
    finally:
        s.family._active.reset(active)
        s.family._deadline.reset(token)
