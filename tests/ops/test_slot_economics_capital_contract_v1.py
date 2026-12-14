"""Capital profile checks. The synthetic time series never enter the Branch B importer."""

from decimal import Decimal
import json
from pathlib import Path

import pytest

from tests.ops.test_admit_slot_economics_v1 import (
    tmp_path as tmp_path,
    approved as approved,
    env as env,
    series as series,
    branch as branch,
    closed,
    hashes,
    run,
    b,
)

SPECS = Path(__file__).resolve().parents[2] / "docs/ops/specs"
PROFILES = {
    1: ("independent_shadow_session", "ORIGINAL_ONLY", "USDT", "10"),
    4: ("prepared_slot4_session", "VERIFIED_PREFIX_ON_RESUME", "USDT", "10"),
    2: ("slot2_book", "CLOSE_OPEN_ONE_FILL", "USDC", "15"),
}


def profile(slot):
    return json.loads((SPECS / f"B_CAPITAL_LANE_{slot}_V1.json").read_bytes())


@pytest.mark.usefixtures("n1_path_reservation")
def test_each_design_has_exactly_one_parent_in_four_isolated_readbacks(branch, monkeypatch):
    closed(branch, monkeypatch)
    before = hashes(branch.a), hashes(branch.folder)
    receipts = run(branch)
    for slot in (1, 2, 4, 5):
        result = receipts[str(slot)]
        path = b.STORE / branch.run.session(slot) / (result["key"] + ".json")
        packet = json.loads(path.read_bytes())["packet"]
        assert result["admitted"] and b.digest(packet) == result["digest"]
        assert not (path.parent / "capital-v1").exists()
        assert all(f"slot{i}_capital" not in result for i in PROFILES if i != slot)
        if slot in PROFILES:
            assert packet["identity"] == dict(
                profile(slot)["parent"], run=branch.run.identity(), session=branch.run.session(slot)
            )
            assert packet["source"]["kind"] == profile(slot)["source_kind"]
            assert result["account_returns"] == packet["source"]["account_returns"]
            assert result[f"slot{slot}_capital"] == dict(
                status="UNAVAILABLE", reason="NO_RESERVATION_HISTORY", persisted=False
            )
        else:
            assert packet["identity"]["contract_version"] == 3
            assert "account_returns" not in packet["source"] and "account_returns" not in result
            assert "slot2_capital" not in result
    assert before == (hashes(branch.a), hashes(branch.folder))


@pytest.mark.parametrize("slot", PROFILES)
def test_individual_profile_and_synthetic_balance_intervals(slot):
    spec = profile(slot)
    marker, guard, currency, hours = PROFILES[slot]
    assert spec["contract_id"] == f"B_CAPITAL_LANE_{slot}_V1"
    assert spec["lane"] == f"LANE_{slot}"
    assert spec["measurement"] == "B_CAPITAL_TIME_V1"
    assert (spec["source_marker"], spec["guard"]) == (marker, guard)
    assert spec["authority"] == "NONE"
    assert spec["phase"] == "OFFLINE_SIMULATION_ONLY"
    case = spec["example"]
    assert case["synthetic"] is True and case["learning_eligible"] is False
    assert case["currency"] == currency
    steps = case["steps"]
    assert steps[0] == [0, "START", "0"]
    assert steps[-1][1] == "END"
    seconds_value = Decimal(0)
    for index, ((start, _, balance), (end, event, next_balance)) in enumerate(
        zip(steps, steps[1:]), 1
    ):
        old, new = Decimal(balance), Decimal(next_balance)
        assert 0 <= start < end <= 7200
        assert new.is_finite() and new >= 0
        assert {
            "RESERVE": old == 0 < new,
            "REPLACE": old > 0 and new > 0,
            "RELEASE": old > 0 == new,
            "CHECKPOINT": new == old,
            "END": index == len(steps) - 1 and new == old,
        }[event]
        seconds_value += old * (end - start)
    assert seconds_value / 3600 == Decimal(case["expected_capital_hours"]) == Decimal(hours)
    assert (Decimal(steps[-1][2]) > 0) == (slot == 2)


def test_slot1_partial_exit_keeps_the_hold_and_unconfirmed_flat_cannot_release():
    from src.ops.shadow_slot1_capital_v1 import ShadowSlot1Capital

    book = ShadowSlot1Capital(
        dict(
            lane_id="LANE_1",
            independent_shadow_session="s1",
            canonical_instrument_id="asset",
            selection_digest="selection",
            venue_native_id="native",
        )
    )
    # Seed only the precondition of this unit test. The WS tests exercise the real opening.
    book.active, book.opening = "r1", "f1"
    book.sequence, book.previous, book.fills = 1, "digest1", {"f1"}
    book.position, book.held, book.funds = Decimal(5), Decimal(8), Decimal(10)
    book.currency = "USDT"
    cycle = dict(
        session_id="s1",
        cycle_index=2,
        cycle_id="c2",
        decision_id="reduce",
        instrument_id="asset",
        canonical_market_context_typed_estimate_present=True,
        shadow_decision_timing=dict(bridge_return_ts_unix=21, decision_cycle_ts_unix=20),
        portfolio_snapshot=dict(
            params=dict(linear_futures_collateral=True),
            broker_writes=False,
            orders_submitted=False,
            applied_fill_ids=["f1", "f2"],
            state=dict(positions=dict(asset=dict(quantity="3")), fill_count=2),
        ),
        fill_id="f2",
        fill=dict(
            fill_id="f2",
            cycle_id="c2",
            instrument_id="asset",
            side="SELL",
            quantity="2",
            quote_currency="USDT",
        ),
        ranked_shadow_exit=dict(
            status="FILLED",
            fill_id="f2",
            opening_fill_id="f1",
            position_after_contracts="3",
            checked_at_unix=21,
        ),
    )
    event = book.for_writer(cycle)
    assert event["reason"] == "REDUCE_KEEP_HOLD"
    assert event["active_id"] == event["prior_id"] == "r1"
    assert event["after"] == event["before"] == "8"
    cycle.update(cycle_index=3, cycle_id="c3", fill=None, fill_id=None)
    del cycle["ranked_shadow_exit"]
    cycle["portfolio_snapshot"]["state"]["positions"] = {}
    assert book.for_writer(cycle)["status"] == "UNAVAILABLE"
    assert book.held == 8
    cycle["portfolio_snapshot"]["state"]["positions"] = {"asset": {"quantity": "3"}}
    assert book.for_writer(cycle)["status"] == "UNAVAILABLE"
