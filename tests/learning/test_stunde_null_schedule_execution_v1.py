"""Private schedule integration with synthetic archives and no external processes."""

from contextvars import Context
from dataclasses import replace
from importlib import import_module
import json
import os
from pathlib import Path
import pytest

from scripts.ops import offline_schedule_execution_v1 as execution
from scripts.ops import offline_schedule_case_v1 as members
from tests.learning.test_stunde_null_schedule_public_custody_v1 import (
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
    source,
)

s, host = execution.s, execution.host
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def sessions(t, monkeypatch):
    t.starts = []
    t.profiles = []
    t.done = set()
    t.captured = []
    t.run_roles = execution.RoleExecution(t.handler, host.LocalApproval("fixture", "synthetic"))
    monkeypatch.setattr(execution.leases, "_root", lambda: t.root.parent / "leases")
    monkeypatch.setattr(host, "time", t.clock)

    def prepare(slot, args, lock):
        assert slot in (1, 2, 5) and "prepare" in args
        t.profiles.append(slot)
        cfg = s.read_v1(t.jobs / f"owner-{slot}.json")["config"]
        root = t.db.root / t.run.session(slot)
        if slot == 1:
            assert json.loads(root.with_suffix(".json").read_bytes()) == cfg
            path = root / "LANE_1/slot.json"
            cfg = dict(cfg, independent_shadow_cycle=True)
        else:
            assert args[args.index("--topology-root") + 1] == t.jobs / f"projection-{slot}"
            path = host.profile_path(root)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(cfg))

    monkeypatch.setattr(host, "call_starter", prepare)

    def launch(root, slot, fd, pin, approval):
        # Same child bootstrap and claim checks, no session process or network.
        def observe(args):
            cfg = s.read_v1(root / f"owner-{slot}.json")["config"]
            native = cfg["native_instrument_id"]
            session = t.db.root / t.run.session(slot)
            assert str(session) in args and native == t.raw.scope["native"]
            if slot != 1:
                assert args[args.index("--duration-seconds") + 1] == "7200"
            if slot == 4:
                assert args[args.index("--expected-config-digest") + 1] == host.canonical_digest_v1(
                    cfg
                )
            with members.session_lease(slot, native, session) as inherited:
                assert inherited == fd[0] and execution.leases.active_contracts() == {4: native}
                with pytest.raises(ValueError, match="STUDY_FOREIGN_SESSION"):
                    with members.session_lease(slot, native, session.parent):
                        pytest.fail()
                with pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
                    with execution.leases.occupy(3, native):
                        pytest.fail()
                t.starts.append((slot, pin, session))

        monkeypatch.setattr(import_module("scripts.ops." + host.MODULES[slot]), "main", observe)
        Context().run(members._child, root, slot, fd, pin, approval.operator, approval.approval)

    t.launch = launch
    monkeypatch.setattr(execution, "_spawn", launch)

    def archived(slot, session, cfg, *_):
        if slot not in t.done:
            raise FileNotFoundError
        return "SHADOW_BUNDLE_VERIFIED" if slot in (1, 4) else "WINDOW_ENDED_OCCUPIED"

    monkeypatch.setattr(host, "read_completion", archived)


@pytest.fixture
def measured(auto, monkeypatch):
    t = auto
    sessions(t, monkeypatch)

    def completed(base, run, slot, binding, reason, updated, now, approval):
        assert (
            slot in t.done and run == t.run and base == t.base and approval == t.run_roles.approval
        )
        cfg = binding["config"]
        if slot in (1, 4):
            end = source.NOW + {1: 9900, 4: 13500}[slot]
            item = dict(
                status="O4_PENDING" if now < end else "O4_DUE_UNVERIFIED",
                measurement_end=execution.signals.service._utc(end * 10**9),
            )
        else:
            item = dict(status="CLOSED_EPISODES_FOR_REVIEW", episodes=[dict(review_key=s.dg(slot))])
        return dict(
            item,
            initial_selection=cfg["n5_source"]["selection_digest"],
            instrument=cfg["canonical_instrument_id"],
            native=cfg["native_instrument_id"],
        )

    monkeypatch.setattr(execution.intake.review, "_completed", completed)

    def capture(run, k, row, *, capture_only):
        assert capture_only and k in (1, 4) and row["status"] == "O4_DUE_UNVERIFIED"
        t.captured.append(k)
        return [dict(status="O4_ARCHIVED", receipt=s.dg(k))]

    monkeypatch.setattr(execution.intake, "_slot", capture)

    def poll():
        series = t.packet()
        return t.run_roles.poll(series, trusted=series["sha256"], copy_pin=t.pin)["days"][0]

    t.step = poll
    assert poll()["pending"] == ["registration"]
    t.clock.now = source.NOW + 1.05
    assert poll()["pending"] == ["observation"]
    t.clock.now = source.NOW + 4
    return t


def test_four_responses(measured):
    t = measured
    assert t.step()["answers"] == {}
    assert t.profiles == [1, 2, 5] and [k for k, *_ in t.starts] == [1, 4, 2, 5]
    assert len({p for _, p, _ in t.starts}) == 1 and len({r for _, _, r in t.starts}) == 4
    assert t.db.plan(t.run)["state"] == "NOT_REQUESTED"
    t.run_roles = replace(t.run_roles)
    t.clock.now = source.NOW + 7300
    t.done.update((2, 1, 4))
    partial = t.step()
    assert set(partial["answers"]) == {"2"} and not t.captured
    t.clock.now = source.NOW + 9900
    assert set(t.step()["answers"]) == {"1", "2"} and t.captured == [1]
    t.done.add(5)
    t.clock.now = source.NOW + 13500
    result = t.step()
    assert result["status"] == "RESPONSES_READY" and len(result["answers"]) == 4
    assert t.step() == result and len(t.starts) == 4 and t.profiles == [1, 2, 5]
    assert all(t.db.job(t.run, k)["state"] == "RETURNED" for k in (1, 4, 2, 5))
    assert not (t.jobs / "complete.json").exists() and not list(t.store.rglob("admitted.json"))


@pytest.mark.parametrize(
    "reason", ["approval", "disabled", "pause", "kill", "foreign", "clock", "profile"]
)
def test_before_start(measured, monkeypatch, reason):
    t = measured
    if reason == "approval":
        t.run_roles = replace(t.run_roles, approval=None)
    if reason == "disabled":
        monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    if reason == "pause":
        (t.other / "PAUSE").touch()
    if reason == "kill":
        monkeypatch.setattr(host, "kill_switch_should_block_trading", lambda: True)
    if reason == "foreign":
        t.run_roles = replace(t.run_roles, handoff=replace(t.handler, read_pin=lambda *_: None))
    if reason == "clock":
        t.clock.now = source.NOW + 3601
    if reason == "profile":
        original = host.call_starter

        def wrong(slot, args, lock):
            original(slot, args, lock)
            p = t.db.root / t.run.session(slot) / "LANE_1/slot.json"
            p.write_text(json.dumps(dict(json.loads(p.read_bytes()), native_instrument_id="other")))

        monkeypatch.setattr(host, "call_starter", wrong)
    with pytest.raises(
        ValueError,
        match="EXECUTION_APPROVAL|VETO|STOP|EXECUTION_CUSTODY|PUBLIC_EXPIRED|PREPARED_SELECTION_CHANGED",
    ):
        t.step()
    assert not t.starts and not (t.jobs / "execution.json").exists()


def test_veto_and_partial_dispatch(measured, monkeypatch):
    t = measured

    def stop_after(*args):
        t.launch(*args)
        t.a.day.stop = True

    monkeypatch.setattr(execution, "_spawn", stop_after)
    with pytest.raises(ValueError, match="VETO"):
        t.step()
    assert [row[0] for row in t.starts] == [1]
    t.a.day.stop = False
    assert t.step()["unstarted"] == [4, 2, 5]
    assert len(t.starts) == 1 and not (t.jobs / "responses.json").exists()


def test_lost_launch_is_not_repeated(measured, monkeypatch):
    t = measured

    def lost(*args):
        if args[1] == 2:
            raise OSError("uncertain")
        t.launch(*args)

    monkeypatch.setattr(execution, "_spawn", lost)
    with pytest.raises(OSError, match="uncertain"):
        t.step()
    assert t.step()["unstarted"] == [5]
    assert [k for k, *_ in t.starts] == [1, 4]
    assert not (t.jobs / "confirmed-observe-2.json").exists()


def test_changed_session_profile_and_approval(measured):
    t = measured
    t.step()
    saved = t.run_roles
    t.run_roles = replace(saved, approval=host.LocalApproval("fixture", "another"))
    with pytest.raises(ValueError, match="EXECUTION_PROFILE|APPROVAL_MISMATCH"):
        t.step()
    t.run_roles = saved
    path = host.profile_path(t.db.root / t.run.session(2))
    path.write_text(json.dumps(dict(json.loads(path.read_bytes()), extra=1)))
    with pytest.raises(ValueError, match="EXECUTION_PROFILE"):
        t.step()
    assert len(t.starts) == 4 and not (t.jobs / "responses.json").exists()


def test_role_cannot_enter_twice(measured, monkeypatch):
    t = measured

    def repeated(*args):
        t.launch(*args)
        with pytest.raises(FileExistsError):
            t.launch(*args)

    monkeypatch.setattr(execution, "_spawn", repeated)
    assert t.step()["answers"] == {}
    assert len(t.starts) == 4 and not list(t.jobs.glob("response-*.json"))


def test_autonomous_timer_and_new_ranking(measured, monkeypatch):
    t = measured

    class Event:
        def clear(self):
            pass

        def wait(self, seconds):
            assert 0 < seconds <= 60
            with execution.intake.exclusive_v1(t.base / "s4-worker.lock"):
                p = t.inputs / "generation.json"
                p.write_text(json.dumps(dict(json.loads(p.read_bytes()), ranking=s.dg("rotation"))))
                t.done.update((1, 2, 4, 5))
                t.clock.now = source.NOW + 13502
            return True

    packet = t.packet()
    state = t.run_roles.drive(packet, trusted=packet["sha256"], copy_pin=t.pin, event=Event())
    assert state["days"][0]["status"] == "RESPONSES_READY"
    assert len(t.starts) == 4 and t.provided == 1
    assert len(set(t.captured)) == 2


def test_same_case_lock_only(tmp_path, monkeypatch):
    monkeypatch.setattr(execution.leases, "_root", lambda: tmp_path / "leases")
    native = "ADA-USDT-SWAP"
    other = "ETH-USDT-SWAP"
    pin = s.dg("one shared study")
    with members.reservation(native, pin) as handles:
        members._held(handles, native, pin)
        with pytest.raises(ValueError, match="STUDY_RESERVATION"):
            members._held(handles, native, s.dg("other"))
        with pytest.raises(ValueError, match="STUDY_DESCRIPTOR"):
            members._held(handles[::-1], native, pin)
        for k in (1, 2, 5):
            with pytest.raises(BlockingIOError):
                with members.session_lease(k, other, tmp_path):
                    pytest.fail()
        with pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
            with members.session_lease(2, native, tmp_path):
                pytest.fail()
        copies = tuple(os.dup(fd) for fd in handles)
    try:
        members._held(copies, native, pin)
    finally:
        for fd in copies:
            os.close(fd)
    with members.session_lease(1, other, tmp_path), members.session_lease(4, native, tmp_path):
        assert execution.leases.active_contracts() == {1: other, 4: native}
    with members.session_lease(2, other, tmp_path):
        with pytest.raises(ValueError, match="STUDY_ROLES_BUSY"):
            with members.reservation(native, pin):
                pytest.fail()
    assert not execution.leases.active_contracts()


def test_process_boundary(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setattr(execution.leases, "_root", lambda: tmp_path / "leases")
    pin = s.dg("study")
    # Exercise descriptor inheritance through the canonical launcher without any slot.
    with members.reservation("ADA-USDT-SWAP", pin) as handles:
        sample = """
import sys
from pathlib import Path
from scripts.ops import offline_schedule_case_v1 as group
group.leases._root=lambda:Path(sys.argv[1])
group._held(tuple(map(int,sys.argv[3:])),"ADA-USDT-SWAP",sys.argv[2])
"""
        subprocess.run(
            [
                str(host.REPO / "scripts/pt"),
                "-B",
                "-c",
                sample,
                str(tmp_path / "leases"),
                pin,
                *map(str, handles),
            ],
            pass_fds=handles,
            check=True,
        )


def test_busy_native_does_not_prepare_replacement(measured):
    t = measured
    with execution.leases.occupy(3, t.raw.scope["native"]):
        with pytest.raises(ValueError, match="EXECUTION_BUSY"):
            t.step()
    assert not t.profiles and not t.starts and not (t.jobs / "execution.json").exists()


def test_no_entry_no_acceptance(measured, monkeypatch):
    t = measured
    monkeypatch.setattr(execution, "_spawn", lambda *_: None)
    assert t.step()["answers"] == {}
    t.done.update((1, 2, 4, 5))
    t.clock.now = source.NOW + 13502
    result = t.step()
    assert result["status"] == "INCOMPLETE_EXECUTION" and result["unresolved"] == [1, 4, 2, 5]
    assert not list(t.jobs.glob("confirmed-observe-*.json")) and not t.starts


def test_missing_paper_does_not_cancel_shadow_deadlines(measured):
    t = measured
    calls = []

    class Timed:
        def clear(self):
            pass

        def wait(self, seconds):
            assert 0 < seconds <= 60
            calls.append(seconds)
            t.done.update((1, 2, 4))
            t.clock.now = source.NOW + {1: 7300, 2: 9900, 3: 13500}[len(calls)]
            return True

    packet = t.packet()
    state = t.run_roles.drive(packet, trusted=packet["sha256"], copy_pin=t.pin, event=Timed())
    day = state["days"][0]
    assert day["status"] == "INCOMPLETE_EXECUTION" and day["unresolved"] == [5]
    assert set(day["answers"]) == {"1", "2", "4"} and set(t.captured) == {1, 4}
    assert len(t.starts) == 4 and not (t.jobs / "responses.json").exists()


def test_no_partial_archive_while_still_held(measured, monkeypatch):
    t = measured
    t.step()
    for k in (1, 4, 2, 5):
        (t.jobs / f"exited-{k}.json").unlink()

    def early(*args):
        pytest.fail("uncompleted manifest read")

    monkeypatch.setattr(host, "read_completion", early)
    with execution.leases.occupy(4, t.raw.scope["native"]):
        state = t.step()
    assert state["status"] == "WAIT_ROLES" and not state["answers"]
    assert len(t.starts) == 4
