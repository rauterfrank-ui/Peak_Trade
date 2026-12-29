"""Synthetic event sources, real calendar, private journals and N5 receiver. No launches."""

from dataclasses import replace
import json
from types import SimpleNamespace
import pytest
import pandas as pd

from scripts.ops import offline_schedule_receiver_v1 as service
from tests.learning import test_stunde_null_schedule_v1 as lab
from tests.learning.test_stunde_null_schedule_calendar_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    n1_path_reservation as n1_path_reservation,
    day as day,
    source,
)

s = service.s
intake = service.intake
NS = service.cycle.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def copy(day, monkeypatch):
    state = SimpleNamespace(day=day, acks={}, run=day.c.run, db=day.db)
    base = day.common["receiver"]
    state.base = base
    state.root = day.db.root / f"s4-roles/{day.c.run.id}"
    stops = base.parent / "operations"
    for name in service._STOPS:
        (stops / name).mkdir(parents=True)
    monkeypatch.setattr(service, "_SERVICE", stops)
    state.worker = service.CopyReceiver(
        base, day.common["learning"], day.common["readers"], state.acks.get
    )

    def attest(design):
        day.clock.now += 1
        cal = lab.old.event(5)["calendar"]["body"]
        cal["terms"][0].update(revision=state.run.sha, due=design["body"]["due"])
        cal.update(mandate=design["sha256"], issued=day.clock.now, until=day.until)
        calendar = s.sealed(cal)
        day.pins = dict(
            term=cal["terms"][0]["id"],
            calendar_pin=calendar["sha256"],
            design_pin=design["sha256"],
            baseline=cal["baseline"],
        )
        day.folder = base / "s4-calendar" / day.pins["term"]
        return dict(day.pins, calendar=calendar)

    assert state.worker.book(terms=day.terms, attest=attest)["status"] == "WAIT_SIGNAL"
    state.resume = lambda **kw: state.worker.resume(**day.pins, **kw)
    return state


def signal(copy):
    copy.day.clock.now = source.NOW + 0.5
    assert copy.resume()["status"] == "WAIT_PUBLIC"
    assert not copy.root.exists()
    assert copy.db.plan(copy.run)["state"] == "NOT_REQUESTED"
    for k in service.roles._slots:
        assert copy.db.job(copy.run, k)["state"] == "PREPARING"


def dispatch(copy):
    signal(copy)
    copy.day.publish()
    result = copy.resume()
    assert result["status"] == "WAIT_ROLES"
    assert result["pending"] == dict.fromkeys(service.roles._slots, "PREPARING")
    return result


def prepared(copy, k):
    req = s.read_v1(copy.root / f"prepare-{k}.json")
    cfg = req["config"]
    assert cfg["session_id"] == copy.run.session(k)
    if k != 4:
        session = copy.db.root / copy.run.session(k)
        path = session / "LANE_1/slot.json" if k == 1 else intake.host.profile_path(session)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(cfg, independent_shadow_cycle=True) if k == 1 else cfg))
    key = s.dg(req)
    copy.acks[key] = key


def test_private_journal_progress_restart_and_late_sibling(copy):
    result = dispatch(copy)
    status = json.loads((copy.base / "status.json").read_bytes())
    assert status["state"] == "POLL_OK" and status["receiver"] == str(copy.base)
    assert status["revision"] == copy.run.sha and status["attempt"] == copy.run.attempt
    assert result == copy.resume()
    for k in (1, 4, 2):
        prepared(copy, k)
    copy.day.clock.now += 1
    assert copy.resume()["pending"] == {1: "STARTING", 4: "STARTING", 2: "STARTING", 5: "PREPARING"}
    before = {p.name: p.read_bytes() for p in copy.root.glob("*.json")}
    prepared(copy, 5)
    copy.day.clock.now += 2
    new = replace(copy.worker)
    assert new.resume(**copy.day.pins)["pending"] == dict.fromkeys(service.roles._slots, "STARTING")
    assert all((copy.root / name).read_bytes() == raw for name, raw in before.items())
    rows, _ = intake.review._snapshot(copy.db, copy.run)
    for k in service.roles._slots:
        assert [e["state"] for e in rows[k]["events"]] == ["PREPARING", "STARTING"]
        request = s.read_v1(copy.root / f"observe-{k}.json")
        assert request["binding"] == s.dg(json.loads(rows[k]["binding"]))
    # A mere completion notification cannot stand in for the archive.
    key = s.dg(s.read_v1(copy.root / "observe-2.json"))
    copy.acks[key] = key
    with pytest.raises(ValueError, match="FOREIGN_SESSION"):
        copy.resume()
    assert copy.db.job(copy.run, 2)["state"] == "STARTING"
    assert not (copy.root / "response-2.json").exists()


@pytest.mark.parametrize(
    "reason",
    [
        "copy",
        "learning",
        "operational",
        "operational_learning",
        "veto",
        "unknown",
        "kill",
        "preflight",
        "main",
        "revision",
    ],
)
def test_stop_before_dispatch(copy, reason, monkeypatch):
    signal(copy)
    copy.day.publish()
    w = copy.worker
    if reason in ("copy", "learning"):
        ((copy.base if reason == "copy" else w.learning) / "PAUSE").touch()
    elif reason.startswith("operational"):
        (service._SERVICE / service._STOPS[int(reason.endswith("learning"))] / "PAUSE").touch()
    elif reason == "veto":
        copy.day.stop = True
    elif reason == "unknown":
        copy.worker = replace(w, readers=replace(w.readers, veto=lambda: None))
    elif reason == "kill":
        monkeypatch.setattr(intake.host, "kill_switch_should_block_trading", lambda: True)
    elif reason == "preflight":
        monkeypatch.setattr(intake.host, "build_paper_shadow_247_preflight_status", lambda **kw: {})
    elif reason == "main":
        monkeypatch.setattr(intake, "github", lambda _: dict(commit=dict(sha="0" * 40)))
    else:
        monkeypatch.setattr(
            intake.host,
            "inspect_code_provenance_v1",
            lambda _: SimpleNamespace(git_sha="0" * 40, working_tree_status="CLEAN"),
        )
    with pytest.raises(
        ValueError, match="COPY_STOP|VETO|COPY_PREFLIGHT|PAUSED_OR_STALE|CHECKOUT_CHANGED"
    ):
        copy.resume()
    assert not copy.root.exists()


def test_no_foreign_ack_or_late_start(copy):
    dispatch(copy)
    first = s.dg(s.read_v1(copy.root / "prepare-1.json"))
    copy.acks[first] = s.dg(s.read_v1(copy.root / "prepare-4.json"))
    with pytest.raises(ValueError, match="FOREIGN_ACK"):
        copy.resume()
    prepared(copy, 1)

    def late(key):
        copy.day.clock.now += 181
        return copy.acks[key]

    copy.worker = replace(copy.worker, read_ack=late)
    with pytest.raises(ValueError, match="RECEIVER_NOT_CURRENT"):
        copy.resume()
    assert copy.db.job(copy.run, 1)["state"] == "PREPARING"
    assert not (copy.root / "observe-1.json").exists()


def test_veto_during_ack(copy):
    dispatch(copy)
    prepared(copy, 1)

    def read(key):
        copy.day.stop = True
        return key

    copy.worker = replace(copy.worker, read_ack=read)
    with pytest.raises(ValueError, match="VETO"):
        copy.resume()
    assert copy.db.job(copy.run, 1)["state"] == "PREPARING"


def test_empty_list_is_not_a_signal_or_a_replacement(copy):
    worker = copy.worker

    def empty(path):
        if path.startswith("actions/workflows/"):
            return dict(total_count=0, workflow_runs=[])
        return worker.readers.get(path)

    other = replace(worker, readers=replace(worker.readers, get=empty))
    copy.day.clock.now = source.NOW + 0.5
    status = copy.base / "status.json"
    status.write_text(
        json.dumps(dict(state="POLL_OK", revision=copy.run.sha, utc=copy.day.raw["created_at"]))
    )
    assert other.resume(**copy.day.pins)["status"] == "WAIT_SIGNAL"
    assert json.loads(status.read_bytes())["state"] != "POLL_OK"
    assert intake.review._snapshot(copy.db, None) == []
    signal(copy)
    with pytest.raises(ValueError, match="SIGNAL_LOST"):
        other.resume(**copy.day.pins)


def test_machine_response_and_independent_o4_wakes(copy, monkeypatch):
    # Only the external archive and public capture boundaries are controlled.
    dispatch(copy)
    for k in (1, 4):
        prepared(copy, k)
    copy.resume()
    ends = {1: source.NOW + 9900, 4: source.NOW + 13500}
    for k in ends:
        key = s.dg(s.read_v1(copy.root / f"observe-{k}.json"))
        copy.acks[key] = key

    def completed(base, run, slot, binding, reason, updated, now, approval):
        end = ends[slot]
        return dict(
            status="O4_PENDING" if now < end else "O4_DUE_UNVERIFIED",
            measurement_end=service._utc(end * NS),
            initial_selection=binding["config"]["n5_source"]["selection_digest"],
            instrument=binding["config"]["canonical_instrument_id"],
            native=binding["config"]["native_instrument_id"],
        )

    monkeypatch.setattr(intake.review, "_completed", completed)
    monkeypatch.setattr(intake.host, "read_completion", lambda *_: "SHADOW_BUNDLE_VERIFIED")
    captures = []

    def capture(run, k, row, *, capture_only):
        assert capture_only is True and run == copy.run and copy.day.clock.now >= ends[k]
        captures.append(k)
        return [dict(status="O4_ARCHIVED", receipt=s.dg(k))]

    monkeypatch.setattr(intake, "_slot", capture)
    copy.day.clock.now = source.NOW + 7300
    early = copy.resume()
    assert early["wake"] == service._utc(ends[1] * NS) and set(early["deadlines"]) == {"1", "4"}
    assert captures == []
    copy.day.clock.now = ends[1]
    result = copy.resume()
    assert captures == [1] and result["wake"] == service._utc(ends[4] * NS)
    assert (copy.root / "response-1.json").is_file() and not (
        copy.root / "response-4.json"
    ).exists()
    copy.day.clock.now = ends[4]
    result = copy.resume()
    assert captures == [1, 1, 4] and result["wake"] is None
    assert (copy.root / "response-4.json").is_file()
    assert not list(copy.worker.learning.rglob("admitted.json"))
    assert not (copy.root / "complete.json").exists()
    response = s.read_v1(copy.root / "response-1.json")
    task = response["body"]["task"]
    pins = {task: s.dg("another response")}
    copy.day.worker = replace(copy.day.worker, read_pin=pins.get)
    with pytest.raises(ValueError):
        copy.resume()
    delivered = []

    def consume(module, run, job, row, *args):
        assert module is intake and run == copy.run and job["sha256"] == task
        assert response["body"]["row"] == row
        delivered.append(task)
        return row, dict(selected=row["session"])

    monkeypatch.setattr(service.roles, "_consume", consume)
    pins[task] = response["sha256"]
    result = copy.resume()
    assert result["received"] == [1] and len(delivered) >= 1
    assert (copy.root / "return-1.json").is_file()
    assert not (copy.root / "return-4.json").exists()
    assert not (copy.root / "complete.json").exists()


@pytest.mark.parametrize("slot", [1, 4])
def test_capture_only_never_hands_off(copy, slot, monkeypatch):
    from tests.ops import test_admit_scheduled_learning_v1 as evidence

    row = evidence.shadow_case(slot, monkeypatch)
    with pytest.raises(ValueError, match="OFFLINE_SHADOW_ONLY"):
        intake._slot(evidence.RUN, slot, row, capture_only=True)
    with s.offline_copy(copy.base, copy.worker.learning):
        copy.day.clock.now = intake._stamp(evidence.END) + 600
        (captured,) = intake._slot(evidence.RUN, slot, row, capture_only=True)
        assert captured["status"] == "O4_ARCHIVED", captured
        copy.day.clock.now += 1
        (late,) = intake._slot(evidence.RUN, slot, row, capture_only=True)
        assert late["reason"] == "O4_OUTSIDE_CAPTURE_WINDOW"
        assert not list(copy.worker.learning.rglob("admitted.json"))
        assert not list(copy.worker.learning.rglob("ledger"))


def test_event_or_clock_and_stop_after_wait(copy):
    copy.day.clock.now = source.NOW + 0.5

    class Events:
        calls = 0

        def clear(self):
            assert intake._research_copy.get() is None

        def wait(self, seconds):
            assert seconds == 60
            self.calls += 1
            if self.calls == 1:
                copy.day.publish()
                return True
            if self.calls == 2:
                copy.day.clock.now += seconds
                return False
            copy.day.stop = True
            return True

    events = Events()
    with pytest.raises(ValueError, match="VETO"):
        copy.worker.drive(**copy.day.pins, event=events)
    assert events.calls == 3
    assert intake._research_copy.get() is None
    assert json.loads((copy.base / "status.json").read_bytes())["utc"] == service._utc(
        (source.NOW + 64) * NS
    )


def test_foreign_status_does_not_authorize_start(copy):
    dispatch(copy)
    prepared(copy, 1)

    def replace_status(key):
        path = copy.base / "status.json"
        status = json.loads(path.read_bytes())
        status["receiver"] = "/different"
        path.write_text(json.dumps(status))
        return key

    copy.worker = replace(copy.worker, read_ack=replace_status)
    with pytest.raises(ValueError, match="FOREIGN_STATUS"):
        copy.resume()
    assert copy.db.job(copy.run, 1)["state"] == "PREPARING"


def test_lease_and_loss_of_confirmed_prepare(copy):
    dispatch(copy)
    with intake.exclusive_v1(copy.base / "s4-worker.lock"):
        with pytest.raises(Exception, match="RETENTION_WRITER_BUSY"):
            copy.resume()
    prepared(copy, 1)
    copy.resume()
    path = copy.root / "confirmed-prepare-1.json"
    path.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        copy.resume()
    assert not path.exists()
    assert copy.db.job(copy.run, 1)["state"] == "STARTING"


def test_wait_uses_earlier_due_time_and_rechecks_kill(copy, monkeypatch):
    state = dict(status="WAIT_CLOSE", wake=service._utc(copy.day.clock.time_ns() + 7 * NS))
    monkeypatch.setattr(service.CopyReceiver, "_round", lambda self, pins: state)

    class Clock:
        def clear(self):
            pass

        def wait(self, seconds):
            assert seconds == 7
            copy.day.clock.now += seconds
            monkeypatch.setattr(intake.host, "kill_switch_should_block_trading", lambda: True)
            return False

    with pytest.raises(ValueError, match="VETO"):
        copy.worker.drive(**copy.day.pins, event=Clock())
    assert intake._research_copy.get() is None


def test_public_source_veto_is_mandatory(copy):
    signal(copy)
    copy.day.publish()
    w = copy.day.worker
    copy.day.worker = replace(w, source=replace(w.source, veto=lambda: True))
    with pytest.raises(ValueError, match="VETO"):
        copy.resume()
    assert not (copy.root / "dispatch.json").exists()


def test_expired_preparation_never_rebinds(copy):
    dispatch(copy)
    prepared(copy, 1)
    copy.day.clock.now = source.NOW + 3601
    with pytest.raises(ValueError, match="ROLE_WINDOW"):
        copy.resume()
    assert not (copy.root / "observe-1.json").exists()
    assert copy.db.job(copy.run, 1)["state"] == "PREPARING"
