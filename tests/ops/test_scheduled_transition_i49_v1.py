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
from tests.ops.test_scheduled_test_slots_v1 import env as env, REV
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
    with site.q.transaction() as db:
        db.execute("UPDATE jobs SET state='EXPIRED'")
    site.clock.now = CREATED + 4000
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
    "fault", ["ok", "changed_main", "changed_plan", "changed_queue", "dirty", "paused_clock"]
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
