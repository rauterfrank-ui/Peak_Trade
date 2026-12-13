"""Slot 3 suppresses only position age in TESTNET, including after recovery."""

from dataclasses import replace

import pytest

from tests.ops.test_position_episode_exit_continuity_v1 import (
    _cycle,
    _identity,
    _natural_entry,
    _open,
)


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize(
    "lane,environment,age_enabled,kill",
    [
        ("LANE_3", "TESTNET", False, False),
        ("LANE_3", "TESTNET", False, True),
        ("LANE_3", "LIVE", True, False),
        ("LANE_3", "INTERNAL_SIMULATED_EXECUTION", True, False),
        ("LANE_2", "TESTNET", True, False),
    ],
)
def test_age_at_actual_exit_consumer_after_reload(
    tmp_path, direction, lane, environment, age_enabled, kill
):
    base = _identity(direction)
    scope = replace(base.account_scope, execution_environment=environment)
    identity = replace(base, lane_id=lane, account_scope=scope)
    core = tmp_path / "core"
    cursor = _natural_entry(core, direction)
    root = tmp_path / "episode"
    original = _open(root, direction, identity=identity)
    assert original.binding.position_age_exit_enabled is age_enabled

    episode = _open(root, direction, mode="recover", identity=identity)
    assert episode.binding.entry_event_time == original.binding.entry_event_time
    assert episode.binding.time_exit_max_hold_seconds == 3600.0
    assert episode.binding.position_age_exit_enabled is age_enabled
    # Entry at step 2. At step 63 the position is 61 minutes old.
    result = _cycle(
        core,
        direction=direction,
        step=63,
        incoming=cursor,
        occupied=True,
        explicit_killstate_active=kill,
        position_episode_binding=episode,
        position_episode_scope=scope,
    )
    assert result.replay_pass == "true", result.fail_reasons
    signal = episode.binding.last_bundle["time_exit"]
    assert signal["triggered"] is age_enabled
    if age_enabled:
        assert result.replay.intermediate.entry_exit_decision.exit_class.value == "time_exit"
    else:
        assert signal["reason_code"] == "position_age_exit_disabled"
        if kill:
            assert result.decision_outcome == "exit"
            assert episode.binding.pending_exit_class == "safety_exit"
        else:
            assert result.decision_outcome != "exit"
            assert not episode.binding.pending_exit_identity
