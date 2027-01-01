"""Private temporary fixtures, synthetic clocks, no operational evidence."""

from contextlib import closing
from copy import deepcopy
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.ops import offline_schedule_readiness_v1 as subject
from tests.learning import test_stunde_null_schedule_observer_v1 as observer
from tests.learning import test_stunde_null_schedule_supervision_v1 as supervisor
from tests.learning.test_stunde_null_schedule_observer_v1 import provision as provision
from tests.learning.test_stunde_null_schedule_supervision_v1 import (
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
    registered as registered,
)
from tests.learning.test_stunde_null_schedule_provenance_v1 import policy as policy
from tests.learning.test_stunde_null_schedule_windows_v1 import _substitute

s, ctx, NS = subject.s, subject.ctx, subject.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def draft(provision, monkeypatch, request):
    t = provision
    prior = observer.prior
    plan = deepcopy(t.proposal["body"])
    spec = prior.previous.prev._grid(t, plan)
    native = t.chosen["native"]
    now = subject.watch._now()
    # The short, simulated ten-minute wait cannot cover the real session.
    delta = getattr(request, "param", 157) * s.MIN
    for target, keys in (
        (spec["windows"][t.key], ("start", "end")),
        (plan["windows"][t.key], ("first_close", "search_at", "second_close")),
    ):
        for k in keys:
            target[k] = ctx._iso(ctx._at(target[k]) + delta)
    prior.previous.prev.settings(spec, t.key, native, ctx._iso(now - 1))
    spec["channels"].update(observer.prep.ORIGINS, protocol=subject.study.protocol.ORIGIN)
    spec["preparation"] = prior.previous.policy(now)
    opening = ctx._at(spec["windows"][t.key]["start"]) // NS - 60
    rule = prior.rule_for(native, opening)
    spec["qualification"] = dict(schema=prior.single.VERSION, days={t.key: {native: rule}})
    observer.configure(spec)
    plan["study"] = spec
    t.plan, t.spec, t.rule = plan, spec, rule

    def forbidden(*args, **kw):
        pytest.fail("active path")

    def preview():
        packet = s.sealed(plan)
        with monkeypatch.context() as mp:
            for owner, key in (
                (subject.supply, "prepare"),
                (subject.supply, "advance"),
                (subject.supply.market, "produce"),
                (observer.prep, "HTTPSConnection"),
            ):
                mp.setattr(owner, key, forbidden)
            return subject.preview(
                t.folder, packet, trusted=packet["sha256"], revision=t.a.plan["revision"]
            )["body"]

    t.preview = preview
    return t


@pytest.mark.parametrize("draft", [0], indirect=True)
def test_original_ten_minute_boundary(draft):
    before = deepcopy(draft.plan)
    report = draft.preview()
    assert report["lock_before_ns"] == report["due_ns"] + 10 * s.MIN
    assert report["status"] == "TIMING_CONFLICT" and report["role_margin_ns"] < 0
    assert draft.plan == before


def test_clock(draft):
    t = draft
    report = t.preview()
    assert report["status"] == "PLAN_ONLY" and report["authority"] == "NONE"
    assert report["role_margin_ns"] == 570 * NS and report["minutes"] == 960
    assert ctx._iso(report["earliest_o4_end_ns"]).endswith("T19:00:00Z")
    assert report["o4_archive_age_ns"] == 600 * NS
    assert len(report["channels"]) == 10 and report["receiver_age_ns"] == 3600 * NS
    [option] = report["options"].values()
    assert len(option["points"]) == 12
    a, b = option["phases"]
    assert a["ticks"][-1]["witness_before_ns"] == b["known_ns"]
    assert b["ticks"][-1]["witness_before_ns"] == report["observation_before_ns"]
    assert a["acknowledged_before_ns"] == a["ticks"][0]["at_ns"] - 14 * NS
    assert a["ticks"][0]["author_before_ns"] == a["ticks"][0]["at_ns"] + NS
    for w in report["windows"].values():
        assert w["last_close_ns"] - w["register_before_ns"] == 360 * s.MIN
    assert not t.folder.exists() and not t.count
    assert all(not list(Path(t.spec[k]).iterdir()) for k in ("records", "register"))


@pytest.mark.parametrize("phase,offset", [(0, 127), (1, 207)])
def test_impossible_minute_before_selection(draft, phase, offset):
    t = draft
    opening = t.rule["calendar"]["events"][0]
    t.spec["preparation"].update(spacing_ns=3 * NS, max_gap_ns=4 * NS)
    t.rule["phases"][phase].update(start=opening + offset, phase_known=opening + offset - 22)
    t.rule["calendar"]["events"] = [opening, opening + 28800, opening + 57600]
    # First tick of phase 1 or last tick of phase 2 splits 14 seconds into 7 + 7.
    with pytest.raises(ValueError, match="TICK_MINUTE"):
        t.preview()
    assert not t.folder.exists() and not t.count


def test_minute_wake_preserves_confirmation_deadline(draft):
    t = draft
    opening = t.rule["calendar"]["events"][0]
    t.rule["phases"][0].update(start=opening + 131, phase_known=opening + 100)
    t.rule["calendar"]["events"] = [opening, opening + 28800, opening + 57600]
    [option] = t.preview()["options"].values()
    phase = option["phases"][0]
    tick = phase["ticks"][0]
    assert phase["acknowledged_before_ns"] == (opening + 117) * NS
    assert tick["capture_ns"] == (opening + 120) * NS
    assert tick["start_before_ns"] == (opening + 126) * NS
    assert tick["finish_before_ns"] == tick["at_ns"] == (opening + 131) * NS


@pytest.mark.parametrize(
    "reason",
    [
        "reuse",
        "existing",
        "revision",
        "archive",
        "instrument",
        "missing",
        "channel",
        "options",
        "self",
        "role",
        "booking",
        "second_day",
        "risk",
        "late",
    ],
)
def test_block(draft, reason, monkeypatch):
    t = draft
    p, d = t.plan, t.spec
    series = p["series"]
    if reason == "reuse":
        (Path(d["records"]) / "old").touch()
    elif reason == "existing":
        t.folder.mkdir()
    elif reason == "revision":
        series["revision"] = "0" * 40
    elif reason == "archive":
        p["origins"] = {t.key: s.dg("old")}
    elif reason == "instrument":
        series["days"][0].update(t.chosen)
    elif reason == "missing":
        del d["observation"]
    elif reason == "channel":
        d["channels"]["first"] = s.dg("custom")
    elif reason == "options":
        d["journal"]["funding"][t.key]["OTHER-USDT-SWAP"] = dict(
            next(iter(d["journal"]["funding"][t.key].values())), native="OTHER-USDT-SWAP"
        )
    elif reason == "self":
        keys = d["journal"]["keys"]
        keys["protocol"]["author"] = keys["books"]["witness"]
    elif reason == "role":
        d["journal"]["lead_ns"] = 600 * NS
        assert t.preview()["status"] == "TIMING_CONFLICT"
        return
    elif reason == "booking":
        monkeypatch.setattr(subject.watch, "_now", lambda: int(t.key) - series["lead_ns"] - 1)
    elif reason == "second_day":
        series["days"] *= 2
    elif reason == "risk":
        d["observation"]["risk"]["closing_ticks"] += 1
    elif reason == "late":
        p["windows"][t.key]["search_at"] = p["windows"][t.key]["second_close"]
    with pytest.raises(ValueError, match={"booking": "PREVIEW_BOOKING"}.get(reason)):
        t.preview()
    assert not t.count


@pytest.mark.usefixtures("policy")
def test_cold(registered, monkeypatch, tmp_path):
    t = registered

    def step():
        row = supervisor._poll(t)["days"][0]
        if row.get("wake_ns"):
            return dict(row, wake=subject.signals.service._utc(row["wake_ns"]))
        return row

    t.step = step
    assert step()["status"] == "WAIT_CLOSE"
    t.clock.now = t.first.timestamp()
    assert step()["status"] == "RECEIVED"
    supervisor._middle_fixture(t, "A")
    t.clock.now = step()["wake_ns"] / NS
    assert step()["status"] == "FOLLOWUP_REGISTERED"
    t.clock.now = t.second.timestamp()
    assert step()["status"] == "RECEIVED"
    supervisor._middle_fixture(t, "B")
    final = supervisor._poll(t)

    def forbidden(*a, **kw):
        pytest.fail("repair or poll")

    monkeypatch.setattr(subject.watch._History, "mirror_row", forbidden)
    monkeypatch.setattr(subject.watch.ScheduleSupervisor, "poll", forbidden)

    def cold(pin=s.dg(final)):
        return subject._measured(
            subject.watch.ScheduleSupervisor(t.run_roles), t.packet(), t.pin, pin
        )

    row, work, vault, history, worker = cold()
    assert row["status"] == "MEASURED" and work == t.work
    hand = work / "stunde-null-handoff"
    assert row["measurement"] == s.dg(subject.read(hand, "measurement.json"))
    with (
        _substitute(hand / "measurement.json", difference=True),
        pytest.raises(ValueError, match="COLD_LINEAGE"),
    ):
        cold()
    jobs = worker.receiver / f"receiver/s4-roles/{row['run']}"
    # This fixture starts at registration. Supply only that earlier boundary.
    # The public reader must reject every loss before attempting study replay.
    with monkeypatch.context() as mp:

        def opened(*args):
            manifest = dict(series=t.packet(), copy=t.pin)
            return manifest, subject.watch.ScheduleSupervisor(t.run_roles)

        mp.setattr(subject, "_open", opened)
        mp.setattr(subject, "_study", forbidden)

        def reopen():
            return subject.readback(
                tmp_path,
                None,
                preview_pin=None,
                trusted=None,
                report_pin=s.dg(final),
                veto=lambda: False,
            )

        for path in (
            hand / "first.json",
            hand / "mandate.json",
            *(jobs / f"confirmed-prepare-{slot}.json" for slot in s.journal.SURFACES),
        ):
            with _substitute(path):
                with pytest.raises(
                    (ValueError, RuntimeError, OSError), match="UNBOUND_SOURCE_FILE"
                ):
                    reopen()
                assert not path.exists()
        for path, edit in (
            (hand / "first.json", dict(plan=s.dg("other"))),
            (hand / "first.json", dict(mandate=s.dg("other"))),
            (hand / "mandate.json", dict(sha256=s.dg("other"))),
            (jobs / "prepare-2.json", dict(slot=5)),
            (jobs / "confirmed-prepare-1.json", dict(request=s.dg("other"))),
            (jobs / "confirmed-prepare-5.json", dict(known_ns=1)),
        ):
            with _substitute(path, **edit), pytest.raises(ValueError):
                reopen()
        db = s.journal.Journal(worker.receiver / "receiver").db
        assert db.resolve().is_relative_to(tmp_path.resolve())
        with closing(sqlite3.connect(db)) as con:
            for slot in s.journal.SURFACES:
                events = con.execute(
                    "SELECT rowid,reason FROM events WHERE run=? AND slot=? ORDER BY rowid",
                    (row["run"], slot),
                ).fetchall()
                assert len(events) >= 3
                key, reason = events[1]
                try:
                    with con:
                        con.execute("UPDATE events SET reason='CHANGED' WHERE rowid=?", (key,))
                    with pytest.raises(ValueError, match="COLD_JOURNAL"):
                        reopen()
                finally:
                    with con:
                        con.execute("UPDATE events SET reason=? WHERE rowid=?", (reason, key))
    assert cold()[0] == row
    with pytest.raises(ValueError, match="COLD_REPORT"):
        cold(s.dg("other"))
    # The mirror is plain JSON, unlike the sealed archive.
    mirror = history.mirror / "status.json"
    saved = mirror.read_bytes()
    mirror.unlink()
    with pytest.raises(ValueError, match="WATCH_GAP|WATCH_UNCONFIRMED"):
        cold()
    assert not mirror.exists()
    mirror.write_bytes(saved)
    with _substitute(history.archive / "1.json", authority="LIVE"):
        with pytest.raises(ValueError, match="WATCH_HISTORY"):
            cold()
    for path in (
        work / "stunde-null-handoff/A/0.json",
        work / "stunde-null-handoff/B/359.json",
        work / "stunde-null-handoff/B-intent/37.json",
        vault / "window-A.json",
        vault / "receipt.json",
        worker.receiver / f"receiver/s4-roles/{row['run']}/response-4.json",
        worker.receiver / f"receiver/s4-roles/{row['run']}/return-1.json",
    ):
        with _substitute(path):
            with pytest.raises((ValueError, RuntimeError, OSError)):
                cold()
            assert not path.exists()
    with _substitute(work / "candidate-shadow/plan.json", native="OTHER-USDT-SWAP"):
        with pytest.raises(ValueError):
            cold()
    with monkeypatch.context() as mp:
        mp.setattr(subject.closure, "_source", lambda *a: s.dg("foreign"))
        with pytest.raises(ValueError, match="COLD_OUTCOME"):
            cold()
    monkeypatch.setattr(subject.watch.ScheduleSupervisor, "_veto", lambda *a: True)
    with pytest.raises(ValueError, match="COLD_VETO"):
        cold()
    assert len(t.calls) == 2880 and len(t.starts) == 4


def test_study_replay(provision, monkeypatch):
    t = provision
    _, lock, _, packet, pin, bars, cfg = observer._observed(t, monkeypatch)
    work = t.folder / "fixture-work"
    vault = t.folder / "fixture-vault"
    key = t.case["request"]
    original = ctx.evaluate(
        lock,
        packet,
        lock_pin=lock["sha256"],
        observation_pin=pin,
        cutoff=ctx._iso(subject.watch._now()),
        bars=bars,
        cfg=cfg,
    )
    s.publish_v1(vault / "context.json", lock)
    s.publish_v1(vault / "research.json", "question")
    s.publish_v1(vault / "study.json", original)
    s.publish_v1(vault / "verdict.json", dict(approval=dict(study=original)))
    s.publish_v1(
        work / "s4-schedule/context-pin.json",
        dict(lock=lock["sha256"], request=key, authority="NONE"),
    )
    t.clock.now += 86400

    def forbidden(*args, **kw):
        pytest.fail("unexpected write")

    monkeypatch.setattr(subject.study, "_save", forbidden)
    monkeypatch.setattr(subject.study.trace.roles, "_save", forbidden)

    def audit():
        with s.offline_copy(*(Path(x[0]) for x in t.bound["paths"])):
            return subject._study(t.folder, t.bound, work, vault, lambda: False)

    assert audit()["study"] == original["sha256"]
    with _substitute(t.folder / f"source/context/{key}/observation/accepted.json"):
        with pytest.raises(ValueError, match="STUDY_UNCONFIRMED"):
            audit()
    mirror = t.folder / f"witness/context/{key}/journal/case.json"
    with _substitute(mirror):
        with pytest.raises(ValueError, match="JOURNAL_CASE_LOST"):
            audit()
        assert not mirror.exists()


@pytest.mark.parametrize(
    "invalid", [None, "lot_size", "minimum_order_size", "tick_size", "snapshot_id", "eligible"]
)
def test_unstarted_copy_cannot_pass(draft, monkeypatch, invalid):
    t = draft
    packet = s.sealed(t.preview())
    t.proposal = s.sealed(t.plan)
    t.chosen.update(
        revision=t.a.plan["revision"],
        lane="LANE_3",
        authority="NONE",
        selections=dict(LANE_3=s.dg(3)),
        ranking=s.dg("rank"),
        universe=s.dg("universe"),
    )

    def selected(path, *, expected_repository_sha):
        assert path.name == "LANE_3" and expected_repository_sha == t.a.plan["revision"]
        pick = SimpleNamespace(
            state="SELECTED_ACTIVE",
            instrument_id=t.chosen["instrument"],
            venue_native_id=t.chosen["native"],
            integrity_digest=s.dg(3),
            ranking_integrity_digest=t.chosen["ranking"],
            selection_id=s.dg("selection"),
            ranking_snapshot_id=s.dg("snapshot"),
        )
        return SimpleNamespace(ok=True, selection=pick)

    monkeypatch.setattr(observer.prep.market.owner, "load_and_validate_selection_v1", selected)
    snapshot = observer.prior.selected_units(t, monkeypatch)
    if invalid is not None:
        reason = "SINGLE_UNITS"
        if invalid == "snapshot_id":
            snapshot.snapshot_id = s.dg("wrong")
            reason = "SINGLE_UNIVERSE"
        elif invalid == "eligible":
            snapshot.instruments[0].eligibility = False
            reason = "SINGLE_CHOICE"
        else:
            setattr(snapshot.instruments[0], invalid, "0.5")
        with pytest.raises(ValueError, match=reason):
            t.start()
        assert not (t.folder / "source/manifest.json").exists()
        assert not (t.folder / "copy").exists()
        return
    pin = t.start()
    settings = dict(trusted=pin, preview_pin=packet["sha256"], veto=lambda: False)
    m, supervision = subject._open(t.folder, packet, **settings)
    assert m["proposal"] == t.proposal and supervision.windows.approval is None
    with monkeypatch.context() as mp:
        mp.setattr(snapshot.instruments[0], "lot_size", "0.5")
        with pytest.raises(ValueError, match="SINGLE_UNITS"):
            subject._open(t.folder, packet, **settings)

    def audit(**edits):
        return subject.readback(
            t.folder, packet, report_pin=s.dg("absent"), **dict(settings, **edits)
        )

    with pytest.raises((ValueError, FileNotFoundError)):
        audit()
    assert not (t.folder / "witness/s4-watch").exists()
    with pytest.raises(ValueError, match="COLD_VETO"):
        audit(veto=lambda: True)
    with pytest.raises(ValueError, match="COLD_MANIFEST"):
        audit(trusted=s.dg("other"))
    with pytest.raises(ValueError, match="SEAL"):
        audit(preview_pin=s.dg("other"))
    t.chosen.update(ranking=s.dg("new winner"))
    with pytest.raises(ValueError, match="COLD_FIRST"):
        audit()
    assert t.count == [t.folder / "source" / t.key]


@pytest.mark.parametrize(
    "offset,ok", [(-1, False), (0, True), (600 * NS, True), (600 * NS + 1, False)]
)
@pytest.mark.parametrize("fraction", [0, 1])
def test_shadow_archive_window(monkeypatch, offset, ok, fraction):
    hour = ctx._at("2026-01-01T17:00:00Z")
    start = hour + (60 * s.MIN if fraction else 0)
    end = start + 120 * s.MIN
    role = dict(
        decision_at=ctx._iso(hour + fraction),
        measurement_start=ctx._iso(start),
        measurement_end=ctx._iso(end),
    )
    monkeypatch.setattr(subject.watch, "_now", lambda: end + s.DAY)
    if ok:
        subject._shadow_time(role, ctx._iso(end + offset))
    else:
        with pytest.raises(ValueError, match="COLD_O4_TIME"):
            subject._shadow_time(role, ctx._iso(end + offset))


def test_vanishing_case_cannot_be_repaired(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    mirror = folder / "mirror"
    journal = object.__new__(subject.study.trace.Journal)
    journal.root, journal.mirror = folder, mirror
    journal.case, journal.day = {}, dict(preparation_ns=1, opening_ns=4)
    journal.lock, journal.read_only = True, True
    journal.feeds = SimpleNamespace(veto=lambda: False)
    name = "case.json"
    initial = dict(requested_ns=2)
    s.publish_v1(folder / name, initial)
    s.publish_v1(mirror / name, dict(pin=s.dg(initial)))
    read = subject.study.trace._read

    def loss(root, filename):
        value = read(root, filename)
        if root == folder:
            (root / filename).unlink()
        return value

    monkeypatch.setattr(subject.study.trace, "_read", loss)
    monkeypatch.setattr(subject.study.trace.roles, "_save", lambda *a: pytest.fail("repair"))
    with pytest.raises(ValueError, match="JOURNAL_CASE_CHANGED"):
        journal.open(3)
    assert not (folder / name).exists()


@pytest.mark.parametrize(
    "old", ["EXPIRED", "MISSED_SIGNAL", "HOLD_RESEARCH", "NO_NEW_PROPOSAL", "rebind"]
)
def test_terminal_or_changed_attempt(tmp_path, old):
    case = dict(open_ns=1, native="ADA-USDT-SWAP")
    day = dict(
        case,
        status="MEASURED",
        attempt=1,
        request=s.dg("question"),
        cycle=s.dg("cycle"),
        windows=s.dg("AB"),
    )
    final = dict(status="SERIES_ENDED", days=[day], number=2)
    previous = dict(day, status=old) if old != "rebind" else dict(day, status="POLLING", attempt=2)
    history = SimpleNamespace(load=lambda **kw: final, archive=tmp_path.resolve())
    s.publish_v1(history.archive / "1.json", dict(days=[previous]))
    with pytest.raises(ValueError, match="COLD_REBIND"):
        subject._history(history, s.dg(final), case)
