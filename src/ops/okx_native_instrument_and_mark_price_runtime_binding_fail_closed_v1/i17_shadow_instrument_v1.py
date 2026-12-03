"""The exact instrument scopes of the existing I17 observation path."""

from collections.abc import Sequence
from dataclasses import replace

from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.constants_v1 import (
    CANONICAL_INSTRUMENT_ID,
)
from .instrument_scope_v1 import I17ShadowInstrumentV1


ETH_I17 = I17ShadowInstrumentV1(CANONICAL_INSTRUMENT_ID, CANONICAL_INSTRUMENT_ID, "ETH")
SOPH_I17 = I17ShadowInstrumentV1(
    "okx_eea:linear_dated_future:SOPH:USD:USD:soph-usd_um_xperp-310912",
    "SOPH-USD_UM_XPERP-310912",
    "SOPH",
    "LANE_2",
)
SOPH_I17_ARCHIVED_SLOT5 = replace(SOPH_I17, lane_id="LANE_5")


# Supported observation contracts. Actual occupancy is read separately from N5.
RANKED_SWAP_SCOPES = tuple(
    I17ShadowInstrumentV1(
        f"okx_eea:linear_perpetual:{base}:USDT:USDT:{base.lower()}-usdt-swap",
        f"{base}-USDT-SWAP",
        base,
        lane,
        "SWAP",
        "USDT",
        "linear_perpetual",
    )
    for base, lane in (
        ("UP", "LANE_1"),
        ("PIEVERSE", "LANE_4"),
        ("OL", "LANE_4"),
        ("CSOPSKHYNIX2L", "LANE_4"),
    )
)


def require_i17_shadow_instrument_v1(allowlist: Sequence[str]) -> I17ShadowInstrumentV1:
    for instrument in (ETH_I17, SOPH_I17, *RANKED_SWAP_SCOPES):
        if tuple(allowlist) == (instrument.native_id,):
            return instrument
    raise ValueError("I17_SHADOW_INSTRUMENT_SCOPE_MISMATCH")


def recorded_i17_shadow_instrument_v1(
    allowlist: Sequence[str], lane_id: str | None
) -> I17ShadowInstrumentV1:
    """Resolve the slot recorded in the original archive, including older sessions."""
    current = require_i17_shadow_instrument_v1(allowlist)
    if current == SOPH_I17 and lane_id == SOPH_I17_ARCHIVED_SLOT5.lane_id:
        return SOPH_I17_ARCHIVED_SLOT5
    if lane_id != current.lane_id:
        raise ValueError("I17_SHADOW_INSTRUMENT_SCOPE_MISMATCH")
    return current


def swap_queries_v1(native, underlying, *, instrument_type="SWAP"):
    exact = {"instId": native, "instType": instrument_type}
    return {
        "index": ("/api/v5/market/index-tickers", {"instId": underlying}),
        "funding": ("/api/v5/public/funding-rate", {"instId": native}),
        "oi": ("/api/v5/public/open-interest", exact),
        "ticker": ("/api/v5/market/ticker", {"instId": native}),
        "book": ("/api/v5/market/books", {"instId": native, "sz": "5"}),
        "mark": ("/api/v5/public/mark-price", exact),
    }


RANKED_CARD_NATIVE_IDS = frozenset({"UP-USDT-SWAP", "PIEVERSE-USDT-SWAP"})


SLOT4_SUCCESSOR_CARD_NATIVE_ID = "CSOPSKHYNIX2L-USDT-SWAP"


def requires_ranked_shadow_card_v1(native, ranked_entry, ranked_swap_observation):
    slot = getattr(ranked_entry, "assignment", None)
    if getattr(slot, "global_assignment", False):
        if slot.lane_id not in ("LANE_1", "LANE_4") or native != slot.selection.venue_native_id:
            raise ValueError("SHADOW_CARD_SLOT_MISMATCH")
        return True
    if native in RANKED_CARD_NATIVE_IDS:
        return True
    if native != SLOT4_SUCCESSOR_CARD_NATIVE_ID:
        return False
    # Without the ranked handoff the host cannot establish which generation owns the mark.
    if ranked_entry is None:
        return ranked_swap_observation is not None
    return (
        ranked_entry.assignment.lane_id == "LANE_4"
        and ranked_entry.assignment.predecessor is not None
    )


def ranked_card_window_queries_v1(native, *, assignment=None):
    if getattr(assignment, "global_assignment", False):
        if (
            assignment.lane_id not in ("LANE_1", "LANE_4")
            or assignment.selection.venue_native_id != native
        ):
            raise ValueError("SHADOW_CARD_SLOT_MISMATCH")
    elif native not in RANKED_CARD_NATIVE_IDS and native != SLOT4_SUCCESSOR_CARD_NATIVE_ID:
        return {}
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
        mark_history_get_query_v1,
    )

    return {
        "trade-candles": (
            "/api/v5/market/candles",
            {"instId": native, "bar": "1m", "limit": "105"},
        ),
        "mark-candles": (
            "/api/v5/market/history-mark-price-candles",
            mark_history_get_query_v1(venue_native_id=native),
        ),
    }
