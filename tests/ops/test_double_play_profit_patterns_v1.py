"""31b. Posterior, magnitude, chronology, pattern controls and real policy consumption."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from scripts.ops import prepare_double_play_profit_patterns_v1 as reader
from src.experiments import double_play_profit_patterns_v1 as model
from tests.ops.test_double_play_profit_guard_v1 import NOW, ee, past
from tests.trading.master_v2.test_double_play_entry_exit_policy_v0 import _policy_input

g = model.guard


def case(i, value):
    p = replace(NOW, known_ns=i, episode=str(i), decision=f"d{i}")
    return p, dict(
        known_ns=i + 1, confirmation=f"r{i}", close_advantage=str(value), hold_extra=str(-value)
    )


def train(*values):
    return [case(i, v) for i, v in enumerate(values, 1)]


def models(hist, obs=NOW):
    return model.freeze(obs, hist)["body"]["models"]


def test_plan_example_and_severity():
    hist = train(1, 1, -9, 1, -9)
    f = models(hist)["joint"]
    assert f["alpha"] == 4 and f["beta"] == 3 and D(f["probability"]) == D(4) / 7
    assert D(f["posterior_variance"]) == D(12) / 392
    assert f["veto"] and D(f["expected_advantage"]) == -D(23) / 7
    assert models(hist[::-1]) == models(hist)
    other = models(train(9, 9, -1, 9, -1))["joint"]
    assert f["probability"] == other["probability"] and not other["veto"]


def test_scale_ties_and_no_fictitious_observations():
    f = models(train(1, 0, -2), replace(NOW, cash_d=D(4), net=D(2)))["side"]
    assert f["ties"] == 1 and D(f["mean_nonwin_cost"]) == 2 and f["beta"] == 3
    assert not models(train(-2, 2))["joint"]["veto"]
    for hist in ([], train(-1), train(1, 1), train(0, 1)):
        f = models(hist)["side"]
        assert not f["veto"] and f["expected_advantage"] is None
        assert (f["probability"] is None) == (not hist)


def test_separate_pattern_memberships_and_no_group():
    a, b, c = train(1, -1, 1)
    hist = [a, (replace(b[0], counter_d=D(".7")), b[1]), (replace(c[0], net=D(3)), c[1])]
    fit = models(hist)
    assert fit["counter"]["parents"] == ["d1", "d3"]
    assert fit["profit"]["parents"] == ["d1", "d2"]
    assert fit["joint"]["parents"] == ["d1"]
    missing = models(hist, replace(NOW, counter_d=D(".8"), net=D(4)))["joint"]
    assert missing["status"] == "NO_GROUP" and missing["probability"] is None
    assert not models([a])["joint"]["above"]["counter_d"]


@pytest.mark.parametrize(
    "changes",
    [
        dict(binding="b"),
        dict(side="short", close_cash=D(-50)),
        dict(episode="live"),
        dict(decision="now"),
    ],
)
def test_mixed_or_reused(changes):
    p, label = case(1, -1)
    with pytest.raises(ValueError):
        models([(replace(p, **changes), label)])


@pytest.mark.parametrize(
    "changes",
    [
        dict(known_ns=1),
        dict(known_ns=100),
        dict(known_ns=101),
        dict(confirmation=""),
        dict(hold_extra="1"),
        dict(close_advantage="NaN"),
    ],
)
def test_unavailable_or_broken(changes):
    p, label = case(1, 1)
    with pytest.raises(ValueError):
        models([(p, dict(label, **changes))])


def test_confirmation_once():
    a, b = train(1, -2)
    with pytest.raises(ValueError):
        models([a, (b[0], dict(b[1], confirmation="r1"))])


def test_native_consumer_and_later_measurement():
    data = _policy_input(
        venue_flat=False,
        position_state=ee.PositionState.OPEN_FULL,
        existing_position_side=ee.ExistingPositionSide.LONG,
    )
    policy = ee.DoublePlayEntryExitPolicyV0()
    obs = replace(NOW, consumer=g.scope.decide(data, policy).input_digest)
    original = g.forecast(obs, [past(1, -2), past(4, -3)])
    before = g.decide(data, policy, original, anchor=original["sha256"], observation=obs)
    baseline = dict(
        first=True,
        decision=obs.decision,
        status="PROTECT",
        forecast=original,
        consumer=before.input_digest,
        simulation=dict(kind="SIMULATED_REDUCE_CONFIRMED", accounting="receipt"),
    )
    for hist, veto in [(train(1, -8), True), (train(-1), False)]:
        frozen = model.freeze(obs, hist)
        actions = model.consume(frozen, frozen["sha256"], obs, data, policy, baseline)
        action = actions["body"]["actions"]["joint"]
        assert action["accounting"] == (None if veto else "receipt")
        for value in (1, -2):
            label = case(101, value)[1]
            scores = model.evaluate(frozen, actions, label)
            assert D(scores["joint"]["versus_guard"]) == (-value if veto else 0)
            report = reader.summary([dict(scores=scores), dict(scores=None)])
            assert report["joint"]["resolved"] == 1
        with pytest.raises(ValueError):
            model.evaluate(frozen, actions, case(99, 1)[1])
        frozen["body"]["models"]["joint"]["veto"] = not veto
        with pytest.raises(ValueError):
            model.consume(frozen, frozen["sha256"], obs, data, policy, baseline)


@pytest.mark.parametrize(
    "key", ["fill_id", "decision_id", "binding_digest", "session", "native_id", "confirmed_ns"]
)
def test_selection_is_not_a_fill(key):
    binding = dict(selection="shared", session="s", native="x")
    label = dict(confirmation="shared", known_ns=102, close_advantage="1")
    ack = dict(
        binding_digest="shared",
        session="s",
        native_id="x",
        confirmed_ns=102,
        fill_id="unique",
        decision_id="exit",
    )
    turn = dict(
        confirmation=ack,
        fill=dict(fill_id="unique"),
        decision="exit",
        before=NOW.episode,
        close=dict(net="49"),
    )
    actual = reader.attach(label, NOW, turn, binding)
    assert actual["selection"] == "shared" and actual["confirmation"] == "unique"
    assert label["confirmation"] == "shared"
    ack[key] = "wrong"
    with pytest.raises(ValueError, match="RECEIPT"):
        reader.attach(label, NOW, turn, binding)
