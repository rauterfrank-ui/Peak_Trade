"""Offline cross-generation restarts. No activation, private reads or exchange writes."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.ops import independent_slot_selection_v1 as selection
from scripts.ops import slot4_shadow_v1 as four
from scripts.ops import run_btc_demo_bounded_host_v1 as demo
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.shadow_slot1_single_run_v1 import controller as one
from src.ops import independent_slot_occupancy_v1 as leases
from src.ops.independent_slot_occupancy_v1 import occupy, active_contracts
from tests.ops.test_scheduled_test_slots_v1 import approved as approved, env as env

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.mark.parametrize("slot", range(1, 6))
def test_unique_contract_not_coin_and_same_slot_is_exclusive(slot):
    other = slot % 5 + 1
    assert active_contracts() == {}
    with occupy(slot, "FOGO-USDT-SWAP"):
        with pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
            with occupy(other, "fogo-usdt-swap"):
                pytest.fail()
        with pytest.raises(ValueError, match="SLOT_ALREADY_RUNNING"):
            with occupy(slot, "ME-USDT-SWAP"):
                pytest.fail()
        with occupy(other, "FOGO-USD_UM-270326"):
            assert len(active_contracts()) == 2
        assert active_contracts() == {slot: "FOGO-USDT-SWAP"}
    assert not active_contracts()
    with occupy(other, "FOGO-USDT-SWAP"):
        assert active_contracts() == {other: "FOGO-USDT-SWAP"}


def test_child_retains_claim_and_failure_does_not_leave_stale_owner():
    with pytest.raises(RuntimeError):
        with occupy(4, "ME-USDT-SWAP") as handle:
            copy = os.dup(handle)
            raise RuntimeError("parent exit")
    try:
        assert active_contracts() == {4: "ME-USDT-SWAP"}
    finally:
        os.close(copy)
    assert not active_contracts()


def test_simultaneous_starts_have_exactly_one_winner():
    ready = Barrier(5, timeout=10)
    finish = Barrier(5, timeout=10)

    def run(slot):
        ready.wait()
        try:
            with occupy(slot, "FOGO-USDT-SWAP"):
                finish.wait()
                return True
        except ValueError as exc:
            assert str(exc) == "SLOT_INSTRUMENT_ALREADY_RUNNING"
            finish.wait()
            return False

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(run, range(1, 6))) == 1
    assert active_contracts() == {}


def test_active_corruption_and_redirect_are_never_free(tmp_path):
    with occupy(1, "ME-USDT-SWAP"):
        (leases._root() / "1").write_bytes(b"{}")
        with pytest.raises(ValueError, match="RECORD_INVALID"):
            active_contracts()
    (leases._root() / "2").symlink_to(tmp_path / "unused")
    with pytest.raises(ValueError, match="N1_TEST_WRITE_ALIAS"):
        active_contracts()


@pytest.mark.parametrize("slot,other", [(1, 2), (2, 3), (4, 5), (5, 1)])
def test_host_republishes_checked_assignment_without_extending_expiry(env, approved, slot, other):
    roots = approved.sources(env.j)
    original = host.selection(env.run, slot, roots)
    first = host.read_ranked_run_slot_v1(original)
    with occupy(other, original["native_instrument_id"]):
        cfg = host.selection(env.run, slot, roots)
        assert cfg == host.selection(env.run, slot, roots)
        assert cfg["lane"] == original["lane"] and cfg["session_id"] == original["session_id"]
        assert cfg["native_instrument_id"] != original["native_instrument_id"]
        assert cfg["n5_source"]["topology_root"] != original["n5_source"]["topology_root"]
        bound = host.read_ranked_run_slot_v1(cfg)
        assert bound.selection.valid_until == first.selection.valid_until
        assert bound.selection.ranking_integrity_digest == first.selection.ranking_integrity_digest
        with pytest.raises(ValueError, match="OUTSIDE_SELECTION_WINDOW"):
            selection.available_config(original, now=env.clock.now + 10000)
    assert original == host.selection(env.run, slot, roots)


def test_two_restarts_get_distinct_free_choices(env, approved):
    roots = approved.sources(env.j)
    original = {s: host.selection(env.run, s, roots)["native_instrument_id"] for s in (1, 2, 4, 5)}
    with occupy(2, original[1]), occupy(5, original[4]), occupy(3, "ADA-USDT-SWAP"):
        new = {s: host.selection(env.run, s, roots)["native_instrument_id"] for s in (4, 1)}
        assert set(new.values()) == {original[2], original[5]}
        with occupy(1, new[1]), occupy(4, new[4]):
            assert len(set(active_contracts().values())) == 5


def test_slot1_prepare_then_conflict_before_dispatch(env, approved, monkeypatch):
    cfg = host.selection(env.run, 1, approved.sources(env.j))
    source = env.folder / "one.json"
    source.write_text(json.dumps(cfg))
    monkeypatch.setattr(selection, "time", env.clock)
    with occupy(2, cfg["native_instrument_id"]):
        one.prepare_folder(env.folder / "one", source, "one")
        control = one.Slot1Control(env.folder / "one")
        assert control.prep["instrument"] != cfg["native_instrument_id"]
    invoke = Mock(side_effect=AssertionError)
    monkeypatch.setattr(one, "invoke", invoke)
    with (
        occupy(3, control.prep["instrument"]),
        pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"),
    ):
        control.start("operator", "owner")
    invoke.assert_not_called()
    assert not control.state.exists()


def test_slot4_never_silently_changes_a_bound_digest(env, approved, monkeypatch):
    roots = approved.sources(env.j)
    cfg = host.selection(env.run, 4, roots)
    root = env.folder / env.run.session(4)
    monkeypatch.setattr(four, "time", env.clock.time)
    with (
        occupy(2, cfg["native_instrument_id"]),
        pytest.raises(ValueError, match="PUBLICATION_CHANGED"),
    ):
        four.start(
            root,
            roots,
            duration=7200,
            operator="operator",
            approval="owner",
            expected_config_digest=host.canonical_digest_v1(cfg),
        )
    assert not root.exists()


def test_demo_conflict_before_signer(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(dict(testnet_root=str(tmp_path / "demo"), session_id="demo")))
    start = SimpleNamespace(validate_v1=Mock())
    signer = Mock(side_effect=AssertionError)
    monkeypatch.setattr(demo, "macos_demo_signer_v1", signer)
    monkeypatch.setattr(demo, "prepare_btc_demo_host_v1", Mock())
    monkeypatch.setattr(demo, "BtcDemoHostStartV1", SimpleNamespace(from_record_v1=lambda _: start))
    monkeypatch.setattr(
        demo, "configured_demo_bound_v1", lambda _: SimpleNamespace(venue_native_id="BTC-USDT-SWAP")
    )
    with occupy(4, "BTC-USDT-SWAP"), pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
        demo.main(["--run", "--config", str(config), "--operator-start", str(config)])
    signer.assert_not_called()


def test_five_independent_processes_restart_one_at_a_time(n1_path_reservation):
    from contextlib import ExitStack
    import selectors
    import subprocess

    code = """
import sys
from pathlib import Path
from src.ops import nonlive_write_paths_v1 as boundary
from src.ops.independent_slot_occupancy_v1 import occupy
boundary._account_home = lambda: Path(sys.argv[1])
with occupy(int(sys.argv[2]), sys.argv[3]):
    print("READY", flush=True)
    sys.stdin.readline()
"""
    contracts = {n: f"TEST{n}-USDT-SWAP" for n in range(1, 6)}
    with ExitStack() as cleanup:

        def start(n):
            args = [str(n1_path_reservation.parent), str(n), contracts[n]]
            proc = subprocess.Popen(
                [str(host.REPO / "scripts/pt"), "-B", "-c", code, *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            cleanup.callback(proc.communicate, timeout=10)
            with selectors.DefaultSelector() as ready:
                ready.register(proc.stdout, selectors.EVENT_READ)
                assert ready.select(15) and proc.stdout.readline().strip() == "READY"
            return proc

        workers = {n: start(n) for n in contracts}
        assert active_contracts() == contracts
        for n in contracts:
            stopped = workers.pop(n)
            stopped.stdin.write("\n")
            stopped.stdin.flush()
            assert stopped.wait(timeout=10) == 0
            assert active_contracts() == {i: contracts[i] for i in workers}
            with pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
                with occupy(n, contracts[next(iter(workers))]):
                    pytest.fail()
            workers[n] = start(n)
            assert all(p.poll() is None for p in workers.values())
            assert active_contracts() == contracts
    assert not active_contracts()


def test_other_process_owns_contract_until_crash(n1_path_reservation):
    import subprocess
    import selectors

    code = """
import sys
from pathlib import Path
from src.ops import nonlive_write_paths_v1 as boundary
from src.ops.independent_slot_occupancy_v1 import occupy
boundary._account_home=lambda:Path(sys.argv[1])
with occupy(2,'FOGO-USDT-SWAP'):
    print("READY",flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen(
        [str(host.REPO / "scripts/pt"), "-B", "-c", code, str(n1_path_reservation.parent)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as worker:
        try:
            with selectors.DefaultSelector() as ready:
                ready.register(worker.stdout, selectors.EVENT_READ)
                assert ready.select(15) and worker.stdout.readline().strip() == "READY"
            with pytest.raises(ValueError, match="INSTRUMENT_ALREADY_RUNNING"):
                with occupy(1, "FOGO-USDT-SWAP"):
                    pytest.fail()
        finally:
            worker.kill()
            worker.wait(timeout=10)
    with occupy(1, "FOGO-USDT-SWAP"):
        assert active_contracts() == {1: "FOGO-USDT-SWAP"}


def test_slot3_nomination_includes_actual_foreign_ownership(env, approved, monkeypatch):
    from contextlib import nullcontext
    import sys
    from scripts.ops import inspect_slot3_demo_nomination_v1 as nominate

    roots = approved.sources(env.j)
    cfg = env.folder / "dummy.json"
    cfg.write_text("{}")
    args = [
        "nominate",
        "--demo-config",
        str(cfg),
        "--features",
        str(cfg),
        "--revision",
        env.run.sha,
    ]
    for key, path in roots.items():
        args += ["--" + key.removesuffix("_root"), str(path)]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(
        nominate,
        "validate_btc_demo_host_config_v1",
        lambda _: dict(account_identity="dummy", entry_budget_policy_path=str(cfg)),
    )
    monkeypatch.setattr(nominate, "macos_demo_signer_v1", lambda _: nullcontext())
    for name in (
        "btc_demo_entry_reader_v1",
        "FullCoreProductiveReadOnlyGetTransportV1",
        "load_slot_entry_budget_v1",
    ):
        monkeypatch.setattr(nominate, name, Mock())

    class Done(Exception):
        pass

    inspect = Mock(side_effect=Done)
    monkeypatch.setattr(nominate, "nominate_slot3_demo_contract_v1", inspect)
    with pytest.raises(Done):
        nominate.main()
    before = inspect.call_args.kwargs["occupied"]
    with occupy(1, "ADA-USDT-SWAP"), pytest.raises(Done):
        nominate.main()
    after = inspect.call_args.kwargs["occupied"]
    assert len(before) == 4 and len(after) == 5 and before < after


def test_empty_reserve_fails_without_relaxing_ranking():
    rank = dict(
        snapshot_state="VALID",
        ranked_candidates=[
            dict(
                rank=i,
                canonical_instrument_id=str(i),
                venue_native_id=f"N{i}",
                eligibility_status="ELIGIBLE" if i != 2 else "INELIGIBLE",
            )
            for i in range(1, 22)
        ],
    )
    assert selection._replacement(rank, ["1"], 1, {2: "N1"}) == "3"
    for row in rank["ranked_candidates"][1:20]:
        row["eligibility_status"] = "INELIGIBLE"
    with pytest.raises(ValueError, match="NO_FREE_RANKED"):
        selection._replacement(rank, ["1"], 1, {2: "N1"})


@pytest.mark.parametrize("lane", [2, 5])
def test_prepared_paper_start_rechecks_before_collecting_or_writing(
    env, approved, monkeypatch, capsys, lane
):
    from tests.ops import test_slot2_paper_preparation_v1 as two
    from tests.ops import test_slot5_paper_preparation_v1 as five
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    case_module = two if lane == 2 else five
    env.j.enqueue(env.run)
    case = case_module.preparation_inputs(env, approved, monkeypatch)
    env.j.change(
        env.run,
        lane,
        "QUEUED",
        "PREPARING",
        binding=dict(
            config=case.cfg,
            scope=host.SCOPE,
            local_approval=host.approval_digest(approved, env.run, lane),
        ),
    )
    case.mode = "fresh"
    assert case.prepare() == 0
    monkeypatch.setattr(driver, "time", case.clock.time)
    monkeypatch.setattr(
        driver, "subprocess", SimpleNamespace(check_output=lambda *a, **kw: env.run.sha)
    )
    capsys.readouterr()
    capture = Mock(side_effect=AssertionError)
    monkeypatch.setattr(driver, "_capture", capture)
    with occupy(1, case.cfg["native_instrument_id"]), pytest.raises(SystemExit) as exc:
        case_module.solo.main(["start", "--run-root", str(case.root), "--duration-seconds", "7200"])
    assert exc.value.code == 2 and "SLOT_INSTRUMENT_ALREADY_RUNNING" in capsys.readouterr().err
    capture.assert_not_called()
    assert not case.root.exists() and not case.root.with_name(case.root.name + "-inputs").exists()


@pytest.mark.parametrize("lane", [2, 5])
def test_paper_binds_replacement_before_opening_account(env, approved, monkeypatch, lane):
    from scripts.ops import slot2_paper_v1 as two, slot5_paper_v1 as five

    cli = two if lane == 2 else five
    monkeypatch.setattr(cli, "inspect_code_provenance_v1", lambda _: env.clean)
    monkeypatch.setattr(cli.entry, "time", env.clock.time)
    roots = approved.sources(env.j)
    cfg = host.selection(env.run, lane, roots)
    target = env.folder / f"paper-{lane}"
    args = ["prepare", "--run-root", str(target)]
    for key, path in roots.items():
        args += ["--" + key.replace("_", "-"), str(path)]
    bind = Mock(return_value=target)
    monkeypatch.setattr(cli.entry, "_bind_verified_paper_entry", bind)
    # No scheduler, other process or aggregate launch required.
    assert not active_contracts()
    assert cli.main(args) == 0
    assert bind.call_args.args[0]["native_instrument_id"] == cfg["native_instrument_id"]
    bind.reset_mock()
    with occupy(1, cfg["native_instrument_id"]):
        expected = host.selection(env.run, lane, roots)
        assert cli.main(args) == 0
        bound, assignment, slot, admission = bind.call_args.args
        assert admission.reference() == assignment.reference()
        assert bound["native_instrument_id"] == expected["native_instrument_id"] == slot.native_id
        assert bound["native_instrument_id"] != cfg["native_instrument_id"]
        assert bound["paper_entry_admission"]["occupancy"] == assignment.reference()


def test_shadow_worker_holds_claim_before_dispatch(env, approved, monkeypatch):
    roots = approved.sources(env.j)
    cfg = host.selection(env.run, 4, roots)
    root = env.folder / env.run.session(4)
    monkeypatch.setattr(four, "time", env.clock.time)

    def inspect(root, profile, *args):
        lease = args[-1]
        assert os.fstat(lease).st_ino == (leases._root() / "4").stat().st_ino
        assert active_contracts()[4] == profile["native_instrument_id"]
        assert profile["native_instrument_id"] != cfg["native_instrument_id"]
        return 0

    monkeypatch.setattr(four, "_observe", inspect)
    with occupy(2, cfg["native_instrument_id"]):
        expected = host.selection(env.run, 4, roots)
        assert (
            four.start(
                root,
                roots,
                duration=7200,
                operator="operator",
                approval="owner",
                expected_config_digest=host.canonical_digest_v1(expected),
            )
            == 0
        )
        assert set(active_contracts()) == {2}
