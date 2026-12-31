"""Synthetic repository reads, new local copy pairs and actual private journals only."""

from dataclasses import replace
from types import SimpleNamespace
import pytest

from scripts.ops import offline_schedule_signal_v1 as signals
from tests.learning.test_stunde_null_schedule_planner_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    n1_path_reservation as n1_path_reservation,
    day as day,
    series as series,
    source,
)

s, intake = signals.s, signals.intake
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def inbox(series, monkeypatch):
    a = series
    root = a.base.parent / "fresh"
    state = SimpleNamespace(a=a, root=root, clock=a.day.clock, reads=[], run=a.day.c.run)
    state.original = a.day.common["readers"].get
    state.read = state.original

    def github(path):
        state.reads.append(path)
        return state.read(path)

    monkeypatch.setattr(intake, "github", github)
    state.box = signals.SignalIntake(root, a.planner.attest, a.planner.lookup, lambda: a.day.stop)
    state.packet = lambda: s.sealed(a.plan)

    def create():
        packet = state.packet()
        state.pin = state.box.initialize(packet, trusted=packet["sha256"])
        state.base, state.store, state.public, state.other = signals._layout(root)
        state.db = s.journal.Journal(state.base / "receiver")
        state.public_db = s.journal.Journal(state.public / "receiver")

    def poll(**kwargs):
        packet = state.packet()
        call = state.box.drive if kwargs else state.box.poll
        return call(packet, trusted=packet["sha256"], copy_pin=state.pin, **kwargs)

    def book():
        create()
        result = poll()
        assert result["signals"][0]["status"] == "WAIT_SIGNAL" and not state.reads
        state.booking = result["planning"]["days"][0]
        state.term = state.booking["pins"]["term"]
        state.folder = state.base / "s4-calendar" / state.term
        state.clock.now = source.NOW + 0.5

    state.create = create
    state.poll = poll
    state.book = book
    return state


def test_prebooked_comparison_uses_original_claim_and_attempt(inbox, monkeypatch):
    from src.learning import stunde_null_dual_a_v1 as dual

    t = inbox
    seen = []

    def reserve(receiver, booking):
        assert not t.reads
        pins = booking["pins"]
        seen.append(dual.scheduled_term(receiver, pins["term"], pins["calendar_pin"]))

    with monkeypatch.context() as mp:
        mp.setattr(
            s.evaluation.core,
            "_day_history",
            SimpleNamespace(get=lambda: SimpleNamespace(reserve=reserve)),
        )
        t.book()
    term = seen[0]
    t.poll()
    now = t.clock.time_ns()
    assert dual.delivered_term(t.base, term, t.run, now)
    with pytest.raises(ValueError, match="ALREADY_RECEIVED"):
        dual.unclaimed_term(t.base, term)
    with pytest.raises(ValueError, match="TERM_DELIVERY"):
        dual.delivered_term(t.base, term, t.run, t.run.created * 10**9 - 1)
    for wrong in (
        replace(t.run, attempt=t.run.attempt + 1),
        replace(t.run, id=t.run.id + 1),
        replace(t.run, created=term["due"] - 1),
        replace(t.run, sha="e" * 40),
    ):
        with pytest.raises(ValueError):
            dual.delivered_term(t.base, term, wrong, now)
    with pytest.raises(ValueError):
        dual.delivered_term(t.base, dict(term, native="other"), t.run, now)
    signals._claim(t.db, t.booking["pins"]).unlink()
    with pytest.raises(ValueError):
        dual.delivered_term(t.base, term, t.run, now)


def test_from_empty_copy_through_request_and_restart(inbox):
    t = inbox
    t.book()
    assert not list(t.store.iterdir()) and not list(t.other.iterdir())
    before = t.a.day.common["receiver"]
    assert t.db.root.parent != before
    outcome = t.poll()
    (row,) = outcome["signals"]
    assert row["status"] == "WAIT_PUBLIC" and set(row["first_ns"]) == {"1", "2", "4", "5"}
    assert row["attempt"] == t.run.attempt and row["run"] == t.run.id
    assert t.reads.count("branches/main") >= 4 and f"actions/runs/{t.run.id}" in t.reads
    assert len([p for p in t.reads if p.startswith("actions/workflows/")]) == 1
    assert (
        intake.review._snapshot(t.public_db, None) == []
        and intake.review._snapshot(t.a.day.db, None) == []
    )
    rows, _ = intake.review._snapshot(t.db, t.run, exact_attempt=True)
    assert rows[3]["state"] == "NOT_REQUESTED"
    assert all([v["state"] for v in rows[i]["events"]] == ["PREPARING"] for i in s.journal.SURFACES)
    assert not (t.db.root / "s4-roles").exists() and not (t.folder / "public.json").exists()
    assert s.read_v1(t.folder / "request.json")["native"] == t.a.plan["days"][0]["native"]
    assert s.read_v1(t.folder / "delivery.json") == row
    original = list(t.reads)
    t.box = replace(t.box)
    t.clock.now += 86400
    assert t.poll() == outcome and t.reads == original
    assert intake.review._snapshot(t.db, None) == [t.run.id]


def test_empty_list_then_external_wake(inbox):
    t = inbox
    t.book()
    t.read = lambda p: (
        dict(total_count=0, workflow_runs=[])
        if p.startswith("actions/workflows/")
        else t.original(p)
    )

    def wait(seconds):
        assert intake.review._snapshot(t.db, None) == [] and seconds == 60
        assert intake.review._read(t.base / "status.json")["state"] == "WAIT_SIGNAL"
        with intake.exclusive_v1(t.root / "signal.lock"):
            t.clock.now += 1
            t.read = t.original
        return True

    assert (
        t.poll(event=SimpleNamespace(clear=lambda: None, wait=wait))["signals"][0]["status"]
        == "WAIT_PUBLIC"
    )


def test_resume_after_second_event(inbox, monkeypatch):
    t = inbox
    t.book()
    original = s.journal.Journal.change

    def change(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if args[1] == 2:
            raise RuntimeError("interrupt")

    with monkeypatch.context() as m:
        m.setattr(s.journal.Journal, "change", change)
        with pytest.raises(RuntimeError, match="interrupt"):
            t.poll()
    assert not (t.folder / "request.json").exists()
    t.clock.now += 3
    r = t.poll()["signals"][0]
    assert len(set(r["first_ns"].values())) == 2
    rows, _ = intake.review._snapshot(t.db, t.run)
    assert all(len(rows[i]["events"]) == 1 for i in s.journal.SURFACES)


@pytest.mark.parametrize(
    "reason",
    [
        "manual",
        "missing",
        "attempt",
        "changed",
        "ambiguous",
        "incomplete",
        "uncounted",
        "main",
        "other_main",
        "kill",
        "late",
    ],
)
def test_failed_source_no_delivery(inbox, reason, monkeypatch):
    t = inbox
    t.book()

    def read(path):
        response = t.original(path)
        if path == "branches/main" and reason == "main":
            return dict(commit=dict(sha="0" * 40))
        if path.startswith("actions/workflows/"):
            if reason == "manual":
                return dict(
                    total_count=1, workflow_runs=[dict(t.a.day.raw, event="workflow_dispatch")]
                )
            if reason == "ambiguous":
                return dict(total_count=2, workflow_runs=[t.a.day.raw] * 2)
            if reason == "uncounted":
                return dict(workflow_runs=[t.a.day.raw])
            if reason == "incomplete":
                return dict(total_count=2, workflow_runs=[t.a.day.raw])
        if path.startswith("actions/runs/"):
            if reason == "attempt":
                return dict(response, run_attempt=t.run.attempt + 1)
            if reason == "changed":
                return dict(response, id=t.run.id + 1)
            if reason == "missing":
                raise OSError("no evidence")
            if reason == "kill":
                monkeypatch.setattr(intake.host, "kill_switch_should_block_trading", lambda: True)
        return response

    t.box = replace(t.box, get=read)
    if reason == "other_main":
        t.read = lambda path: dict(commit=dict(sha="0" * 40))
    if reason == "late":
        t.clock.now = t.run.created + s.journal.RECEIVER_MAX_AGE_S
    with pytest.raises((ValueError, OSError)) as exc:
        t.poll()
    assert str(exc.value)
    assert not (t.folder / "request.json").exists() and intake.review._snapshot(t.db, None) == []


@pytest.mark.parametrize("which", ["root", "base", "public", "store", "other", "service", "veto"])
def test_pause(inbox, which):
    t = inbox
    t.book()
    if which == "veto":
        t.box = replace(t.box, veto=lambda: None)
    elif which == "service":
        p = signals.service._SERVICE / signals.service._STOPS[0]
        p.mkdir(parents=True)
        (p / "PAUSE").touch()
    else:
        (getattr(t, which) / "PAUSE").touch()
    with pytest.raises(ValueError, match="COPY_STOP|VETO"):
        t.poll()
    assert not t.reads and intake.review._snapshot(t.db, None) == []


def test_no_reinitialization_or_old_storage(inbox):
    t = inbox
    t.book()
    with pytest.raises(ValueError, match="FRESH_COPY"):
        t.create()
    t.pin = s.dg("other")
    with pytest.raises(ValueError, match="COPY_PIN"):
        t.poll()
    t.box = replace(t.box, root=signals.service._SERVICE / "bad")
    with pytest.raises(ValueError, match="COPY_RESERVED"):
        t.create()
    assert not t.reads


def test_late_setup(inbox):
    t = inbox
    t.clock.now = t.a.day.terms["development_ns"] // signals.cycle.NS
    with pytest.raises(ValueError, match="COPY_START"):
        t.create()
    assert not t.root.exists()


def test_next_day_occupied(inbox):
    t = inbox
    t.a.plan["days"] *= 2
    t.create()
    first = t.poll()
    t.clock.now = first["wake_ns"] // signals.cycle.NS
    second = t.poll()
    assert [r["status"] for r in second["planning"]["days"]] == ["BOOKED", "BOOKED"]
    t.clock.now = source.NOW + 0.5
    assert t.poll()["signals"][0]["status"] == "WAIT_PUBLIC"
    old = list(t.reads)
    t.clock.now += 86400
    result = t.poll()
    assert [r["status"] for r in result["signals"]] == ["WAIT_PUBLIC", "WAIT_CAPACITY"]
    assert old == t.reads and intake.review._snapshot(t.db, None) == [t.run.id]
    t.clock.now += 86400
    assert t.poll()["signals"][1]["status"] == "MISSED_SIGNAL"


def test_no_delivery_reconstruction_after_lost_request(inbox):
    t = inbox
    t.book()
    t.poll()
    (t.folder / "request.json").unlink()
    with pytest.raises(ValueError, match="REQUEST_LOST"):
        t.poll()


def test_skipped_planning_window_is_not_a_signal_failure(inbox):
    t = inbox
    t.a.plan["days"] *= 2
    t.book()
    result = t.poll()
    assert [r["status"] for r in result["planning"]["days"]] == ["BOOKED", "MISSED"]
    assert len(result["signals"]) == 1


def test_late_signal_does_not_replace_missed_day(inbox):
    t = inbox
    t.book()
    t.clock.now += 86400
    result = t.poll()
    assert result["signals"][0]["status"] == "MISSED_SIGNAL" and not t.reads
    assert s.read_v1(t.folder / "missed.json") == result["signals"][0]
    t.clock.now -= 86400
    with pytest.raises(ValueError, match="PARTIAL_DELIVERY"):
        t.poll()
    assert not t.reads


@pytest.mark.parametrize(
    "reason", ["directory", "journal", "source", "attempt", "first", "request"]
)
def test_swapped_provenance(inbox, reason):
    t = inbox
    t.book()
    t.poll()
    if reason == "directory":
        t.other.rename(t.root / "original")
        t.other.mkdir()
    elif reason == "journal":
        old = t.public_db.db
        saved = old.rename(t.root / "old.sqlite")
        old.write_bytes(saved.read_bytes())
    elif reason == "request":
        file = t.folder / "request.json"
        value = s.read_v1(file)
        file.unlink()
        s.publish_v1(file, dict(value, native="OTHER-SWAP"))
    else:
        with t.db.transaction() as con:
            con.execute(
                {
                    "source": "UPDATE runs SET source='bad'",
                    "attempt": "UPDATE runs SET first_attempt=first_attempt+1",
                    "first": "DELETE FROM events WHERE slot=2",
                }[reason]
            )
    with pytest.raises(
        ValueError,
        match="COPY_CHANGED|JOB_BINDING_CHANGED|SCHEDULE_OR_DEADLINE_MISMATCH|MISSING_OBSERVATION|REQUEST_CHANGED",
    ):
        t.poll()


def test_veto_on_wake(inbox):
    t = inbox
    t.create()

    def wait(seconds):
        t.clock.now += 1
        t.a.day.stop = True
        return True

    with pytest.raises(ValueError, match="VETO"):
        t.poll(event=SimpleNamespace(clear=lambda: None, wait=wait))
    assert not t.reads


def test_crash_after_public_request_revalidates(inbox, monkeypatch):
    t = inbox
    t.book()
    original = s.publish_v1

    def publish(path, data):
        if path.name == "delivery.json":
            raise RuntimeError("interrupted")
        return original(path, data)

    with monkeypatch.context() as m:
        m.setattr(s, "publish_v1", publish)
        with pytest.raises(RuntimeError, match="interrupted"):
            t.poll()
    assert (t.folder / "request.json").exists()
    t.clock.now += 1
    assert t.poll()["signals"][0]["status"] == "WAIT_PUBLIC"
    assert t.reads.count(f"actions/runs/{t.run.id}") == 2
    rows, _ = intake.review._snapshot(t.db, t.run)
    assert all(len(rows[i]["events"]) == 1 for i in s.journal.SURFACES)
