"""Reopen an exhausted N1 allowance after process loss before or after durable booking."""

from contextlib import closing
from functools import partial
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.ops import n1_occupied_net_reversal_host_v2 as host
from src.ops.full_core_live_path_composition_root_v1.current_productive_shared_post_owner_authority_v1 import (
    PostOwnerAuthorityStoreV1,
)
from tests.ops import test_authenticated_net_reversal_booking_v1 as booking
from tests.ops.test_current_productive_shared_post_owner_authority_v1 import _claim_rows

BUDGET_CASE = (
    "tests/ops/test_execution_reconciliation_get_provenance_v1.py::"
    "test_owned_entry_proof_reaches_original_position_episode"
    "[occupied-mark-direct-funded-booked-continuation-budget-None]"
)


def booking_rows(db_path, pending):
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        (payload,) = db.execute("SELECT payload FROM states ORDER BY seq DESC LIMIT 1").fetchone()
    rows = json.loads(payload)["live_net_reversal_bookings"][pending["reservation_id"]]
    return [row for row in rows if row["envelope_digest"] == pending["envelope_digest"]]


class RestartProbe:
    def __init__(self, directory, phase):
        self.path = directory / "restart-fixture.json"
        self.phase = phase
        self.registration = {} if phase == "wait" else json.loads(self.path.read_bytes())
        self.venue = self.registration.get("venue")

    def run(
        self,
        *,
        args,
        root,
        monkeypatch,
        fixtures,
        runs,
        orders,
        authority,
        closes,
        cursor,
        budget_db,
    ):
        receipt = args["state_root"] / "occupied_host_state_v2.json"
        authorization = SimpleNamespace(authority=authority)
        if self.phase == "wait":
            write = host._write

            def interrupt_after_checkpoint(path, state):
                write(path, state)
                if state["status"] != "AWAITING_BOOKING" or not state.get("reconciliation_blocker"):
                    return
                assert state == json.loads(receipt.read_bytes())
                assert "RECONCILIATION_GET_RESPONSE_UNPROVEN" in state["reconciliation_blocker"]
                assert state["attempt"] == 2 and state["cycles_used"] == 1
                assert [r.trace.post_count for r in runs] == [1, 0]
                pending = state["awaiting"]
                assert len(orders) == 1 and orders[0].envelope_digest == pending["envelope_digest"]
                assert not booking_rows(budget_db, pending)
                # Persist offline venue inputs and independent observations only.
                # The next host must load its own checkpoint and original budget store.
                self.path.write_text(
                    json.dumps(
                        {
                            "root": str(root),
                            "gate": state["filegate_path"],
                            "venue": fixtures[-1].data,
                            "closes": list(closes),
                            "pending": pending,
                            "cursor": cursor.read_bytes().hex(),
                            "claims": _claim_rows(authorization),
                            "authority": {
                                "path": str(authority.path),
                                "store_id": authority.store_id,
                                "issuer_id": authority.issuer_id,
                                "verify_key": authority.verify_key.hex(),
                                "checkpoint_path": str(authority.checkpoint_path),
                            },
                        }
                    )
                )
                os.kill(os.getpid(), signal.SIGKILL)

            monkeypatch.setattr(host, "_write", interrupt_after_checkpoint)
            host.run_occupied_n1_net_reversal_host_v2(**args)
            pytest.fail("host did not reach the durable waiting checkpoint")

        before = json.loads(receipt.read_bytes())
        pending = self.registration["pending"]
        witness = self.path.with_name("confirmed-booking.json")
        expected_status = {
            "resume": "AWAITING_BOOKING",
            "interrupt_completion": "AWAITING_BOOKING",
            "recover_completion": "RUNNING",
            "reread": "BOUNDS_EXHAUSTED",
        }
        assert before["status"] == expected_status[self.phase]
        if self.phase != "reread":
            assert before["awaiting"] == pending
        if self.phase in {"resume", "interrupt_completion"}:
            assert not booking_rows(budget_db, pending)
        else:
            (row,) = booking_rows(budget_db, pending)
            if self.phase == "recover_completion" or witness.exists():
                assert row == json.loads(witness.read_bytes())

        writes = []
        write = host._write

        def observe_checkpoint(path, state):
            if state["status"] == "BOUNDS_EXHAUSTED" and self.phase == "interrupt_completion":
                persisted = json.loads(receipt.read_bytes())
                assert persisted["status"] == "RUNNING" and persisted["awaiting"] == pending
                (row,) = booking_rows(budget_db, pending)
                assert row["booking_digest"] == state["last_booking"]["booking_digest"]
                (result,) = runs
                assert (
                    not orders and result.trace.post_count == result.trace.governed_cycle_count == 0
                )
                witness.write_text(json.dumps(row))
                os.kill(os.getpid(), signal.SIGKILL)
            write(path, state)
            writes.append(state["status"])

        monkeypatch.setattr(host, "_write", observe_checkpoint)
        state = host.run_occupied_n1_net_reversal_host_v2(**args)
        assert state == json.loads(receipt.read_bytes())
        assert state["status"] == "BOUNDS_EXHAUSTED" and state["awaiting"] is None
        assert state["cycles_used"] == 1 and state["attempt"] == (4 if witness.exists() else 3)
        (row,) = booking_rows(budget_db, pending)
        assert row["booking_digest"] == state["last_booking"]["booking_digest"]
        if witness.exists():
            assert row == json.loads(witness.read_bytes())
        for key in ("episode_id", "envelope_digest", "reservation_id"):
            assert state["last_booking"][key] == pending[key]
        assert cursor.read_bytes().hex() == self.registration["cursor"]
        assert _claim_rows(authorization) == [tuple(r) for r in self.registration["claims"]]
        assert not orders
        if self.phase != "reread":
            assert writes.count("BOUNDS_EXHAUSTED") == 1
            (result,) = runs
            assert result.trace.governed_cycle_count == result.trace.post_count == 0
            assert (
                result.trace.extra["startup_account_bound"]
                and result.trace.pretrade_truth_refreshed
            )
            if self.phase == "resume":
                assert any("/fills" in url and "after=" in url for url in fixtures[-1].calls)
        else:
            assert not writes and not runs and state == before


def worker(directory, phase):
    def forbid_network(event, args):
        if event.startswith("socket."):
            raise AssertionError(event)

    sys.addaudithook(forbid_network)
    probe = RestartProbe(directory, phase)
    if phase == "wait":
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                booking,
                "_assert_n1_continuation_v2",
                partial(booking._assert_n1_continuation_v2, restart_probe=probe),
            )
            return pytest.main(
                [
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "--basetemp",
                    str(directory / "initial"),
                    BUDGET_CASE,
                ]
            )

    from tests.ops._current_productive_pre_external_test_process_isolation_v1 import (
        establish_current_productive_pre_external_test_process_isolation_v1,
    )

    registration = probe.registration
    root = Path(registration["root"])
    data = json.loads((root / "net-reversal-test-input.json").read_bytes())
    config = json.loads((root / "host-manifest-v2.json").read_bytes())["runtime_request_config"]
    f1_root = Path(config["roots"]["f1_m9_ledger_root"])
    key = registration["authority"]
    store = PostOwnerAuthorityStoreV1(
        **{
            **key,
            "path": Path(key["path"]),
            "checkpoint_path": Path(key["checkpoint_path"]),
            "verify_key": bytes.fromhex(key["verify_key"]),
        }
    )
    assert f1_root.is_relative_to(directory)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PEAK_KILL_SWITCH_STATE_PATH", registration["gate"])
        establish_current_productive_pre_external_test_process_isolation_v1(
            monkeypatch=patch, f1_root=f1_root, reseed_workspace_f1_m9=False
        )
        booking._assert_n1_continuation_v2(
            root,
            patch,
            data,
            booking.BoundInstrumentV1(**data["bound"]),
            registration["closes"],
            SimpleNamespace(authority=store),
            None,
            crash=False,
            end_budget=True,
            restart_probe=probe,
        )
    return 0


def test_exhausted_budget_reopens_after_waiting_for_the_original_booking(tmp_path):
    run_phases(tmp_path, ("wait", "resume", "reread"))


def test_exhausted_budget_reopens_after_booking_before_host_completion(tmp_path):
    run_phases(tmp_path, ("wait", "interrupt_completion", "recover_completion", "reread"))


def run_phases(tmp_path, phases):
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    if env.get("GITHUB_ACTIONS") == "true":
        env.update(PT_RUNTIME_MODE="provisioned", PT_PROVISIONED_PYTHON=sys.executable)
    for phase in phases:
        result = subprocess.run(
            [
                str(root / "scripts/pt"),
                "-B",
                "-m",
                "tests.ops.test_n1_exhausted_budget_process_restart_v1",
                str(tmp_path.resolve()),
                phase,
            ],
            cwd=root,
            env=env,
            timeout=60,
            capture_output=True,
            text=True,
        )
        assert result.returncode == (
            -signal.SIGKILL if phase in {"wait", "interrupt_completion"} else 0
        ), (
            phase,
            result.stdout,
            result.stderr,
        )


if __name__ == "__main__":
    raise SystemExit(worker(Path(sys.argv[1]), sys.argv[2]))
