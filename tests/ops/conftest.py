"""Shared fixtures for tests/ops (PRE_EXTERNAL process-state isolation)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.governance._f1_m9_isolated_caller_v1 import signed_f1_m9 as signed_f1_m9
from tests.ops._current_productive_pre_external_shared_process_state_v1 import (
    reset_current_productive_pre_external_shared_test_process_state_v1,
)
from tests.ops._current_productive_pre_external_test_process_isolation_v1 import (
    establish_current_productive_pre_external_test_process_isolation_v1,
)


@pytest.fixture(scope="module")
def legacy_repo_root() -> Path:
    path = os.environ.get("PEAKTRADE_LEGACY_ATLAS_REPO_ROOT")
    if not path:
        pytest.skip("Historical YAML Atlas tests require PEAKTRADE_LEGACY_ATLAS_REPO_ROOT")
    return Path(path).resolve()


@pytest.fixture(autouse=True)
def _capital_observation_process_isolation_v1():
    """Independent synthetic tests must not inherit another test's account clock.

    Replay/order/content guards stay active throughout each whole test. Only
    process-local test state is cleared at its boundary; no durable store or
    productive replay rule is changed.
    """
    from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_available_for_sizing_base_binding_v1 import (
        clear_current_productive_base_binding_state_v1,
    )
    from src.ops.treasury_phase_2_read_only_reconciliation_v1 import (
        clear_treasury_reconciliation_idempotency_cache_v1,
    )

    clear_current_productive_base_binding_state_v1()
    clear_treasury_reconciliation_idempotency_cache_v1()
    yield
    clear_current_productive_base_binding_state_v1()
    clear_treasury_reconciliation_idempotency_cache_v1()


def _needs_current_productive_pre_external_process_isolation_v1(nodeid: str) -> bool:
    needles = (
        "pre_external",
        "gap_true_01",
        "order_independence",
        "one_shot_enter_e2e",
        "e2e_runtime_handoff",
    )
    return any(needle in nodeid for needle in needles)


@pytest.fixture(autouse=True)
def _f1_m9_ledger_scope():
    from tests.ops._current_productive_f1_m9_durable_seam_fixture_v1 import isolated_ledger_scope

    with isolated_ledger_scope():
        yield


@pytest.fixture(autouse=True)
def _current_productive_pre_external_process_isolation_v1(
    _f1_m9_ledger_scope,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Per-test isolated F1/M9 canonical ledger resolution + G17/F1 test caches."""
    if not _needs_current_productive_pre_external_process_isolation_v1(request.node.nodeid):
        yield
        return

    f1_root = tmp_path / "f1-m9-canonical-isolation"
    establish_current_productive_pre_external_test_process_isolation_v1(
        monkeypatch=monkeypatch,
        f1_root=f1_root,
        reseed_workspace_f1_m9=False,
    )

    yield

    reset_current_productive_pre_external_shared_test_process_state_v1()


@pytest.fixture
def n1_path_reservation(tmp_path, monkeypatch):
    """Park a service descriptor for the offline account without loading a service."""
    import json
    import plistlib
    from src.ops import nonlive_write_paths_v1 as boundary

    home = tmp_path / "offline-account"
    monkeypatch.setattr(boundary, "_account_home", lambda: home)
    live = home / "live"
    descriptor = home / ".config/peak_trade/de.peaktrade.n1-host.v2.plist"
    descriptor.parent.mkdir(parents=True)
    manifest = home / "manifest.json"
    repo = live / "checkout"
    gate = str(live / "projection/state.json")
    roots = {
        key: str(live / key)
        for key in (
            "lane_state_root",
            "lock_root",
            "private_store_root",
            "public_store_root",
            "cap24_productivity_root",
            "f1_m9_ledger_root",
            "occupied_mark_proof_root",
        )
    }
    manifest.write_text(
        json.dumps(
            {
                "schema": "n1_unattended_host_service.v2",
                "repository_root": str(repo),
                "state_root": str(live / "host"),
                "runtime_request_config": {"roots": roots},
                "filegate": {"path": gate, "authority_root": str(live / "authority")},
            }
        )
    )
    descriptor.write_bytes(
        plistlib.dumps(
            {
                "Label": "de.peaktrade.n1-host.v2",
                "WorkingDirectory": str(repo),
                "ProgramArguments": [
                    str(repo / "scripts/pt"),
                    "-m",
                    "src.ops.n1_mac_host_service_v2",
                    "run",
                    "--manifest",
                    str(manifest),
                ],
                "EnvironmentVariables": {
                    "PEAK_KILL_SWITCH_STATE_PATH": gate,
                    "PEAK_FILEGATE_AUTHORITY_ROOT": str(live / "authority"),
                },
            }
        )
    )
    return live
