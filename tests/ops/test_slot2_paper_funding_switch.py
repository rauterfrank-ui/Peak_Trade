"""Slot 2 only. Recheck a settlement packet immediately or after its book expires."""

from decimal import Decimal

import pytest

from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
    ZkpPaperContinuationV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import RankedPaperSlotV1
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import C1, REPO, _against_position, _market


@pytest.mark.parametrize("expired", [False, True])
@pytest.mark.parametrize(
    ("direction", "side", "order"), [(1, "long", "SELL"), (-1, "short", "BUY")]
)
def test_slot2_switch_on_settlement_packet_after_readback(
    tmp_path, direction, side, order, expired
):
    slot = RankedPaperSlotV1(
        "LANE_2",
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )
    root = tmp_path.resolve() / "slot2-settlement"
    args = dict(root=root, repo=REPO, revision="f" * 40, slot=slot)

    def packet(step, **kwargs):
        return _market(step, slot=slot, direction=direction, funding_cut=C1 + 120, **kwargs)

    def readback():
        return ZkpPaperContinuationV1(**args, resume_slot2=True)

    def apply(host, market, delay=0.01):
        return host.step_v1(market, clock=lambda: market.observed_unix + delay)

    opening = ZkpPaperEntryV1(**args, initial_market=packet(0), duration=7200)
    for i in range(7):
        first = apply(opening, packet(i))
        if first["status"] == "FIRST_FILL_BOOKED":
            break
    assert first["status"] == "FIRST_FILL_BOOKED"
    host = readback()
    assert host.episode.identity.position_side == side
    assert apply(host, packet(28, price=packet(i + 1).mark))["status"] == "WAIT"
    before = read_occupied_scope_mark_snapshot_v1(host.cursor_root)
    switch_price = _against_position(host.cursor_root, direction)
    incomplete = packet(29, price=switch_price, depth=1000, settled_rate="")
    assert apply(host, incomplete)["status"] == "FUNDING_WAIT"
    assert not host.accounting.funding_events
    assert read_occupied_scope_mark_snapshot_v1(host.cursor_root) == before

    complete = packet(30, price=switch_price, depth=1000, settled_rate="0.0012")
    receipt = apply(host, complete)
    assert receipt["status"] == "FUNDING_BOOKED"
    assert receipt["terms"]["episode_id"] == first["episode_id"]
    assert receipt["terms"]["position_side"] == side
    assert Decimal(receipt["amount_usdt"]) * direction < 0
    assert len(host.fills) == 1
    assert read_occupied_scope_mark_snapshot_v1(host.cursor_root) == before

    resumed = readback()
    assert resumed.last_funding == receipt
    execution = complete
    if expired:
        # A stale price at the decision must not even advance the occupied scope.
        early = apply(resumed, complete, delay=6)
        assert early["status"] == "BLOCKED"
        assert early["reason"] == "PAPER_PRICE_EXPIRED_AT_CONTINUATION"
        assert read_occupied_scope_mark_snapshot_v1(resumed.cursor_root) == before
        assert len(resumed.fills) == len(resumed.accounting.funding_events) == 1
        resumed = readback()
        assert resumed.last_funding == receipt

        # Advance time only once the original switch has been persisted. Funding
        # and index checks still see a fresh packet, the simulated fill does not.
        def expire_at_fill():
            scope = read_occupied_scope_mark_snapshot_v1(resumed.cursor_root)
            pending_id = scope["mark"].get("pending_reversal_episode_id")
            return complete.observed_unix + (6 if pending_id == first["episode_id"] else 0.01)

        denied = resumed.step_v1(complete, clock=expire_at_fill)
        assert denied["status"] == "REVERSAL_BLOCKED"
        assert "ZKP_PAPER_MARKET_EXPIRED_AT_FILL" in denied["reason_codes"]
        assert len(resumed.fills) == 1
        pending = read_occupied_scope_mark_snapshot_v1(resumed.cursor_root)
        assert pending["mark"]["pending_reversal_episode_id"] == first["episode_id"]
        resumed = readback()
        # The spread/age gate may have cleared after a rebound. A pending
        # signal cannot fill simply because the new book is executable.
        bounce = packet(
            32,
            price=Decimal(str(before["snapshot"]["running_reference"]["reference_price_r_t"])),
            depth=1000,
            settled_rate="0.0012",
        )
        refused = apply(resumed, bounce)
        assert refused["reason"] == "PAPER_RETRY_SWITCH_REVERSED"
        assert not resumed.retry_review["confirmed"]
        assert not list((root / "reversals").glob("*.json"))
        assert read_occupied_scope_mark_snapshot_v1(resumed.cursor_root) == pending
        resumed = readback()
        execution = packet(34, price=switch_price, depth=1000, settled_rate="0.0012")
    reversal = apply(resumed, execution, delay=0.09)
    assert reversal["fill"]["event_time_unix"] == execution.observed_unix + 0.09
    assert reversal["status"] == "NET_REVERSAL_BOOKED"
    assert reversal["previous_episode_id"] == first["episode_id"]
    assert reversal["episode_id"] != first["episode_id"]
    assert reversal["fill"]["side"] == order
    assert reversal["accounting"]["funding_pnl"] == receipt["amount_usdt"]
    assert reversal["orders_sent"] == reversal["permits_created"] == 0
    scope = read_occupied_scope_mark_snapshot_v1(resumed.cursor_root)
    assert scope["mark"]["event_unix"] == complete.market_event_unix
    assert scope["mark"]["switch_condition_met"]
    if expired:
        assert scope["digest"] == pending["digest"]
        assert resumed.retry_review["confirmed"]
        assert resumed.confirmed_ns > 0
    assert scope["mark"]["position_episode_id"] == first["episode_id"]

    again = readback()
    assert apply(again, execution, delay=0.12)["status"] == "WAITING_FOR_NEW_MARK"
    assert again.last_receipt == reversal
    assert len(again.fills) == 2
    assert len(again.accounting.funding_events) == 1
    assert again.episode.identity.episode_id == reversal["episode_id"]
