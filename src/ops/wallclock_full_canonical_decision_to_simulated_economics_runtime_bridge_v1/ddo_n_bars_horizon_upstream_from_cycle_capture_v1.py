"""Resolve DDO N_BARS horizon decision_event from same-cycle capture (optional).

Observation-only. Does not alter cycle decisions. Explicit injection wins.
"""

from __future__ import annotations

from typing import Any, Final, Mapping

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.learning.deterministic_decision_outcome_v0.captured_decision_event_v1 import (
    resolve_decision_event_from_capture_binding_v1,
)

BINDING_ID: Final[str] = (
    "peak_trade.ops.wallclock_bridge.ddo_n_bars_horizon_upstream_from_cycle_capture_v1"
)
EXTERNAL_EFFECT_AUTHORIZED: Final[bool] = False


def maybe_bind_ddo_n_bars_horizon_decision_from_cycle_capture_v1(
    state: Any,
    *,
    correlation_id: str,
    cycle_id: str | None = None,
) -> dict[str, Any] | None:
    """Fill ``ddo_n_bars_horizon_decision_event`` when not explicitly injected."""
    existing = getattr(state, "ddo_n_bars_horizon_decision_event", None)
    if existing is not None:
        return None
    binding = getattr(state, "ddo_capture_binding", None)
    if not isinstance(binding, DdoCaptureBindingV0):
        return None
    resolved = resolve_decision_event_from_capture_binding_v1(
        binding, correlation_id=correlation_id, cycle_id=cycle_id
    )
    if resolved is None:
        return None
    state.ddo_n_bars_horizon_decision_event = resolved
    return {
        "ok": True,
        "binding_id": BINDING_ID,
        "decision_event_ref": resolved.get("record_id"),
        "source": "cycle_capture_binding",
        "external_effect_authorized": EXTERNAL_EFFECT_AUTHORIZED,
    }
