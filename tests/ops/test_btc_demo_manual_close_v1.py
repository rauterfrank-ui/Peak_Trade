"""A full, reducing exit is required even if its order already says filled."""

from copy import deepcopy
from decimal import Decimal

import pytest

from src.ops.btc_demo_manual_close_v1 import order_fill, order_paths


def close_sources():
    native = "BTC-USD_UM_XPERP-310328"
    order_path, fill_path = order_paths(native, "42")
    identity = dict(
        ordId="42",
        instId=native,
        instType="FUTURES",
        clOrdId="close42",
        side="buy",
        posSide="net",
        feeCcy="USDC",
    )
    order = dict(
        identity,
        tdMode="cross",
        state="filled",
        reduceOnly="true",
        accFillSz="0.5",
        sz="0.5",
        fee="-0.03",
    )
    fills = [
        dict(identity, tradeId="91", fillSz="0.2", fee="-0.01"),
        dict(identity, tradeId="92", fillSz="0.3", fee="-0.02"),
    ]
    return {order_path: [order], fill_path: fills}, native


def test_manual_exit_requires_all_distinct_partial_fills():
    data, native = close_sources()
    order, fills = order_fill(data, native, "42", "buy", Decimal("0.5"), True)
    assert order["ordId"] == "42" and [f["tradeId"] for f in fills] == ["91", "92"]


@pytest.mark.parametrize(
    "fault", ["opening_buy", "missing_fill", "duplicate_fill", "other_order", "fee_currency"]
)
def test_opening_or_incomplete_close_cannot_settle(fault):
    data, native = close_sources()
    order_path, fill_path = order_paths(native, "42")
    if fault == "opening_buy":
        data[order_path][0]["reduceOnly"] = "false"
    elif fault == "missing_fill":
        data[fill_path].pop()
    elif fault == "duplicate_fill":
        data[fill_path][1] = deepcopy(data[fill_path][0])
    elif fault == "other_order":
        data[fill_path][1]["ordId"] = "43"
    else:
        data[fill_path][1]["feeCcy"] = "BTC"
    with pytest.raises(ValueError, match="SLOT3_MANUAL_CLOSE_"):
        order_fill(data, native, "42", "buy", Decimal("0.5"), True)
