"""I02. A content digest never grants operating permissions to research data."""

from collections.abc import Mapping
from typing import Any

_DENIED = (
    "write_live_config",
    "increase_risk",
    "increase_leverage",
    "fund",
    "submit_order",
    "arm",
    "enable",
    "create_confirm_token",
    "use_confirm_token",
    "authorize_canary",
    "promote_to_live",
    "mutate_live_config",
    "promote",
)
_ROLES = (
    "learning",
    "meta_learning",
    "search",
    "comparison_ssot",
    "robustness_suite",
    "champion_challenger",
    "research_loop",
    "portfolio_learning",
    "reality_gap",
    "regime_aware_evaluation",
)
_FALSE_FIELDS = (
    frozenset(f"{role}_can_{right}" for role in _ROLES for right in _DENIED)
    | {f"{role}_has_runtime_authority" for role in _ROLES}
    | {
        "reality_gap_store_has_runtime_authority",
        "autonomous_champion_swap",
        "autonomous_promotion",
        "productive_config_mutation",
        "learning_may_autonomously_replace_core_logic",
        "search_can_replace_productive_champion",
        "search_can_write_testnet_config",
        "search_can_autonomously_replace_core_logic",
    }
)
_TRUE_FIELDS = ("self_learning_not_self_authorizing", "self_learning_self_authorizing_separation")


def require_offline_permissions(
    payload: Mapping[str, Any], role: str, error: type[ValueError]
) -> None:
    """Full records require explicit negatives. Zero and missing values are not proof."""
    _require_negative_fields(payload, role, error)
    reject_permission_claims(payload, error)


def _require_negative_fields(
    payload: Mapping[str, Any], role: str, error: type[ValueError]
) -> None:
    for right in _DENIED:
        key = f"{role}_can_{right}"
        if payload.get(key) is not False:
            raise error(f"{key} must be false")
    if payload.get(f"{role}_has_runtime_authority") is not False:
        raise error(f"{role}_has_runtime_authority must be false")
    if payload.get("self_learning_self_authorizing_separation") is not True:
        raise error("self_learning_self_authorizing_separation must be true")
    if payload.get("runtime_authority_impact") != "NONE":
        raise error("runtime_authority_impact must be NONE")


def reject_permission_claims(value: Any, error: type[ValueError]) -> None:
    """Partial research packets may omit fields, but cannot grant a nested or foreign role."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "meta_learning_record":
                if not isinstance(item, Mapping):
                    raise error("Invalid meta_learning_record")
                _require_negative_fields(item, "meta_learning", error)
            if key in _FALSE_FIELDS and item is not False:
                raise error(f"{key} must be false")
            if key in _TRUE_FIELDS and item is not True:
                raise error(f"{key} must be true")
            if key in ("promotion_authority", "runtime_authority_impact") and item != "NONE":
                raise error(f"{key} must be NONE")
            if isinstance(item, (Mapping, list, tuple)):
                reject_permission_claims(item, error)
    elif isinstance(value, (list, tuple)):
        for item in value:
            reject_permission_claims(item, error)
