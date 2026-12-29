"""One calendar, an early signal and a later synthetic 07a publication. No service."""

from types import SimpleNamespace
from scripts.ops import offline_schedule_cycle_v1 as flow
from tests.learning import test_stunde_null_schedule_v1 as lab
from dataclasses import replace
import json
import shutil
from src.learning.stunde_null_schedule_receiver_v1 import Receiver
import pytest
import pandas as pd

from scripts.ops import prepare_scheduled_learning_v1 as review
from src.learning import stunde_null_schedule_cycle_v1 as cycle
from tests.learning import test_stunde_null_slot3_public_v1 as source
from tests.learning.test_stunde_null_slot3_public_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    n1_path_reservation as n1_path_reservation,
)

journal = cycle.schedule.journal
enqueue = journal.Journal.enqueue


s = cycle.schedule
NS = cycle.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def day(five, env, monkeypatch):
    c = five
    monkeypatch.setattr(journal.Journal, "enqueue", enqueue)
    receiver = c.base.parent / "copy"
    store = c.base.parent / "copy-learning"
    receiver.mkdir()
    store.mkdir()
    db = journal.Journal(receiver / "receiver")
    journal.time.now = source.NOW - 1
    db.initialize(journal.RECEIVER_MAX_AGE_S)
    journal.time.now = source.NOW + 1

    clock = c.clock
    monkeypatch.setattr(journal, "time", clock)
    monkeypatch.setattr(review, "time", clock)
    monkeypatch.setattr(lab.admit, "time", clock)
    monkeypatch.setattr(cycle.h, "_now", lambda: pd.Timestamp(clock.time_ns(), tz="UTC"))
    midnight = source.NOW // 86400 * 86400
    clock.now = midnight - 3 * 86400
    state = SimpleNamespace(worker=None, calls=[], current=True, stop=False, change=None)
    state.terms = dict(
        development_ns=(midnight - 2 * 86400) * NS,
        open_ns=(midnight - 86400) * NS,
        revision=c.run.sha,
        slot=5,
        instrument=c.scope["instrument"],
        native=c.scope["native"],
        stress=lab.lab.POLICY,
        criteria={k: s.dg(k) for k in ("minimum_edge", "comparison", "replication", "uncertainty")},
    )
    state.terms["criteria"]["comparison"] = source.intake.digest_v1(
        dict(feature="spread", horizon_seconds=60)
    )
    raw = dict(
        env.data,
        display_title=journal.FIVE_SLOT_TITLE,
        created_at=pd.Timestamp(source.NOW, unit="s", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    state.raw = raw

    def get(path):
        if path == "branches/main":
            return dict(commit=dict(sha=c.run.sha))
        if path.startswith("actions/workflows/"):
            return dict(total_count=1, workflow_runs=[raw])
        assert path == f"actions/runs/{c.run.id}"
        return raw

    monkeypatch.setattr(lab.admit, "github", get)

    def veto():
        return state.stop

    def resolve(run, request):
        assert run == c.run
        state.calls.append(request)
        return state.worker

    def forbidden(*args, **kw):
        pytest.fail("No research or measurement before actual returns")

    def change(term, result):
        if state.change:
            return state.change(term, result)
        return False

    readers = cycle.Readers(get, cycle.ScheduledPublic(resolve), forbidden, forbidden, veto)
    state.until = source.NOW + 900
    state.common = dict(receiver=receiver, learning=store, readers=readers, await_change=change)

    def attest(design):
        clock.now += 1
        due = design["body"]["due"]
        assert due == midnight + s.master.CRON
        cal = lab.old.event(5)["calendar"]["body"]
        cal["terms"][0].update(revision=c.run.sha, due=due)
        cal.update(mandate=design["sha256"], issued=clock.now, until=state.until)
        calendar = s.sealed(cal)
        pins = dict(
            term=cal["terms"][0]["id"],
            calendar_pin=calendar["sha256"],
            baseline=cal["baseline"],
            design_pin=design["sha256"],
        )
        state.pins = pins
        state.folder = receiver / "s4-calendar" / pins["term"]
        state.saved = state.folder.with_suffix(".json")
        return dict(pins, calendar=calendar)

    def book():
        return flow.follow_day(
            **state.common, terms=state.terms, attest=attest, await_signal=lambda *_: False
        )

    def resume(**kw):
        if state.current:
            (receiver / "status.json").write_text(
                json.dumps(
                    dict(
                        state="POLL_OK",
                        revision=c.run.sha,
                        utc=pd.Timestamp(clock.now, unit="s", tz="UTC").strftime(
                            "%Y-%m-%dT%H:%M:%SZ"
                        ),
                    )
                )
            )
        return flow.resume_day(**(state.common | state.pins | kw))

    def publish():
        clock.now = source.NOW + 1
        plan = source.freeze(c, source.plan(c))
        receipt = source.ready(c)
        generation = plan["body"]["generation"]
        item = dict(
            instId=c.scope["native"],
            instType="SWAP",
            ctType="linear",
            uly=c.scope["native"].removesuffix("-SWAP"),
        )
        inventory = c.capture / f"universe-acquisition-{generation['round']}.json"
        inventory.write_text(json.dumps(dict(instruments_payload=dict(data=[item]))))
        shutil.copytree(c.base / "inputs", receiver / "inputs")
        approval = review.host.LocalApproval("test", "study")
        episode = cycle.JournalEpisode(c.base, plan, plan["sha256"], receipt, approval, veto)
        state.worker = Receiver(c.run, episode, {}.get)

    state.book, state.resume, state.publish = book, resume, publish
    state.c, state.db, state.clock = c, db, clock
    return state


def pending(day):
    assert day.book()["status"] == "WAIT_SIGNAL"
    assert day.calls == [] and not day.folder.exists()
    day.clock.now = source.NOW + 0.5
    waiting = day.resume()
    assert waiting["status"] == "WAIT_PUBLIC"
    assert not (day.db.root / "s4-roles").exists()
    assert day.db.plan(day.c.run)["state"] == "NOT_REQUESTED"
    return waiting


def test_booking_signal_then_public_and_replay(day):
    waiting = pending(day)
    saved = day.saved.read_bytes()
    request = s.read_v1(day.folder / "request.json")
    assert s.sealed(request) == waiting["request"] == day.calls[0]
    assert request["received_ns"] == day.clock.time_ns()
    day.publish()
    result = day.resume()
    assert result["status"] == "WAIT_ROLES" and sorted(result["pending"]) == [1, 2, 4, 5]
    link = s.read_v1(day.folder / "public.json")
    assert link["request"] == s.dg(request)
    assert (
        request["received_ns"]
        < link["frozen_ns"]
        < link["known_ns"]
        < link["cutoff_ns"]
        <= link["linked_ns"]
    )
    root = day.db.root / f"s4-roles/{day.c.run.id}"
    dispatch = s.read_v1(root / "dispatch.json")
    assert dispatch["public_receipt"] == link["receipt"] and dispatch["bundle"] == link["bundle"]
    assert dispatch["signal"] == request["signal"]
    assert dispatch["public_link"] == s.dg(link)
    for k in (1, 4, 2, 5):
        owner = s.read_v1(root / f"owner-{k}.json")
        assert owner["task"]["body"]["public_link"] == s.dg(link)
    assert day.saved.read_bytes() == saved
    before = {p.name: p.read_bytes() for p in root.glob("*.json")}
    day.clock.now = day.until - 1
    for k in (1, 4, 2, 5):
        day.db.change(day.c.run, k, "QUEUED", "PREPARING")
    day.clock.now = source.NOW + 7200
    assert day.resume()["pending"] == dict.fromkeys((1, 4, 2, 5), "PREPARING")
    assert before == {p.name: p.read_bytes() for p in root.glob("*.json")}
    assert day.calls == [waiting["request"]] * 3
    assert day.saved.read_bytes() == saved


def test_external_event_bridges_without_rebooking(day):
    events = []

    def change(term, state):
        events.append(state["status"])
        assert term == day.pins["term"]
        if state["status"] == "WAIT_SIGNAL":
            day.clock.now = source.NOW + 0.5
            (day.common["receiver"] / "status.json").write_text(
                json.dumps(dict(state="POLL_OK", revision=day.c.run.sha, utc=day.raw["created_at"]))
            )
            return True
        if state["status"] == "WAIT_PUBLIC":
            day.publish()
            return True
        return False

    day.change = change
    assert day.book()["status"] == "WAIT_ROLES"
    assert events == ["WAIT_SIGNAL", "WAIT_PUBLIC", "WAIT_ROLES"]
    assert day.calls[0] == day.calls[1]
    day.worker = None
    with pytest.raises(ValueError, match="PUBLIC_SOURCE_LOST"):
        day.resume()


@pytest.mark.parametrize(
    "reason", ["comparison", "instrument", "receipt", "run", "attempt", "expired"]
)
def test_public_must_match_first_mandate(day, reason):
    if reason == "comparison":
        day.terms["criteria"]["comparison"] = s.dg("different")
    if reason == "instrument":
        day.terms.update(
            instrument="okx_eea:linear_perpetual:SOL:USDT:USDT:sol-usdt-swap",
            native="SOL-USDT-SWAP",
        )
    pending(day)
    day.publish()
    expected = "PUBLIC_APPOINTMENT"
    if reason == "receipt":
        day.worker = replace(
            day.worker, source=replace(day.worker.source, receipt_pin=s.dg("other"))
        )
        expected = "SLOT3_PUBLIC"
    if reason == "run":
        day.worker = replace(day.worker, run=replace(day.c.run, id=987))
        expected = "PUBLIC_RECEIVER"
    if reason == "attempt":
        day.raw["run_attempt"] += 1
        expected = "REBOUND"
    if reason == "expired":
        day.clock.now = day.until
        expected = "MISSING_OBSERVATION"
    with pytest.raises(ValueError, match=expected):
        day.resume()
    assert not (day.folder / "public.json").exists()
    assert not (day.db.root / "s4-roles").exists()


def test_independent_pins_and_stop_while_waiting(day):
    pending(day)
    with pytest.raises(ValueError, match="FOREIGN_APPOINTMENT"):
        day.resume(calendar_pin=s.dg("other"))
    with pytest.raises(ValueError, match="CALENDAR_ROUTE"):
        day.resume(readers=replace(day.common["readers"], episode=lambda *_: None))
    day.stop = True
    with pytest.raises(ValueError, match="VETO"):
        day.resume()
    day.stop = False
    (day.common["learning"] / "PAUSE").touch()
    with pytest.raises(ValueError, match="COPY_STOP"):
        day.resume()
    assert len(day.calls) == 1


@pytest.mark.parametrize("interval", [900, 3600])
def test_one_missing_or_late_first_event_is_not_a_timely_return(day, interval):
    day.until = source.NOW + 900 if interval == 900 else source.NOW + 7200
    pending(day)
    day.publish()
    assert day.resume()["status"] == "WAIT_ROLES"
    day.clock.now = source.NOW + interval - 1
    for k in (1, 4, 2):
        day.db.change(day.c.run, k, "QUEUED", "PREPARING")
    day.clock.now += 1
    with pytest.raises(ValueError, match="MISSING_OBSERVATION"):
        day.resume()
    day.db.change(day.c.run, 5, "QUEUED", "PREPARING")
    with pytest.raises(ValueError, match="FIRST_OBSERVATION"):
        day.resume()
    with s.offline_copy(day.common["receiver"], day.common["learning"]):
        with pytest.raises(ValueError, match="FIRST_OBSERVATION"):
            day.worker.configuration(5)
        assert day.worker.configuration(1)["session_id"] == day.c.run.session(1)


def test_cannot_redate_after_signal_or_replace_public_receipt(day):
    pending(day)
    day.publish()
    day.resume()
    path = day.folder / "public.json"
    path.unlink()
    with pytest.raises(ValueError, match="PUBLIC_LINK_LOST"):
        day.resume()
    assert not path.exists()
    with s.offline_copy(day.common["receiver"], day.common["learning"]):
        with pytest.raises(ValueError, match="UNBOUND_SOURCE_FILE"):
            day.worker.configuration(4)


def test_late_signal_never_asks_for_public_source(day):
    day.until = source.NOW + 7200
    day.book()
    day.clock.now = source.NOW + 3600
    with pytest.raises(ValueError, match="LATE"):
        day.resume()
    assert not day.calls and not day.folder.exists()


def test_public_journal_of_previous_attempt_rejected(day):
    day.raw["run_attempt"] = 2
    day.c.run = replace(day.c.run, attempt=2)
    pending(day)
    day.publish()
    with pytest.raises(ValueError, match="SCHEDULE_OR_DEADLINE_MISMATCH"):
        day.resume()
    assert not (day.folder / "public.json").exists()
    assert not (day.db.root / "s4-roles").exists()


def test_calendar_end_limits_first_events_not_later_public_readback(day):
    day.until = source.NOW + 6
    pending(day)
    day.publish()
    for k in (1, 4, 2, 5):
        day.db.change(day.c.run, k, "QUEUED", "PREPARING")
    day.clock.now = day.until + 1
    assert day.resume()["pending"] == dict.fromkeys((1, 4, 2, 5), "PREPARING")


def test_closed_calendar_without_signal_keeps_journal_empty(day):
    day.book()
    day.clock.now = day.until
    with pytest.raises(ValueError, match="PUBLIC_EXPIRED"):
        day.resume()
    assert not day.calls and not day.folder.exists()
    assert review._snapshot(day.db, None) == []
