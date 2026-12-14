"""Paper 2 calibration. No Paper 5 state or validation records."""

from scripts.ops.paper_capital_history_v1 import PaperCapitalHistory
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_capital_v1 import (
    FIELD,
    MODEL,
    booking_event,
)
from scripts.ops.scheduled_test_slots_v1.journal import require


class Slot2CapitalHistory(PaperCapitalHistory):
    slot = 2
    field = FIELD
    model = MODEL
    guard = "CLOSE_OPEN_ONE_FILL"
    booking_event = staticmethod(booking_event)

    def _verify_scope(self, profile, archive, session):
        require(
            "independent_slot5_session" not in archive.profile["ranked_config"],
            "B_SLOT2_FOREIGN_SESSION",
        )
