"""Isolated WebSocket owner for Shadow 1."""

from contextvars import ContextVar
from src.ops import ranked_shadow_ws_v1 as protocol
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_scope_v1,
)

from src.ops.ranked_shadow_ws_v1 import (
    MARK as MARK,
    BOOK as BOOK,
    INDEX as INDEX,
    TICKER as TICKER,
    CHANNELS as CHANNELS,
    HISTORY_LIMIT as HISTORY_LIMIT,
    EEA_PUBLIC_WS_BASE as EEA_PUBLIC_WS_BASE,
    Push as Push,
    require_ws_environment as require_ws_environment,
    _connect as _connect,
    _ack as _ack,
    _timestamp as _timestamp,
)

_ACTIVE = ContextVar("shadow1_public_stream", default=None)


class Slot1Stream(protocol.ShadowStream):
    number = 1
    lane = "LANE_1"

    @staticmethod
    def scope():
        return ranked_shadow_scope_v1()

    @staticmethod
    def session_matches(slot, session):
        return slot.independent_shadow_session == session and slot.prepared_slot4_session is None


def slot1_ws_scope(bound, enabled):
    return protocol.stream_scope(Slot1Stream, _ACTIVE, bound, enabled)


def current_stream():
    return _ACTIVE.get()


def verify_tick(root, tick, session):
    if session.get("lane_id") != Slot1Stream.lane:
        raise ValueError("SLOT1_WS_FOREIGN_SESSION")
    return protocol.verify_tick(root, tick, session)


def verify_push(receipt, raw, channel, native, session):
    return protocol.verify_push(receipt, raw, channel, native, session, lane=Slot1Stream.lane)
