"""Slot 4 owns its connection even with indistinguishable exchange data."""

from contextvars import Context
import json

import pytest

from scripts.ops import slot4_shadow_v1
from src.ops import ranked_shadow_ws_v1 as protocol
from src.ops import shadow_slot1_ws_v1 as one, shadow_slot4_ws_v1 as four
from src.ops.shadow_slot1_capture_deadline_v1 import RankedShadowCapture
from tests.ops.test_shadow_slot1_ws_v1 import Feed, scope


def prepared():
    bound = scope("LANE_4")
    bound.assignment.independent_shadow_session = None
    bound.assignment.prepared_slot4_session = bound.session
    return bound


def test_isolated_connections_same_native_session_and_connection_id(monkeypatch):
    first, fourth = scope(), prepared()
    monkeypatch.setattr(one, "ranked_shadow_scope_v1", lambda: first)
    monkeypatch.setattr(four, "ranked_shadow_scope_v1", lambda: fourth)
    feeds = [Feed(), Feed()]

    def begin(owner, bound, feed):
        client = owner.current_stream()
        assert protocol.current_stream() is client
        client.connect = lambda: feed
        client.clock = lambda: 1.1
        client.bind_inventory(
            dict(code="0", data=[dict(instId=client.native, instType="SWAP", uly=client.index_id)])
        )
        client.start(bound.assignment, bound.session)
        return client

    def send(client, feed, ts):
        for channel, row in (
            (protocol.BOOK, dict(bids=[["0.99", "1"]], asks=[["1.01", "2"]])),
            (protocol.INDEX, dict(idxPx="1.02")),
            (protocol.TICKER, dict(instType="SWAP", vol24h="123")),
            (protocol.MARK, dict(instType="SWAP", markPx="1")),
        ):
            native = client.target(channel)
            feed.queue.put(
                json.dumps(
                    dict(
                        arg=dict(instId=native, channel=channel),
                        data=[dict(row, instId=native, ts=str(ts))],
                    )
                )
            )

    ctx = Context()
    second_scope = four.slot4_ws_scope(fourth, True)
    with one.slot1_ws_scope(first, True):
        with pytest.raises(ValueError):
            with four.slot4_ws_scope(fourth, True):
                pytest.fail("overlapping context")
        left = begin(one, first, feeds[0])
        ctx.run(second_scope.__enter__)
        try:
            right = ctx.run(begin, four, fourth, feeds[1])
            assert one.current_stream() is left and four.current_stream() is None
            assert ctx.run(one.current_stream) is None and ctx.run(four.current_stream) is right
            assert left.generation != right.generation and left.history is not right.history
            send(left, feeds[0], 1000)
            a = left.take(RankedShadowCapture())
            assert right.pair is None
            send(right, feeds[1], 1000)
            with pytest.raises(ValueError):
                right.take(RankedShadowCapture())
            b = right.take(RankedShadowCapture(fourth.session))
            assert left.connection == right.connection == "one"
            assert left.sock is not right.sock and left.thread is not right.thread
            for key, channel in protocol.CHANNELS.items():
                assert a[key].body == b[key].body
                for foreign, client, peer, owner in (
                    (a[key], right, left, four),
                    (b[key], left, right, one),
                ):
                    with pytest.raises(ValueError):
                        client.receipt(foreign)
                    with pytest.raises(ValueError):
                        owner.verify_push(
                            peer.receipt(foreign),
                            foreign.body,
                            channel,
                            client.target(channel),
                            client.bound.session,
                        )
            feeds[1].abort()
            right.thread.join(timeout=2)
            with pytest.raises(ValueError, match="SLOT4_WS_DISCONNECTED"):
                right.check()
            send(left, feeds[0], 1050)
            assert left.take(RankedShadowCapture())["mark"].event_ms == 1050
        finally:
            ctx.run(second_scope.__exit__, None, None, None)
    assert all(f.closed for f in feeds)
    assert protocol.current_stream() is ctx.run(protocol.current_stream) is None


@pytest.mark.parametrize("lane", ["LANE_1", "LANE_2", "LANE_3", "LANE_4", "LANE_5"])
def test_foreign_or_unprepared_slot_before_socket(lane):
    with pytest.raises(ValueError):
        four.Slot4Stream(scope(lane))
    with pytest.raises(ValueError):
        four.require_slot4(scope(lane))
    bound = prepared()
    bound.assignment.prepared_slot4_session = "other"
    with pytest.raises(ValueError):
        four.Slot4Stream(bound)


def test_no_http_only_replay_for_socket(tmp_path):
    root = tmp_path / "unused"
    with pytest.raises(ValueError, match="SLOT4_WS_RESTART_REPLAY_UNSUPPORTED"):
        slot4_shadow_v1.start(
            root,
            {},
            duration=7200,
            operator="test",
            approval="test",
            websocket=True,
            with_restart=True,
        )
    assert not root.exists()
