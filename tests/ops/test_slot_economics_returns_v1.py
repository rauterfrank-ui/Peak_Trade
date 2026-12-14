import pytest
from scripts.ops.slot_economics_returns_v1 import ShadowReturns


def observe(reader, slot, kind, t, realized, floating, *, cash_gap=0):
    state = dict(
        positions={},
        cash=100 + realized + cash_gap,
        realized_pnl=realized,
        cumulative_fees=0,
        cumulative_funding=0,
        unrealized_pnl=floating,
        equity=100 + realized + floating + cash_gap,
    )
    reader.observe(
        dict(
            session_id="test",
            instrument_id="i",
            fill=None if kind == "HOLD" else dict(quote_currency="USD"),
            shadow_decision_timing=dict(decision_cycle_ts_unix=t),
            portfolio_snapshot=dict(
                state=state,
                params=dict(linear_futures_collateral=True, initial_equity=100),
                model_digest="m",
            ),
        ),
        dict(lane=f"LANE_{slot}", kind=kind, after_contracts=0 if kind == "CLOSE" else 1),
    )


def test_flat_gap_is_part_of_session_but_open_successor_is_separate():
    slot = 1
    reader = ShadowReturns(slot, 0)
    assert reader.result["reason"] == "NO_FILL"
    observe(reader, slot, "ENTRY", 100, 0, 0)
    assert reader.result["marked"]["time_adjusted"]["reason"] == "ZERO_ELAPSED_TIME"
    observe(reader, slot, "CLOSE", 200, 1, 0)
    assert reader.result["executable"] == reader.result["closed_prefix"]
    observe(reader, slot, "REENTRY", 380, 1, -1)
    observe(reader, slot, "HOLD", 400, 1, -2)
    assert reader.result["closed_prefix"]["net_quote"] == "1"
    assert reader.result["marked"]["net_quote"] == "-1"
    assert reader.result["marked"]["elapsed_seconds"] == "300"
    assert reader.result["session_to_last_mark"]["elapsed_seconds"] == "400"
    assert reader.result["executable"]["status"] == "UNAVAILABLE"


def test_shadow_unexplained_flow_and_foreign_slot():
    reader = ShadowReturns(1, 0)
    observe(reader, 1, "ENTRY", 1, 0, 0, cash_gap=1)
    observe(reader, 1, "HOLD", 2, 0, 0)
    assert reader.result["reason"] == "UNRECONCILED_CASH"
    with pytest.raises(ValueError, match="LANE"):
        observe(ShadowReturns(1, 0), 4, "ENTRY", 1, 0, 0)
    for slot in (2, 3, 4, 5):
        with pytest.raises(ValueError, match="SCOPE"):
            ShadowReturns(slot, 0)
