"""Funding terms for the prepared Shadow 4 cost context. No settlement here."""

import re
from decimal import Decimal
from math import isfinite

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import _timestamp


class FundingOutsideWindow(ValueError):
    def __init__(self):
        super().__init__("I17_SWAP_FUNDING_OUTSIDE_WINDOW")


def terms(row, native, kind, received, now, *, push=False):
    """Return comparable decimal rates per period. All venue timestamps are ms."""
    if (
        row.get("instId") != native
        or row.get("instType") != kind
        or row.get("method", None if push else "current_period") != "current_period"
    ):
        raise ValueError("SHADOW_SLOT4_FUNDING_IDENTITY")

    def millis(key):
        if not isinstance(row.get(key), str) or not re.fullmatch(r"[1-9][0-9]{12}", row[key]):
            raise ValueError("ZKP_PAPER_EVENT_TIMESTAMP_INVALID")
        return _timestamp(row, key)

    stamp, due = millis("ts"), millis("fundingTime")
    if (
        type(received) not in (int, float)
        or type(now) not in (int, float)
        or not isfinite(received)
        or not isfinite(now)
        or not stamp / 1000 <= received <= now < due / 1000
        or now - stamp / 1000 > 180
        or now - received > 15
    ):
        raise FundingOutsideWindow()
    if push or "prevFundingTime" in row or "nextFundingTime" in row:
        if not (
            "prevFundingTime" in row
            and "nextFundingTime" in row
            and millis("prevFundingTime") <= stamp < due < millis("nextFundingTime")
        ):
            raise ValueError("SHADOW_SLOT4_FUNDING_PERIOD")

    def rate(key):
        raw = row.get(key)
        if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", raw):
            raise ValueError("SHADOW_SLOT4_FUNDING_RATE")
        return Decimal(raw)

    floor, current, cap = map(rate, ("minFundingRate", "fundingRate", "maxFundingRate"))
    if not floor <= min(current, 0) <= max(current, 0) <= cap:
        raise ValueError("SHADOW_SLOT4_FUNDING_BOUNDS")
    return stamp, due, floor, current, cap
