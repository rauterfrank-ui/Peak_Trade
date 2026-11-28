"""A BTC Demo fill retains its original account scope at the episode consumer."""

from dataclasses import replace

import pytest

from tests.ops.test_btc_testnet_original_occupied_core_v1 import (
    demo_entry as demo_entry,
    entry_send as entry_send,
    no_network as no_network,
    original_testnet_entry as original_testnet_entry,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def test_demo_fill_cannot_bind_a_live_position_episode(original_testnet_entry, tmp_path):
    from src.ops.exit_policy_producer_binding_v1.authenticated_execution_entry_source_v1 import (
        open_position_episode_from_authenticated_execution_v1,
    )
    from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
        PositionEpisodeScopeV1,
    )

    world = original_testnet_entry
    host, context, proof = world["host"], world["context"], world["proof"]
    bound = host.bindings["LANE_3"]
    assert host.execution_environment == "TESTNET"
    assert bound.venue_native_id == "BTC-USD_UM_XPERP-310328"
    scope = PositionEpisodeScopeV1(context.account, "TESTNET")
    head = host.owner.risk_snapshot_v1()["durable_head"]
    args = dict(
        bound=bound,
        lane_id="LANE_3",
        proof_root=world["proof_root"],
        budget_owner_root=host.root / "owner",
        source_session_id=proof.session_id,
        reservation_id=proof.reservation_id,
        revision_ref=proof.revision_ref,
        repository_sha=host.repository_sha,
        writer_session_id=host.session_id,
        config_digest=world["episode"].binding.config_digest,
        mode="create",
    )
    accepted = open_position_episode_from_authenticated_execution_v1(
        **args, account_scope=scope, state_root=tmp_path / "demo-episode"
    )
    assert accepted.identity.episode_id == world["episode"].identity.episode_id
    live_root = tmp_path / "live-episode"
    with pytest.raises(ValueError, match="VENUE_ENTRY_BOUND_SCOPE_MISMATCH"):
        open_position_episode_from_authenticated_execution_v1(
            **args, account_scope=replace(scope, execution_environment="LIVE"), state_root=live_root
        )
    assert not live_root.exists()
    assert host.owner.risk_snapshot_v1()["durable_head"] == head
