"""GVEF contract for the two selections and their common reference on 400 closes."""

from math import isfinite

from .domain_result_binding_v1 import EvaluationBindingError

WINDOW_KIND = "offline_selection_window"
WINDOW_SCHEMA = "gvef_offline_selection_window.v1"
WINDOW_CLAIM = "MODELED_NET_PNL_ON_ONE_SUBSEQUENT_400_MINUTE_WINDOW"
WINDOW_ROLES = {"panel_selection": 95, "single_selection": 75, "reference": 100}


def window_differences_v1(arms):
    if set(arms) != set(WINDOW_ROLES):
        raise EvaluationBindingError("WINDOW_REQUIRES_TWO_SELECTIONS_AND_REFERENCE")
    for role, slow in WINDOW_ROLES.items():
        arm = arms[role]
        if arm["parameters"] != {"fast_window": 10, "slow_window": slow} or not isfinite(
            arm["net_pnl_usdt"]
        ):
            raise EvaluationBindingError("WINDOW_ARM_MISMATCH")
    panel = arms["panel_selection"]["net_pnl_usdt"]
    return {
        "panel_minus_single_usdt": panel - arms["single_selection"]["net_pnl_usdt"],
        "panel_minus_reference_usdt": panel - arms["reference"]["net_pnl_usdt"],
    }
