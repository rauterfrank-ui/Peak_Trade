"""Clean-checkout F1/M9 durable bootstrap (no pre-existing runtime/governance)."""

from __future__ import annotations

from tests.ops._current_productive_reconciliation_admission_test_helpers_v1 import (
    non_productive_test_master_v2_reconciliation_admission_v1,
)

from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    build_provenance_from_governed_synthetic_close_mark_and_index_v1,
)


from pathlib import Path

import pytest

from src.governance.f1_m9_productive_apply_durable_ledger_paths_v1 import (
    resolve_canonical_f1_m9_productive_apply_ledger_paths_v1,
    resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_f1_m9_canonical_durable_bootstrap_v1 import (
    ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    run_current_productive_master_v2_runtime_cycle_v1,
)
from trading.master_v2.double_play_entry_exit_policy_v0 import ExistingPositionSide
from tests.ops.test_current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    _bound,
    _mark_payload,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated_canonical_f1_m9_ledgers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect canonical ledger paths to tmp (simulates clean checkout)."""
    ledger_root = tmp_path / "f1_m9_scoped_owner_productive_apply_v1"
    ledger_root.mkdir(parents=True)
    apply_path = ledger_root / "apply_ledger.jsonl"
    rev_path = ledger_root / "revocation_ledger.jsonl"
    threshold_path = ledger_root / "threshold_value_authorization_ledger.jsonl"
    threshold_rev_path = ledger_root / "threshold_value_authorization_revocation_ledger.jsonl"

    from src.governance.f1_m9_productive_apply_ledger_v1 import F1M9ProductiveApplyLedgerPathsV1
    from src.governance.f1_m9_threshold_value_authorization_ledger_v1 import (
        F1M9ThresholdValueAuthorizationLedgerPathsV1,
    )

    apply_paths = F1M9ProductiveApplyLedgerPathsV1(
        apply_ledger_path=apply_path,
        revocation_ledger_path=rev_path,
    )
    threshold_paths = F1M9ThresholdValueAuthorizationLedgerPathsV1(
        threshold_ledger_path=threshold_path,
        threshold_revocation_ledger_path=threshold_rev_path,
    )

    def _apply_resolve(*, repo_root: Path | None = None):
        _ = repo_root
        return apply_paths

    def _threshold_resolve(*, repo_root: Path | None = None):
        _ = repo_root
        return threshold_paths

    monkeypatch.setattr(
        "src.governance.f1_m9_productive_apply_durable_ledger_paths_v1."
        "resolve_canonical_f1_m9_productive_apply_ledger_paths_v1",
        _apply_resolve,
    )
    monkeypatch.setattr(
        "src.governance.f1_m9_productive_apply_durable_ledger_paths_v1."
        "resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1",
        _threshold_resolve,
    )
    return apply_paths, threshold_paths


def test_clean_checkout_bootstrap_materializes_seam_and_idempotent_restart(
    signed_f1_m9,
    tmp_path: Path,
    isolated_canonical_f1_m9_ledgers: tuple[object, object],
) -> None:
    apply_paths, threshold_paths = isolated_canonical_f1_m9_ledgers
    assert not apply_paths.apply_ledger_path.exists()

    bootstrap = ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1(
        repo_root=REPO_ROOT,
        apply_ledger_paths=apply_paths,
        threshold_ledger_paths=threshold_paths,
    )
    assert bootstrap.status == "BOOTSTRAP_COMPLETE"
    assert apply_paths.apply_ledger_path.is_file()

    bootstrap_again = ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1(
        repo_root=REPO_ROOT,
        apply_ledger_paths=apply_paths,
        threshold_ledger_paths=threshold_paths,
    )
    assert bootstrap_again.status == "ALREADY_MATERIALIZED"

    mark_payload = _mark_payload()
    latest_open_ms = max(int(row[0]) for row in mark_payload["data"])
    observed_ms = latest_open_ms + 61_000
    g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=tmp_path / "g17",
        bound_instrument=_bound(),
        mark_candles_payload=mark_payload,
        receive_or_capture_timestamp=str(observed_ms),
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
        REQUIRED_CANDIDATE_FINALIZED_CLOSES,
    )

    closes = tuple(100.0 + i * 0.01 for i in range(REQUIRED_CANDIDATE_FINALIZED_CLOSES))
    last = float(closes[-1])
    index_px = last * 0.995
    bound = _bound()
    ledger_kw = {
        "f1_m9_productive_apply_ledger_paths": apply_paths,
        "f1_m9_threshold_ledger_paths": threshold_paths,
    }
    cold = run_current_productive_master_v2_runtime_cycle_v1(
        bound_instrument=bound,
        cycle_id="clean-checkout-cold",
        observed_unix=observed_ms / 1000,
        mark_px=last,
        index_px=index_px,
        bid_px=last - 0.5,
        ask_px=last + 0.5,
        volume=12_345.0,
        open_interest=1_000.0,
        funding_rate=0.0001,
        finalized_closes=closes,
        last_finalized_event_ts_unix=latest_open_ms / 1000,
        venue_flat=True,
        existing_position_side=ExistingPositionSide.NONE,
        g17_typed_vol_producer=g17.producer,
        **ledger_kw,
        canonical_price_provenance=build_provenance_from_governed_synthetic_close_mark_and_index_v1(
            venue_native_id=str(bound.venue_native_id or bound.instrument_id),
            mark_px=float(last),
            index_px=float(index_px),
        ),
        master_v2_reconciliation_admission=non_productive_test_master_v2_reconciliation_admission_v1(
            bound=bound
        ),
    )
    assert cold.input_blocker == ""
    assert cold.outgoing_cursor is not None

    warm = run_current_productive_master_v2_runtime_cycle_v1(
        bound_instrument=bound,
        cycle_id="clean-checkout-restart",
        observed_unix=observed_ms / 1000 + 60,
        mark_px=last,
        index_px=index_px,
        bid_px=last - 0.5,
        ask_px=last + 0.5,
        volume=12_345.0,
        open_interest=1_000.0,
        funding_rate=0.0001,
        finalized_closes=closes,
        last_finalized_event_ts_unix=latest_open_ms / 1000 + 60,
        venue_flat=True,
        existing_position_side=ExistingPositionSide.NONE,
        incoming_cursor=cold.outgoing_cursor,
        g17_typed_vol_producer=g17.producer,
        **ledger_kw,
        canonical_price_provenance=build_provenance_from_governed_synthetic_close_mark_and_index_v1(
            venue_native_id=str(bound.venue_native_id or bound.instrument_id),
            mark_px=float(last),
            index_px=float(index_px),
        ),
        master_v2_reconciliation_admission=non_productive_test_master_v2_reconciliation_admission_v1(
            bound=bound
        ),
    )
    assert warm.cursor_restore_status == "restored"
    assert warm.outgoing_cursor is not None
    assert warm.outgoing_cursor.trading_epoch == cold.outgoing_cursor.trading_epoch + 1


def test_canonical_paths_resolve_without_local_runtime_artifacts(tmp_path: Path) -> None:
    from src.governance.f1_m9_productive_apply_execution_boundary_v1 import DECISION_CONFIG

    decision = tmp_path / DECISION_CONFIG
    decision.parent.mkdir(parents=True)
    decision.write_bytes((REPO_ROOT / DECISION_CONFIG).read_bytes())
    paths = resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(repo_root=tmp_path)
    assert not paths.apply_ledger_path.exists()


def test_unsigned_bootstrap_does_not_initialize_ledgers(isolated_canonical_f1_m9_ledgers):
    applies, thresholds = isolated_canonical_f1_m9_ledgers
    result = ensure_canonical_f1_m9_runtime_applied_seam_materialized_v1(
        repo_root=REPO_ROOT,
        apply_ledger_paths=applies,
        threshold_ledger_paths=thresholds,
    )
    assert result.status == "REJECTED"
    assert result.blocking_reasons == ("F1_M9_CALLER_KEY_UNBOUND",)
    assert not result.seam_available
    assert not list(applies.apply_ledger_path.parent.iterdir())
