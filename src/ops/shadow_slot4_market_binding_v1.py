"""Read-only session identity for the two independent Shadow 4 public transports."""

from hashlib import sha256
import json
import re


def valid_session(session):
    return bool(
        isinstance(session, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", session)
        and (
            not session.lower().startswith("scheduled-")
            or re.fullmatch(r"scheduled-[1-9][0-9]*-s4", session)
        )
    )


def profile_bytes(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("SLOT4_MARKET_PROFILE_REDIRECTED")
    return path.read_bytes()


def profile_digest(bound):
    """N5 reference alone omits the prepared position marker. Pin both."""
    slot = bound.assignment
    instrument = slot.instrument
    if not (
        slot.global_assignment
        and slot.lane_id == "LANE_4"
        and valid_session(bound.session)
        and slot.prepared_slot4_session == bound.session
        and slot.independent_shadow_session is None
        and slot.selection.repository_sha == bound.revision
        and slot.selection.venue_native_id
        == bound.instrument.native_id
        == instrument.venue_native_inst_id
        and instrument.canonical_instrument_id == bound.instrument.canonical_id
        and instrument.instrument_type == bound.instrument.instrument_type
    ):
        raise ValueError("SLOT4_MARKET_SESSION_INVALID")
    raw = profile_bytes(bound.path)
    cfg = json.loads(raw)
    if not (
        cfg.get("surface") == "SHADOW"
        and cfg.get("lane") == "LANE_4"
        and cfg.get("authority") == "NONE"
        and cfg.get("session_id") == bound.session
        and cfg.get("native_instrument_id") == bound.instrument.native_id
        and cfg.get("canonical_instrument_id") == bound.instrument.canonical_id
        and cfg.get("slot4_position_binding")
        == dict(session_id=bound.session, assignment=slot.reference())
    ):
        raise ValueError("SLOT4_MARKET_PROFILE_CHANGED")
    return sha256(raw).hexdigest()
