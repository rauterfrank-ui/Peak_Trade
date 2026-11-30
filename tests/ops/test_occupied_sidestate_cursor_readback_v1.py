"""Occupied offline MV2 cycles resume the same confirmation progress from disk."""

from dataclasses import replace
from unittest.mock import patch

import pytest

from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_master_v2_runtime_cycle_v1 as host,
    current_productive_sidestate_confirmation_cursor_v1 as store,
)
from tests.ops.test_current_productive_master_v2_ddo_learning_capture_join_v1 import _cycle_kwargs
from trading.master_v2.deterministic_scope_event_generator_v1 import ScopeCandidateKind
from trading.master_v2.double_play_state import SideState


@pytest.mark.parametrize(
    "position,side_state,candidate",
    [
        (host.ExistingPositionSide.LONG, SideState.LONG_ACTIVE, ScopeCandidateKind.UPSCOPE),
        (host.ExistingPositionSide.SHORT, SideState.SHORT_ACTIVE, ScopeCandidateKind.DOWNSCOPE),
    ],
)
def test_occupied_cycle_after_cursor_readback(tmp_path, position, side_state, candidate):
    inputs = _cycle_kwargs(cycle_id="restore-check", tmp_path=tmp_path)
    inputs.pop("ddo_durable_evidence_ledger_path")
    seed = host.run_current_productive_master_v2_runtime_cycle_v1(**inputs).outgoing_cursor
    progress = replace(seed.scope_confirmation, candidate_kind=candidate, candidate_count=1)
    cursor = replace(seed, side_state=side_state, scope_confirmation=progress)
    store.persist_current_productive_sidestate_confirmation_cursor_v1(cursor, store_root=tmp_path)
    loaded = store.load_current_productive_sidestate_confirmation_cursor_v1(tmp_path)
    assert loaded == cursor.to_dict()

    inputs.update(
        cycle_id="next-occupied-cycle",
        venue_flat=False,
        existing_position_side=position,
        observed_unix=inputs["observed_unix"] + 60,
        last_finalized_event_ts_unix=inputs["last_finalized_event_ts_unix"] + 60,
    )
    outcomes = []
    for incoming in (cursor, loaded):
        with patch.object(
            host,
            "build_integrated_offline_replay_input_v1",
            wraps=host.build_integrated_offline_replay_input_v1,
        ) as build:
            result = host.run_current_productive_master_v2_runtime_cycle_v1(
                **inputs, incoming_cursor=incoming
            )
        build.assert_called_once()
        assert build.call_args.kwargs["scope_confirmation_state"] == progress
        assert build.call_args.kwargs["side_state"] is side_state
        assert result.cursor_restore_status == "restored"
        assert result.decision_outcome == "hold"
        assert result.outgoing_cursor.side_state is side_state
        outcomes.append((result.input_digest, result.outgoing_cursor.to_dict()))
    assert outcomes[0] == outcomes[1]
