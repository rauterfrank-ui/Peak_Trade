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
    monkeypatch.setattr(cli.time, "sleep", sleep, raising=False)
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
