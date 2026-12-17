"""Prefix, support, event identity, predictive scoring and isolated Paper economics."""

from decimal import Decimal as D
from math import log
import pytest
from src.experiments import double_play_pattern_evidence_v1 as m
from scripts.ops import prepare_double_play_pattern_evidence_v1 as reader
from tests.ops.test_double_play_ehlers_v1 import TERMS, events


def candles(count=60):
    return [(D(i + 10), D(i + 12), D(i + 9), D(i + 11), D(i % 4)) for i in range(count)]


def query(bars, n=5):
    state = m.indicators(bars, D(".1"))
    features = [m.feature(bars, state, i, n) for i in range(n - 1, len(bars))]
    weights = dict.fromkeys(("frequency", *m.ARMS, "profile_volume"), 0.0)
    return m.forecast(bars, features, n, weights, m.left_profile(features)[-1], source="id")


def test_plan_beta_and_uncertainty():
    assert m.beta(0, 0) is None
    p = m.beta(3, 5)
    assert p["mean"] == 4 / 7 and p["variance"] == 12 / 392
    with pytest.raises(ValueError):
        m.beta(6, 5)


@pytest.mark.parametrize(
    "side,delta,want",
    [
        (1, 1, "continue"),
        (-1, -1, "continue"),
        (1, -1, "reverse"),
        (-1, 1, "reverse"),
        (1, 0, "flat"),
        (-1, 0, "flat"),
    ],
)
def test_three_outcomes(side, delta, want):
    assert m.target(side, D(delta)) == want


def test_prefix_replay_with_shock():
    x = candles()
    before = m.indicators(x, 0.1)
    after = m.indicators(x + [(D(1000), D(1000), D(1000), D(1000), D(10000))], 0.1)
    for a, b in zip(before, after, strict=True):
        assert a == b[:-1]
    assert m.kalman([10.0, 11.0], 1)[1]["level"] == pytest.approx(10 + 13 / 14)
    assert m.blocks([0] * 3)[-1]["start"] == 0
    assert m.blocks([0, 0, 100])[-1]["start"] == 2
    assert m.change_points([1, -1])[1]["reset"] == pytest.approx((1 / 9) / (1 / 9 + 1 / 6))


@pytest.mark.parametrize("kind", ["price", "unit", "direction", "length"])
def test_invalid_input(kind):
    with pytest.raises(ValueError):
        if kind == "price":
            m.kalman([float("nan")], 1)
        elif kind == "unit":
            m.blocks([1, -1])
        elif kind == "direction":
            m.target(0, 1)
        else:
            query(candles(), 4)


@pytest.mark.parametrize("n", m.LENGTHS)
def test_strict_exclusion_and_ties(n):
    assert query(candles(2 * n), n)["body"]["profile"] is None
    first = query(candles(2 * n + 1), n)["body"]
    assert first["profile"]["index"] == n - 1
    assert first["profile"]["distance"] == pytest.approx(0)
    full = query(candles(), n)["body"]
    for arm in full["arms"].values():
        estimate = arm["estimate"]
        ids = sorted(estimate["parents"])
        assert max(ids) + 1 < full["query"]["start"]
        assert all(b - a > n for a, b in zip(ids, ids[1:]))
        assert sum(estimate["prob"]) == pytest.approx(1)
        assert estimate["n"] <= arm["disjoint"] <= arm["candidates"]
    assert sum(full["weights"].values()) == pytest.approx(1)
    assert sum(full["pooled"]) == pytest.approx(1)


def test_constant_history_and_missing_neighbor():
    v = query([(D(1),) * 5] * 15)["body"]
    assert v["status"] == "NO_DIRECTION" and v["profile"] is None and v["pooled"] is None
    cold = query(candles(5))["body"]
    assert cold["status"] == "NO_NEIGHBOR" and cold["pooled"] is None


def test_label_does_not_change_frozen_estimate():
    f = query(candles())
    a = m.score(f, f["sha256"], 1)
    b = m.score(f, f["sha256"], -1)
    assert a["errors"]["pooled"] < b["errors"]["pooled"]
    assert a["log_likelihood"]["shape"] == log(f["body"]["arms"]["shape"]["estimate"]["prob"][0])
    f["body"]["query"]["side"] = -1
    with pytest.raises(ValueError):
        m.score(f, f["sha256"], 1)


def test_economic_identity_overlap_and_unknowns():
    current = dict(
        symbol="A", side=1, id="now", time=20, regime="higher", shape=[1], start=16, spread=2
    )
    old = dict(current, id="old", time=1, resolved=3, start=1, end=4, net_bp=-4, cost_bp=5)
    for changes in (dict(resolved=20), dict(side=-1), dict(end=16)):
        assert m.economics(current, [dict(old, **changes)])["body"]["samples"]["side"] is None
    for changes in (dict(symbol="B"), dict(id="now")):
        with pytest.raises(ValueError):
            m.economics(current, [dict(old, **changes)])
    with pytest.raises(ValueError):
        m.economics(current, [old, old])
    v = m.economics(current, [old, dict(old, id="next", start=3, end=8, regime="lower")])["body"][
        "samples"
    ]
    assert v["side"]["positive"]["n"] == 1
    assert v["regime"]["parents"] == ["old"] and v["pattern"]["gain_bp"] is None
    assert v["pattern"]["loss_bp"] == -4


def test_round_trip_cost_and_funding():
    a, b, _ = events()
    a.update(n=1)
    b.update(n=2, i=10, decision="b")
    pay = dict(time=90, per_contract="-.02", terms=dict(observed_unix=130))
    value = reader.settlement(a, b, TERMS, [pay])
    assert D(value["fees"]) == D(".1") and D(value["net"]) == D("-2.12")
    assert value["cost_bp"] == 212 and value["resolved"] == 130
    with pytest.raises(ValueError):
        reader.settlement(b, a, TERMS, [])


def test_calibration_drift():
    assert m.calibration([]) is None
    r = m.calibration([(1, 1), (1, 0)])
    assert r["brier"] == 0.5 and r["later_minus_earlier_brier"] == 1


def test_full_walk_future_book_and_candle_cannot_change_forecast():
    bars = candles(60)
    times = [i * 60000 for i in range(len(bars))]
    s = dict(session="one", contract=dict(symbol="A"), funding=[])
    stream = events()
    for k, r in enumerate(stream):
        i = 39 + 10 * k
        r.update(n=k, decision=str(k), time=(i + 1) * 60 + 1, i=i, execution=dict(sha256=str(k)))

    def replay():
        return reader.walk(
            stream, TERMS, bars, times, dict.fromkeys(times, 0), m.indicators(bars, 0.1), s, 5
        )["rows"]

    before = replay()
    bars[50] = (D(2), D(3), D(1), D(2), D(500))
    stream[-1]["mark"] = D("100")
    after = replay()
    assert before[1]["forecast"] == after[1]["forecast"]
    assert before[1]["economic"] == after[1]["economic"]
    assert before[1]["outcome"]["actual"] != after[1]["outcome"]["actual"]
    assert before[1]["cash"]["cost_bp"] != after[1]["cash"]["cost_bp"]
    assert after[-1]["cash"] is after[-1]["outcome"] is None
