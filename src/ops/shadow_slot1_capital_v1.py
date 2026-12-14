"""Independent Shadow 1 model. Each session owns a fresh account."""

from src.ops.shadow_sizing_hold_v1 import ShadowSizingHold

FIELD = "shadow_slot1_capital_v1"
MODEL = "LANE_1_SIMULATED_SIZING_HOLD_V1"


class ShadowSlot1Capital(ShadowSizingHold):
    lane = "LANE_1"
    model = MODEL
    error = "SLOT1_CAPITAL_UNRECONCILED"

    def __init__(self, assignment):
        super().__init__(assignment, assignment["independent_shadow_session"])
