"""One prospective copy, externally controlled clock, journal, review and public inputs."""

from dataclasses import replace
from types import SimpleNamespace
import json

import pandas as pd
import pytest

from scripts.ops import offline_schedule_cycle_v1 as flow
from src.learning import stunde_null_schedule_cycle_v1 as cycle
from tests.learning import test_stunde_null_schedule_v1 as lab
from tests.learning.test_stunde_null_handoff_v1 import sensor
from tests.ops.test_admit_scheduled_learning_v1 import case as case

s, j, intake = lab.s, lab.j, lab.admit


def example(case, mp):
    root, store = intake.BASE, intake.STORE
    root.mkdir()
    store.mkdir()
    db = j.Journal(root / "receiver")
    run, row = lab.scheduled()
    clock = [pd.Timestamp("2026-08-29T00:00Z")]
    mp.setattr(s.bridge.shadow, "_clock", lambda: s.bridge._z(clock[0]))
    mp.setattr(j, "time", SimpleNamespace(time=lambda: clock[0].timestamp()))
    db.initialize(j.RECEIVER_MAX_AGE_S)
    design = s.freeze(
        development_ns=lab.ns("2026-08-30T00:00Z"),
        open_ns=lab.ns("2026-08-31T00:00Z"),
        native=row["native"],
        instrument=row["instrument"],
        slot=5,
        revision=run.sha,
        stress=lab.lab.POLICY,
        criteria={
            key: s.dg(key) for key in ("minimum_edge", "comparison", "replication", "uncertainty")
        },
    )
    cal = lab.old.event(5)["calendar"]["body"]
    due = design["body"]["due"]
    cal["terms"][0].update(revision=run.sha, due=due)
    cal.update(
        mandate=design["sha256"], issued=lab.ns("2026-08-29T01:00Z") // lab.NS, until=due + 86400
    )
    calendar = s.sealed(cal)
    raw = lab.old.github(run.id, run.sha, lab.CREATED)

    def get(path):
        if path == "branches/main":
            return dict(commit=dict(sha=run.sha))
        if path.startswith("actions/workflows/"):
            return dict(total_count=1, workflow_runs=[raw])
        assert path == f"actions/runs/{run.id}"
        return raw

    clock[0] = pd.Timestamp(lab.CREATED) + pd.Timedelta(seconds=3)

    def forbidden(*args, **kwargs):
        pytest.fail("unearned transition")

    readers = cycle.Readers(get, lambda *a: None, forbidden, forbidden, lab.no)
    args = dict(
        receiver=root,
        learning=store,
        design=design,
        design_pin=design["sha256"],
        calendar=calendar,
        calendar_pin=calendar["sha256"],
        baseline=lab.old.H,
        term=cal["terms"][0]["id"],
        readers=readers,
    )
    return args, clock, db, run


def returned(db, run, clock):
    db.change(run, 5, "QUEUED", "PREPARING")
    db.change(run, 5, "PREPARING", "STARTING")
    clock[0] = pd.Timestamp("2026-09-01T19:00Z")
    db.change(run, 5, "STARTING", "RETURNED")
    clock[0] = pd.Timestamp("2026-09-02T00:01Z")


def roles(mp, run, row):
    mp.setattr(lab.old.meta, "RUN", run)
    bundle = lab.old.meta.bundle()["body"]
    shared = bundle["shared"]["body"]
    shared["question"]["scope"].update(
        native=row["native"],
        instrument=row["instrument"],
        session=f"slot3-public-scheduled-{run.id}",
    )
    shared.update(
        known_ns=lab.ns(lab.CREATED) + 4 * lab.NS, cutoff_ns=lab.ns(lab.CREATED) + 5 * lab.NS
    )
    bundle["shared"] = s.sealed(shared)
    bundle["views"] = [
        s.sealed(dict(r["body"], case=bundle["shared"]["sha256"])) for r in bundle["views"]
    ]
    return s.sealed(bundle)


def test_return_and_no_unearned_admission(case, monkeypatch):
    args, clock, db, run = example(case, monkeypatch)
    assert cycle.run_cycle(**args)["status"] == "NO_RETURN"
    returned(db, run, clock)
    assert cycle.run_cycle(**args)["status"] == "WAIT_EPISODE"
    assert db.plan(run)["state"] == "NOT_REQUESTED"
    assert not list(args["learning"].iterdir())


def test_registration_and_restart(case, monkeypatch):
    control(case, monkeypatch, complete=False)


def control(case, monkeypatch, *, complete):
    """The extended local verification also settles both 360-minute windows."""
    args, clock, db, run = example(case, monkeypatch)
    initial = args["readers"]
    mp = monkeypatch
    mp.setattr(intake, "time", SimpleNamespace(time=lambda: intake._stamp("2026-09-01T19:00:30Z")))
    restore = intake._require_current_receiver
    prepared, row, work, _ = lab.setup(mp)
    assert prepared == run
    admitted = work.parent / "admitted.json"
    expected = admitted.read_bytes()
    admitted.unlink()  # only this disposable fixture, exercise the original admission owner
    mp.setattr(intake, "_require_current_receiver", restore)
    mp.setattr(intake.host, "clean_revision", lambda revision: None)
    mp.setattr(intake, "github", initial.get)
    (intake.BASE / "status.json").write_text(
        json.dumps(dict(state="POLL_OK", revision=run.sha, utc="2026-09-01T19:00:30Z"))
    )
    bundle = roles(mp, run, row)
    calls = []
    messages = []

    def episode(current, slot):
        assert current == run and slot == 5
        if db.job(run, 5)["state"] == "QUEUED":
            if not complete:
                return None
            returned(db, run, clock)
        return row, bundle, bundle["sha256"]

    original = s.bridge.shadow._clock

    def tick():
        path = work / "completion-clock.json"
        if path.is_file():
            clock[0] = max(
                clock[0], pd.Timestamp(s.read_v1(path)["end"]).ceil("min") + s.bridge.MINUTE
            )
        return original()

    mp.setattr(s.bridge.shadow, "_clock", tick)
    issued = []

    def review(back):
        if not complete and "WAIT_REVIEW" not in messages:
            assert not (work / "candidate-shadow/plan.json").exists()
            return None
        if issued:
            return issued[0]
        assert len(back["proof"]["evidence"]["body"]["answers"]["body"]["answers"]) == 10
        ticket = lab.approved(run, work, back, args, clock)
        reg = ticket["registration"]
        owner = ticket["handoff"]
        mandate = owner.mandate["body"]
        nonlocal observe
        observe = sensor(mandate["first_close"], mandate["second_close"], calls)
        issued.append(
            dict(
                study=reg["study"],
                preflight=reg["preflight"],
                preflight_pin=reg["preflight_pin"],
                mandate=owner.mandate,
                mandate_pin=owner.trusted,
                search=owner.search,
            )
        )
        if not complete:
            altered = s.sealed(dict(reg["preflight"]["body"], question=s.dg("foreign")))
            bad = dict(issued[0], preflight=altered, preflight_pin=altered["sha256"])
            with pytest.raises(ValueError, match="INDEPENDENT_REVIEW"):
                cycle._ticket(args["design"], args["design_pin"], back, bad, args["readers"])
        return issued[0]

    def page(endpoint, params):
        assert observe is not None
        (match,) = [v for v in pages.values() if v["endpoint"] == endpoint]
        assert match["instId"] == params["instId"]
        return match["body"].encode()

    pages = {}

    def read(**kw):
        nonlocal pages
        pages = observe(**kw)
        return cycle.minute_reader(page, lab.no)(**kw)

    observe = None

    def wait(due):
        if len(calls) % 20 == 0:
            print("minute", len(calls), due, flush=True)
        if complete or not calls:
            clock[0] = due

    args["readers"] = replace(initial, episode=episode, review=review, observe=read, wait=wait)

    def attest(d):
        assert d == args["design"]
        clock[0] = pd.Timestamp("2026-08-29T01:00Z")
        return {k: args[k] for k in ("calendar", "calendar_pin", "term", "baseline", "design_pin")}

    def arrival(due, revision):
        clock[0] = pd.Timestamp(lab.CREATED) + pd.Timedelta(seconds=3)
        return due == args["design"]["body"]["due"] and revision == run.sha

    clock[0] = pd.Timestamp("2026-08-29T00:00Z")
    terms = {
        k: args["design"]["body"][k]
        for k in (
            "development_ns",
            "open_ns",
            "revision",
            "instrument",
            "native",
            "slot",
            "stress",
            "criteria",
        )
    }

    def change(term, state):
        assert term == args["term"]
        messages.append(state["status"])
        if messages == ["NO_RETURN"]:
            assert not admitted.exists()
            returned(db, run, clock)
        else:
            assert messages == ["NO_RETURN", "WAIT_REVIEW"]
            assert not calls
            clock[0] += pd.Timedelta(minutes=1)
        return True

    out = flow.follow_day(
        intake.BASE,
        intake.STORE,
        terms=terms,
        attest=attest,
        await_signal=arrival,
        await_change=change,
        readers=args["readers"],
    )
    assert admitted.read_bytes() == expected
    if not complete:
        assert out["status"] == "RECEIVED" and len(calls) == 1, out
        assert messages == ["NO_RETURN", "WAIT_REVIEW"]
        resume = {
            k: args[k]
            for k in (
                "receiver",
                "learning",
                "term",
                "design_pin",
                "calendar_pin",
                "baseline",
                "readers",
            )
        }
        with pytest.raises(ValueError, match="FOREIGN_APPOINTMENT"):
            flow.resume_day(**dict(resume, design_pin=s.dg("other")), await_change=change)
        assert flow.resume_day(**resume, await_change=change)["status"] == "WAIT_CLOSE"
        (intake.BASE / "PAUSE").touch()
        with pytest.raises(ValueError, match="COPY_STOP"):
            flow.resume_day(**resume, await_change=change)
        assert len(calls) == 1
        return
    assert out["status"] == "MEASURED", out
    assert len(calls) == len(set(calls)) == 720
    assert cycle.run_cycle(**args) == out
    assert len(calls) == 720
    assert s.read_v1(work / "s4-schedule/cycle.json") == out["cycle"]["body"]


@pytest.mark.parametrize("reason", ["veto", "receiver", "learning", "role", "late", "calendar"])
def test_before_admission(case, monkeypatch, reason):
    args, clock, db, run = example(case, monkeypatch)
    if reason == "late":
        clock[0] += pd.Timedelta(hours=1)
    if reason == "calendar":
        args["calendar_pin"] = s.dg("unrelated calendar")
    if reason in ("receiver", "learning"):
        (args[reason] / "PAUSE").touch()
    if reason == "veto":
        args["readers"] = replace(args["readers"], veto=lambda: None)
    if reason == "role":

        def episode(current, slot):
            returned(db, current, clock)
            _, row = lab.scheduled()
            bundle = roles(monkeypatch, run, row)
            row.update(
                episodes=[dict(review_key=s.dg("question"), decision_at="2026-09-01T17:00:00Z")],
                job_state="RETURNED",
                surface=j.SURFACES[slot],
                session=current.session(slot),
                initial_selection=s.dg("selection"),
                native="OTHER-USD-SWAP",
            )
            return row, bundle, bundle["sha256"]

        args["readers"] = replace(args["readers"], episode=episode)
    with pytest.raises(ValueError):
        cycle.run_cycle(**args)
    assert not list(args["learning"].rglob("admitted.json"))
    assert not list(db.root.glob("s4-cycles/*.json"))
    assert intake._research_copy.get() is None


@pytest.mark.parametrize("reason", ["pause", "stop", "unknown", "late"])
def test_no_second_page_after_stop(case, monkeypatch, reason):
    args, clock, db, run = example(case, monkeypatch)
    calls = []
    veto = [False]

    def page(endpoint, params):
        calls.append(endpoint)
        if reason == "late":
            clock[0] += pd.Timedelta(minutes=1)
        if reason == "pause":
            (args["learning"] / "PAUSE").touch()
        if reason == "stop":
            veto[0] = True
        if reason == "unknown":
            veto[0] = None
        return b"{}"

    with s.offline_copy(args["receiver"], args["learning"]):
        with pytest.raises(ValueError):
            cycle.minute_reader(page, lambda: veto[0])(
                native="SOL-USD-SWAP",
                underlying="SOL-USD",
                close=s.bridge._z(clock[0].floor("min")),
            )
    assert len(calls) == 1


@pytest.mark.parametrize(
    "status", ["BLOCKED", "HOLD_RESEARCH", "EXPIRED", "MEASURED", "WAIT_CALENDAR"]
)
def test_no_automatic_override(status):
    assert not flow._pending(dict(status=status))
    assert not flow._pending(dict(status="NO_RETURN", job="UNCERTAIN"))
    assert not flow._pending(dict(status="NO_RETURN", job="EXPIRED"))


def test_skip_without_external_mandate(case, monkeypatch):
    args, clock, db, run = example(case, monkeypatch)
    clock[0] = pd.Timestamp("2026-08-29T00:00Z")
    terms = {
        k: args["design"]["body"][k]
        for k in (
            "development_ns",
            "open_ns",
            "revision",
            "instrument",
            "native",
            "slot",
            "stress",
            "criteria",
        )
    }
    result = flow.follow_day(
        intake.BASE,
        intake.STORE,
        terms=terms,
        readers=args["readers"],
        attest=lambda design: None,
        await_signal=args["readers"].review,
        await_change=args["readers"].review,
    )
    assert result["status"] == "WAIT_CALENDAR" and result["authority"] == "NONE"
    assert not list(intake.BASE.glob("s4-calendar/*.json"))
    assert not list(db.root.glob("s4-receipts/*.json"))
