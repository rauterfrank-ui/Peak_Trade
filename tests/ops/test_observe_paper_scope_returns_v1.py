"""Arithmetic, matching, absence of an independent result, and surface boundaries."""

from decimal import Decimal as D
import pytest
from scripts.ops import observe_paper_scope_returns_v1 as watch


def reversal(i, contracts, amount, slot=5):
    ident = str(i)
    delta = abs(2 * contracts)
    fee = D(amount) * D("0.001")
    plan = dict(
        decision_id=ident,
        cycle_id=ident,
        episode_id=ident,
        current_contracts=str(-contracts),
        target_contracts=str(contracts),
        reference_mark="100",
        scope_distance="0.5",
        costs=dict(currency="USD", net_fee=str(fee), next_funding_unix=900),
        **{
            f"slot{slot}_book": dict(
                quantity=str(delta), contract_size="0.5", total=str(2 * amount)
            )
        },
    )
    fill = dict(
        fill_id=ident,
        notional=str(amount),
        quantity=str(delta),
        fee=str(fee),
        mark_price="100",
        side="BUY" if contracts > 0 else "SELL",
        event_time_unix=i,
        slippage_cost="3",
    )
    closing = dict(
        decision_id=ident, cycle_id=ident, fill_id=ident, episode_contracts=str(abs(contracts))
    )
    episode = dict(
        episode=ident,
        funding_signed="0",
        currency="USD",
        fills=[{}, closing],
        execution=dict(
            account_after=dict(last_fill=ident, reversal_fee=str(fee)),
            currency="USD",
            base_per_contract="0.5",
            fee_rate="0.001",
        ),
    )
    return episode, dict(plan=plan, fill=fill)


def leg(i, contracts, amount, slot=5):
    return watch._switch(*reversal(i, contracts, amount, slot), slot)


@pytest.mark.parametrize("slot", [2, 5])
@pytest.mark.parametrize("direction", [1, -1])
def test_cash_difference_on_book_delta(slot, direction):
    left = leg(1, direction, 100, slot)
    right = leg(2, -direction, 101, slot)
    result = watch._pair(left, right)
    assert D(result["switch_minus_hold"]) == direction - D("0.201")
    assert result["outcome"] == ("SWITCH" if direction == 1 else "HOLD")
    assert result["scope_distance"] == ["0.5", "0.5"]


def test_overlaps_never_added_and_last_leg_remains_open():
    legs = [leg(1, 1, 100), leg(2, -1, 101), leg(3, 1, 104), leg(4, -1, 104)]
    report = watch._observe(legs)
    assert report["comparable"] == 3
    even, odd = report["separate_offsets"]
    assert even["observations"] == 2 and odd["observations"] == 1
    assert D(even["switch_minus_hold"]) == D("0.591")
    assert D(odd["switch_minus_hold"]) == D("-3.205")
    assert "switch_minus_hold" not in report
    assert watch._observe(legs[:1])["status"] == "NO_COMPARABLE_PAIR"
    with pytest.raises(ValueError, match="DUPLICATE"):
        watch._observe(legs + legs[:1])


def test_funding_transition_or_changed_size_has_no_score():
    a, b = leg(1, 1, 100), leg(2, -1, 101)
    for change in (dict(funding_at=901), dict(funding=D("0.001")), dict(event=900)):
        r = watch._pair(a, dict(b, **change))
        assert r["status"] == "FUNDING_UNRESOLVED" and "outcome" not in r
    for left, right in ((dict(a, before=-2), b), (a, dict(b, after=-2))):
        assert watch._pair(left, right)["status"] == "SIZE_CHANGED"
    for change in (dict(event=1), dict(before=2), dict(currency="EUR"), dict(size=10)):
        with pytest.raises(ValueError, match="PAPER_CHAIN"):
            watch._pair(a, dict(b, **change))


@pytest.mark.parametrize("key", ["fill_id", "quantity", "notional", "fee", "side"])
def test_swapped_execution_rejected(key):
    episode, booking = reversal(1, 1, 100)
    booking["fill"][key] = "9"
    with pytest.raises(ValueError, match="NOT_BOUND"):
        watch._switch(episode, booking, 5)


@pytest.mark.parametrize("slot", [1, 3, 4])
def test_no_testnet_or_shadow_valuation(slot):
    with pytest.raises(ValueError, match="PAPER_ONLY"):
        watch.observe(None, slot)
