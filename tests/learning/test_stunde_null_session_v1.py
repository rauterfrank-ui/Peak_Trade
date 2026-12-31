"""Simulated original owners, real persistence and real 04c/10a/dual readers."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.learning import stunde_null_session_v1 as s
from tests.learning import test_stunde_null_dual_a_v1 as trial
from tests.learning import test_stunde_null_attribution_v1 as native
from tests.ops.conftest import n1_path_reservation as n1_path_reservation

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def day(index, mp):
    def clock(hour, second=0):
        return f"2025-09-{8 + index:02}T{hour:02}:00:{second:02}Z"

    run = replace(trial.run, id=1700 + index, created=trial.run.created + (index - 2) * 86400)
    with mp.context() as m:
        m.setattr(trial.owner, "RUN", run)
        m.setattr(trial.owner, "BEFORE", s.ns(clock(15)))
        build = trial.owner.bundle

        def public_question():
            data = build()
            data["body"]["shared"]["body"]["question"]["scope"]["session"] = (
                f"slot3-public-scheduled-{run.id}"
            )
            return data

        m.setattr(trial.owner, "bundle", public_question)
        bundle = trial.question()
    return SimpleNamespace(clock=clock, run=run, bundle=bundle)


def begin(ctx, d):
    ctx.now = s.ns(d.clock(15))
    return ctx.owner.begin(
        d.run, d.bundle, bundle_pin=d.bundle["sha256"], deadline=d.clock(19), veto=False
    )


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    d = day(0, monkeypatch)
    c = SimpleNamespace(now=s.ns(d.clock(15)), day=d)
    monkeypatch.setattr(s.dual, "time_ns", lambda: c.now)
    monkeypatch.setattr(s.dual.start, "time_ns", lambda: c.now)
    root = tmp_path.resolve() / "stunde-null-session-a"
    pins = tmp_path.resolve() / "stunde-null-session-pins"
    for p in (root, pins):
        p.mkdir()
    c.owner = s.Sessions.initialize(
        root, pins, d.run, d.bundle, bundle_pin=d.bundle["sha256"], veto=False
    )
    c.first = begin(c, d)
    return c


def ask(ctx, d, slot, change=None):
    ctx.now = s.ns(d.clock(16))
    setup, measure = (
        (native._shadow_setup, native._shadow_measure)
        if slot in (1, 4)
        else (native._paper_setup, native._paper_measure)
    )
    b, records, db, original, scope = setup(d.run.session(slot), slot, d.clock(16))
    args = dict(
        scope=scope, decision=b["decision"], decision_at=d.clock(16), original=original, veto=False
    )
    if change:
        change(args)
    receipt = ctx.owner.ask(d.run, d.bundle, slot, **args)
    assert ctx.owner.ask(d.run, d.bundle, slot, **args) == receipt
    case = ctx.owner.sources / b["session"] / b["review_key"]

    def deliver(price):
        case.mkdir(parents=True, exist_ok=True)
        return native._deliver(case, b, records, db, measure, d.clock, price)

    return receipt["question"], deliver


def _cold_start():
    import json
    from pathlib import Path
    import sys

    root, witness, origin, index, bundle, now, deadline = json.load(sys.stdin)
    owner = s.Sessions(Path(root), Path(witness), origin)
    run = replace(trial.run, id=1700 + index, created=trial.run.created + (index - 2) * 86400)
    s.dual.time_ns = s.dual.start.time_ns = lambda: now
    record = owner.begin(run, bundle, bundle_pin=bundle["sha256"], deadline=deadline, veto=False)
    for slot in s.SLOTS:
        reader = record["readers"][str(slot)]
        assert reader["baseline"] == (1 if index == 1 else 0.5)
        assert reader["count"] == index
        assert list(reader["cells"].values()) == [dict(n=index, probability=reader["baseline"])]


def test_three_sessions(ctx, monkeypatch):
    import json
    import subprocess

    c = ctx
    completed = []
    for i, price in enumerate((103, 98, 102)):
        d = day(i, monkeypatch)
        c.owner = replace(c.owner)
        if i == 2:
            c.now = d.run.created * 10**9 - 1
            assert set(c.owner.reserve(d.run, veto=False)) == {"1", "2"}
        if i:
            data = [
                c.owner.root,
                c.owner.witness,
                c.owner.trusted,
                i,
                d.bundle,
                s.ns(d.clock(15)),
                d.clock(19),
            ]
            subprocess.run(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    "from tests.learning.test_stunde_null_session_v1 import _cold_start; _cold_start()",
                ],
                input=json.dumps(data, default=str),
                text=True,
                timeout=90,
                check=True,
            )
        first = begin(c, d)
        if not i:
            assert first == c.first
        users = {slot: ask(c, d, slot) for slot in s.SLOTS}
        c.now = s.ns(d.clock(18, 6))
        for slot in (5, 4, 2, 1):
            q, deliver = users[slot]
            assert q["probability"] == (None, 1, 0.5)[i]
            assert c.owner.poll(d.run, d.bundle, slot, veto=False)["kind"] == "PENDING"
            deliver(price)
            result = c.owner.poll(d.run, d.bundle, slot, veto=False)
            assert (
                result["n"] == i + 1 and result["kind"] == "CLOSED" and result["action"] == "HOLD"
            )
            assert result["authority"] == "NONE"
            if i:
                last = completed[i - 1][slot]
                assert q["previous"] == last["next_plan"] == result["measurement"]["source_plan"]
            if i == 2:
                forecast = result["forecast"]["body"]["measurement"]["body"]
                assert forecast["pair"]["reduction"] == -0.25
                assert forecast["pair"]["probability_delta"] == -0.5
                assert forecast["next_model"] == result["model"]
                if slot in (4, 5):
                    assert s.dual._load(
                        c.owner._workspace(d.run) / f"holdout-{slot}.json",
                        result["comparison"],
                        "HOLDOUT",
                    )["plan"]
            if len(completed) == i:
                completed.append({})
            completed[i][slot] = result
            assert c.owner.poll(d.run, d.bundle, slot, veto=False) == result
    before = trial.snapshot(c.owner.root)
    for i in (0, 2):
        d = day(i, monkeypatch)
        for slot in s.SLOTS:
            assert replace(c.owner).reopen(d.run, d.bundle, slot, veto=False) == completed[i][slot]
    assert before == trial.snapshot(c.owner.root)


def expire(c, d):
    c.now = s.ns(d.clock(19, 1))
    return [c.owner.poll(d.run, d.bundle, slot, veto=False) for slot in s.SLOTS]


def test_expiry_never_imputes_or_retrofits(ctx, monkeypatch):
    c = ctx
    d = c.day
    _, deliver = ask(c, d, 1)
    c.now = s.ns(d.clock(19))
    assert c.owner.poll(d.run, d.bundle, 1, veto=False)["kind"] == "PENDING"
    expired = expire(c, d)
    assert all(r["kind"] == "EXPIRED" and r["value"] is None for r in expired)
    assert expired[0]["question"] and expired[1]["question"] is None
    deliver(103)
    assert c.owner.poll(d.run, d.bundle, 1, veto=False) == expired[0]
    later = day(1, monkeypatch)
    assert begin(c, later)["readers"]["1"] is None
    q, later_return = ask(c, later, 1)
    assert q["previous"] is None and q["probability"] is None
    c.now = s.ns(later.clock(18, 6))
    later_return(98)
    result = c.owner.poll(later.run, later.bundle, 1, veto=False)
    assert result["n"] == 1 and result["value"] == 0 and result["measurement"] is None


def test_reject_early_advance_and_changed_retry(ctx, monkeypatch):
    c = ctx
    with pytest.raises(ValueError, match="RETRY"):
        c.owner.begin(
            c.day.run,
            c.day.bundle,
            bundle_pin=c.day.bundle["sha256"],
            deadline=c.day.clock(20),
            veto=False,
        )
    with pytest.raises(ValueError, match="GENERATION"):
        c.owner.poll(replace(c.day.run, attempt=2), c.day.bundle, 1, veto=False)
    with pytest.raises(ValueError, match="INCOMPLETE"):
        begin(c, day(1, monkeypatch))


@pytest.mark.parametrize("bad", ["native", "instrument", "git_sha", "slot"])
def test_locked_scope(ctx, bad):
    def mutate(args):
        args["scope"][bad] = 5 if bad == "slot" else "other"

    with pytest.raises(ValueError, match="SCOPE"):
        ask(ctx, ctx.day, 1, mutate)


def test_late_question_and_lookahead(ctx):
    c = ctx
    d = c.day
    q, deliver = ask(c, d, 1)
    deliver(103)
    with pytest.raises(ValueError, match="RETURN"):
        c.owner.poll(d.run, d.bundle, 1, veto=False)
    assert not list(c.owner.sources.rglob("pending.json"))
    with pytest.raises(ValueError, match="RETRY"):
        ask(c, d, 1, lambda args: args.update(decision="replacement"))
    path = c.owner.sources / d.run.session(2)
    path.mkdir()
    (path / "answer").touch()
    with pytest.raises(ValueError, match="OUTCOME_PRESENT"):
        ask(c, d, 2)
    c.now = s.ns(d.clock(18, 6))
    result = c.owner.poll(d.run, d.bundle, 1, veto=False)
    assert result["question"] == s.dg(q)


@pytest.mark.parametrize("which", ["journal", "witness", "wrong", "stop", "link"])
def test_damaged_or_stopped(ctx, which):
    c = ctx
    p = c.owner.witness / "0.json"
    if which == "journal":
        (c.owner.root / "journal/0.json").unlink()
    if which == "witness":
        p.unlink()
    if which == "wrong":
        p.unlink()
        s.dual._save(p, dict(tip="1" * 64))
    if which == "stop":
        (c.owner.root / "PAUSE").touch()
    if which == "link":
        p.rename(c.owner.root / "moved")
        p.symlink_to(c.owner.root / "moved")
    with pytest.raises(ValueError):
        ask(c, c.day, 1)
    assert not (c.owner.root / "journal/1.json").exists()


def test_veto_and_no_public_training(ctx):
    d = ctx.day
    for slot, stop in [(3, False), (1, True), (True, False), (4, None)]:
        with pytest.raises(ValueError):
            ctx.owner.poll(d.run, d.bundle, slot, veto=stop)
    with pytest.raises(ValueError, match="ORIGIN"):
        replace(ctx.owner, trusted="1" * 64).poll(d.run, d.bundle, 1, veto=False)


def test_missing_regular_prevents_silent_reset(ctx, monkeypatch):
    c = ctx
    d = c.day
    _, deliver = ask(c, d, 1)
    c.now = s.ns(d.clock(18, 6))
    deliver(103)
    c.owner.poll(d.run, d.bundle, 1, veto=False)
    expire(c, d)
    (c.owner._workspace(d.run) / "regular-1.json").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        begin(c, day(1, monkeypatch))


def test_journal_delivery(ctx, monkeypatch, tmp_path):
    from src.learning import stunde_null_schedule_cycle_v1 as cycle

    c = ctx
    d = c.day
    episode = cycle.JournalEpisode(None, {}, None, None, None, lambda: False)
    monkeypatch.setattr(cycle.JournalEpisode, "public_bundle", lambda self, run: d.bundle)
    base = tmp_path.resolve() / "receiver"
    base.mkdir()

    def event(slot, **kw):
        return episode.learning_event(d.run, c.owner, slot, deadline=d.clock(19), **kw)

    with pytest.raises(ValueError):
        event(3)
    with cycle.schedule.offline_copy(base, c.owner.sources):
        for bad in (False, 0, 6):
            with pytest.raises(ValueError):
                event(bad)
        with pytest.raises(ValueError):
            event(3, decision={})
        assert event(3) == c.first
        c.now = s.ns(d.clock(16))
        b, records, db, original, scope = native._shadow_setup(d.run.session(1), 1, d.clock(16))
        q = event(
            1,
            decision=dict(
                scope=scope, decision=b["decision"], decision_at=d.clock(16), original=original
            ),
        )
        assert event(1)["kind"] == "PENDING"
        case = c.owner.sources / b["session"] / b["review_key"]
        case.mkdir(parents=True)
        native._deliver(case, b, records, db, native._shadow_measure, d.clock, 103)
        c.now = s.ns(d.clock(18, 6))
        assert event(1)["question"] == s.dg(q["question"])


def _restart():
    import json
    import os
    from pathlib import Path
    import sys

    root, witness, origin, action, bundle, expected = json.load(sys.stdin)
    owner = s.Sessions(Path(root), Path(witness), origin)
    run = replace(trial.run, id=1700, created=trial.run.created - 2 * 86400)
    if action == "interrupt":
        confirm = s.dual.recovery._confirm

        def crash(path, body):
            confirm(path, body)
            if path.name == "inflight.json" and body["kind"] == "CLOSED":
                os._exit(73)

        s.dual.recovery._confirm = crash
        owner.poll(run, bundle, 1, veto=False)
        raise AssertionError("missing write")
    assert owner.reopen(run, bundle, 1, veto=False) == expected


def test_process_restart(ctx):
    import json
    import subprocess

    c = ctx
    d = c.day
    _, deliver = ask(c, d, 1)
    c.now = s.ns(d.clock(18, 6))
    deliver(103)

    def child(action, expected=None):
        data = [c.owner.root, c.owner.witness, c.owner.trusted, action, d.bundle, expected]
        return subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-c",
                "from tests.learning.test_stunde_null_session_v1 import _restart; _restart()",
            ],
            input=json.dumps(data, default=str),
            text=True,
            timeout=60,
        ).returncode

    assert child("interrupt") == 73
    with pytest.raises(ValueError, match="UNCONFIRMED"):
        c.owner.reopen(d.run, d.bundle, 1, veto=False)
    draft = s._read(c.owner.witness / "inflight.json")
    c.now = draft["at"]
    assert c.owner.poll(d.run, d.bundle, 1, veto=False) == draft
    assert not (c.owner.witness / "inflight.json").exists()
    assert child("read", draft) == 0
    assert len(c.owner._events()) == 3


def test_precommitted_cohort_and_identity(ctx, monkeypatch):
    c = ctx
    d = c.day
    expire(c, d)
    future = day(1, monkeypatch)
    c.now = s.ns(future.clock(15))
    changed = replace(future.run, sha="9" * 40)
    with pytest.raises(ValueError, match="SELECTION"):
        c.owner.begin(
            changed,
            future.bundle,
            bundle_pin=future.bundle["sha256"],
            deadline=future.clock(19),
            veto=False,
        )
    begin(c, future)
    path = c.owner.root / "prefix" / (future.run.session(1) + ".json")
    old = s._read(path)
    path.unlink()
    s.dual._save(path, dict(old, previous=[dict(case="foreign", plan="f" * 64)]))
    with pytest.raises(ValueError, match="COHORT"):
        ask(c, future, 1)


def test_late_shadow_registration(ctx):
    c = ctx
    d = c.day
    b, records, db, original, scope = native._shadow_setup(d.run.session(1), 1, d.clock(16))
    c.now = s.ns(d.clock(16, 1))
    c.owner.ask(
        d.run,
        d.bundle,
        1,
        scope=scope,
        decision=b["decision"],
        decision_at=d.clock(16),
        original=original,
        veto=False,
    )
    case = c.owner.sources / b["session"] / b["review_key"]
    case.mkdir(parents=True)
    native._deliver(case, b, records, db, native._shadow_measure, d.clock, 103)
    c.now = s.ns(d.clock(18, 6))
    with pytest.raises(ValueError, match="LATE_QUESTION"):
        c.owner.poll(d.run, d.bundle, 1, veto=False)
    assert not (case / "pending.json").exists()


def test_partial_return_expires_without_blocking_next_day(ctx, monkeypatch):
    c = ctx
    d = c.day
    _, deliver = ask(c, d, 2)
    c.now = s.ns(d.clock(18, 6))
    deliver(103)
    next(c.owner.sources.rglob("forward.json")).unlink()
    assert c.owner.poll(d.run, d.bundle, 2, veto=False)["kind"] == "PENDING"
    expired = expire(c, d)
    assert expired[1]["reason"] == "INCOMPLETE_ARCHIVE" and expired[1]["value"] is None
    assert begin(c, day(1, monkeypatch))["readers"]["2"] is None
