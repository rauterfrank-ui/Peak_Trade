"""31a. Exercise actual policy, price depth, historical clocks and isolated fills."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from scripts.ops import prepare_double_play_profit_guard_v1 as reader
from src.experiments import double_play_profit_guard_v1 as g
from src.experiments.double_play_paper_pair_v1 import execute
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT
from tests.ops.test_scheduled_double_play_v1 import point
from tests.trading.master_v2.test_double_play_entry_exit_policy_v0 import _policy_input

ee = g.scope.ee
NOW = g.Observation("a", "live", "now", 100, "long", D(2), D(1), D(".4"), D(50), "input")


def past(n, extra):
    p = replace(NOW, episode=str(n), decision=f"{n}a", known_ns=n)
    return g.Finished((p,), n + 1, p.close_cash + D(extra), f"fill{n}")


@pytest.mark.parametrize(
    "changes",
    [
        dict(cash_d=D(0)),
        dict(counter_d=D(1)),
        dict(net=D(0)),
        dict(net=D("NaN")),
        dict(close_cash=D(-1)),
        dict(known_ns=True),
    ],
)
def test_bad_value(changes):
    with pytest.raises(ValueError):
        replace(NOW, **changes)


def test_no_future_tie_mixing_or_reuse():
    a = past(1, -2)
    other = replace(a, points=(replace(a.points[0], binding="b"),))
    short = replace(
        a, points=(replace(a.points[0], side="short", close_cash=D(-50)),), final_cash=D(-48)
    )
    assert g.forecast(NOW, [other, short, past(99, -2), past(101, -3)]) == g.forecast(NOW, [])
    with pytest.raises(ValueError, match="DUPLICATE"):
        g.forecast(NOW, [a, a])
    with pytest.raises(ValueError, match="CHAIN"):
        replace(a, confirmed_ns=1)


@pytest.mark.parametrize(
    "values,status",
    [
        ([], "NO_HISTORY"),
        ([-1], "ONE_EPISODE"),
        ([-3, 1], "INCONCLUSIVE"),
        ([-1, 0], "INCONCLUSIVE"),
        ([-1, 1], "INCONCLUSIVE"),
        ([2, -1], "HOLD_FAVORED"),
        ([-3, -2, 1], "PROTECT"),
    ],
)
def test_delete_each(values, status):
    history = [past(i, v) for i, v in enumerate(values, 1)]
    f = g.forecast(NOW, history)["body"]
    assert f["status"] == status and f["protect"] == (status == "PROTECT")
    if len(values) > 1:
        assert D(f["worst_for_close"]) == max(
            D(sum(values) - v) / (len(values) - 1) for v in values
        )


def test_one_match_scale_then_settle():
    a = past(1, -2)
    p = a.points[0]
    b = replace(p, decision="b", known_ns=2, net=D(2), close_cash=D(53))
    hist = replace(a, points=(p, b), confirmed_ns=3)
    signal = g.forecast(replace(NOW, cash_d=D(4), net=D(4)), [hist])
    row = signal["body"]
    assert row["n"] == 1 and row["matches"][0]["decision"] == "b"
    assert D(row["expected_hold_extra"]) == -10
    assert D(g.settle(signal, D(53), 101, "receipt")["error"]) == -13
    with pytest.raises(ValueError):
        g.settle(signal, D(53), 100, "receipt")


def test_policy_binding_and_priority():
    policy = ee.DoublePlayEntryExitPolicyV0()
    data = _policy_input(
        venue_flat=False,
        position_state=ee.PositionState.OPEN_FULL,
        existing_position_side=ee.ExistingPositionSide.LONG,
    )
    obs = replace(NOW, consumer=g.scope.decide(data, policy).input_digest)

    def run(x, obs, h):
        f = g.forecast(obs, h)
        return g.decide(x, policy, f, anchor=f["sha256"], observation=obs)

    hist = [past(1, -1), past(3, -2)]
    assert run(data, obs, []).decision_outcome.value == "hold"
    assert run(data, obs, hist).reduce_only
    with pytest.raises(ValueError, match="BINDING"):
        run(data, NOW, hist)
    risk = g.scope.change(data, "hard_risk_reduction_signal", ee.PolicySignalV0(True, "control"))
    assert run(risk, NOW, hist).decision_outcome.value == "reduce"
    f = g.forecast(obs, hist)
    f["body"]["protect"] = False
    with pytest.raises(ValueError):
        g.decide(data, policy, f, anchor=f["sha256"], observation=obs)


@pytest.mark.parametrize("side", [1, -1])
def test_book_and_copy(side):
    acc = g.paths.pc.ProductiveFuturesAccountingSessionV1(CONTRACT, D(100))
    acc, _ = execute(acc, point(10, 100), D(side))
    orig = acc.to_durable_dict()
    price = D(100 + side)
    entry = dict(
        target=side, price=price, qty=2, fee=2 * price * D(".001"), notional=2 * price, funding=0
    )
    p = point(20, 100 + 10 * side, old=side)
    binding = dict(native=CONTRACT.symbol, fee=".001")

    def quote(p):
        return g.quote(acc, p, entry=entry, fee_rate=D(".001"))

    q = quote(p)
    assert D(q["net"]) == 8 - D(".001") * (price + 100 + 9 * side)
    assert quote(point(20, 100 + 2 * side, old=side))["status"] == "NOT_POSITIVE"
    assert quote(replace(p, book=replace(p.book, bids=(), asks=())))["status"] == "DEPTH"
    assert g.simulate(acc, p, binding, p.stamp, q, entry=entry)["fill"]["reduce_only"]
    assert orig == acc.to_durable_dict()
    with pytest.raises(ValueError):
        g.simulate(acc, p, binding, p.stamp, dict(q, net="99"), entry=entry)
    with pytest.raises(ValueError):
        quote(replace(p, fee=D(0)))
    entry["funding"] = 1
    with pytest.raises(ValueError):
        quote(p)


def test_confirmation_identity():
    t = dict(
        current=-1,
        before="ep",
        decision="x",
        close=dict(net="-101", amount="100", fee="1"),
        confirmation=dict(fill_id="a", decision_id="x", confirmed_ns=10**9, binding_digest="id"),
        fill=dict(fill_id="a", event_time_unix=1),
    )
    e = dict(target=-1, episode_after="ep")
    assert reader.close_label(t, e, D(".01")) == (D(-101), 10**9, "id")
    t["confirmation"]["decision_id"] = "y"
    with pytest.raises(ValueError):
        reader.close_label(t, e, D(".01"))
