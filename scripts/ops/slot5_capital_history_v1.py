"""Paper 5 validation. Check the original pre-fill rule against the sealed profile."""

from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    IndependentSlot5PaperV1,
)
from scripts.ops.paper_capital_history_v1 import PaperCapitalHistory
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest
from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_capital_v1 import (
    FIELD,
    MODEL,
    RULE_DIGEST,
    RULE_FIELD,
    booking_event,
)


class Slot5CapitalHistory(PaperCapitalHistory):
    slot = 5
    field = FIELD
    model = MODEL
    guard = "INDEPENDENT_FROZEN_RULE"
    booking_event = staticmethod(booking_event)

    def _verify_scope(self, profile, archive, session):
        cfg = archive.profile["ranked_config"]
        require(
            isinstance(archive.slot, IndependentSlot5PaperV1)
            and cfg.get("independent_slot5_session") == cfg["session_id"] == session
            and archive.read("paper-profile.json") == archive.profile
            and archive.profile.get(RULE_FIELD) == RULE_DIGEST == digest(profile)
            and archive.opening[FIELD].get("rule_digest") == RULE_DIGEST,
            "B_SLOT5_FROZEN_RULE_OR_SESSION_MISMATCH",
        )
