"""Isolated entry and profit comparison with real card and policy readers."""

from dataclasses import replace
from decimal import Decimal as D
import pytest
from src.experiments.double_play_individual_economics_v1 import (
    entry_trial,
    protection_trial,
    protection_signal,
    confirmed_digest,
)
from src.experiments.double_play_comparison_lock_v1 import sealed, digest
from tests.ops.test_slot_entry_economics_v1 import (
    _card,
    _run,
    _market,
    SOPH,
    HardenedBridgeSessionStateV2,
    shadow_budget_source_v1,
    REPO,
    EntryCardV1,
    bound,
)
from tests.ops.test_double_play_profit_guard_v1 import NOW, past, g, ee, _policy_input


def sample(card, seconds=(120, 240), side="BUY"):
    b = _run(card, side)
    r = b["review"]
    x = b["inputs"]
    t = b["decision_unix"]
    ident = dict(
        instrument=r["instrument_id"],
        native=r["venue_native_id"],
        lane=r["lane_id"],
        unit=str(x["unit"]),
        currency=x["quote"],
        mode=x["mode"],
        side=side,
    )
    common = dict(
        identity=ident, role="DEVELOPMENT", kind="FLAT_ENTRY", slot=2 if x["mode"] == "PAPER" else 1
    )
    rows = []
    start = int(t - 100000) * 10**9
    for i, duration in enumerate(seconds):
        end = start + duration * 10**9
        rows.append(
            dict(
                **common,
                open_ns=start,
                closed_ns=end,
                confirmed_ns=end + 1,
                confirmation=f"fill{i}",
                decision=f"d{i}",
                episode=f"e{i}",
            )
        )
        start = end + 2
    return dict(
        **common,
        decision="now",
        decision_unix=t,
        episodes=rows,
        quantity="2",
        selection=digest(r["binding"]),
        book=r["book_digest"],
        mark=r["mark_digest"],
        budget=r["budget_digest"],
    )


def run(card, case):
    p = sealed(case)
    return entry_trial(
        card,
        now=card.market.observed_unix,
        side=case["identity"]["side"],
        quantity=D(2),
        evidence=p,
        trusted=p["sha256"],
    )["body"]


@pytest.mark.parametrize(
    "seconds,status",
    [
        ((), "NO_CONFIRMED_DURATION"),
        ((120,), "ONE_DURATION_ONLY"),
        ((15, 35), "BELOW_BAR_RESOLUTION"),
        ((4000, 5000), "NO_COMPLETE_HORIZON"),
    ],
)
def test_no_fallback(seconds, status):
    card = _card()
    row = run(card, sample(card, seconds))
    assert row["status"] == status and "measurements" not in row


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_card_values(side):
    card = _card()
    row = run(card, sample(card, side=side))
    (m,) = row["measurements"]
    assert m["report"]["body"] == _run(card, side)
    assert row["median_seconds"] == "180" and not row["productive_entry_admitted"]
    assert row["status"] == ("AWAIT_INDEPENDENT_TEST" if side == "BUY" else "INCONCLUSIVE")


def test_shadow_uses_both_horizons_without_booking():
    m = _market(slot=SOPH)
    state = HardenedBridgeSessionStateV2(
        instrument_id=m.slot.instrument_id, venue_instrument_id=m.slot.native_id
    )
    card = EntryCardV1(
        bound(m), m, shadow_budget_source_v1(state, repo=REPO)(market=m, now=m.observed_unix)
    )
    before = state.portfolio.snapshot()
    row = run(card, sample(card, (120, 180)))
    assert [v["report"]["body"]["horizon_minutes"] for v in row["measurements"]] == [2, 3]
    assert row["identity"]["mode"] == "SHADOW" and state.portfolio.snapshot() == before


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.update(selection="foreign"),
        lambda p: p.update(book="foreign"),
        lambda p: p.update(mark="foreign"),
        lambda p: p.update(budget="foreign"),
        lambda p: p.update(slot=5),
        lambda p: p.update(role="INDEPENDENT"),
        lambda p: p.update(kind="REVERSAL"),
        lambda p: p["episodes"][1].update(confirmed_ns=int(p["decision_unix"] * 10**9) + 100000),
        lambda p: p["episodes"][1].update(confirmation="fill0"),
        lambda p: p["episodes"][0].update(identity={}),
        lambda p: p["episodes"][0].update(role="INDEPENDENT"),
        lambda p: p["episodes"][1].update(open_ns=p["episodes"][0]["closed_ns"] - 1),
    ],
)
def test_wrong_history_even_resealed(change):
    card = _card()
    case = sample(card)
    change(case)
    with pytest.raises(ValueError, match="INDIVIDUAL"):
        run(card, case)


def trial(history, active=False, risk=False, pin=None):
    policy = ee.DoublePlayEntryExitPolicyV0()
    data = _policy_input(
        venue_flat=False,
        position_state=ee.PositionState.OPEN_FULL,
        existing_position_side=ee.ExistingPositionSide.LONG,
    )
    if active:
        data = replace(data, profit_protection_signal=ee.PolicySignalV0(True, "old"))
    if risk:
        data = replace(data, hard_risk_reduction_signal=ee.PolicySignalV0(True, "risk"))
    key = g.scope.decide(data, policy).input_digest
    obs = replace(NOW, consumer=key)
    return protection_trial(
        data,
        policy,
        obs,
        history,
        trusted_input=key,
        trusted_observation=digest(obs.record()),
        trusted_history=pin or confirmed_digest(history, obs.known_ns),
    )["body"]


def test_profit_independent_of_old_trigger():
    for active in (False, True):
        assert trial([], active)["status"] == "NO_HISTORY"
        assert trial([past(1, 1), past(4, 2)], active)["outcome"] == "hold"
        row = trial([past(1, -1), past(4, -2)], active)
        assert row["outcome"] == "exit" and not row["productive_apply_authorized"]
        assert trial([], active, True)["outcome"] == "reduce"


def test_duplicate_overlap_and_future():
    with pytest.raises(ValueError, match="HISTORY"):
        trial([past(1, -1)], pin=confirmed_digest([past(1, 1)], NOW.known_ns))
    for history in ([past(1, -1)] * 2, [past(1, -1), past(2, -2)]):
        with pytest.raises(ValueError):
            protection_signal(NOW, history)
    assert protection_signal(NOW, [past(99, -1)]) == protection_signal(NOW, [])
