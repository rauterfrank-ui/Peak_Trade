"""Prepared Shadow 4 session. Replaying a verified prefix rebuilds its own account."""

from src.ops.shadow_sizing_hold_v1 import ShadowSizingHold
from src.ops.ranked_shadow_slot4_scope_recovery_v1 import logical_cycle

FIELD = "shadow_slot4_capital_v1"
MODEL = "LANE_4_SIMULATED_SIZING_HOLD_V1"


class ShadowSlot4Capital(ShadowSizingHold):
    lane = "LANE_4"
    model = MODEL
    error = "SLOT4_CAPITAL_UNRECONCILED"

    def advance(self, cycle):
        if (
            not self.session
            or "independent_shadow_session" in self.assignment
            or "shadow_slot1_capital_v1" in cycle
        ):
            raise ValueError(self.error)
        if cycle.get("fill") and cycle.get("ranked_shadow_first_purchase"):
            if (
                cycle["ranked_shadow_first_purchase"]["entry"]["slot4_position_session"]
                != self.session
            ):
                raise ValueError(self.error)
        # Replayed Cap24 pointers have a new local path. Bind the verified content.
        return super().advance(logical_cycle(cycle))
