"""Paper 2 only. Record an observation without changing the original fill."""

from .paper_margin_event_v1 import build_event

FIELD = "paper_slot2_capital_v1"
MODEL = "LANE_2_SIMULATED_INITIAL_MARGIN_AT_FILL_V1"


def booking_event(config, account, plan, booking, previous):
    return build_event(config, account, plan, booking, previous, slot=2, model=MODEL)


def record_booking(config, account, plan, booking, previous=None):
    """Attach the observation to the same immutable write. Never veto an original fill."""
    try:
        booking[FIELD] = booking_event(config, account, plan, booking, previous)
    except Exception:
        booking[FIELD] = dict(
            model=MODEL, status="UNAVAILABLE", reason="SLOT2_CAPITAL_UNRECONCILED"
        )
