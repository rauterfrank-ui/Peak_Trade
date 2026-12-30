"""Private copies, independent in-memory calendar owner and synthetic UTC events only."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from scripts.ops import offline_schedule_planner_v1 as planner
from tests.learning.test_stunde_null_schedule_worker_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    n1_path_reservation as n1_path_reservation,
    day as day,
    lab,
    source,
)

s, service, NS = planner.s, planner.service, planner.cycle.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def series(day, monkeypatch):
    base = day.common["receiver"]
    monkeypatch.setattr(service, "_SERVICE", base.parent / "operations")
    worker = service.CopyReceiver(base, day.common["learning"], day.common["readers"], {}.get)
    state = SimpleNamespace(day=day, base=base, entries={}, calls=[], pending=False, worker=worker)
    opening = day.terms["open_ns"]
    choice = {k: day.terms[k] for k in ("instrument", "native", "slot", "criteria", "stress")}
    baseline = lab.old.event(5)["calendar"]["body"]["baseline"]
    state.plan = dict(
        first_open_ns=opening,
        lead_ns=s.DAY,
        advance_ns=s.DAY,
        revision=day.c.run.sha,
        baseline=baseline,
        days=[choice],
    )
    state.opening = opening
    state.folder = base / f"s4-planning/{opening}"

    def approve(design):
        d = design["body"]
        day.clock.now += 1
        cal = lab.old.event(5)["calendar"]["body"]
        term = s.dg(["term", d["open_ns"]])
        cal["terms"][0].update(id=term, due=d["due"], revision=d["revision"])
        cal.update(issued=int(day.clock.now), until=d["due"] + 86400, mandate=design["sha256"])
        calendar = s.sealed(cal)
        booking = dict(
            calendar=calendar,
            term=term,
            design_pin=design["sha256"],
            calendar_pin=calendar["sha256"],
            baseline=baseline,
        )
        state.entries[d["open_ns"]] = booking
        return booking

    def attest(design):
        state.calls.append(deepcopy(design))
        if not state.pending:
            return approve(design)

    state.approve = approve
    state.planner = planner.DailyPlanner(worker, attest, state.entries.get)

    def run(**kw):
        packet = s.sealed(state.plan)
        p = replace(state.planner)
        return (p.drive if kw else p.plan)(packet, trusted=packet["sha256"], **kw)

    state.run = run
    return state


def test_pending_restart_later_confirmation_and_real_receiver(series):
    a = series
    a.pending = True
    first = a.run()["days"][0]
    assert first["status"] == "WAIT_CALENDAR" and not (a.base / "s4-calendar").exists()
    a.day.clock.now += 180
    assert a.run()["days"] == [first] and a.calls[0] == a.calls[1]
    a.approve(a.calls[0])
    result = a.run()
    row = result["days"][0]
    assert row["status"] == "BOOKED" and row["due"] == (a.opening + s.DAY) // NS + s.master.CRON
    assert len(a.calls) == 2 and not (a.base / "status.json").exists()
    entry = a.entries[a.opening]
    assert entry["calendar"]["body"]["terms"][0]["manual_id"] is None
    assert a.worker.resume(**row["pins"])["status"] == "WAIT_SIGNAL"
    a.day.clock.now = source.NOW + 0.5
    assert a.run() == result
    assert a.worker.resume(**row["pins"])["status"] == "WAIT_PUBLIC"
    a.day.publish()
    assert a.worker.resume(**row["pins"])["status"] == "WAIT_ROLES"
    assert len(a.calls) == 2


def test_next_day_even_if_previous_unconfirmed(series):
    a = series
    a.plan["days"].append(dict(a.plan["days"][0], slot=1))
    a.pending = True
    first = a.run()
    a.day.clock.now = first["wake_ns"] // NS
    a.pending = False
    result = a.run()
    missed, second = result["days"]
    assert missed["status"] == "MISSED" and missed["design_pin"] == a.calls[0]["sha256"]
    assert second["status"] == "BOOKED" and second["open_ns"] == a.opening + s.DAY
    assert a.calls[1]["body"]["slot"] == 1 and len(a.entries) == 1
    assert a.run() == result and len(a.calls) == 2


def test_drive_two_terms_and_replay(series):
    a = series
    a.plan["days"] *= 2
    a.day.clock.now -= 5
    early = a.run()
    assert early["days"] == [] and not a.calls
    waits = []

    def wait(seconds):
        waits.append(seconds)
        # Simulate a suspended caller, returning at the next UTC planning boundary.
        a.day.clock.now = early["wake_ns"] // NS + (len(waits) - 1) * 86400
        return False

    result = a.run(event=SimpleNamespace(clear=lambda: None, wait=wait))
    rows = result["days"]
    assert waits == [5, 60] and result["status"] == "PLANNING_ENDED"
    assert [r["status"] for r in rows] == ["BOOKED", "BOOKED"]
    assert rows[1]["due"] - rows[0]["due"] == 86400
    assert rows[0]["pins"]["term"] != rows[1]["pins"]["term"]
    assert a.run() == result and len(a.calls) == 2


@pytest.mark.parametrize(
    "reason", ["manual", "foreign", "basis", "missing", "late", "stop", "revision", "kill", "pause"]
)
def test_invalid_confirmation_and_veto(series, reason, monkeypatch):
    a = series

    def attest(design):
        answer = a.approve(design)
        if reason == "manual":
            cal = answer["calendar"]["body"]
            cal["terms"][0]["manual_id"] = 5
            answer["calendar"] = s.sealed(cal)
            answer["calendar_pin"] = answer["calendar"]["sha256"]
        if reason == "foreign":
            return dict(answer, term=s.dg("other"))
        if reason == "basis":
            answer["baseline"] = s.dg("other")
        if reason == "missing":
            a.entries.clear()
        if reason == "late":
            a.day.clock.now = design["body"]["development_ns"] // NS
        if reason == "stop":
            a.day.stop = True
        if reason == "pause":
            path = service._SERVICE / service._STOPS[1] / "PAUSE"
            path.parent.mkdir(parents=True)
            path.touch()
        if reason == "kill":
            monkeypatch.setattr(
                service.intake.host, "kill_switch_should_block_trading", lambda: True
            )
        if reason == "revision":
            monkeypatch.setattr(
                service.intake.host,
                "inspect_code_provenance_v1",
                lambda _: SimpleNamespace(git_sha="0" * 40, working_tree_status="CLEAN"),
            )
        return answer

    a.planner = replace(a.planner, attest=attest)
    if reason == "late":
        assert a.run()["days"][0]["status"] == "MISSED"
    else:
        with pytest.raises(
            ValueError,
            match="STUNDE_NULL_SCHEDULE|ATTESTATION|FOREIGN_CONFIRMATION|VETO|PREFLIGHT|CHECKOUT_CHANGED",
        ):
            a.run()
    assert not (a.base / "s4-calendar").exists()


def test_no_backdating_or_fallback(series):
    a = series
    a.day.clock.now = (a.opening - s.DAY) // NS
    assert a.run()["days"][0]["status"] == "MISSED"
    assert not a.calls and not (a.folder / "design.json").exists()


def test_crash_after_publication(series, monkeypatch):
    a = series
    original = s.publish_v1

    def interrupted(path, data):
        if path.name == "result.json":
            raise RuntimeError("interrupted")
        original(path, data)

    with monkeypatch.context() as m:
        m.setattr(s, "publish_v1", interrupted)
        with pytest.raises(RuntimeError, match="interrupted"):
            a.run()
    a.day.clock.now = a.opening // NS
    row = a.run()["days"][0]
    assert row["status"] == "BOOKED" and len(a.calls) == 1
    a.entries.clear()
    with pytest.raises(ValueError, match="CONFIRMATION_LOST"):
        a.run()


def test_confirmation_event_releases_lease_and_rereads(series):
    a = series
    a.pending = True

    def wait(seconds):
        assert seconds == 60
        with service.intake.exclusive_v1(a.base / "s4-planning.lock"):
            a.approve(a.calls[0])
        return True

    assert (
        a.run(event=SimpleNamespace(clear=lambda: None, wait=wait))["days"][0]["status"] == "BOOKED"
    )
    assert len(a.calls) == 1


@pytest.mark.parametrize("reason", ["veto", "clock", "early"])
def test_wake_guard(series, reason):
    a = series
    a.pending = True

    def wait(seconds):
        a.day.stop = reason == "veto"
        if reason == "early":
            a.day.clock.now += 1
        return reason != "early"

    with pytest.raises(
        ValueError,
        match={"veto": "VETO", "clock": "NONADVANCING_CLOCK", "early": "EARLY_WAKE"}[reason],
    ):
        a.run(event=SimpleNamespace(clear=lambda: None, wait=wait))
    assert not (a.base / "s4-calendar").exists()


def test_no_series_replacement_or_foreign_pin(series):
    a = series
    with pytest.raises(ValueError, match="SEAL"):
        a.planner.plan(s.sealed(a.plan), trusted=s.dg("other"))
    a.run()
    a.plan["days"][0]["slot"] = 1
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        a.run()
    assert len(a.calls) == 1


def test_lost_booking_never_reissued(series):
    a = series
    term = a.run()["days"][0]["pins"]["term"]
    (a.base / f"s4-calendar/{term}.json").unlink()
    with pytest.raises(ValueError, match="BOOKING_LOST"):
        a.run()
    assert len(a.calls) == 1


def test_no_reentry_or_draft_substitution(series):
    a = series

    def corrupt(design):
        with pytest.raises(ValueError, match="WRITER_BUSY"):
            with service.intake.exclusive_v1(a.base / "s4-planning.lock"):
                pytest.fail("another writer entered")
        path = a.folder / "design.json"
        path.unlink()
        s.publish_v1(path, s.sealed(dict(design["body"], slot=1)))
        return a.approve(design)

    a.planner = replace(a.planner, attest=corrupt)
    with pytest.raises(ValueError, match="DESIGN_CHANGED"):
        a.run()
    assert not (a.base / "s4-calendar").exists()


def test_invalid_future_choice_rejected_before_first_day(series):
    a = series
    a.plan["days"].append(dict(a.plan["days"][0], slot=3))
    with pytest.raises(ValueError, match="DESIGN"):
        a.run()
    assert not a.calls and not (a.base / "s4-planning").exists()
