"""Branch B only. Original independent Shadow 1 sessions."""

from scripts.ops.shadow_capital_history_v1 import ShadowCapitalHistory
from src.ops.shadow_slot1_capital_v1 import FIELD, MODEL, ShadowSlot1Capital


class Slot1CapitalHistory(ShadowCapitalHistory):
    slot = 1
    field = FIELD
    model = MODEL
    marker = "independent_shadow_session"
    guard = "ORIGINAL_ONLY"

    def _book(self, manifest):
        return ShadowSlot1Capital(manifest["n5_assignment"])
