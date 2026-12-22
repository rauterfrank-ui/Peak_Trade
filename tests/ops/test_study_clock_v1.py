"""Private study and receiver journals only. No market, launchd or remote calls."""

from contextlib import nullcontext
import json
import plistlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.ops.autonomy_control_v1 import forschungszeit as clock, paket, ressourcen, studien
from scripts.ops.autonomy_control_v1 import steuerung as ctl, termine
from scripts.ops.scheduled_test_slots_v1 import __main__ as poll, host, journal as j, manual
from scripts.ops import verify_scheduled_transition_i49_v1 as audit
from src.experiments import double_play_study_store_v1 as store
from src.experiments.double_play_comparison_lock_v1 import digest
from tests.ops.test_autonomy_operations_v1 import bound, enrolled  # noqa: F401

NS = 10**9


@pytest.fixture
def local_series(enrolled, monkeypatch):  # noqa: F811
    s, timer, rev, queue, cfg, cp, budget, manifest = enrolled
    monkeypatch.setattr(ctl.time, "time_ns", lambda: int(timer.clock[0] * NS))
    monkeypatch.setattr(studien, "DURATION", 69)
    monkeypatch.setattr(store, "_load", lambda: [0, 0, 0])
    monkeypatch.setattr(manual, "BASE", queue.root.parent)
    monkeypatch.setattr(ctl, "work_section", lambda *a, **k: nullcontext())
    monkeypatch.setattr(host, "clean_revision", lambda sha: ctl.check(sha == rev, "CHECKOUT"))
    monkeypatch.setattr(poll, "clean_revision", host.clean_revision)
    monkeypatch.setattr(
        ctl,
        "command",
        lambda *a, **k: ctl.check(a[:4] == ("git", "merge-base", "--is-ancestor", rev), "ANCESTRY"),
    )
    monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    ctl.directory.chmod(0o700)
    gate = ctl.directory / "enabled.json"
    cfg["operations"]["signal"] = "study_clock_v1"
    ctl.dump(manifest, cfg)
    plan = json.loads(ctl.private(gate))
    release = plan["releases"][rev]
    release["study"]["digest"] = ctl.sha(ctl.private(manifest))
    release["study_clock"] = "study_clock_v1"
    name = ctl.labels[0] + ".plist"
    adapter = plistlib.dumps(
        dict(
            WorkingDirectory=str(host.REPO),
            ProgramArguments=[str(host.REPO / "scripts/pt"), "-B"],
            EnvironmentVariables=dict(PEAK_TRADE_PAPER_ONLY="1"),
        )
    )
    folder = Path(release["path"])
    ctl.save(folder / name, adapter)
    ctl.save(ctl.files()[name], adapter)
    release["digest"] = ctl.fingerprint(ctl.payload(folder))
    ctl.dump(gate, plan)
    campaign = studien.enrollment(queue, rev)
    # Routing alone requires an earlier signed availability notice. Actual
    # measurement and assignment validation are exercised by the provenance suite.
    v = studien.study.originals.provenance
    first = campaign.schedule[0]["first_ns"]
    timer.clock[0] = first // NS - 1
    task = dict(block=0, slot=4, window=s.p["calendar"][0]["shadow"])
    v.supply(s.d, s.p, task, "basis", None, dict(known_ns=first - NS), s.sign("assessor"))
    timer.clock[0] = first // NS
    remote = dict(sha=rev)

    def github(path):
        if path == "branches/main":
            return dict(commit=remote)
        assert path.startswith("actions/workflows/")
        return {"workflow_runs": []}

    monkeypatch.setattr(poll, "github", github)
    return SimpleNamespace(
        q=queue,
        c=campaign,
        timer=timer.clock,
        gate=gate,
        plan=plan,
        release=release,
        cp=cp / (s.key + ".json"),
        remote=remote,
        rev=rev,
        head=s.head,
    )


def grant(x, upstream):
    x.remote["sha"] = upstream
    approval = dict(
        scope="CONTINUE_EXISTING_STUDY_V1",
        study=x.c.key,
        revision=x.rev,
        main=upstream,
        release=digest(x.release),
        expires=490,
        compatibility="REVIEWED",
        safety="APPROVED",
    )
    x.plan["research_continuations"] = {upstream: approval}
    ctl.dump(x.gate, x.plan)
    return approval


def issue(x):
    result = poll._apply_poll(x.q, x.rev, None, None, {"workflow_runs": []})
    (rid,) = result
    return poll.checked_run(rid, x.rev)


def test_same_day_disjoint_pairs_and_funding():
    ops = dict(delivery_s=300, preparation_s=60, max_age_s=3600, signal="study_clock_v1")

    def window(i):
        start = 1000 + i * 8500
        return dict(
            start_ns=start * NS + 1,
            end_ns=(start + 8100) * NS,
            data=digest(i),
            groups=[digest([i])],
        )

    windows = [window(i) for i in range(62)]
    p = dict(
        request=dict(issued_ns=NS, expiry_ns=700000 * NS, windows=windows[1::2], embargo_ns=NS),
        calendar=[
            dict(
                shadow=windows[i - 1],
                funding_due=1000 + i * 8500 + 1800,
                end=1000 + i * 8500 + 6500,
            )
            for i in range(1, 62, 2)
        ],
    )
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY"):
        termine.calendar(p, dict(ops, signal="github"))
    rows = termine.calendar(p, ops)
    assert len({r["first_ns"] for r in rows}) == 62
    assert rows[0]["first_ns"] == 1001 * NS and rows[1]["first_ns"] == 9501 * NS
    assert rows[-1]["first_ns"] < 7 * 86400 * NS
    p["calendar"][1]["shadow"]["start_ns"] = windows[1]["end_ns"] + NS
    with pytest.raises(ValueError, match="STUDY_ORDER"):
        termine.calendar(p, ops)
    p["calendar"][1]["shadow"] = window(2)
    p["calendar"][0]["funding_due"] = 9500 + 360
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY"):
        termine.calendar(p, ops)


def test_atomic_local_origin_and_cold_read(local_series):
    x = local_series
    run = issue(x)
    assert run.research and not run.manual and run.created == x.timer[0]
    assert x.q.plan(run)["requested"] == [4] and x.q.plan(run)["state"] == "NOT_REQUESTED"
    assert x.q.deadline(run) == run.created + 3600
    assert issue(x) == run
    assert poll.dispatch_source(x.q, run, x.rev)
    with pytest.raises(ValueError, match="GITHUB_RUN_ID_REQUIRED"):
        poll.checked_run(run.id, x.rev, five=True)
    with pytest.raises(ValueError, match="STUDY_SIGNAL_SOURCE"):
        x.q.enqueue(run, requested=[3])
    with pytest.raises(ValueError, match="STUDY_SIGNAL_SOURCE"):
        x.c.choose(
            x.c.snapshot(), j.Run(1, x.rev, run.created, 1), run.created * NS, run.created + 3600
        )
    _, records, pending = audit.snapshot(x.q, run.created + 0.1)
    assert records[run.id]["research"] and [entry["slot"] for entry in pending] == [4]
    with x.q.transaction() as db:
        db.execute("UPDATE research_ticks_v1 SET mark_ns=mark_ns+1")
    with pytest.raises(ValueError, match="STUDY_TICK_CHANGED"):
        poll.checked_run(run.id, x.rev)


def test_research_clock_keeps_subsecond_delivery(local_series):
    x = local_series
    x.timer[0] += 0.125
    run = issue(x)
    v = studien.study.originals.provenance
    task = x.c.snapshot()["task"]
    basis = v.fetch(x.c.directory, x.c.p, task, "basis")
    cfg = dict(session_id=run.session(4), native_instrument_id=x.c.p["request"]["instrument"])
    x.q.change(run, 4, "QUEUED", "PREPARING", binding=dict(config=cfg))
    now = run.created * NS + 125000000
    v.remember(x.q, run, task, cfg, x.c.key, basis, now + 1)
    assert v.host(x.c.directory, x.c.p, task, x.rev, basis)[1:3] == (now, now + 1)
    with x.q.transaction() as db:
        db.execute("UPDATE study_preparation_v3 SET selected=?", (now - 1,))
    with pytest.raises(ValueError, match="CREATION"):
        v.host(x.c.directory, x.c.p, task, x.rev, basis)


def test_no_delivery_without_earlier_basis(local_series):
    x = local_series
    v = studien.study.originals.provenance
    key = v.locator(x.c.p, x.c.snapshot()["task"], "basis", None)
    (x.c.directory.owner / "measurements" / (key + ".json")).unlink()
    assert poll._apply_poll(x.q, x.rev, None, None, {"workflow_runs": []}) == {}
    with x.q.transaction() as db:
        assert not db.execute("SELECT id FROM runs").fetchall()


def test_no_backfill_or_missing_proof(local_series):
    x = local_series
    x.timer[0] += 2
    assert poll._apply_poll(x.q, x.rev, None, None, {"workflow_runs": []}) == {}
    assert x.c.snapshot()["head"] == x.head
    with x.q.transaction() as db:
        assert not db.execute("SELECT id FROM runs").fetchall()


def test_missing_checkpoint(local_series):
    x = local_series
    x.cp.unlink()
    assert poll._apply_poll(x.q, x.rev, None, None, {"workflow_runs": []}) == {}
    assert x.c.snapshot()["head"] == x.head


def test_rollback_of_interrupted_delivery(local_series, monkeypatch):
    x = local_series
    with monkeypatch.context() as patch:

        def crash(*args):
            raise OSError("interrupted")

        patch.setattr(j.Journal, "_enqueue", crash)
        with pytest.raises(OSError, match="interrupted"):
            issue(x)
    with x.q.transaction() as db:
        assert not db.execute("SELECT id FROM runs").fetchall()
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name='study_slots_v1'"
        ).fetchall()
    assert issue(x).research


def test_pinned_poll_after_two_main_changes(local_series):
    x = local_series
    ressourcen.admit(x.c)
    pool = object.__new__(poll.BackgroundSlots)
    pool.active = {}
    seen = []
    workers = SimpleNamespace(workers=pool, schedule=lambda q, r, h: seen.append(r))
    for head in ("d" * 40, "b" * 40):
        assert head != x.rev
        grant(x, head)
        poll.poll(x.q, x.rev, workers=workers)
        assert seen[-1].sha == x.rev and seen[-1] == seen[0]
        assert poll.dispatch_source(x.q, seen[-1], x.rev)
        assert x.c.snapshot()["head"] == x.head
        with pytest.raises(ValueError, match="STUDY_REVISION_PENDING"):
            studien.require_drained(x.q, x.rev)
    assert len(seen) == 2
    x.remote["sha"] = "c" * 40
    with pytest.raises(ValueError, match="MAIN_REVISION_MISMATCH"):
        poll.poll(x.q, x.rev, workers=workers)
    assert len(seen) == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("study", "1" * 64),
        ("scope", "PAPER"),
        ("expires", 300),
        ("expires", 501),
        ("compatibility", "UNKNOWN"),
        ("safety", "REVOKED"),
        ("release", "0" * 64),
        ("main", "c" * 40),
        ("revision", "2" * 40),
    ],
)
def test_recheck_revocation_before_start(local_series, field, value):
    x = local_series
    run = issue(x)
    approval = grant(x, "b" * 40)
    assert poll.dispatch_source(x.q, run, x.rev)
    approval[field] = value
    ctl.dump(x.gate, x.plan)
    with pytest.raises(ValueError, match="STUDY_CONTINUATION_DENIED"):
        poll.dispatch_source(x.q, run, x.rev)
    assert x.q.job(run, 4)["state"] == "QUEUED"


def test_pause_and_missing_reservation(local_series):
    x = local_series
    grant(x, "b" * 40)
    with pytest.raises(ValueError, match="STUDY_CONTINUATION"):
        clock.continuing(x.q, x.rev, x.remote["sha"])
    ctl.dump(ctl.receiver / "PAUSE", {})
    with pytest.raises(ValueError, match="STUDY_RELEASE"):
        clock.continuing(x.q, x.rev, x.remote["sha"])


def test_adapter_requires_exact_gate():
    source = b'receiver.github("branches/main")["commit"]["sha"] == REV'
    new = paket.paper_adapter(source, ctl.check)
    assert new == paket.paper_adapter(new, ctl.check)
    for invalid in (b"", source + source, new + source):
        with pytest.raises(ValueError, match="PAPER_ADAPTER_GATE"):
            paket.paper_adapter(invalid, ctl.check)


def test_real_session_boundaries_and_one_unused_replacement(tmp_path, monkeypatch):
    assert studien.DURATION == termine.DURATION == 7200
    now = [900]
    monkeypatch.setattr(ctl.time, "time", lambda: now[0])
    monkeypatch.setattr(ctl.time, "time_ns", lambda: now[0] * NS)
    queue = j.Journal(tmp_path / "jobs")
    queue.initialize(3600)
    ops = dict(signal="study_clock_v1", delivery_s=120, preparation_s=60, max_age_s=3600)
    c = studien.Campaign.__new__(studien.Campaign)
    c.key = digest("study")
    c.cfg = dict(operations=ops, revision="a" * 40)
    shadow = dict(start_ns=1000 * NS, end_ns=16000 * NS)
    paper = dict(start_ns=17000 * NS, end_ns=26000 * NS)
    c.p = dict(
        calendar=[dict(shadow=shadow, funding_due=18400, end=25000)],
        request=dict(issued_ns=NS, windows=[paper], embargo_ns=100 * NS, expiry_ns=27000 * NS),
    )
    c.schedule = termine.calendar(c.p, ops)
    assert c.schedule[1]["first_ns"] == (25000 - 7200) * NS
    assert c.schedule[1]["start_by_ns"] == 18400 * NS - 1
    calls = []

    def capacity(campaign, *, commit):
        assert commit
        calls.append(campaign.key)
        return "OK"

    monkeypatch.setattr(ressourcen, "inspect", capacity)

    def at(t, slot, window):
        now[0] = t
        queue.sweep()
        task = dict(
            step="SHADOW_BIND" if slot == 4 else "PAPER_BIND",
            due=True,
            block=0,
            slot=slot,
            window=window,
            end_ns=window["end_ns"],
        )
        return clock.issue(queue, c, dict(task=task), c.cfg["revision"])

    a = at(1000, 4, shadow)
    assert a and at(1001, 4, shadow) == a
    b = at(4600, 4, shadow)
    assert b and b.id != a.id and queue.job(a, 4)["state"] == "EXPIRED"
    assert at(8200, 4, shadow) is None
    assert at(17799, 5, paper) is None
    last = at(17800, 5, paper)
    assert last and last.id not in (a.id, b.id)
    assert queue.plan(last)["requested"] == [5]
    assert all(queue.job(last, slot)["state"] == "NOT_REQUESTED" for slot in (1, 2, 4))
    assert len(calls) == 4
    with queue.transaction() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT COUNT(*) FROM research_ticks_v1").fetchone()[0] == 3


def test_preparation_does_not_spend_second_run(local_series):
    x = local_series
    run = issue(x)
    x.q.change(run, 4, "QUEUED", "PREPARING", binding={"frozen": True})
    task = dict(x.c.snapshot()["task"], step="SHADOW_COMMIT")
    assert clock.issue(x.q, x.c, dict(task=task), x.rev) == run
    x.q.change(run, 4, "PREPARING", "STARTING")
    assert clock.issue(x.q, x.c, dict(task=task), x.rev) is None
    with x.q.transaction() as db:
        db.execute("DELETE FROM slot_plans_v1")
    with pytest.raises(ValueError, match="STUDY_TICK_PLAN"):
        x.q.plan(run)


def test_combined_registration_failure_and_revision_change(local_series, monkeypatch, tmp_path):
    # A separate empty journal reproduces the boundary between the two writers.
    # No release or regeneration of the missing registration is admissible on drift.
    x = local_series
    blank = tmp_path / "unregistered"
    blank.mkdir()
    x.c.root = blank
    x.c.cfg["root"] = str(blank)

    def abort(expected):
        assert expected is None
        raise OSError("cut after claim")

    monkeypatch.setattr(x.c, "advance", abort)
    with pytest.raises(OSError, match="cut after claim"):
        x.c.progress(polling=True)
    assert x.c.snapshot() is None
    monkeypatch.setattr(studien, "enrollment", lambda *a: x.c)
    grant(x, "b" * 40)
    assert not clock.continuing(x.q, x.rev, x.remote["sha"])
    studien.retire_expired(x.q, x.rev)
    with pytest.raises(ValueError, match="STUDY_BUDGET_PENDING"):
        studien.require_drained(x.q, x.rev)
    assert ressourcen.inspect(x.c, check_released=True) == "RESERVED"


def test_expired_exception_cannot_prevent_normal_expiry(local_series):
    x = local_series
    ressourcen.admit(x.c)
    grant(x, "b" * 40)["expires"] = x.timer[0]
    ctl.dump(x.gate, x.plan)
    before = x.c.snapshot()
    pool = object.__new__(poll.BackgroundSlots)
    for at in (x.timer[0], before["task"]["end_ns"] // NS):
        x.timer[0] = at
        with pytest.raises(ValueError, match="MAIN_REVISION_MISMATCH"):
            poll.poll(x.q, x.rev, workers=pool)
    stopped = x.c.snapshot()
    assert stopped["step"] == "STOP" and stopped["diagnosis"]["parent"] == x.head
    studien.require_drained(x.q, x.rev)


def test_wrong_runtime_or_unavailable_ancestry(local_series, monkeypatch):
    x = local_series
    run = issue(x)
    grant(x, "d" * 40)

    def missing(*args, **kw):
        raise OSError("no local ancestor")

    monkeypatch.setattr(ctl, "command", missing)
    with pytest.raises(OSError, match="no local ancestor"):
        poll.dispatch_source(x.q, run, x.rev)
    with monkeypatch.context() as patch:
        patch.setattr(clock.sys, "prefix", str(x.q.root))
        with pytest.raises(ValueError, match="STUDY_CLOCK_RUNTIME"):
            poll.dispatch_source(x.q, run, x.rev)
    assert x.q.job(run, 4)["state"] == "QUEUED"


def test_original_session_and_paper_only_gate(local_series):
    x = local_series
    run = issue(x)
    held = studien.reservation(x.q, run)
    assert held["identity"] == run.identity() and held["slot"] == 4
    cfg = dict(session_id=run.session(4), native_instrument_id="WRONG")
    with pytest.raises(ValueError, match="STUDY_ORIGINAL"):
        studien.prepared(x.q, run, 4, cfg, x.q.root / run.session(4))
    x.release.pop("study_clock")
    ctl.dump(x.gate, x.plan)
    with pytest.raises(ValueError, match="STUDY_CLOCK_RELEASE"):
        poll.dispatch_source(x.q, run, x.rev)


def test_withdrawal_during_last_checkpoint_read(local_series, monkeypatch):
    from scripts.ops.autonomy_control_v1 import deckung

    x = local_series
    run = issue(x)
    grant(x, "b" * 40)
    original = deckung.inspect

    def withdraw(*a, **k):
        result = original(*a, **k)
        x.plan.pop("research_continuations")
        ctl.dump(x.gate, x.plan)
        return result

    monkeypatch.setattr(deckung, "inspect", withdraw)
    with pytest.raises(ValueError, match="STUDY_CLOCK_CHANGED"):
        poll.dispatch_source(x.q, run, x.rev)
    assert x.q.job(run, 4)["state"] == "QUEUED"


@pytest.mark.parametrize(
    "change,reason",
    [
        ("stable", None),
        ("during_checkpoint", "STUDY_MAIN_CHANGED"),
        ("from_original", "STUDY_MAIN_CHANGED"),
        ("unreachable", "TimeoutExpired"),
        ("withdraw", "STUDY_CLOCK_CHANGED"),
        ("pause", "STUDY_CLOCK_CHANGED"),
        ("grant_expiry", "STUDY_CLOCK_CHANGED"),
        ("window_expiry", "STUDY_TICK_EXPIRED"),
        ("checkpoint_expiry", "STUDY_TICK_EXPIRED"),
    ],
)
def test_host_rechecks_main_after_checkpoint(
    local_series,
    enrolled,
    monkeypatch,
    change,
    reason,  # noqa: F811
):
    """The host must keep the original preparation when final approval is uncertain."""
    import subprocess
    from scripts.ops.autonomy_control_v1 import deckung

    x = local_series
    run = issue(x)
    if change != "from_original":
        approval = grant(x, "b" * 40)
    if change == "checkpoint_expiry":
        s = enrolled[0]
        ctl.dump(
            x.cp,
            s.d.wrap(
                "checkpoints",
                s.key,
                dict(
                    study=s.key, digest=s.latest, at_ns=295 * NS, expires_ns=(run.created + 1) * NS
                ),
                s.sign("assessor"),
            ),
        )

    inspected = False
    original = deckung.inspect

    def inspect(*args, **kwargs):
        nonlocal inspected
        result = original(*args, **kwargs)
        inspected = True
        if change in ("during_checkpoint", "from_original"):
            x.remote["sha"] = "c" * 40
        return result

    def github(path):
        assert path == "branches/main"
        if inspected:
            if change == "unreachable":
                raise subprocess.TimeoutExpired("gh", 30)
            if change == "withdraw":
                x.plan.pop("research_continuations")
                ctl.dump(x.gate, x.plan)
            if change == "pause":
                ctl.dump(ctl.receiver / "PAUSE", {})
            if change == "grant_expiry":
                x.timer[0] = approval["expires"]
            if change == "window_expiry":
                x.timer[0] = x.c.schedule[0]["start_by_ns"] // NS + 1
            if change == "checkpoint_expiry":
                x.timer[0] = run.created + 1
        return {"commit": dict(x.remote)}

    # Only the local decision, transition and journal are under test. Never start a worker.
    folder = x.q.root.parent / "fixture-sources"
    folder.mkdir()
    owner = host.Host(folder, folder, folder, "test", "simulation")
    cfg = dict(session_id=run.session(4), native_instrument_id=x.c.p["request"]["instrument"])
    calls = []
    monkeypatch.setattr(deckung, "inspect", inspect)
    monkeypatch.setattr(poll, "github", github)
    monkeypatch.setattr(host, "preflight", lambda: None)
    monkeypatch.setattr(host, "selection", lambda *a: cfg)
    monkeypatch.setattr(host, "_forecast", lambda *a: {})
    monkeypatch.setattr(host, "_observe_preflight", lambda *a: {})
    monkeypatch.setattr(host, "prepare", lambda *a, **k: (["fixture"], "0" * 64))
    monkeypatch.setattr(studien, "prepared", lambda *a, recheck: recheck())
    monkeypatch.setattr(host, "call_starter", lambda slot, *a: calls.append(slot))
    monkeypatch.setattr(host, "read_completion", lambda *a: "SIMULATED")
    state = host.drive(x.q, run, 4, owner)
    assert inspected
    job = x.q.job(run, 4)
    if reason is None:
        assert calls == [4] and state == job["state"] == "RETURNED"
    else:
        assert calls == []
        assert state == job["state"] == "PREPARING" and job["reason"] == reason
        with x.q.transaction() as db:
            assert not db.execute(
                "SELECT 1 FROM events WHERE run=? AND state='STARTING'", (run.id,)
            ).fetchone()
        assert studien.reservation(x.q, run)["identity"] == run.identity()


@pytest.mark.parametrize("returncode", [1, 128])
def test_unproven_descent_never_blocks_gap(local_series, monkeypatch, returncode):
    import subprocess

    x = local_series
    ressourcen.admit(x.c)
    grant(x, "b" * 40)

    def rejected(*args, **kwargs):
        assert args == ("git", "merge-base", "--is-ancestor", x.rev, x.remote["sha"])
        raise subprocess.CalledProcessError(returncode, args)

    monkeypatch.setattr(ctl, "command", rejected)
    pool = object.__new__(poll.BackgroundSlots)
    before = x.c.snapshot()
    for at in (x.timer[0], before["task"]["end_ns"] // NS):
        x.timer[0] = at
        with pytest.raises(ValueError, match="MAIN_REVISION_MISMATCH"):
            poll.poll(x.q, x.rev, workers=pool)
        if at * NS < before["task"]["end_ns"]:
            assert x.c.snapshot()["head"] == x.head
            assert ressourcen.inspect(x.c, check_released=True) == "RESERVED"
    closed = x.c.snapshot()
    assert closed["step"] == "STOP" and closed["diagnosis"]["parent"] == x.head
    studien.require_drained(x.q, x.rev)


def test_daily_and_local_delivery_are_disjoint_at_consumers(local_series, monkeypatch):
    from datetime import datetime, timezone
    from scripts.ops import prepare_scheduled_learning_v1 as learning

    x = local_series
    item = dict(
        id=33,
        run_attempt=1,
        created_at=datetime.fromtimestamp(x.timer[0], timezone.utc).isoformat(),
        repository=dict(full_name=j.PROJECT),
        head_repository=dict(full_name=j.PROJECT),
        path=j.WORKFLOW,
        workflow_id=j.WORKFLOW_ID,
        event="schedule",
        head_branch="main",
        status="completed",
        conclusion="success",
        head_sha=x.rev,
        display_title=j.FIVE_SLOT_TITLE,
    )
    remote = poll.github
    monkeypatch.setattr(poll, "github", lambda p: item if p == "actions/runs/33" else remote(p))
    daily = j.Run.from_github(item, x.rev)
    for _ in range(2):
        result = poll._apply_poll(x.q, x.rev, None, None, dict(workflow_runs=[item]))
        (number,) = set(result) - {daily.id}
        current = poll.checked_run(number, x.rev)
        assert current.research
        assert x.q.plan(current)["requested"] == [4]
        assert x.q.plan(daily)["requested"] == [1, 2]
        assert studien.reservation(x.q, daily) is None
        assert studien.reservation(x.q, current)["study"] == x.c.key
        report = learning.prepare(
            x.q.root.parent, x.rev, host.LocalApproval("fixture", "offline"), current
        )
        assert report["authority"] == "NONE" and not report["admitted"]
        assert {k for k, row in report["slots"].items() if row["status"] != "NOT_REQUESTED"} == {
            "4"
        }
    _, records, _ = audit.snapshot(x.q, x.timer[0] + 0.1)
    assert set(records) == {daily.id, current.id}
    with pytest.raises(ValueError, match="SCHEDULED_TEST_SOURCE_REJECTED"):
        j.Run.from_github(dict(item, id=current.id), x.rev)
