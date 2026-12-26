"""Cold receivers, original journals and isolated test hosts. No service access."""

from dataclasses import asdict, replace
import json

import pytest

from scripts.ops.scheduled_test_slots_v1 import __main__ as cli, host, journal, manual, testnet
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    bundle_verifier_v1,
)
from tests.ops.test_five_slot_schedule_i42_v1 import (
    NOW,
    REV,
    approved as approved,
    choose,
    demo as demo,
    env as env,
    fake_starters,
    prepared as prepared,
    ranked_config as ranked_config,
    write,
)
from tests.ops.test_scheduled_shadow_abort_v1 import case as case
from tests.ops.test_slot2_paper_preparation_v1 import queued_job as paper_two  # noqa: F401
from tests.ops.test_slot5_paper_preparation_v1 import queued_job as paper_five  # noqa: F401
from tests.ops.test_slot3_ranked_xperp_session_v1 import bounded

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def status(queue, slot):
    return next(row for row in queue.status() if row["slot"] == slot)


def test_serve_rechecks_stop_without_exiting(env, approved, monkeypatch, capsys):
    seen = []

    def preflight():
        if not seen:
            raise SystemExit(2)

    def sleep(delay):
        assert delay == 60
        seen.append("wait")
        if len(seen) > 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "preflight", preflight)
    monkeypatch.setattr(cli, "poll", lambda *a: seen.append("poll"))
    # The receiver owns the idle wait. Keep the actual wait logic and
    # substitute only its clock, without changing sleep for other modules.
    from scripts.ops.autonomy_control_v1 import empfang

    monkeypatch.setattr(env.clock, "sleep", sleep, raising=False)
    monkeypatch.setattr(empfang, "time", env.clock)
    with pytest.raises(KeyboardInterrupt):
        cli.main(
            [
                "--root",
                str(env.j.root),
                "serve",
                "--approved-sha",
                REV,
                "--operator",
                approved.operator,
                "--freigabe-identitaet",
                approved.approval,
                *[
                    str(arg)
                    for k, v in approved.sources(env.j).items()
                    for arg in ("--" + k.replace("_", "-"), v)
                ],
            ]
        )
    assert seen == ["wait", "poll", "wait"]
    assert "WAIT_FOR_CLEAR_STOP_AND_PREFLIGHT" in capsys.readouterr().out


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
@pytest.mark.parametrize("cause", ["stop", "pause"])
def test_blocked_then_clear_same_job_once(env, approved, monkeypatch, slot, cause):
    choose(env, slot)
    calls = fake_starters(env, monkeypatch)
    pause = env.folder / "PAUSE"
    with monkeypatch.context() as m:
        if cause == "stop":
            m.setattr(host, "kill_switch_should_block_trading", lambda: True)
        else:
            pause.touch()
        for offset in (1, 61):
            env.clock.now = NOW + offset
            cli.poll(env.j, REV, approved)
            held = status(journal.Journal(env.j.root), slot)["recovery"]
            assert held["next_check"] == "WAIT_FOR_CLEAR_STOP_AND_PREFLIGHT"
            assert held["checked_at"] == env.clock.now
            assert not calls and pause.exists() == (cause == "pause")
    pause.unlink(missing_ok=True)
    assert cli.poll(env.j, REV, approved)[124][slot] == "RETURNED"
    assert cli.poll(env.j, REV, approved)[124][slot] == "RETURNED"
    assert "recovery" not in status(env.j, slot)
    assert len([a for s, a in calls if "prepare" not in a]) == 1


def test_prior_slot4_publication_cannot_be_extended_after_stop(env, approved, monkeypatch):
    choose(env, 4)
    calls = fake_starters(env, monkeypatch)
    pause = env.folder / "PAUSE"
    pause.touch()
    cli.poll(env.j, REV, approved)
    pause.unlink()
    env.clock.now = NOW + 121
    assert cli.poll(env.j, REV, approved)[124][4] == "QUEUED"
    assert status(env.j, 4)["recovery"]["next_check"] == "REQUIRE_N5_THROUGH_SLOT4_END"
    env.clock.now = NOW + 3601
    cli.poll(env.j, REV, approved)
    assert status(env.j, 4)["recovery"]["next_check"] == "NEXT_SCHEDULE_ONLY"
    assert not calls


@pytest.mark.parametrize("slot,name", [(2, "paper_two"), (5, "paper_five")])
def test_real_paper_preparation_reopens_without_new_capture(
    env, approved, monkeypatch, request, slot, name
):
    choose(env, slot)
    enqueue = env.j.enqueue
    with monkeypatch.context() as m:
        m.setattr(env.j, "enqueue", lambda run: enqueue(run, requested=[slot]))
        paper = request.getfixturevalue(name)
    paper.mode = "fresh"
    attempts = []

    def child(number, args, lock):
        assert slot == number
        attempts.append(args[0])
        if args[0] == "prepare":
            assert paper.prepare() == 0
            if len(attempts) == 1:
                raise KeyboardInterrupt
        else:
            # Stop at the subprocess boundary after both real preparation checks.
            raise RuntimeError("INTERRUPTED")

    monkeypatch.setattr(host, "call_starter", child)
    with pytest.raises(KeyboardInterrupt):
        host.drive(env.j, env.run, slot, approved)
    profile = paper.profile.read_bytes()
    assert host.drive(journal.Journal(env.j.root), env.run, slot, approved) == "UNCERTAIN"
    assert attempts == ["prepare", "prepare", "start"]
    assert paper.profile.read_bytes() == profile and len(paper.attempts) == 1


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
@pytest.mark.parametrize("fault", [TimeoutError, KeyboardInterrupt])
def test_preparation_dies_after_writing_before_start(env, approved, monkeypatch, slot, fault):
    choose(env, slot)
    cli.poll(env.j, REV)
    calls = fake_starters(env, monkeypatch)
    prepare = host.prepare
    with monkeypatch.context() as m:

        def interrupt(*args, **kwargs):
            prepare(*args, **kwargs)
            raise fault

        m.setattr(host, "prepare", interrupt)
        if fault is KeyboardInterrupt:
            with pytest.raises(fault):
                host.drive(env.j, env.run, slot, approved)
        else:
            assert host.drive(env.j, env.run, slot, approved) == "PREPARING"
    assert env.j.job(env.run, slot)["state"] == "PREPARING"
    original = json.loads(env.j.job(env.run, slot)["binding"])
    env.j = journal.Journal(env.j.root)
    if slot in (2, 5):
        # The older starter fixture only creates new folders. Paper's real
        # bind_paper_entry also validates and returns a pre-existing profile.
        original_call = host.call_starter

        def replay(number, args, lock):
            if args[0] == "prepare":
                assert number == slot
                assert (
                    json.loads(host.profile_path(env.j.root / env.run.session(slot)).read_bytes())
                    == original["config"]
                )
                calls.append((number, args))
                return
            return original_call(number, args, lock)

        monkeypatch.setattr(host, "call_starter", replay)
    assert cli.poll(env.j, REV, approved)[124][slot] == "RETURNED"
    assert cli.poll(env.j, REV, approved)[124][slot] == "RETURNED"
    starts = [args for s, args in calls if "prepare" not in args]
    assert len(starts) == 1 and "resume" not in starts[0]
    final = json.loads(env.j.job(env.run, slot)["binding"])
    assert final["config"] == original["config"]
    if slot in (1, 4):
        assert final["guard_receipt"] == original["shadow"]["guard_receipt"]
    else:
        assert len(calls) == 3


@pytest.mark.parametrize("problem", ["approval", "pause", "history", "active", "expired"])
def test_no_repair_across_scope_or_deadline(env, approved, monkeypatch, problem):
    choose(env, 2)
    cli.poll(env.j, REV)
    calls = fake_starters(env, monkeypatch)
    with monkeypatch.context() as m:

        def interrupt(*args, **kwargs):
            raise ConnectionError

        m.setattr(host, "prepare", interrupt)
        assert host.drive(env.j, env.run, 2, approved) == "PREPARING"
    if problem == "approval":
        approved = replace(approved, approval="foreign")
    elif problem == "pause":
        (env.folder / "PAUSE").touch()
    elif problem == "active":
        choose(env, 5)
    elif problem == "history":
        with env.j.transaction() as db:
            db.execute("UPDATE events SET state='STARTING' WHERE slot=2")
        with pytest.raises(ValueError, match="PREPARATION_HISTORY"):
            host.drive(env.j, env.run, 2, approved)
        assert not calls
        return
    else:
        env.clock.now = NOW + 3601
        with host.BackgroundSlots() as pool:
            cli.poll(env.j, REV, workers=pool)
            assert pool.active[2].result() == "EXPIRED"
        assert not calls
        return
    assert host.drive(env.j, env.run, 2, approved) == "PREPARING"
    assert not calls


@pytest.mark.parametrize("slot", [2, 5])
@pytest.mark.parametrize("listed", [True, False])
def test_cold_installed_receiver_finds_original_paper(env, approved, monkeypatch, slot, listed):
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    choose(env, slot)
    calls = fake_starters(env, monkeypatch, interrupted=slot)
    cli.poll(env.j, REV, approved)
    monkeypatch.setattr(manual, "BASE", env.folder)
    monkeypatch.setattr(
        manual, "_approval", lambda: host.LocalApproval(approved.operator, approved.approval)
    )
    github = cli.github
    if not listed:
        monkeypatch.setattr(
            cli,
            "github",
            lambda p: {"workflow_runs": []} if p.startswith("actions/workflows/") else github(p),
        )
    env.clock.now = NOW + 3601
    env.j = journal.Journal(env.j.root)
    with host.BackgroundSlots() as pool:
        cli.poll(env.j, REV, workers=pool)
        assert pool.active[slot].result() == "RETURNED"
    assert len(calls) == 3 and calls[-1][1][0] == "resume"
    assert env.j.deadline(env.run) == NOW + 3600


@pytest.mark.parametrize("bad", [False, True])
def test_shadow_automatically_releases_only_verified_aborts(case, monkeypatch, bad):
    q, r, s = case.q, case.run, case.slot
    # Project the two existing original-bundle fixtures onto a scheduled plan.
    with q.transaction() as db:
        db.execute(journal.PLAN)
        chosen = list(journal.ALL_SLOTS)
        db.execute(
            "INSERT INTO slot_plans_v1 VALUES(?,?,?,?,?,NULL,NULL,?)",
            (
                r.id,
                journal.encode(
                    [r.identity(), journal.FIVE_SLOT_TITLE, journal.assignments(chosen)]
                ),
                journal.encode(chosen),
                r.session(3),
                "QUEUED",
                r.created,
            ),
        )
        db.execute(
            "UPDATE jobs SET binding=json_set(binding,'$.scope',?,'$.local_approval',?,'$.profile_digest',NULL) WHERE slot=?",
            (host.SCOPE, host.approval_digest(case.approval, r, s), s),
        )
    monkeypatch.setattr(host, "clean_revision", lambda sha: None)
    monkeypatch.setattr(
        bundle_verifier_v1, "verify_wallclock_evidence_bundle_v1", lambda **kw: case.verdict
    )
    if bad:
        case.data["no_order_attestation.json"]["orders_submitted"] = 1
        case.seal()
        with pytest.raises(ValueError):
            host.recover(q, r, s, case.approval)
        assert q.job(r, s)["state"] == "UNCERTAIN"
    else:
        assert host.recover(q, r, s, case.approval) == case.entry.FINAL
        assert q.job(r, s)["reason"] == "ABORT_MANIFEST_SHA256=" + case.digest
    assert all(q.job(r, i)["state"] == "UNCERTAIN" for i in journal.SURFACES if i != s)


@pytest.fixture
def registered(env, demo):
    tick, folder, root, start, calls, _ = demo
    ticket = folder / "operator-start.json"
    write(ticket, asdict(start))
    assert tick()["reason"] == "INTERRUPTED"
    ticket.unlink()
    cfg = testnet._private(folder / "prepared.json")
    handle = bounded.bind_already_held_k1_venue_auth_session_v1(
        api_key="fixture-key",
        api_secret="fixture-secret",
        passphrase="fixture-phrase",
        execution_environment="TESTNET",
    )
    backend = bounded.MockCurrentProductive29PIntegrityBackendV1(
        origin_main=REV, head=REV, drift=""
    )

    def reopen(drive=None):
        runtime = bounded.BtcDemoRuntimeV1(
            config=cfg,
            signing_handle=handle,
            clock=env.clock.time,
            execution_integrity_backend=backend,
        )
        try:
            if drive:
                return drive(runtime)
            return runtime.start_or_recover_v1(operator_start=start)
        finally:
            runtime.close()

    try:
        reg = reopen()
        assert tick() == "WAIT_REGISTERED_RECOVERY"
        env.clock.now = NOW + 3602
        yield tick, folder, root, start, reg, reopen
    finally:
        bounded.release_k1_venue_auth_session_v1(handle)


@pytest.mark.parametrize(
    "fault", ["none", "pause", "unregistered", "changed", "expired", "clock", "disabled", "foreign"]
)
def test_registered_demo_only_recovers_its_original(env, registered, monkeypatch, fault):
    tick, folder, root, start, reg, reopen = registered
    calls = []

    def recover(module, args, lock):
        assert module == "run_btc_demo_bounded_host_v1" and "--run" in args
        assert testnet._read(args[-1]) == asdict(start)
        assert testnet._read(args[1]) == testnet._private(folder / "prepared.json")
        calls.append(reopen())
        raise RuntimeError("SIMULATED_CRASH")

    monkeypatch.setattr(testnet, "_call", recover)
    if fault == "pause":
        (env.folder / "PAUSE").touch()
    if fault == "unregistered":
        (root / "testnet-state/budget-owner/owner/reservations.sqlite3").unlink()
    if fault == "changed":
        (folder / ("start-" + start.digest_v1() + ".json")).unlink()
    if fault == "expired":
        env.clock.now = NOW + 7321
    if fault == "clock":
        env.clock.now = NOW
    if fault == "disabled":
        choose(env, 1)
    if fault == "foreign":
        write(
            root / "bounded-host-progress.json",
            dict(schema="btc_demo_bounded_host_progress.v1", session_id="other"),
        )
    assert tick()["status"] == "BLOCKED"
    assert calls == ([reg] if fault == "none" else [])
    assert env.j.plan(env.run)["state"] == "STARTING"


def test_registered_demo_recovers_after_pause_without_new_ticket(env, registered, monkeypatch):
    tick, folder, root, start, reg, reopen = registered
    pause = env.folder / "PAUSE"
    prepared = folder / "prepared.json"
    before = prepared.read_bytes()
    prepared.unlink()
    pause.touch()
    assert tick()["reason"] == "LOCAL_PAUSE"
    assert status(env.j, 3)["recovery"]["next_check"] == "WAIT_FOR_CLEAR_STOP_AND_PREFLIGHT"
    assert pause.exists()
    assert not prepared.exists()
    pause.unlink()
    reopened = []

    def resume(*args):
        reopened.append(reopen())
        raise RuntimeError("SIMULATED_CRASH")

    monkeypatch.setattr(testnet, "_call", resume)
    assert tick()["reason"] == "SIMULATED_CRASH"
    assert reopened == [reg]
    assert prepared.read_bytes() == before
    assert status(env.j, 3)["recovery"]["reason"] == "SIMULATED_CRASH"
    assert not (folder / "operator-start.json").exists()


@pytest.mark.parametrize("slot", [2, 5])
def test_paper_resumes_across_deadline_without_double_credit(env, approved, monkeypatch, slot):
    from scripts.ops import run_zkp_lane1_paper_v1 as paper
    from types import SimpleNamespace

    choose(env, slot)
    fake_starters(env, monkeypatch, interrupted=slot)
    cli.poll(env.j, REV, approved)
    root = env.j.root / env.run.session(slot)
    began = env.clock.now
    original = (root / "window.json").read_bytes()
    target = host.profile_path(root)
    profile = json.loads(target.read_bytes())
    target.unlink()
    deadlines = []
    monkeypatch.setattr(paper, "time", env.clock.time)
    monkeypatch.setattr(paper, "monotonic", lambda: 100)
    monkeypatch.setattr(paper, "_requires_entry_card", lambda *a: False)
    monkeypatch.setattr(
        paper,
        "ZkpPaperContinuationV1",
        lambda **kw: SimpleNamespace(profile=dict(duration_seconds=7200)),
    )
    monkeypatch.setattr(paper, "_drive", lambda *args: deadlines.append(args[5]))

    def resumed(n, args, lock):
        assert n == slot and args[0] == "resume"
        paper._resume(
            root,
            policy=None,
            revision=REV,
            capture=None,
            slot=SimpleNamespace(lane_id=f"LANE_{slot}"),
        )
        env.clock.now += 37
        raise RuntimeError(f"SLOT_{slot}_EXIT_-9")

    monkeypatch.setattr(host, "call_starter", resumed)
    for delay in (8100, 60):
        env.clock.now += delay
        assert host.recover(env.j, env.run, slot, approved) == "UNCERTAIN"
    assert deadlines == [7300, 7263]
    assert json.loads(target.read_bytes()) == profile
    assert journal.paper_end(root, began, 7200, REV) == began + 7200 + 8160
    assert (root / "window.json").read_bytes() == original
    with env.j.transaction() as db:
        db.execute("UPDATE events SET at=at+99999 WHERE state='UNCERTAIN' AND slot=?", (slot,))
    with pytest.raises(ValueError, match="PAPER_CLOCK"):
        journal.paper_end(root, began, 7200, REV)


def test_registered_host_extends_risk_and_close_once(env, registered, monkeypatch):
    from src.ops.btc_demo_session_control_v1 import require_risk_window_v1
    from datetime import datetime, timezone
    import subprocess

    tick, folder, root, start, reg, reopen = registered
    monkeypatch.delenv("PEAK_KILL_SWITCH_STATE_PATH", raising=False)
    bounded.write_demo_gate_v1(testnet._private(folder / "prepared.json"), initialize=True)

    def exit_host(*a):
        raise subprocess.CalledProcessError(-9, "demo")

    monkeypatch.setattr(testnet, "_call", exit_host)
    assert tick()["status"] == "BLOCKED"
    first_exit = env.clock.now
    env.clock.now += 8000
    assert tick()["status"] == "BLOCKED"
    proof = testnet.archive.read(root / "scheduled-recovery/exit-0.json")
    assert testnet.utc(proof["at"]) == first_exit
    end = testnet.utc(reg.deadline_utc) + 8000
    checks = []

    def exercise(runtime):
        def risk():
            return require_risk_window_v1(
                runtime.owner,
                now_utc=datetime.fromtimestamp(env.clock.now, timezone.utc).isoformat(),
            )

        def step():
            assert risk() == runtime.registration == runtime.post_owner.registration
            checks.append(env.clock.now)
            return dict(status="WAITING")

        def close():
            assert env.clock.now == end
            with pytest.raises(ValueError, match="RISK_WINDOW_CLOSED"):
                risk()
            return dict(status="CONFIRMED_NO_ENTRY")

        runtime.step_v1 = step
        runtime.finish_v1 = close
        runtime.occupied_stream_ready_v1 = lambda: False

        def sleep(_):
            env.clock.now = end if env.clock.now == end - 1 else end - 1

        return bounded.run_btc_demo_bounded_host_v1(
            runtime=runtime, operator_start=start, clock=env.clock.time, sleep=sleep
        )

    def resume(*args):
        assert reopen(exercise)["status"] == "CONFIRMED_NO_ENTRY"
        raise RuntimeError("TERMINAL_READBACK_REQUIRED")

    monkeypatch.setattr(testnet, "_call", resume)
    result = tick()
    assert checks == [first_exit + 8000, end - 1], result
    assert result["reason"] == "TERMINAL_READBACK_REQUIRED"
    cold = reopen()
    assert testnet.utc(cold.deadline_utc) == end and len(cold.interruptions) == 1
    assert cold.digest_v1() == reg.digest_v1()
    assert cold.duration_seconds == 7200
    with pytest.raises(ValueError, match="CLOCK_CHANGED"):
        replace(cold, interruptions=()).validate_v1()


@pytest.mark.parametrize("lane", [1, 4])
def test_scheduled_shadow_active_time_after_dns_loss(tmp_path, monkeypatch, lane):
    from tests.ops.test_ranked_shadow_first_purchase_v1 import _check_rotated_global_slot

    _check_rotated_global_slot(
        tmp_path, monkeypatch, lane, "SWAP", "USDT", "USDT", outage_seconds=49, scheduled=True
    )


@pytest.mark.parametrize("slot", [2, 5])
@pytest.mark.parametrize("problem", ["missing_source", "tamper", "stop"])
def test_profile_repair_never_bypasses_missing_or_changed_original(
    env, approved, monkeypatch, slot, problem
):
    choose(env, slot)
    calls = fake_starters(env, monkeypatch, interrupted=slot)
    cli.poll(env.j, REV, approved)
    root = env.j.root / env.run.session(slot)
    target = host.profile_path(root)
    target.unlink()
    source = root / "paper-profile.json"
    if problem == "missing_source":
        source.unlink()
    elif problem == "tamper":
        record = json.loads(source.read_bytes())
        record["ranked_config"]["session_id"] = "different"
        source.write_text(json.dumps(record))
    else:
        (root / "STOP").touch()
    env.clock.now += 30
    with pytest.raises(ValueError, match="PAPER_"):
        host.recover(env.j, env.run, slot, approved)
    assert not target.exists() and len(calls) == 2
    assert env.j.job(env.run, slot)["state"] == "UNCERTAIN"


@pytest.mark.parametrize("problem", ["head", "expiry", "retrograde", "duplicate", "clock"])
def test_demo_clock_rejects_unproven_credit(env, registered, problem):
    from src.ops.btc_demo_session_control_v1 import _resume_scheduled_clock_v1
    from datetime import datetime, timezone

    tick, folder, root, start, reg, reopen = registered

    def guard(runtime):
        runtime.start_or_recover_v1(operator_start=start)
        owner = runtime.owner
        head = owner._store.head
        proof = dict(
            at=datetime.fromtimestamp(env.clock.now, timezone.utc).isoformat(),
            registration=reg.digest_v1(),
            clock=None,
            head=head,
        )
        expiry = int(runtime.config["fixed_pin"]["receipt"]["contract"]["expiry"])
        now = datetime.fromtimestamp(env.clock.now + 60, timezone.utc).isoformat()
        if problem == "expiry":
            expiry = int((testnet.utc(reg.deadline_utc) + 60 + 120) * 1000)
        elif problem == "head":
            proof["head"] = "f" * 64
        elif problem == "clock":
            proof["clock"] = "d" * 64
        elif problem == "retrograde":
            now = reg.started_at_utc
        elif problem == "duplicate":
            recovered = _resume_scheduled_clock_v1(owner, reg, proof, now, expiry)
            assert testnet.utc(recovered.deadline_utc) == testnet.utc(reg.deadline_utc) + 60
            head = owner._store.head
        with pytest.raises(ValueError, match="SLOT3_"):
            _resume_scheduled_clock_v1(owner, reg, proof, now, expiry)
        assert owner._store.head == head

    reopen(guard)
    assert len(reopen().interruptions) == int(problem == "duplicate")


_host_call = testnet._call


@pytest.fixture
def supervision(registered, env, monkeypatch):
    import plistlib
    import os

    control = testnet.controller
    monkeypatch.setattr(control.Launch, "bound", lambda self, label: label == control.labels[3])
    monkeypatch.setattr(
        control.Launch, "listing", lambda self: {control.labels[3]: str(os.getpid())}
    )
    monkeypatch.setattr(control, "receiver", env.folder)
    monkeypatch.setattr(control, "learning", env.folder.parent / "learning")
    monkeypatch.setattr(control, "directory", env.folder / "autonomy-v1")
    monkeypatch.setattr(control, "head", lambda: REV)
    monkeypatch.setattr(control, "time", env.clock)
    monkeypatch.setattr(testnet, "monotonic", env.clock.time)
    control.directory.mkdir(mode=0o700)
    package = env.folder / "release"
    package.mkdir()
    for name in control.names:
        control.save(package / name, name.encode())
    control.save(
        package / (control.labels[3] + ".plist"), plistlib.dumps(dict(Label=control.labels[3]))
    )
    files = control.payload(package)
    monkeypatch.setattr(control, "deployed", lambda: files)
    control.dump(
        control.directory / "enabled.json",
        dict(
            scope="LOCAL_SCHEDULED_TEST_SERVICES_V1",
            expires=int(NOW + 20000),
            releases={REV: dict(path=str(package), digest=control.fingerprint(files))},
        ),
    )
    return registered


@pytest.fixture
def watched(supervision, env):
    with testnet.controller.work_section(env.folder, "testnet", REV):
        yield supervision


def _offline_host():
    """Run the original bounded loop in a separate process with no transport."""
    import os
    from pathlib import Path
    import signal
    import socket
    import sys
    from src.ops import nonlive_write_paths_v1 as boundary

    def forbidden(*args, **kwargs):
        raise AssertionError("OFFLINE_ONLY")

    socket.socket.connect = forbidden
    _, config, auth, home, now, attempt, phase = sys.argv
    boundary._account_home = lambda: Path(home)
    cfg = testnet._private(Path(config))
    start = testnet.BtcDemoHostStartV1.from_record_v1(testnet._private(Path(auth)))
    handle = bounded.bind_already_held_k1_venue_auth_session_v1(
        api_key="fixture-key",
        api_secret="fixture-secret",
        passphrase="fixture-phrase",
        execution_environment="TESTNET",
    )
    runtime = bounded.BtcDemoRuntimeV1(
        config=cfg,
        signing_handle=handle,
        clock=lambda: float(now),
        execution_integrity_backend=bounded.MockCurrentProductive29PIntegrityBackendV1(
            origin_main=REV, head=REV, drift=""
        ),
    )

    def stall():
        os.kill(os.getpid(), signal.SIGSTOP)
        raise AssertionError("Unexpected continuation")

    def step():
        if attempt == "0" and (
            phase in ("first", "delayed")
            or (
                phase == "active"
                and (Path(cfg["testnet_root"]) / "bounded-host-progress.json").exists()
            )
        ):
            stall()
        return dict(status="WAITING", attempt=attempt)

    def sleep(_):
        nonlocal now
        if attempt == "1":
            raise SystemExit(17)
        if phase == "closing":
            now = testnet.utc(runtime.registration.deadline_utc)

    def finish():
        if attempt == "0":
            stall()
        raise SystemExit(18)

    try:
        runtime.step_v1 = step
        runtime.occupied_stream_ready_v1 = lambda: False
        runtime.finish_v1 = finish
        bounded.run_btc_demo_bounded_host_v1(
            runtime=runtime, operator_start=start, clock=lambda: float(now), sleep=sleep
        )
    finally:
        runtime.close()
        bounded.release_k1_venue_auth_session_v1(handle)


@pytest.mark.parametrize("phase", ["first", "active", "closing", "delayed"])
def test_hung_host_is_reaped_then_original_resumes(watched, env, monkeypatch, request, phase):
    import os
    import signal
    import subprocess
    import time
    from types import SimpleNamespace
    from src.ops import nonlive_write_paths_v1 as boundary

    tick, folder, root, start, reg, reopen = watched
    monkeypatch.delenv("PEAK_KILL_SWITCH_STATE_PATH", raising=False)
    bounded.write_demo_gate_v1(testnet._private(folder / "prepared.json"), initialize=True)
    children = []
    began = env.clock.now + 1 if phase != "closing" else testnet.utc(reg.deadline_utc) + 1

    def spawn(cmd, **options):
        assert cmd[3] == "scripts.ops.run_btc_demo_bounded_host_v1"
        assert testnet._read(folder / "prepared.json") == testnet._private(testnet.Path(cmd[5]))
        assert asdict(start) == testnet._private(testnet.Path(cmd[-1]))
        assert len(options["pass_fds"]) == 1
        attempt = len(children)
        if not attempt:
            env.clock.now += 1
        options["stderr"] = None
        child = subprocess.Popen(
            [
                cmd[0],
                "-B",
                "-c",
                "from tests.ops.test_five_slot_recovery_i43_v1 import _offline_host; _offline_host()",
                cmd[5],
                cmd[-1],
                str(boundary._account_home()),
                str(env.clock.now),
                str(attempt),
                phase,
            ],
            **options,
        )
        children.append(child)
        wait = child.wait
        kill = child.kill

        def cleanup():
            if child.poll() is None:
                kill()
                wait(timeout=5)

        request.addfinalizer(cleanup)
        if attempt:
            return child
        env.clock.now = began
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            pid, wait_status = os.waitpid(child.pid, os.WNOHANG | os.WUNTRACED)
            if pid:
                if not os.WIFSTOPPED(wait_status):
                    child.returncode = os.waitstatus_to_exitcode(wait_status)
                    pytest.fail("child exited before stall")
                assert os.WSTOPSIG(wait_status) == signal.SIGSTOP
                break
            time.sleep(0.01)
        else:
            pytest.fail("No actual stop")

        requests = []

        def stop():
            requests.append(env.clock.now)
            if phase != "delayed":
                kill()

        child.kill = stop

        def advance(timeout=None):
            if timeout is None or (requests and phase != "delayed"):
                return wait(timeout=5)
            if requests:
                assert len(requests) == 1 and child.poll() is None
                if env.clock.now - requests[0] >= 25:
                    assert status(env.j, 3)["recovery"]["reason"] == "WAIT_HOST_EXIT"
                    assert not (root / "scheduled-recovery/exit-1.json").exists()
                    c = testnet.controller
                    assert json.loads(c.watch_paths(env.folder, "testnet")[1].read_bytes())[
                        "stopping"
                    ]
                    assert c.cycle(_local_manager(os.getpid())) == "WAIT_HOST_EXIT"
                    kill()
                    return wait(timeout=5)
            env.clock.now += timeout
            if env.clock.now - began > 360:
                cleanup()
                pytest.fail(str(env.j.status()))
            return wait(timeout=0.005)

        child.wait = advance
        return child

    monkeypatch.setattr(
        testnet,
        "subprocess",
        SimpleNamespace(
            Popen=spawn,
            DEVNULL=subprocess.DEVNULL,
            PIPE=subprocess.PIPE,
            TimeoutExpired=subprocess.TimeoutExpired,
            CalledProcessError=subprocess.CalledProcessError,
        ),
    )
    monkeypatch.setattr(testnet, "_call", _host_call)
    result = tick()
    assert result["status"] == "BLOCKED" and children[0].returncode == -signal.SIGKILL, result
    assert result["reason"] == "HostReaped"
    delay = {"closing": 45, "delayed": 325}.get(phase, 300)
    assert delay <= env.clock.now - began <= delay + 5
    first = reopen()
    exit_path = root / f"scheduled-recovery/exit-{len(first.interruptions)}.json"
    if phase == "closing":
        assert not exit_path.exists()
    else:
        assert testnet.utc(testnet.archive.read(exit_path)["at"]) == env.clock.now
    env.clock.now += 1
    assert tick()["status"] == "BLOCKED"
    assert len(children) == 2
    if phase == "closing":
        assert children[1].returncode == 18
    else:
        assert children[1].returncode == 17
        assert testnet._read(root / "bounded-host-progress.json")["result"]["attempt"] == "1"
    resumed = reopen()
    assert resumed.digest_v1() == first.digest_v1() == reg.digest_v1()
    assert testnet.utc(resumed.deadline_utc) == testnet.utc(first.deadline_utc) + (
        0 if phase == "closing" else 1
    )
    assert not (folder / "operator-start.json").exists()
    c = testnet.controller
    role = testnet._private(c.directory / "retries.json")[c.labels[3]]
    assert len(role["attempts"]) == 1 and role["unresolved"]["number"] == env.run.id
    assert env.j.plan(env.run)["state"] == "STARTING"


@pytest.mark.parametrize(
    "fault",
    [
        "pulse",
        "budget",
        "stop",
        "revoked",
        "foreign_worker",
        "limit",
        "scope",
        "package",
        "transition",
        "handoff",
        "registration",
        "terminal",
        "released",
        "late_pulse",
        "late_stop",
        "new_main",
        "expired",
    ],
)
def test_host_veto_keeps_custody(watched, env, monkeypatch, fault):
    import fcntl
    import subprocess
    from types import SimpleNamespace
    from contextlib import ExitStack

    _, folder, root, start, reg, _ = watched
    control = testnet.controller
    row = env.j.plan(env.run)
    retries = control.directory / "retries.json"
    auth = folder / "copy.json"
    write(auth, asdict(start))
    args = ["--config", folder / "prepared.json", "--run", "--operator-start", auth]
    progress = root / "bounded-host-progress.json"
    budget = root / "testnet-state/budget-owner/owner"
    if fault == "expired":
        env.clock.now = testnet.utc(reg.deadline_utc) + 121
    began = env.clock.now
    seen = []

    def change():
        seen.append(fault)
        if fault == "pulse":
            write(progress, dict(status="WAITING"))
        elif fault == "budget":
            read = testnet.read_latest_budget_revision_read_only_v1
            monkeypatch.setattr(
                testnet,
                "read_latest_budget_revision_read_only_v1",
                lambda *a, **kw: dict(read(*a, **kw), digest="e" * 64),
            )
        elif fault == "stop":
            (env.folder / "PAUSE").touch()
        elif fault == "revoked":
            (control.directory / "enabled.json").unlink()
        elif fault == "foreign_worker":
            monkeypatch.setattr(control.Launch, "listing", lambda self: {control.labels[3]: "0"})
        elif fault == "limit":
            control.dump(retries, {control.labels[3]: dict(attempts=[began] * 3)})
        elif fault == "scope":
            write(auth, {})
        elif fault == "package":
            control.save(env.folder / "release" / control.names[0], b"changed")
        elif fault == "transition":
            control.dump(control.directory / "transaction.json", dict(phase="HELD"))
        elif fault == "handoff":
            control.dump(
                retries, {control.labels[3]: dict(attempts=[], unresolved={"number": 999})}
            )
        elif fault == "registration":
            (budget / "reservations.sqlite3").unlink()
        elif fault == "terminal":
            write(progress, dict(status="CONFIRMED_NO_ENTRY"))
        elif fault == "released":
            writer.close()
        elif fault in ("late_pulse", "late_stop", "new_main"):

            def head():
                if fault == "late_pulse":
                    write(progress, dict(status="WAITING"))
                if fault == "late_stop":
                    (env.folder / "PAUSE").touch()
                return REV if fault != "new_main" else "0" * 40

            monkeypatch.setattr(control, "head", head)

    def wait(timeout):
        env.clock.now += timeout
        elapsed = env.clock.now - began
        if elapsed == 295:
            change()
        if elapsed >= 330:
            return 0
        raise subprocess.TimeoutExpired("offline", timeout)

    def forbidden():
        pytest.fail("A stall alone must never authorize termination")

    with ExitStack() as stack:

        def held(path):
            handle = stack.enter_context(path.open("ab"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle

        lock = held(env.j.root / "slot-3.lock")
        held(root / "bounded-host.lock")
        writer = held(budget / "writer.lock")
        child = SimpleNamespace(wait=wait, poll=lambda: None, kill=forbidden)
        assert testnet._wait_host(child, env.j, env.run, row, lock, args) == 0
    assert seen == [fault]
    assert (
        not retries.exists() or "host_attempt" not in testnet._private(retries)[control.labels[3]]
    )
    assert env.j.plan(env.run) == row
    assert not (root / "scheduled-recovery").exists()


def test_host_watch_only_shortens_poll_for_confirmed_interruption(monkeypatch, capsys):
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace

    delays = []
    results = iter(["CalledProcessError", "HostReaped", "HOST_WINDOW_ENDED"])
    monkeypatch.setattr(testnet, "os", SimpleNamespace(umask=lambda _: None))
    monkeypatch.setattr(
        sys, "argv", ["testnet", "--approved-sha", REV, "--template", "offline", "--serve"]
    )
    monkeypatch.setattr(testnet.controller, "work_section", lambda *a: nullcontext())
    monkeypatch.setattr(testnet, "Journal", lambda root: None)
    monkeypatch.setattr(
        testnet, "tick", lambda *a: {124: dict(status="BLOCKED", reason=next(results))}
    )

    def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(testnet, "time", SimpleNamespace(sleep=sleep))
    with pytest.raises(KeyboardInterrupt):
        testnet.main()
    assert delays == [60, 1, 60]


def _local_manager(pid):
    from types import SimpleNamespace

    control = testnet.controller
    return SimpleNamespace(
        listing=lambda: {label: str(pid) for label in control.labels},
        bound=lambda label: label == control.labels[3],
        health=lambda revision: True,
        replace=lambda label: pytest.fail("unexpected replacement"),
    )


def _freeze_receiver():
    """Isolated test receiver. Its real child stops inside the bounded host."""
    import fcntl
    import os
    from pathlib import Path
    import signal
    import subprocess
    import sys
    from types import SimpleNamespace
    from src.ops import nonlive_write_paths_v1 as boundary

    _, base, home, created, now, event = sys.argv
    boundary._account_home = lambda: Path(home)
    c = testnet.controller
    c.receiver = Path(base)
    c.time = testnet.time = journal.time = SimpleNamespace(time=lambda: float(now))
    q = journal.Journal(c.receiver / "receiver")
    run = journal.Run(124, REV, int(created), 1)
    row = q.plan(run)
    folder, _ = testnet._paths(q, run)
    with c.work_section(c.receiver, "testnet", REV), (q.root / "slot-3.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        child = subprocess.Popen(
            [
                "./scripts/pt",
                "-B",
                "-c",
                "from tests.ops.test_five_slot_recovery_i43_v1 import _offline_host; _offline_host()",
                str(folder / "prepared.json"),
                str(folder / "copy.json"),
                home,
                now,
                "0",
                "active",
            ],
            pass_fds=(lock.fileno(),),
        )
        assert os.WIFSTOPPED(os.waitpid(child.pid, os.WUNTRACED)[1])
        if event == "exited":
            child.kill()
            assert child.wait(timeout=5) == -signal.SIGKILL
        with c.replay_point("host_wait", demo_lock=lock, handoff=(run, row)) as beat:
            beat(False)
            os.kill(os.getpid(), signal.SIGSTOP)
            raise AssertionError("test process resumed")


@pytest.mark.parametrize("event", ["stalled", "boot", "progress", "pause", "exited"])
def test_stopped_receiver_and_host(supervision, env, monkeypatch, event):
    from src.ops import nonlive_write_paths_v1 as boundary
    import os
    import signal
    import time
    import subprocess
    import fcntl

    tick, folder, root, start, reg, reopen = supervision
    c = testnet.controller
    monkeypatch.delenv("PEAK_KILL_SWITCH_STATE_PATH", raising=False)
    bounded.write_demo_gate_v1(testnet._private(folder / "prepared.json"), initialize=True)
    write(folder / "copy.json", asdict(start))
    log = env.folder / "log/slot3.log"
    log.parent.mkdir()
    log.write_text("before")
    os.utime(log, (env.clock.now, env.clock.now))
    worker = subprocess.Popen(
        [
            "./scripts/pt",
            "-B",
            "-c",
            "from tests.ops.test_five_slot_recovery_i43_v1 import _freeze_receiver; _freeze_receiver()",
            str(env.folder),
            str(boundary._account_home()),
            str(env.run.created),
            str(env.clock.now),
            event,
        ],
        start_new_session=True,
    )
    manager = _local_manager(worker.pid)
    replacements = []

    def stop_group():
        # Only the private test session created just above.
        if worker.poll() is None:
            assert os.getpgid(worker.pid) == worker.pid
            os.killpg(worker.pid, signal.SIGKILL)
            assert worker.wait(timeout=10) == -signal.SIGKILL

    def replace(label):
        assert label == c.labels[3]
        assert json.loads(c.watch_paths(env.folder, "testnet")[1].read_bytes())["withdrawn"]
        replacements.append(label)
        stop_group()

    manager.replace = replace
    try:
        until = time.monotonic() + 35
        while time.monotonic() < until:
            pid, code = os.waitpid(worker.pid, os.WNOHANG | os.WUNTRACED)
            if pid:
                if not os.WIFSTOPPED(code):
                    worker.returncode = os.waitstatus_to_exitcode(code)
                    pytest.fail("worker exited early")
                assert os.WSTOPSIG(code) == signal.SIGSTOP
                break
            time.sleep(0.02)
        else:
            pytest.fail("no worker stop")
        with (env.j.root / "slot-3.lock").open("rb") as f, pytest.raises(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert not (root / "scheduled-recovery").exists()
        env.clock.now += 181
        assert c.cycle(manager) == "WATCH_STALLED"
        env.clock.now += 121
        path = c.directory / "retries.json"
        if event == "pause":
            (env.folder / "PAUSE").touch()
            assert c.cycle(manager) == "OPERATOR_PAUSE"
            assert not replacements
            return
        if event == "progress":
            progress = root / "bounded-host-progress.json"
            c.save(progress, progress.read_bytes())
            assert c.cycle(manager) == "WATCH_STALLED"
            assert not replacements
            return
        if event == "boot":
            stop_group()
            # Same PID in a different simulated kernel session, stale marker
            # and no previous in-memory proof of the interrupted transfer.
            old = testnet._private(path)
            role = old[c.labels[3]]
            role.pop("unresolved", None)
            role["attempts"] = [env.clock.now - 40]
            role["replacing"] = dict(pid=str(worker.pid), at=env.clock.now, output=0)
            c.dump(path, old)
            monkeypatch.setattr(c, "boot_session", lambda: "11111111-2222-3333-4444-555555555555")
            # No inherited controller memory or SQLite connection on cold read.
            subprocess.run(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    """
from scripts.ops.autonomy_control_v1 import steuerung as c
import json,sys
from pathlib import Path
c.receiver=Path(sys.argv[1])
c.boot_session=lambda:sys.argv[2]
path=c.receiver/"autonomy-v1/retries.json"
old=json.loads(c.private(path))
c.recover_boot(old,sys.argv[3])
c.dump(path,old)
""",
                    str(env.folder),
                    c.boot_session(),
                    REV,
                ],
                check=True,
                timeout=30,
            )
            assert c.cycle(manager) == "WAIT_BOOT_PROOF"
            role = testnet._private(path)[c.labels[3]]
            assert not replacements and "suspect" not in role and "replacing" not in role
            assert role["attempts"] == [env.clock.now - 40]
        else:
            assert c.cycle(manager) == "WAIT_RESTART_PROOF"
            assert replacements == [c.labels[3]]
        role = testnet._private(path)[c.labels[3]]
        assert role["unresolved"]["number"] == env.run.id
        assert not (root / "scheduled-recovery").exists()
        # The replacement can act only after the inherited lock has gone.
        with (env.j.root / "slot-3.lock").open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resumed = []

        def resume(module, args, lock, **kwargs):
            assert testnet._private(args[-1]) == asdict(start)
            resumed.append(reopen())
            raise RuntimeError("ORIGINAL_RECOVERED")

        monkeypatch.setattr(testnet, "_call", resume)
        with c.work_section(env.folder, "testnet", REV):
            assert tick()["reason"] == "ORIGINAL_RECOVERED"
        assert resumed == [reg]
        proof = testnet.archive.read(root / "scheduled-recovery/exit-0.json")
        assert testnet.utc(proof["at"]) == env.clock.now
        assert env.j.plan(env.run)["state"] == "STARTING"
        assert not (folder / "operator-start.json").exists()
    finally:
        stop_group()


def _interrupt_sqlite(db, table):
    """Force an uncommitted page spill, then die without SQLite cleanup."""
    import sqlite3
    import subprocess
    from contextlib import closing

    assert table in ("states", "runs")
    child = subprocess.run(
        [
            "./scripts/pt",
            "-B",
            "-c",
            """
import os,sqlite3,sys
c=sqlite3.connect(sys.argv[1])
c.execute('pragma synchronous=FULL')
c.execute('pragma cache_size=2')
c.execute('begin immediate')
c.execute("update states set payload='torn'" if sys.argv[2]=='states' else "update runs set source='torn'")
c.execute('create table unfinished(x blob)')
c.executemany('insert into unfinished values(zeroblob(6000))',[()]*64)
os._exit(17)
""",
            str(db),
            table,
        ],
        timeout=20,
    )
    assert child.returncode == 17
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as reader:
        with pytest.raises(sqlite3.OperationalError) as error:
            reader.execute("pragma quick_check")
        assert getattr(error.value, "sqlite_errorcode", 776) == 776


@pytest.mark.parametrize("event", ["journal", "budget", "paused", "writer", "changed"])
def test_hot_rollback_before_recovery(supervision, env, monkeypatch, event):
    import fcntl
    from contextlib import ExitStack

    c = testnet.controller
    tick, folder, root, start, reg, reopen = supervision
    budget = root / "testnet-state/budget-owner/owner"
    db = env.j.db if event == "journal" else budget / "reservations.sqlite3"
    account = testnet._private(folder / "prepared.json")["account_identity"]
    original = testnet.read_latest_budget_revision_read_only_v1(budget, account_identity=account)
    row = env.j.plan(env.run)
    (root / "bounded-host.lock").touch(mode=0o600)
    _interrupt_sqlite(db, "runs" if event == "journal" else "states")
    rollback = db.with_name(db.name + "-journal")
    assert rollback.exists()
    if event == "journal":
        assert c.cycle(_local_manager(123)) == "WAIT_HANDOFF_RECONCILIATION"
        assert not rollback.exists()
        assert env.j.plan(env.run) == row
    calls = []

    def receive(module, args, lock, **kwargs):
        assert testnet._private(args[-1]) == asdict(start)
        calls.append(reopen())
        raise RuntimeError("ORIGINAL_RECOVERED")

    monkeypatch.setattr(testnet, "_call", receive)
    with ExitStack() as stack:
        if event == "paused":
            (env.folder / "PAUSE").touch()
        elif event == "writer":
            lock = stack.enter_context((budget / "writer.lock").open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif event == "changed":
            (folder / ("start-" + start.digest_v1() + ".json")).unlink()
        result = tick()
        if event in ("paused", "writer", "changed"):
            assert result["status"] == "BLOCKED" and not calls
            assert rollback.exists() and not (root / "scheduled-recovery").exists()
            return
    assert result["reason"] == "ORIGINAL_RECOVERED", result
    assert calls == [reg] and not rollback.exists()
    assert env.j.plan(env.run) == row
    assert (
        testnet.read_latest_budget_revision_read_only_v1(budget, account_identity=account)
        == original
    )
