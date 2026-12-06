"""Regression cases for the Slot 3 Demo delivery contract BTC-USD_UM-270326."""

from decimal import Decimal
from threading import Barrier

import pytest

from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.slot3_demo_card_market_v1 import _demo_quote_adv
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    no_network as no_network,
    runtime_case as runtime_case,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared as prepared


def test_btc_daily_quote_turnover():
    # Final OKX Demo candles for Dec 5 and Nov 17 (independent one-day windows).
    rows = [
        [
            "1796428800000",
            "45385",
            "45821.6",
            "41535.2",
            "42960.7",
            "3309287747.5",
            "330901.18",
            "14481044470.345525",
            "1",
        ],
        ["1794873600000", "60868.9", "60868.9", "60868.9", "60868.9", "0.1", "0", "0.608689", "1"],
    ]
    for row in rows:
        midnight = int(row[0]) // 1000 + 86400
        assert _demo_quote_adv({"data": rows}, now=midnight, days=1) == Decimal(row[7])
    with pytest.raises(ValueError, match="IDENTITY_INVALID"):
        _demo_quote_adv({"data": rows + rows[-1:]}, now=midnight, days=1)


@pytest.mark.parametrize("elapsed", [5, 5.001])
def test_btc_flat_inventory_concurrent_and_fresh(runtime_case, prepared, monkeypatch, elapsed):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    account = runtime.config["account_identity"]
    prepared["account_identity"] = account
    pin = prepared["fixed_pin"]
    pin["receipt"]["account"] = account
    pin["receipt_digest"] = digest(pin["receipt"])
    runtime.bound = configured_demo_bound_v1(prepared)
    assert runtime.bound.venue_native_id == "BTC-USD_UM-270326"

    response = venue.response
    # Balance and positions must overlap, as must the two distinct grid queries.
    groups = {path: Barrier(2, timeout=3) for path in ("baseline", "bots")}
    started = venue.clock
    finished = False

    def read(path, query):
        nonlocal finished
        if path in {"/api/v5/account/balance", "/api/v5/account/positions"}:
            groups["baseline"].wait()
        if path == "/api/v5/tradingBot/grid/orders-algo-pending":
            groups["bots"].wait()
        if path.endswith("/fills"):
            finished = True
        return response(path, query)

    monkeypatch.setattr(venue, "response", read)
    monkeypatch.setattr(runtime, "clock", lambda: started + (elapsed if finished else 0))
    before = len(venue.calls)
    if elapsed > 5:
        with pytest.raises(ValueError, match="HOST_BUDGET_PRIVATE_SNAPSHOT_STALE"):
            runtime._require_flat_inventory_v1()
    else:
        runtime._require_flat_inventory_v1()
    calls = venue.calls[before:]
    assert calls[0] == ("GET", "/api/v5/account/config")
    assert len(set(calls)) == len(calls) == 20
    assert all(method == "GET" for method, _ in calls)
