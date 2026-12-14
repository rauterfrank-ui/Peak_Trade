"""Isolated WebSocket owner for Shadow 4."""

from contextvars import ContextVar
from src.ops import ranked_shadow_ws_v1 as protocol
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_scope_v1,
)

_ACTIVE = ContextVar("shadow4_public_stream", default=None)


class Slot4Stream(protocol.ShadowStream):
    number = 4
    lane = "LANE_4"

    @staticmethod
    def scope():
        return ranked_shadow_scope_v1()

    @staticmethod
    def session_matches(slot, session):
        return slot.prepared_slot4_session == session and slot.independent_shadow_session is None


def require_slot4(bound):
    if (
        bound is None
        or bound.assignment.lane_id != "LANE_4"
        or not bound.assignment.global_assignment
        or not bound.session
        or not Slot4Stream.session_matches(bound.assignment, bound.session)
    ):
        raise ValueError("SLOT4_WS_PREPARED_SESSION_REQUIRED")
    protocol.require_ws_environment()


def slot4_ws_scope(bound, enabled):
    return protocol.stream_scope(Slot4Stream, _ACTIVE, bound, enabled)


def current_stream():
    return _ACTIVE.get()


def verify_tick(root, tick, session):
    if session.get("lane_id") != Slot4Stream.lane:
        raise ValueError("SLOT4_WS_FOREIGN_SESSION")
    return protocol.verify_tick(root, tick, session)


def verify_push(receipt, raw, channel, native, session):
    return protocol.verify_push(receipt, raw, channel, native, session, lane=Slot4Stream.lane)
