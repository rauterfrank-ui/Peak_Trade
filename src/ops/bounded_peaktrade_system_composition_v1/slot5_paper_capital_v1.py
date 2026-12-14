"""Paper 5 only. Record an observation without changing the original fill."""

from .paper_margin_event_v1 import build_event

FIELD = "paper_slot5_capital_v1"
MODEL = "LANE_5_SIMULATED_INITIAL_MARGIN_AT_FILL_V1"

# Digest of the reviewed validation profile, excluding only its synthetic example.
RULE_DIGEST = "141ae7212adccbc48d9b822331d487d83f8eba73cc615a0d6b32fbade41ebb1d"
RULE_FIELD = "paper_slot5_capital_rule_v1"


def booking_event(config, account, plan, booking, previous):
    if (
        not config["session_id"]
        or config.get("independent_slot5_session") != config["session_id"]
        or "paper_slot2_capital_v1" in booking
        or (previous is not None and previous.get("rule_digest") != RULE_DIGEST)
    ):
        raise ValueError("SLOT5_CAPITAL_SCOPE")
    return build_event(
        config, account, plan, booking, previous, slot=5, model=MODEL, rule=RULE_DIGEST
    )


def record_booking(config, account, plan, booking, previous=None):
    """Attach the observation to the same immutable write. Never veto an original fill."""
    try:
        booking[FIELD] = booking_event(config, account, plan, booking, previous)
    except Exception:
        booking[FIELD] = dict(
            model=MODEL, status="UNAVAILABLE", reason="SLOT5_CAPITAL_UNRECONCILED"
        )
