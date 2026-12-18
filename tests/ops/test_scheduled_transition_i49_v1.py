"""I49. No GitHub writes, service installation, clock changes or trading runs."""

from datetime import datetime, timezone
from itertools import combinations
import json
from pathlib import Path
import plistlib
from types import SimpleNamespace

import pytest

from scripts.ops import verify_scheduled_transition_i49_v1 as audit
from scripts.ops.scheduled_test_slots_v1 import journal as j, manual, testnet
from tests.ops.test_five_slot_schedule_i42_v1 import demo as demo, returned as returned
from tests.ops.test_paper_clock_prestart_v1 import case as clock_case
from tests.ops.test_prepare_scheduled_learning_v1 import GO, series as series
from tests.ops.test_scheduled_paper5_prestart_v1 import case as paper_case
from tests.ops.test_scheduled_shadow1_prestart_v1 import case as shadow_case
from tests.ops.test_scheduled_shadow_abort_v1 import case as abort_case
from tests.ops.test_scheduled_test_slots_v1 import approved as approved, env as env, REV
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared as prepared
from tests.ops.test_slot3_ranked_xperp_session_v1 import ranked_config as ranked_config

DAY = datetime(2025, 6, 12, 16, 23, tzinfo=timezone.utc)
DUE = int(DAY.timestamp())
CREATED = DUE + 300


@pytest.fixture
def site(env, monkeypatch):
    base = env.folder / "site"
    base.mkdir()
    monkeypatch.setattr(manual, "BASE", base)
    monkeypatch.setattr(audit.learning, "STORE", base.parent / "learning")
    monkeypatch.setattr(audit, "_workflow", lambda sha: audit.CLOCK)
    env.clock.now = DUE - 1
    queue = j.Journal(base / "receiver")
    queue.initialize(3600)
    env.clock.now = CREATED + 5
    env.data.update(display_title=j.FIVE_SLOT_TITLE, created_at=DAY.replace(minute=28).isoformat())
    run = j.Run.from_github(env.data, REV)
    return SimpleNamespace(base=base, q=queue, run=run, item=env.data, clock=env.clock)


def report(site, *runs):
    owner, records, pending = audit.snapshot(site.q, site.clock.now)
    days = audit.coverage(
        DAY.date(), site.clock.now, owner, records, dict(total_count=len(runs), workflow_runs=runs)
    )
    return days[DAY.date().isoformat()], pending


@pytest.mark.parametrize(
    "slots", [list(c) for n in range(1, 6) for c in combinations(j.ALL_SLOTS, n)]
)
def test_every_selection_and_retry_is_read_only(site, slots):
    site.q.enqueue(site.run, requested=slots)
    before = site.q.db.read_bytes()
    day, pending = report(site, dict(site.item, run_attempt=2))
    assert day["status"] == "JOURNALLED"
    (entry,) = day["runs"]
    assert entry["attempt"] == 2 and entry["journal"]["first_attempt"] == 1
    assert {r["slot"] for r in pending} == set(slots)
    assert entry["journal"]["sessions"] == {str(s): site.run.session(s) for s in slots}
    assert entry["journal"]["states"] == {
        str(s): "QUEUED" if s in slots else "NOT_REQUESTED" for s in j.ALL_SLOTS
    }
    assert site.q.db.read_bytes() == before


def test_legacy_and_later_local_run_never_close_a_gap(site, monkeypatch):
    monkeypatch.setattr(audit, "_workflow", lambda sha: audit.LEGACY_CLOCK)
    item = dict(site.item, display_title="Scheduled PeakTrade test slots")
    site.q.enqueue(site.run)
    site.clock.now = CREATED + 4000
    site.q.sweep()
    monkeypatch.setattr(manual, "time", site.clock)
    with site.q.transaction() as db:
        local = manual._request(db, site.q, "separate-window", REV, True)
    day, _ = report(site, item)
    assert day["runs"][0]["workflow_slots"] == [1, 2, 4, 5]
    assert day["local_only"][0]["id"] == local["run_id"]
    assert day["local_only"][0]["manual"]
    assert report(site)[0]["status"] == "UNMATCHED_GITHUB_SOURCE"
    owner, records, _ = audit.snapshot(site.q, site.clock.now)
    only_local = {local["run_id"]: records[local["run_id"]]}
    missing = audit.coverage(
        DAY.date(), site.clock.now, owner, only_local, dict(total_count=1, workflow_runs=[item])
    )
    assert missing[DAY.date().isoformat()]["status"] == "MISSED_DEADLINE"


@pytest.mark.parametrize("slot", j.ALL_SLOTS)
def test_i50_state_only_return_never_clears_an_open_job(site, slot):
    q, run = site.q, site.run
    q.enqueue(run, requested=[slot])
    if slot != 3:
        q.change(run, slot, "QUEUED", "PREPARING")
        q.change(run, slot, "PREPARING", "STARTING")
        q.change(run, slot, "STARTING", "UNCERTAIN", reason="INTERRUPTED")
    (pending,) = audit.snapshot(q, site.clock.now)[2]
    assert pending["slot"] == slot
    with q.transaction() as db:
        if slot == 3:
            db.execute("UPDATE slot_plans_v1 SET state='RETURNED'")
        else:
            db.execute("UPDATE jobs SET state='RETURNED' WHERE slot=?", (slot,))
    before = q.db.read_bytes()
    with pytest.raises(ValueError, match="JOB_HEAD|SLOT3_HANDOFF_UNVERIFIED"):
        report(site, site.item)
    assert q.db.read_bytes() == before


@pytest.mark.parametrize(
    "fault",
    [
        "UPDATE jobs SET state='EXPIRED' WHERE slot=2",
        "UPDATE jobs SET updated=updated+1 WHERE slot=2",
        "UPDATE jobs SET reason='DIFFERENT' WHERE slot=2",
        "UPDATE events SET at=at+1 WHERE state='PREPARING'",
        "UPDATE events SET at=at-10 WHERE state='PREPARING'",
        "UPDATE events SET at=NULL WHERE state='PREPARING'",
        "DELETE FROM events WHERE state='STARTING'",
        "INSERT INTO events VALUES(999,2,'QUEUED',NULL,0)",
        "INSERT INTO events SELECT run,3,state,reason,at FROM events",
        "INSERT INTO events SELECT * FROM events WHERE state='UNCERTAIN'",
        "UPDATE slot_plans_v1 SET state='EXPIRED'",
        "UPDATE slot_plans_v1 SET result='{}'",
        "UPDATE slot_plans_v1 SET state='WAIT_START'",
        "UPDATE slot_plans_v1 SET state='STARTING',binding='{}'",
        "UPDATE slot_plans_v1 SET updated=updated+1",
    ],
)
def test_unordered_missing_and_contradictory_evidence(site, fault):
    q, run = site.q, site.run
    q.enqueue(run, requested=[2, 3])
    q.change(run, 2, "QUEUED", "PREPARING")
    q.change(run, 2, "PREPARING", "STARTING")
    q.change(run, 2, "STARTING", "UNCERTAIN", reason="INTERRUPTED")
    with q.transaction() as db:
        db.execute(fault)
    with pytest.raises(ValueError):
        report(site, site.item)


def test_sweep_after_retry_preserves_open_starts_and_unrequested_slots(site):
    q, run = site.q, site.run
    q.enqueue(run, requested=[1, 2, 3])
    q.change(run, 1, "QUEUED", "QUEUED", reason="BUSY")
    q.change(run, 2, "QUEUED", "PREPARING")
    q.change(run, 2, "PREPARING", "STARTING")
    q.change(run, 4, "QUEUED", "NOT_REQUESTED")
    site.clock.now = CREATED + 3600
    q.sweep()
    day, pending = report(site, site.item)
    assert day["runs"][0]["journal"]["states"] == {
        "1": "EXPIRED",
        "2": "STARTING",
        "3": "EXPIRED",
        "4": "NOT_REQUESTED",
        "5": "NOT_REQUESTED",
    }
    assert pending == [dict(run=run.id, slot=2, state="STARTING", start_window_elapsed=True)]


@pytest.mark.parametrize("slot", j.SURFACES)
def test_matching_terminal_event_without_source_proves_nothing(site, slot):
    q, run = site.q, site.run
    q.enqueue(run, requested=[slot])
    q.change(run, slot, "QUEUED", "PREPARING")
    q.change(run, slot, "PREPARING", "STARTING", binding={})
    result = "SHADOW_BUNDLE_VERIFIED" if slot in (1, 4) else "WINDOW_ENDED_OCCUPIED"
    q.change(run, slot, "STARTING", "RETURNED", reason=result)
    with pytest.raises(ValueError, match=f"SLOT{slot}_HANDOFF_UNVERIFIED"):
        report(site, site.item)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("series", ["schedule", "five", "manual"], indirect=True)
def test_original_session_and_outcome_required_even_with_matching_event(series, monkeypatch):
    monkeypatch.setattr(manual, "BASE", series.folder)
    monkeypatch.setattr(audit.learning, "APPROVAL", GO)
    q = series.j
    with q.transaction() as db:
        db.execute("""UPDATE events SET state='UNCERTAIN',reason='INTERRUPTED'
                      WHERE slot IN (1,5) AND state='RETURNED'""")
        db.execute("""INSERT INTO events SELECT run,slot,'RECONCILED',reason,updated
                      FROM jobs WHERE slot IN (1,5)""")
        db.execute("UPDATE jobs SET state='RECONCILED' WHERE slot IN (1,5)")
    before = q.db.read_bytes()
    _, records, pending = audit.snapshot(q, series.clock.now)
    states = records[series.run.id]["states"]
    assert states["1"] == states["5"] == "RECONCILED"
    assert states["2"] == states["4"] == "RETURNED"
    assert [p["slot"] for p in pending] == ([3] if "3" in states else [])
    assert q.db.read_bytes() == before
    with q.transaction() as db:
        db.execute("UPDATE jobs SET reason='WINDOW_ENDED_OCCUPIED' WHERE slot=2")
        db.execute(
            "UPDATE events SET reason='WINDOW_ENDED_OCCUPIED' WHERE slot=2 AND state='RETURNED'"
        )
    with pytest.raises(ValueError, match="SLOT2_HANDOFF_UNVERIFIED"):
        audit.snapshot(q, series.clock.now)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("returned", ["VERIFIED", "OPEN"], indirect=True)
def test_slot3_readback_checks_archived_start_and_result(env, demo, returned, monkeypatch):
    monkeypatch.setattr(manual, "BASE", env.folder)
    _, folder, _, _, calls, _ = demo
    (folder / "operator-start.json").unlink()
    (folder / "prepared.json").unlink()
    before = env.j.db.read_bytes()
    _, records, pending = audit.snapshot(env.j, env.clock.now)
    assert not pending and records[env.run.id]["states"]["3"] == "RETURNED"
    assert env.j.db.read_bytes() == before
    with env.j.transaction() as db:
        db.execute("UPDATE slot_plans_v1 SET result='{}'")
    with pytest.raises(ValueError, match="SLOT3_HANDOFF_UNVERIFIED"):
        audit.snapshot(env.j, env.clock.now)
    assert len(calls) == 2


def check_resolution(case, slot, monkeypatch):
    monkeypatch.setattr(manual, "BASE", case.q.root.parent)
    _, records, pending = audit.snapshot(case.q, audit.time.time())
    assert records[case.run.id]["states"][str(slot)] in audit.TERMINAL[slot]
    assert slot not in {p["slot"] for p in pending}
    with case.q.transaction() as db:
        db.execute("UPDATE jobs SET reason=reason || '0' WHERE slot=?", (slot,))
        db.execute(
            """UPDATE events SET reason=reason || '0'
                      WHERE slot=? AND state=(SELECT state FROM jobs WHERE slot=?)""",
            (slot, slot),
        )
    with pytest.raises(ValueError, match=f"SLOT{slot}_HANDOFF_UNVERIFIED"):
        audit.snapshot(case.q, audit.time.time())


def test_sealed_abort(abort_case, monkeypatch):
    monkeypatch.setattr(audit.learning, "APPROVAL", abort_case.approval)
    abort_case.resolve(abort_case.digest)
    check_resolution(abort_case, abort_case.slot, monkeypatch)


def test_sealed_clock_rejection(clock_case, monkeypatch):
    clock_case.apply(clock_case.pin)
    check_resolution(clock_case, clock_case.slot, monkeypatch)


def test_sealed_shadow_prestart(shadow_case, monkeypatch):
    shadow_case.resolve(shadow_case.resolve()["proof_sha256"])
    check_resolution(shadow_case, 1, monkeypatch)


def test_sealed_paper_prestart(paper_case, monkeypatch):
    paper_case.resolve(paper_case.resolve()["proof_sha256"])
    check_resolution(paper_case, 5, monkeypatch)


@pytest.mark.usefixtures("n1_path_reservation")
def test_slot3_wait_and_sweep_retain_nomination_but_never_a_start(env, demo, monkeypatch):
    monkeypatch.setattr(manual, "BASE", env.folder)
    assert audit.snapshot(env.j, env.clock.now)[2][0]["state"] == "WAIT_START"
    env.clock.now += 3600
    env.j.sweep()
    assert not audit.snapshot(env.j, env.clock.now)[2]
    with env.j.transaction() as db:
        db.execute("UPDATE slot_plans_v1 SET binding=json_set(binding,'$.start',?)", ("a" * 64,))
    with pytest.raises(ValueError, match="SLOT3_HANDOFF_UNVERIFIED"):
        audit.snapshot(env.j, env.clock.now)


@pytest.mark.parametrize("final", ["BLOCKED", "EXPIRED"])
def test_stopped_preparation_is_never_an_already_dispatched_job(site, final):
    q, run = site.q, site.run
    q.enqueue(run, requested=[2] if final == "EXPIRED" else None)
    bound = dict(
        scope=audit.host.SCOPE,
        local_approval=audit.host.approval_digest(audit.learning.APPROVAL, run, 2),
        config=dict(
            session_id=run.session(2),
            lane="LANE_2",
            surface=j.SURFACES[2],
            authority="NONE",
            n5_source=dict(repository_sha=run.sha),
        ),
    )
    q.change(run, 2, "QUEUED", "PREPARING", binding=bound)
    if final == "EXPIRED":
        site.clock.now += 3600
    q.change(
        run,
        2,
        "PREPARING",
        final,
        reason="TEST_START_WINDOW_ENDED" if final == "EXPIRED" else "INTERRUPTED",
    )
    assert audit.snapshot(q, site.clock.now)[1][run.id]["states"]["2"] == final
    with q.transaction() as db:
        db.execute(
            "UPDATE jobs SET binding=? WHERE slot=2", (j.encode(dict(bound, dispatch_at=CREATED)),)
        )
    with pytest.raises(ValueError, match="PREPARATION_CHANGED"):
        audit.snapshot(q, site.clock.now)


def test_creation_clock_deadline_and_absent_trigger(site):
    site.clock.now = DUE - 1
    assert report(site)[0]["status"] == "NOT_DUE"
    site.clock.now = DUE
    assert report(site)[0]["status"] == "NO_GITHUB_RUN_OBSERVED"
    site.clock.now = CREATED + 3599
    assert report(site, site.item)[0]["status"] == "NOT_YET_JOURNALLED"
    site.clock.now += 1
    assert report(site, site.item)[0]["status"] == "MISSED_DEADLINE"
    assert (
        report(site, dict(site.item, conclusion="failure"))[0]["status"] == "ATTEMPT_NOT_SUCCESSFUL"
    )
    assert report(site, site.item, dict(site.item, id=125))[0]["status"] == "AMBIGUOUS_SCHEDULE"
    assert not site.q.status()


@pytest.mark.parametrize(
    "fault", ["deadline", "source", "session", "plan", "unrequested", "unknown"]
)
def test_torn_or_substituted_journal_is_never_repaired(site, fault):
    site.q.enqueue(site.run, requested=[3, 5])
    with site.q.transaction() as db:
        db.execute(
            {
                "deadline": "UPDATE runs SET deadline=deadline+1",
                "source": "UPDATE runs SET source=replace(source,'schedule','manual')",
                "session": "UPDATE jobs SET session='other' WHERE slot=2",
                "plan": "UPDATE slot_plans_v1 SET requested='[2]'",
                "unrequested": "UPDATE jobs SET state='RETURNED' WHERE slot=1",
                "unknown": "UPDATE jobs SET state='FAKE' WHERE slot=5",
            }[fault]
        )
    raw = site.q.db.read_bytes()
    with pytest.raises(ValueError):
        report(site, site.item)
    assert site.q.db.read_bytes() == raw


@pytest.mark.parametrize(
    "field,bad",
    [
        ("head_sha", "b" * 40),
        ("event", "workflow_dispatch"),
        ("path", "other"),
        ("workflow_id", True),
        ("display_title", "foreign"),
        ("run_attempt", False),
        ("head_repository", dict(full_name="other")),
        ("created_at", DAY.isoformat()),
    ],
)
def test_github_and_frozen_source_cannot_be_substituted(site, field, bad):
    site.q.enqueue(site.run, requested=[2])
    with pytest.raises(ValueError):
        report(site, dict(site.item, **{field: bad}))


def test_incomplete_listing_or_duplicate_run_is_not_coverage(site):
    for runs in ([site.item], [site.item, site.item]):
        with pytest.raises(ValueError, match="INCOMPLETE_LIST"):
            audit.coverage(DAY.date(), CREATED, {}, {}, dict(total_count=2, workflow_runs=runs))


def status(site, age=0):
    stamp = datetime.fromtimestamp(CREATED - age, timezone.utc).isoformat()
    (site.base / "status.json").write_text(
        json.dumps(dict(state="POLL_OK", revision=REV, pid=1, utc=stamp))
    )


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "changed_main",
        "changed_plan",
        "changed_queue",
        "changed_retry",
        "dirty",
        "paused_clock",
    ],
)
def test_end_to_end_verdict_and_observation_races(site, monkeypatch, fault):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.fromtimestamp(site.clock.now, tz)

    def git(root, *args):
        if args[0] == "status":
            return b"M file" if fault == "dirty" else b""
        return (str(root) if "--show-toplevel" in args else REV).encode()

    calls = []
    if fault == "changed_retry":
        site.q.enqueue(site.run, requested=[1])

    def github(path):
        if path == "branches/main":
            calls.append(path)
            if len(calls) == 2:
                if fault == "changed_main":
                    return {"commit": {"sha": "a" * 40}}
                if fault == "changed_plan":
                    (site.q.root / "active-slots.json").write_text(
                        json.dumps(dict(revision=REV, slots=[4]))
                    )
                if fault == "changed_retry":
                    site.q.change(site.run, 1, "QUEUED", "QUEUED", reason="BUSY")
                if fault == "changed_queue":
                    site.q.enqueue(site.run, requested=[3])
            return {"commit": {"sha": REV}}
        if path == f"actions/workflows/{j.WORKFLOW_ID}":
            return dict(
                id=j.WORKFLOW_ID,
                path=j.WORKFLOW,
                state="disabled" if fault == "paused_clock" else "active",
            )
        assert path.startswith(f"actions/workflows/{j.WORKFLOW_ID}/runs?event=schedule&branch=main")
        return dict(total_count=1, workflow_runs=[site.item])

    monkeypatch.setattr(audit, "datetime", Clock)
    monkeypatch.setattr(audit, "time", site.clock)
    monkeypatch.setattr(audit.receiver, "github", github)
    monkeypatch.setattr(audit, "_git", git)
    roles = [*audit.LABELS, "testnet"]
    monkeypatch.setattr(
        audit, "_agent", lambda role, *a: dict(revision=REV, pid=roles.index(role) + 1)
    )
    status(site)
    if fault.startswith("changed"):
        with pytest.raises(ValueError, match="OBSERVATION_CHANGED"):
            audit.audit(REV, DAY.date(), site.base, "local.testnet")
        return
    result = audit.audit(REV, DAY.date(), site.base, "local.testnet")
    assert result["authority"] == "NONE"
    assert result["blockers"] == dict(
        dirty=["CHECKOUT_MISMATCH"], paused_clock=["SCHEDULE_NOT_CURRENT"]
    ).get(fault, [])
    assert result["days"][DAY.date().isoformat()]["status"] == "NOT_YET_JOURNALLED"


@pytest.mark.parametrize(
    "fault", ["ok", "revision", "stale", "future", "pid", "pause", "testnet", "disabled"]
)
def test_process_and_heartbeat_bindings(site, monkeypatch, fault):
    roles = [*audit.LABELS, "testnet"]

    def agent(role, label, root):
        j.require(label, "MISSING")
        changed = fault == "revision" and role == "research"
        pid = 1 if fault == "pid" else roles.index(role) + 1
        return dict(revision="c" * 40 if changed else REV, pid=pid)

    monkeypatch.setattr(audit, "_agent", agent)
    status(site, dict(stale=181, future=-1).get(fault, 180))
    if fault == "pause":
        (site.base / "PAUSE").symlink_to(site.base / "missing")
    slots = [2] if fault == "disabled" else [3]
    label = None if fault in ("testnet", "disabled") else "local.testnet"
    observed, issues = audit.services(site.base, REV, slots, label, CREATED)
    assert ("testnet" in observed) == (fault not in ("testnet", "disabled"))
    assert bool(issues) == (fault not in ("ok", "disabled"))


def test_loaded_arguments_and_testnet_template_are_independently_bound(
    site, monkeypatch, ranked_config
):
    monkeypatch.setattr(Path, "home", lambda: site.base)
    folder = site.base / "Library/LaunchAgents"
    folder.mkdir(parents=True)
    file = folder / "demo.plist"
    template = site.base / "private.json"
    cfg = dict(ranked_config, repository_sha=REV, schema=testnet.SLOT3_EVENT_CONFIG)
    for k in ("session_id", "fixed_pin", "testnet_root"):
        del cfg[k]
    template.write_text(json.dumps(cfg))
    template.chmod(0o600)
    args = [
        str(site.base / "scripts/pt"),
        "-B",
        "-m",
        "scripts.ops.scheduled_test_slots_v1.testnet",
        "--approved-sha",
        REV,
        "--template",
        str(template),
        "--serve",
    ]
    file.write_bytes(
        plistlib.dumps(dict(Label="demo", WorkingDirectory=str(site.base), ProgramArguments=args))
    )
    loaded = "\n".join(
        [
            "\tstate = running",
            "\tpid = 20",
            f"\tprogram = {args[0]}",
            f"\tworking directory = {site.base}",
            "\targuments = {",
            *["\t\t" + s for s in args],
            "\t}",
            "",
        ]
    )
    monkeypatch.setattr(audit.subprocess, "check_output", lambda *a, **kw: loaded)
    assert audit._agent("testnet", "demo", site.base) == dict(revision=REV, pid=20)
    for change in (dict(repository_sha="b" * 40), dict(fixed_pin={}), dict(session_id="foreign")):
        template.write_text(json.dumps(dict(cfg, **change)))
        with pytest.raises(ValueError):
            audit._agent("testnet", "demo", site.base)
    template.write_text(json.dumps(cfg))
    loaded = loaded.replace(REV, "b" * 40)
    with pytest.raises(ValueError, match="AGENT_NOT_BOUND"):
        audit._agent("testnet", "demo", site.base)
