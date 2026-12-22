"""GitHub -> durable queue -> ranked test starters, without a network or trading process."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
import json
from pathlib import Path
import sqlite3
import socket
import threading

import pytest

from scripts.ops.scheduled_test_slots_v1 import __main__ as cli, host, journal
from scripts.ops import slot4_shadow_v1 as four
from scripts.ops.shadow_slot1_single_run_v1 import controller as one
from scripts.ops.shadow_slot1_single_run_v1.selection import selection_horizon
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from tests.ops import test_single_selected_future_runtime_binding_v1 as fixtures
from tests.ops.test_checked_lane_selection_publication_v1 import (
    DurableLaneAssignmentSingleWriterV1,
    _membership,
    checkpoint_root_for,
    publication,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    require_learning_surface_v1,
)

REV = fixtures.REPO_SHA
NOW = int(fixtures.OBSERVED_UNIX)
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def env(tmp_path, monkeypatch):
    report = host.build_paper_shadow_247_preflight_status(repo_root=host.REPO)
    report["operator_moment_snapshot_v0"]["stop_signal_snapshot"] = {
        "contract": "operator_stop_signal_snapshot_v1",
        "repo_root": str(host.REPO),
        "process_environment_pt": dict.fromkeys(
            ("PT_INCIDENT_STOP", "PT_FORCE_NO_TRADE", "PT_ENABLED", "PT_ARMED")
        ),
        "consistency_notes": [],
        "incident_stop_artifact": {"status": "none"},
    }
    monkeypatch.setattr(host, "build_paper_shadow_247_preflight_status", lambda **kw: report)
    monkeypatch.setattr(host, "kill_switch_should_block_trading", lambda: False)
    folder = tmp_path.resolve()

    def fail(*a, **kw):
        pytest.fail("No actual service or network in the test")

    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(host, "call_starter", fail)
    clock = SimpleNamespace(now=NOW - 30)
    clock.time = lambda: clock.now
    for module in (host, cli, journal):
        monkeypatch.setattr(module, "time", clock)
    j = journal.Journal(folder / "state")
    j.initialize(3600)
    clock.now = NOW + 1
    data = dict(
        id=124,
        repository=dict(full_name=journal.PROJECT),
        head_repository=dict(full_name=journal.PROJECT),
        event="schedule",
        head_branch="main",
        head_sha=REV,
        status="completed",
        conclusion="success",
        path=journal.WORKFLOW,
        workflow_id=journal.WORKFLOW_ID,
        run_attempt=1,
        created_at=datetime.fromtimestamp(NOW, timezone.utc).isoformat(),
    )

    def github(path):
        if path == "branches/main":
            return {"commit": {"sha": REV}}
        if path.startswith("actions/workflows/434233593/runs?"):
            return {"workflow_runs": [data]}
        assert path == "actions/runs/124"
        return data

    monkeypatch.setattr(cli, "github", github)
    clean = SimpleNamespace(git_sha=REV, working_tree_status="CLEAN")
    monkeypatch.setattr(host, "inspect_code_provenance_v1", lambda _: clean)
    monkeypatch.setattr(four.runner, "inspect_code_provenance_v1", lambda _: clean)
    return SimpleNamespace(
        j=j,
        data=data,
        clock=clock,
        clean=clean,
        folder=folder,
        run=journal.Run.from_github(data, REV),
    )


@pytest.fixture
def approved(env):
    source = env.folder / "n5"
    source.mkdir()
    rows = [
        fixtures._perp(base + "-USDT-SWAP", base=base, ct_val="10")
        for base in ("ETH", "SOL", "ADA", "BTC", "AKE")
    ]
    chain = fixtures._build_chain(source, rows)
    rank = load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=REV
    ).snapshot
    ids = {c.venue_native_id: c.canonical_instrument_id for c in rank.ranked_candidates}
    topo = source / "topology"
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topo))
    writer.acquire()
    try:
        publication.publish_checked_lane_selections_v1(
            membership=_membership(rank.to_dict(), [ids[r["instId"]] for r in rows]),
            ranking_snapshot=rank.to_dict(),
            topology_state_root_base=topo,
            writer=writer,
            repository_sha=REV,
            producer_observed_at_unix=NOW,
            selection_validity_seconds=selection_horizon(rank.event_time, NOW),
        )
    finally:
        writer.release()
    return host.Host(topo, chain["ranking_root"], chain["universe_root"], "local", "approved")


@pytest.mark.parametrize(
    "changes",
    [
        dict(repository={"full_name": "another"}),
        dict(head_repository={"full_name": "fork"}),
        dict(status="in_progress"),
        dict(conclusion="failure"),
        dict(path="other.yml"),
        dict(workflow_id=99),
        dict(event="workflow_dispatch"),
        dict(head_branch="dev"),
        dict(head_sha="1" * 40),
        dict(id=True),
        dict(run_attempt=0),
    ],
)
def test_wrong_run_is_never_an_order(env, changes):
    with pytest.raises(ValueError):
        journal.Run.from_github(dict(env.data, **changes), REV)
    assert not env.j.status()


def test_filters_history_and_requires_current_source(env, monkeypatch):
    env.data["created_at"] = "2000-01-01T00:00:00Z"
    assert cli.poll(env.j, REV) == {}
    env.clean.working_tree_status = "DIRTY"
    with pytest.raises(ValueError, match="CHECKOUT"):
        cli.poll(env.j, REV)
    env.clean.working_tree_status = "CLEAN"
    monkeypatch.setattr(cli, "github", lambda _: {"commit": {"sha": "a" * 40}})
    with pytest.raises(ValueError, match="MAIN_REVISION"):
        cli.poll(env.j, REV)
    assert not env.j.status()


def test_transaction_never_repairs_torn_or_modified_rows(env):
    with env.j.transaction() as db:
        db.execute("""CREATE TRIGGER stop BEFORE INSERT ON jobs WHEN NEW.slot=4
            BEGIN SELECT RAISE(ABORT,'cut'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="cut"):
        cli.poll(env.j, REV)
    assert env.j.status() == []
    with env.j.transaction() as db:
        db.execute("DROP TRIGGER stop")
    assert cli.poll(env.j, REV) == {124: "ENQUEUED"}
    env.data["run_attempt"] = 2
    assert cli.poll(journal.Journal(env.j.root), REV) == {124: "EXISTING"}
    with env.j.transaction() as db:
        db.execute("UPDATE jobs SET seconds=3600 WHERE slot=5")
    with pytest.raises(ValueError, match="JOB_BINDING"):
        cli.poll(env.j, REV)


def test_concurrent_redelivery_and_restart(env):
    with ThreadPoolExecutor(max_workers=8) as workers:
        assert (
            sum(workers.map(lambda i: env.j.enqueue(replace(env.run, attempt=i + 1)), range(16)))
            == 1
        )
    rows = journal.Journal(env.j.root).status()
    assert [r["slot"] for r in rows] == [1, 2, 4, 5]
    assert len({r["session"] for r in rows}) == 4
    env.clock.now = NOW + 3600
    assert cli.poll(env.j, REV) == {}
    assert {r["state"] for r in env.j.status()} == {"EXPIRED"}
    with pytest.raises(ValueError, match="STALE"):
        env.j.enqueue(replace(env.run, id=222))


def test_redirected_journal_and_repo_paths_rejected(env):
    link = env.folder / "alias"
    link.symlink_to(env.j.root, target_is_directory=True)
    for path in (link, host.REPO / "tmp-denied"):
        with pytest.raises(ValueError):
            journal.Journal(path)
    with pytest.raises(FileExistsError):
        env.j.initialize(3600)
    with pytest.raises(ValueError):
        host.drive(env.j, env.run, 3, None)


def test_slot4_change_blocked_before_local_authorization(env, approved, monkeypatch):
    monkeypatch.setattr(four, "time", env.clock.time)
    root = env.j.root / env.run.session(4)
    roots = approved.sources(env.j)
    cfg = host.selection(env.run, 4, roots)
    with pytest.raises(ValueError, match="PUBLICATION_CHANGED"):
        four.start(
            root,
            roots,
            duration=7200,
            operator="test",
            approval="test",
            expected_config_digest="0" * 64,
        )
    assert not root.exists()
    env.clock.now = NOW + 121
    with pytest.raises(ValueError, match="OUTSIDE_SELECTION_WINDOW"):
        host.selection(env.run, 4, roots)
    assert cfg["lane"] == "LANE_4"


def fake_starters(env, monkeypatch, interrupted=None):
    calls = []

    def invoke(slot, args, lock):
        assert not lock.closed
        args = list(map(str, args))
        calls.append((slot, args))
        root = env.j.root / env.run.session(slot)
        binding = json.loads(env.j.job(env.run, slot)["binding"])
        cfg = binding["config"]
        assert cfg["lane"] == f"LANE_{slot}" and cfg["session_id"] == root.name
        assert cfg["surface"] == journal.SURFACES[slot] and cfg["authority"] == "NONE"
        if "prepare" in args:
            if slot == 1:
                one.prepare_folder(root, root.with_suffix(".json"), root.name)
                assert one.Slot1Control(root).prep["laufzeit_min"] == 120
            else:
                path = host.profile_path(root)
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(cfg))
            return
        assert env.j.job(env.run, slot)["state"] == "STARTING"
        if slot in (2, 5):
            if "resume" not in args:
                root.mkdir()
                (root / "paper-profile.json").write_text(
                    json.dumps(
                        dict(
                            ranked_config=cfg,
                            binding=dict(
                                session_id=root.name,
                                lane_id=cfg["lane"],
                                venue_native_id=cfg["native_instrument_id"],
                                instrument_id=cfg["canonical_instrument_id"],
                            ),
                        )
                    )
                )
                (root / "window.json").write_text(
                    json.dumps(dict(started_at=env.clock.now, duration_seconds=7200))
                )
                if slot == interrupted:
                    raise RuntimeError("INTERRUPTED")
            (root / "closeout.json").write_text(
                json.dumps(
                    dict(
                        status="WINDOW_ENDED_BEFORE_FIRST_FILL",
                        orders_sent=0,
                        permits_created=0,
                        authority="NONE",
                    )
                )
            )
        else:
            assert args[args.index("--operator") + 1] == "local"
            assert args[args.index("--freigabe-identitaet") + 1] == "approved"
            if slot == 4:
                assert args[args.index("--expected-config-digest") + 1] == host.canonical_digest_v1(
                    cfg
                )
            if slot == interrupted:
                raise RuntimeError("INTERRUPTED")
            state = root / "Zustand" / root.name if slot == 1 else root
            evidence = state / "sources" / "shadow" / root.name / "evidence"
            evidence.mkdir(parents=True)
            (evidence / "repo_sha.txt").write_text(REV)
            (evidence / "session_manifest.json").write_text(
                json.dumps(
                    dict(
                        lane_id=cfg["lane"],
                        session_id=root.name,
                        venue_instrument_id=cfg["native_instrument_id"],
                        canonical_instrument_id=cfg["canonical_instrument_id"],
                        n5_assignment=dict(cfg["n5_source"], independent_shadow_session=root.name),
                    )
                )
            )

    monkeypatch.setattr(host, "call_starter", invoke)
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        bundle_verifier_v1,
    )

    monkeypatch.setattr(
        bundle_verifier_v1,
        "verify_wallclock_evidence_bundle_v1",
        lambda **kw: SimpleNamespace(verified=True, incomplete=False, verdict="PASS"),
    )
    return calls


def test_four_distinct_starters_and_no_learning(env, approved, monkeypatch):
    calls = fake_starters(env, monkeypatch)
    env.data["operator"] = "untrusted"
    env.data["slot"] = 3
    env.data["duration_seconds"] = 10
    result = cli.poll(env.j, REV, approved)
    rows = env.j.status()
    assert result == {124: dict.fromkeys((1, 2, 4, 5), "RETURNED")}, rows
    assert len(calls) == 7
    assert all(
        a[a.index("--duration-seconds") + 1] == "7200"
        for s, a in calls
        if s != 1 and "prepare" not in a
    )
    assert len({json.loads(r["binding"])["config"]["native_instrument_id"] for r in rows}) == 4
    assert all(r["seconds"] == 7200 for r in rows)
    assert all(r["reason"] == "WINDOW_ENDED_BEFORE_FIRST_FILL" for r in rows if r["slot"] in (2, 5))
    env.data["run_attempt"] = 2
    assert cli.poll(journal.Journal(env.j.root), REV, approved) == result
    assert len(calls) == 7
    for mode in ("SHADOW", "PAPER_EXCHANGE", "TESTNET"):
        with pytest.raises(ValueError, match="EXCLUDED"):
            require_learning_surface_v1(mode)


@pytest.mark.parametrize("slot", [2, 5])
def test_resume_bound_paper_only_with_original_window(env, approved, monkeypatch, slot):
    calls = fake_starters(env, monkeypatch, interrupted=slot)
    j, r = env.j, env.run
    j.enqueue(r)
    assert host.drive(j, r, slot, approved) == "UNCERTAIN"
    assert host.drive(j, r, slot, approved) == "UNCERTAIN"
    assert len(calls) == 2
    with pytest.raises(ValueError, match="PAPER_APPROVAL_CHANGED"):
        host.drive(j, r, slot, replace(approved, approval="different"), resume=True)
    env.clock.now = NOW + 7201
    with pytest.raises(ValueError, match="ORIGINAL_WINDOW"):
        host.drive(j, r, slot, approved, resume=True)
    env.clock.now = NOW + 90
    assert host.drive(journal.Journal(j.root), r, slot, approved, resume=True) == "RETURNED"
    assert calls[-1] == (slot, ["resume", "--run-root", str(j.root / r.session(slot))])
    with pytest.raises(ValueError, match="NOT_PENDING"):
        host.drive(j, r, slot, approved, resume=True)


def test_interrupted_study_cannot_resume_without_witness(env, approved, monkeypatch):
    from scripts.ops.autonomy_control_v1 import studien

    calls = fake_starters(env, monkeypatch, interrupted=5)
    j, r = env.j, env.run
    j.enqueue(r)
    assert host.drive(j, r, 5, approved) == "UNCERTAIN"
    monkeypatch.setattr(j, "plan", lambda run: dict(requested=[5]))
    monkeypatch.setattr(studien, "reservation", lambda *a: dict(study="a" * 64))
    with pytest.raises(ValueError, match="STUDY_RESUME_REVIEW"):
        host.drive(j, r, 5, approved, resume=True)
    assert j.job(r, 5)["state"] == "UNCERTAIN" and len(calls) == 2


def test_unresolved_shadow_blocks_later_run(env, approved, monkeypatch):
    calls = fake_starters(env, monkeypatch, interrupted=4)
    j, r = env.j, env.run
    j.enqueue(r)
    assert host.drive(j, r, 4, approved) == "UNCERTAIN"
    with pytest.raises(ValueError, match="NOT_ALLOWED"):
        host.drive(j, r, 4, None, resume=True)
    later = replace(r, id=999)
    j.enqueue(later)
    assert host.drive(j, later, 4, approved) == "QUEUED"
    assert j.job(later, 4)["reason"] == "PRIOR_SESSION_UNRESOLVED"
    assert len(calls) == 1


def test_real_starter_preflight_paths_without_activation(env, approved, monkeypatch):
    from scripts.ops import slot2_paper_v1 as two, slot5_paper_v1 as five

    class Boundary(Exception):
        pass

    reached = []

    def capture(*args, slot, **kwargs):
        reached.append(slot.lane_id)
        raise Boundary

    def authorize(self, plan, slot, cfg, *args):
        assert slot["duration_seconds"] == 7200 and cfg["surface"] == "SHADOW"
        reached.append(cfg["lane"])
        raise Boundary

    monkeypatch.setattr(four.RankedStartCompanion, "authorize_shadow", authorize)
    monkeypatch.setattr(four, "time", env.clock.time)
    for paper in (two, five):
        monkeypatch.setattr(paper, "inspect_code_provenance_v1", lambda _: env.clean)
        monkeypatch.setattr(paper.entry, "time", env.clock.time)
        monkeypatch.setattr(paper.entry, "_capture", capture)

    def cli_boundary(slot, args, lock):
        if slot == 1:
            if "prepare" in args:
                one.prepare_folder(Path(args[1]), Path(args[-3]), args[-1])
                return
            assert one.Slot1Control(Path(args[1])).session == env.run.session(1)
            reached.append("LANE_1")
            raise Boundary
        {2: two, 4: four, 5: five}[slot].main(list(map(str, args)))
        pytest.fail("uncontrolled start")

    monkeypatch.setattr(host, "call_starter", cli_boundary)
    env.j.enqueue(env.run)
    for s in (1, 2, 4, 5):
        assert host.drive(env.j, env.run, s, approved) in ("BLOCKED", "UNCERTAIN")
    assert reached == ["LANE_1", "LANE_2", "LANE_4", "LANE_5"], env.j.status()


def test_lane_lock_and_process_interruption(env, approved, monkeypatch):
    j, r = env.j, env.run
    j.enqueue(r)
    started = threading.Event()
    release = threading.Event()

    def hang(slot, args, lock):
        started.set()
        assert release.wait(10)
        raise KeyboardInterrupt

    monkeypatch.setattr(host, "call_starter", hang)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(host.drive, j, r, 4, approved)
        try:
            assert started.wait(10)
            assert host.drive(journal.Journal(j.root), r, 4, approved) == "BUSY"
        finally:
            release.set()
        with pytest.raises(KeyboardInterrupt):
            future.result()
    assert j.job(r, 4)["state"] == "STARTING"
    assert host.drive(journal.Journal(j.root), r, 4, approved) == "UNCERTAIN"
    assert j.job(r, 4)["reason"] == "INTERRUPTED"


def test_recheck_before_dispatch_and_reject_wrong_readback(env, approved, monkeypatch):
    j, r = env.j, env.run
    j.enqueue(r)
    events = fake_starters(env, monkeypatch)
    original = host.prepare

    def swapped(*args):
        command = original(*args)
        env.clean.working_tree_status = "DIRTY"
        return command

    monkeypatch.setattr(host, "prepare", swapped)
    assert host.drive(j, r, 2, approved) == "BLOCKED"
    assert len(events) == 1
    assert j.job(r, 2)["reason"] == "TEST_CHECKOUT_CHANGED"
    env.clean.working_tree_status = "CLEAN"
    monkeypatch.setattr(host, "prepare", original)
    call = host.call_starter

    def wrong(slot, args, lock):
        call(slot, args, lock)
        if "start" in args:
            (j.root / r.session(slot) / "closeout.json").write_text("{}")

    monkeypatch.setattr(host, "call_starter", wrong)
    assert host.drive(j, r, 5, approved) == "UNCERTAIN"


def test_serve_repoll_never_resubmits_completed_slots(env, approved, monkeypatch):
    calls = fake_starters(env, monkeypatch)
    bad = replace(approved, ranking_root=env.folder / "missing")
    with host.BackgroundSlots() as pool:
        cli.poll(env.j, REV, bad, pool)
        for f in pool.active.values():
            assert f.result() == "QUEUED"
        cli.poll(env.j, REV, approved, pool)
        for f in pool.active.values():
            assert f.result() == "RETURNED"
        cli.poll(env.j, REV, approved, pool)
        assert not pool.active
    assert len(calls) == 7


@pytest.mark.parametrize(
    "preflight",
    [
        dict(
            status="READY",
            scheduler_execution_authorized=True,
            hold_context_v0=dict(current_state="HOLD_NO_PAPER_RUN"),
        ),
        dict(status="BLOCKED", scheduler_execution_authorized=True),
        dict(status="READY", scheduler_execution_authorized=False),
        dict(status="READY"),
    ],
)
def test_preflight_holds_every_slot_but_keeps_collection_separate(
    env, approved, monkeypatch, preflight
):
    monkeypatch.setattr(host, "build_paper_shadow_247_preflight_status", lambda **kw: preflight)
    monkeypatch.setenv(
        "PEAK_TRADE_SCHEDULER_BOUNDARY_TEST_PREFLIGHT_JSON",
        '{"status":"READY","scheduler_execution_authorized":true}',
    )
    assert cli.poll(env.j, REV) == {124: "ENQUEUED"}
    for slot in journal.SURFACES:
        with pytest.raises(SystemExit) as exc:
            host.drive(env.j, env.run, slot, approved)
        assert exc.value.code == 2
        assert env.j.job(env.run, slot)["state"] == "QUEUED"
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--root",
                str(env.j.root),
                "resume-paper",
                "--operator",
                "local",
                "--freigabe-identitaet",
                "approved",
                "--approved-sha",
                REV,
                "--run-id",
                "124",
                "--slot",
                "2",
            ]
        )
    assert exc.value.code == 2


def test_repeated_freshness_check_for_slot4_and_source_swap(env, approved, monkeypatch):
    prior = host.selection
    values = []

    def changed(*a):
        cfg = prior(*a)
        if values:
            cfg = dict(cfg, native_instrument_id="DIFFERENT")
        values.append(cfg)
        return cfg

    monkeypatch.setattr(host, "selection", changed)
    env.j.enqueue(env.run)
    assert host.drive(env.j, env.run, 4, approved) == "BLOCKED"
    assert env.j.job(env.run, 4)["reason"] == "N5_CHANGED_DURING_PREPARATION"


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_read_completion_after_crash_never_calls_a_starter_again(env, approved, monkeypatch, slot):
    calls = fake_starters(env, monkeypatch)
    env.j.enqueue(env.run)
    with monkeypatch.context() as patch:

        def die(*args):
            raise KeyboardInterrupt

        patch.setattr(host, "read_completion", die)
        with pytest.raises(KeyboardInterrupt):
            host.drive(env.j, env.run, slot, approved)
    assert env.j.job(env.run, slot)["state"] == "STARTING"
    n = len(calls)
    cli.main(
        [
            "--root",
            str(env.j.root),
            "reconcile",
            "--approved-sha",
            REV,
            "--run-id",
            "124",
            "--slot",
            str(slot),
        ]
    )
    assert env.j.job(env.run, slot)["state"] == "RECONCILED"
    assert host.drive(env.j, env.run, slot, approved) == "RECONCILED"
    assert len(calls) == n


def test_reconcile_requires_corresponding_output(env, approved, monkeypatch):
    calls = fake_starters(env, monkeypatch, interrupted=4)
    env.j.enqueue(env.run)
    assert host.drive(env.j, env.run, 4, approved) == "UNCERTAIN"
    with pytest.raises(FileNotFoundError):
        host.drive(env.j, env.run, 4, None, reconcile=True)
    assert env.j.job(env.run, 4)["state"] == "UNCERTAIN"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "signal",
    [
        "kill",
        "incident",
        "PT_INCIDENT_STOP",
        "PT_FORCE_NO_TRADE",
        "PT_ARMED",
        "PT_ENABLED",
        "blocker",
        "other_hold",
        "inconsistent",
    ],
)
def test_scoped_host_respects_real_stop_signals(env, approved, monkeypatch, signal):
    report = host.build_paper_shadow_247_preflight_status(repo_root=host.REPO)
    stop = report["operator_moment_snapshot_v0"]["stop_signal_snapshot"]
    assert report["scheduler_execution_authorized"] is False
    host.preflight()
    if signal == "kill":
        monkeypatch.setattr(host, "kill_switch_should_block_trading", lambda: True)
    elif signal == "incident":
        stop["incident_stop_artifact"]["status"] = "ok"
    elif signal == "blocker":
        report["blockers"].append("new")
    elif signal == "other_hold":
        report["hold_context_v0"]["current_state"] = "OTHER"
    elif signal == "inconsistent":
        stop["consistency_notes"].append("divergence")
    else:
        stop["process_environment_pt"][signal] = "1"
    env.j.enqueue(env.run)
    for slot in journal.SURFACES:
        with pytest.raises(SystemExit) as exc:
            host.drive(env.j, env.run, slot, approved)
        assert exc.value.code == 2
        assert env.j.job(env.run, slot)["state"] == "QUEUED"


def test_scope_and_feedback_are_isolated_by_run_and_slot(env, approved, monkeypatch):
    from scripts.ops.scheduler_start_boundary_guard_v0 import assert_scheduler_start_authorized

    fake_starters(env, monkeypatch)
    cli.poll(env.j, REV, approved)
    bindings = [json.loads(row["binding"]) for row in env.j.status()]
    assert len({b["local_approval"] for b in bindings}) == 4
    for b in bindings:
        assert b["scope"] == host.SCOPE
        assert b["config"]["authority"] == "NONE"
    with pytest.raises(SystemExit):
        assert_scheduler_start_authorized(
            preflight_status=host.build_paper_shadow_247_preflight_status(repo_root=host.REPO)
        )


def test_swapped_paper_receipt_cannot_complete_sibling(env, approved, monkeypatch):
    fake_starters(env, monkeypatch)
    env.j.enqueue(env.run)
    assert host.drive(env.j, env.run, 2, approved) == "RETURNED"
    starter = host.call_starter

    def swapped(slot, args, lock):
        starter(slot, args, lock)
        if "start" in args:
            origin = env.j.root / env.run.session(2) / "paper-profile.json"
            target = env.j.root / env.run.session(5) / "paper-profile.json"
            target.write_bytes(origin.read_bytes())

    monkeypatch.setattr(host, "call_starter", swapped)
    assert host.drive(env.j, env.run, 5, approved) == "UNCERTAIN"
    assert env.j.job(env.run, 5)["reason"] == "PAPER_SESSION_CHANGED"
    with pytest.raises(ValueError, match="PAPER_SESSION_CHANGED"):
        host.drive(env.j, env.run, 5, None, reconcile=True)


def test_rollback_journal_disappears_during_path_validation(env, monkeypatch):
    original = journal.require_nonlive_write_paths_v1
    calls = []

    def raced(*paths):
        calls.append(paths)
        if len(calls) == 1:
            raise FileNotFoundError(2, "gone", str(env.j.db) + "-journal")
        return original(*paths)

    monkeypatch.setattr(journal, "require_nonlive_write_paths_v1", raced)
    assert env.j.enqueue(env.run)
    assert len(env.j.status()) == 4
    assert calls[0] == calls[1] and len(calls[0]) == 4


@pytest.mark.parametrize("failure", ["different", "persistent", "alias"])
def test_missing_sidecar_retry_does_not_ignore_a_path_failure(env, monkeypatch, failure):
    calls = []

    def fail(*paths):
        calls.append(paths)
        if failure == "alias" and len(calls) > 1:
            raise ValueError("N1_TEST_WRITE_ALIAS")
        suffix = "" if failure == "different" else "-journal"
        raise FileNotFoundError(2, "gone", str(env.j.db) + suffix)

    monkeypatch.setattr(journal, "require_nonlive_write_paths_v1", fail)
    with pytest.raises(ValueError if failure == "alias" else FileNotFoundError):
        env.j.enqueue(env.run)
    assert len(calls) == {"different": 1, "persistent": 3, "alias": 2}[failure]
