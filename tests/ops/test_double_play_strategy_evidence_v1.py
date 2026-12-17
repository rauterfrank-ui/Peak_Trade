"""Strategy roles and causal boundaries on isolated samples."""

from copy import deepcopy
from pathlib import Path
import pytest
from scripts.ops import prepare_double_play_strategy_evidence_v1 as report
from src.experiments import double_play_strategy_evidence_v1 as study


def observe(prices):
    return study.observe(
        [(i * 60000, p) for i, p in enumerate(prices)], len(prices) * 60, len(prices) * 60
    )


def test_signal_roles():
    data = [100 + i % 2 for i in range(60)] + [98, 103]
    row = observe(data)
    assert row["donchian"] == dict(prior_low=98, prior_high=101, breakout=1, state=1)
    assert row["bollinger"]["event"] == -1
    assert row["ehlers"] is row["lopez"] is row["rsi_keltner"] is None
    assert row["el"]["valid"] == 42 and row["el"]["denominator"] == 62
    assert row["el"]["lower"] / 42 == row["el"]["valid_only"]
    assert row["gatheral"]["drawdown"] == 0


def test_preceding_extrema_and_mask():
    data = [100 + i % 2 for i in range(60)] + [90, 90]
    r = observe(data)
    assert r["donchian"]["state"] == -1 and r["donchian"]["breakout"] == 0
    assert r["gatheral"]["dd_block"] and r["gatheral"]["position"] == 0


@pytest.mark.parametrize("n", [61, 99, 100, 104, 300])
def test_window(n):
    r = observe([100 + i % 7 for i in range(n)])
    assert r["el"]["denominator"] == min(n, 252)
    assert r["el"]["valid"] == min(n - 20, 252)
    assert (r["ehlers"] is None) == (n < 100)


@pytest.mark.parametrize("fault", ["future", "missing", "late", "nan", "zero", "unordered"])
def test_input(fault):
    points = [(i * 60000, 100 + i) for i in range(61)]
    if fault == "missing":
        del points[1]
    if fault == "unordered":
        points.reverse()
    if fault in ("zero", "nan"):
        points[1] = (60000, 0 if fault == "zero" else float("nan"))
    with pytest.raises(ValueError, match="WINDOW"):
        study.observe(
            points, 3659 if fault == "future" else 3660, 3659 if fault == "late" else 3660
        )


def books():
    return [
        dict(
            decision=str(i),
            trade_hash="test",
            known=f"{i:04d}",
            clocks=dict(book=dict(event_ms=i)),
            windows={"1": dict(flow=dict(status="NO_TAPE", pressure=None))},
            depth=dict(bid_contracts="4", ask_contracts="1"),
            mark="2",
        )
        for i in range(101)
    ]


def test_no_tape_no_historical_backfill():
    rows = books()
    r = study.liquidity(rows)
    assert r[98]["signal"] is None and r[99]["signal"] == 1 and r[99]["flow"] is None
    rows[-1]["depth"]["bid_contracts"] = "1"
    assert study.liquidity(rows)[:-1] == r[:-1]
    rows[0]["windows"]["1"]["flow"]["pressure"] = 0
    with pytest.raises(ValueError, match="FLOW_CHANGED"):
        study.liquidity(rows)


def test_duplicate_decision():
    rows = books()
    rows[-1]["decision"] = rows[0]["decision"]
    with pytest.raises(ValueError, match="ORDER"):
        study.liquidity(rows)


def cohort():
    result = []
    for i in range(4):
        obs = observe([100 + j % 3 for j in range(61)])
        obs.update(first=i * 10000, at=10 * i + 3)
        result.append(
            dict(decision=str(i), side=1, observation=obs, cash=dict(net="1", resolved=i * 10 + 12))
        )
    return result


def test_forecast_does_not_read_current_label_or_repeat_a_vote():
    rows = cohort()
    old = study.compare(rows)
    rows[2]["cash"]["net"] = "-1"
    new = study.compare(rows)
    assert old["frozen"][:3] == new["frozen"][:3]
    assert old["frozen"][3] != new["frozen"][3]
    p = new["frozen"][2]["body"]["predictions"]
    assert p["overlap_el"]["ids"] == ["0", "1"] and p["separate_el"]["ids"] == ["0"]
    assert p["overlap_el"]["candidate"] == p["overlap_el"]["control"]
    assert new["independent_increment"] is None


def test_label_unavailable_or_different_side():
    rows = cohort()
    rows[0]["cash"]["resolved"] = rows[2]["observation"]["at"]
    rows[1]["side"] = -1
    assert not study.compare(rows)["frozen"][2]["body"]["predictions"]


def test_overlay_within_same_el_class():
    rows = cohort()
    rows[1]["observation"]["el"]["position"] = 0
    p = study.compare(rows)["frozen"][2]["body"]["predictions"]
    assert p["overlap_gatheral_vol"]["baseline_ids"] == ["0"]
    assert p["overlap_drawdown"]["baseline_ids"] == ["0"]


@pytest.mark.parametrize("fault", ["duplicate", "order", "leak"])
def test_clock(fault):
    r = cohort()
    if fault == "duplicate":
        r.append(deepcopy(r[-1]))
    elif fault == "order":
        r.reverse()
    else:
        r[0]["cash"]["resolved"] = 1
    with pytest.raises(ValueError):
        study.compare(r)


def test_historical_only():
    reports = report.historical(Path(__file__).resolve().parents[2])
    assert len(reports) == 4 and all(v["stress"] < v["regular"] for v in reports.values())
    packet = study.sealed(dict(history=reports))
    review = study.review(packet, packet["sha256"])
    assert len(review["closed"]) == 2 and not review["apply"] and not review["training_allowed"]
    assert {q["reader"] for q in review["questions"]} == {"OPT", "LEARNING_RESEARCH"}
    reports.clear()
    with pytest.raises(ValueError, match="SEAL"):
        study.review(packet, packet["sha256"])
