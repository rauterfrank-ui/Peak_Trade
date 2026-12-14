"""Isolated simulation account returns in B. No trade or learning authority."""

from decimal import Decimal as D

import pytest

from scripts.ops.slot_economics_returns_v1 import ShadowReturns, paper_returns


def paper(slot):
    return dict(
        currency="USDT",
        realized="2",
        fees="0.2",
        funding_signed="-0.5",
        net="1.3",
        fills=[
            dict(fill_id="a", fee="0.1", fill_event_at_utc="1970-01-01T00:01:00.125000Z"),
            dict(fill_id="b", fill_event_at_utc="1970-01-01T00:31:00.125000Z"),
        ],
        execution=dict(
            opened_notional_quote="19",
            initial_margin_required_quote="1",
            account_after=dict(
                lane=f"LANE_{slot}",
                initial="20",
                last_fill="b",
                realized="2",
                unrealized="-0.2",
                fees="0.3",
                funding_signed="-0.5",
                successor_fee="0.1",
                reversal_fee="0.2",
                equity="21",
            ),
        ),
    )


@pytest.mark.parametrize("slot", [2, 5])
def test_account_and_closed_pnl_have_different_boundaries(slot):
    r = paper_returns(slot, [paper(slot)], 0.125)
    closed = r["closed_prefix"]
    assert D(closed["return_on_initial_equity"]) == D("0.065")
    assert D(closed["time_adjusted"]["net_quote_per_hour"]) == D("2.6")
    assert D(closed["time_adjusted"]["return_per_initial_equity_hour"]) == D("0.13")
    assert D(r["marked"]["net_quote"]) == 1
    assert D(r["marked"]["reconciliation_residual_quote"]) == 0
    assert D(r["session_to_last_mark"]["elapsed_seconds"]) == 1860
    assert D(r["session_to_last_mark"]["pre_entry_seconds"]) == 60
    assert r["bound_capital_hours"]["status"] == r["executable"]["status"] == "UNAVAILABLE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("initial", "0"),
        ("equity", "22"),
        ("equity", "NaN"),
        ("lane", "LANE_5"),
        ("last_fill", "foreign"),
        ("successor_fee", "0.15"),
    ],
)
def test_contradictory_paper_account(field, value):
    row = paper(2)
    row["execution"]["account_after"][field] = value
    with pytest.raises(ValueError, match="B_RETURN_"):
        paper_returns(2, [row], 0)


def test_paper_chain_rejects_repeated_episode_and_foreign_lane():
    with pytest.raises(ValueError, match="CHAIN"):
        paper_returns(2, [paper(2), paper(2)], 0)
    with pytest.raises(ValueError, match="SCOPE"):
        paper_returns(3, [paper(3)], 0)
    with pytest.raises(ValueError, match="CHAIN"):
        paper_returns(5, [paper(2)], 0)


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
    for slot in (2, 3, 5):
        with pytest.raises(ValueError, match="SCOPE"):
            ShadowReturns(slot, 0)
