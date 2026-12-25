"""Signed, isolated Paper comparisons with separate discovery and replication windows."""

from copy import deepcopy
from decimal import Decimal as D

import pytest

from tests.ops.test_offline_paper_study_v1 import originals, s, setup


@pytest.mark.parametrize("change", ["missing", "order", "duplicate", "source", "authority"])
def test_released_summary_needs_all_original_development_sessions(tmp_path, change):
    key, dev, series, _, grant, feed, batches = setup(tmp_path)
    proof = s.develop(tmp_path, key, batches)
    path = tmp_path / (dev + ".lineage")
    history = proof["history"]
    if change == "missing":
        history.clear()
    elif change == "order":
        history.reverse()
    elif change == "duplicate":
        history[1] = history[0]
    elif change == "source":
        proof["population"][0] = "PUBLIC"
    else:
        proof["authority"] = "GRANTED"
    path.unlink()
    pin = originals.retain(path, proof)
    g = grant("a", pin)
    # A new reviewer signature on a summary does not replace the original session evidence.
    with pytest.raises(ValueError, match="LINEAGE"):
        s.drive(
            tmp_path, key, dev, "a", feed(g, series(112)), release=g, assignments=[], arm="wait"
        )
    assert not (tmp_path / "capture" / s.digest(g.order)).exists()


def _row(after, before, drawdown="0"):
    def arm(net, forecasts):
        return dict(net=net, forecasts=forecasts, drawdown="0", problems=[])

    return dict(
        arms=dict(
            wait=arm("0", 0), before=arm(before, 1), after=dict(arm(after, 1), drawdown=drawdown)
        )
    )


@pytest.mark.parametrize("baseline", ["before", "wait"])
@pytest.mark.parametrize("bound", ["0.999999", "1", "1.000001"])
def test_strict_lower_margin_for_each_reference(baseline, bound):
    plan = dict(comparison=["a", "b"], minimum_delta=bound, uncertainty="2", max_drawdown="1")
    rows = (
        dict(a=_row("2", "-1", "1"), b=_row("4", "-1"))
        if baseline == "wait"
        else dict(a=_row("3", "1"), b=_row("5", "1", "1"))
    )
    phase = s._phase(plan, "comparison", rows)
    stats = phase["stats"][baseline]
    assert stats["n"] == 2
    assert [D(stats[k]) for k in ("mean", "standard_error", "lower")] == [D(3), D(1), D(1)]
    assert phase["reasons"] == ([] if D(bound) < 1 else [baseline + ":MARGIN"])


@pytest.mark.parametrize(
    "fault", ["OPEN", "UNMEASURED", "INCOMPLETE", "BLOCKED", "NO_FORECAST", "DRAWDOWN"]
)
def test_pair_inclusion_and_risk(fault):
    plan = dict(replication=list("abc"), minimum_delta="0", uncertainty="2", max_drawdown="1")
    rows = dict(a=_row("3", "1"), b=_row("3", "1"), c=_row("-1", "1"))
    affected = rows["c"]["arms"]["after"]
    if fault == "NO_FORECAST":
        affected["forecasts"] = 0
    elif fault == "DRAWDOWN":
        affected["drawdown"] = "1.000001"
    else:
        affected["problems"] = [fault]
        affected["net"] = None
    phase = s._phase(plan, "replication", rows)
    assert any(reason.endswith(":" + fault) for reason in phase["reasons"])
    assert phase["included"] == list("abc" if fault == "DRAWDOWN" else "ab")
    for key in ("before", "wait"):
        assert phase["stats"][key]["n"] == len(phase["included"])
    if fault == "DRAWDOWN":
        assert phase["deltas"]["wait"][-1] == "-1"
        assert D(phase["stats"]["before"]["lower"]) < 0


@pytest.mark.parametrize(
    "lane,lots,mark,loss",
    [(2, 40, ".03407", "0.0739417000"), (5, 6, ".20675", "0.0346135000000000000000000040")],
)
def test_seven_sessions_and_separate_control(tmp_path, lane, lots, mark, loss):
    key, dev, series, record, grant, feed, batches = setup(tmp_path, lane)
    lineage = s.develop(tmp_path, key, batches)
    releases, results = {}, {}
    for j, name in enumerate("abcd"):
        start = 112 + 36 * j
        rows = series(start) + [record(start + i, D(mark), 200) for i in [4, 5, 32, 33]]
        g = grant(name, s.digest(lineage), duration=67, gap=60, close_lots=lots)
        releases[name] = g
        results[name] = {
            arm: s.drive(
                tmp_path, key, dev, name, feed(g, rows), release=g, assignments=[], arm=arm
            )
            for arm in s.ARMS
        }
    args = dict(plan_key=key, development=dev, releases=releases, results=results)
    report = s.compare(tmp_path, **args)
    assert report["changed"] and not report["proposal_only"] and report["authority"] == "NONE"
    assert report["lineage"] == s.digest(lineage) and report["versions"] == lineage["versions"]
    assert report["quote"] == "USD"
    assert report["criteria"] == dict(minimum_delta="0", uncertainty="2", max_drawdown="1")
    end = 0
    for phase, pair in (("comparison", "ab"), ("replication", "cd")):
        result = report["phases"][phase]
        assert result["included"] == result["planned"] == list(pair)
        assert result["reasons"] == ["wait:MARGIN"]
        assert list(map(D, result["deltas"]["before"])) == [D(loss)] * 2
        assert list(map(D, result["deltas"]["wait"])) == [D(0)] * 2
        for name in pair:
            row = report["sessions"][name]
            assert end < row["first"] < row["end"]
            end = row["end"]
            assert row["phase"] == phase and row["order"] == s.digest(releases[name].order)
            assert row["arms"]["before"]["statuses"]["CLOSED"] == 1
    key = s.digest(report)
    assert s.read_comparison(tmp_path, key, **args) == report
    wrong = deepcopy(report)
    wrong["phases"]["replication"]["reasons"] = []
    wrong["proposal_only"] = True
    pin = s.digest(wrong)
    originals.retain(tmp_path / (pin + ".comparison"), wrong)
    with pytest.raises(ValueError, match="COMPARISON"):
        s.read_comparison(tmp_path, pin, **args)
    path = tmp_path / (key + ".comparison")
    path.unlink()
    with pytest.raises(FileNotFoundError):
        s.read_comparison(tmp_path, key, **args)
    assert not path.exists()


@pytest.mark.parametrize("change", ["shared", "short", "negative", "zero", "infinite"])
def test_cold_design_before_reading_any_results(tmp_path, change):
    key, dev, *_ = setup(tmp_path)
    path = tmp_path / "plan.json"
    plan = originals.checked(path, key)
    if change == "shared":
        plan["replication"][0] = plan["comparison"][0]
    elif change == "short":
        plan["replication"].pop()
    elif change == "negative":
        plan["minimum_delta"] = "-1"
    elif change == "infinite":
        plan["max_drawdown"] = "Infinity"
    else:
        plan["uncertainty"] = "0"
    path.unlink()
    new = originals.retain(path, plan)
    with pytest.raises(ValueError, match="DESIGN"):
        s.compare(tmp_path, new, dev, {}, {})


def test_partial_pair_cannot_borrow_coverage_from_another_phase():
    plan = dict(
        comparison=list("ab"),
        replication=list("cd"),
        minimum_delta="0",
        uncertainty="2",
        max_drawdown="1",
    )
    rows = {name: _row("3", "1") for name in "abcd"}
    rows["c"]["arms"]["before"]["forecasts"] = 0
    assert not s._phase(plan, "comparison", rows)["reasons"]
    repeat = s._phase(plan, "replication", rows)
    assert repeat["included"] == ["d"] and not repeat["stats"]
    assert repeat["reasons"] == ["c:NO_FORECAST", "before:COVERAGE", "wait:COVERAGE"]


def test_exact_equality_after_uncertainty_deduction_is_not_an_advantage():
    plan = dict(comparison=["a", "b"], minimum_delta="0.01", uncertainty="1", max_drawdown="1")
    rows = dict(a=_row("0.01", "0"), b=_row("0.17", "0"))
    phase = s._phase(plan, "comparison", rows)
    assert phase["reasons"] == ["before:MARGIN", "wait:MARGIN"]
    for stats in phase["stats"].values():
        assert D(stats["lower"]) == D("0.01")
        assert D(stats["standard_error"]) == D("0.08")


def test_decision_is_independent_of_display_rounding_and_keeps_small_differences():
    plan = dict(uncertainty="1", minimum_delta="1")
    tiny = D("1e-30")
    larger = s.paired_delta("1", "-1e-30")
    smaller = s.paired_delta("1", "1e-30")
    assert larger - D(1) == D(1) - smaller == tiny
    for value, passed in ((larger, True), (D(1), False), (smaller, False)):
        result = s.paired_margin([value] * 3, plan)
        assert D(result["lower"]) == 1
        assert result["above_minimum"] is passed


@pytest.mark.parametrize(
    "factor,passed",
    [("1.7320508075688772935274463415", True), ("1.7320508075688772935274463416", False)],
)
def test_irrational_standard_error_threshold(factor, passed):
    # Mean 2, sample variance 1. The crossover is sqrt(3).
    result = s.paired_margin([D(1), D(2), D(3)], dict(uncertainty=factor, minimum_delta="1"))
    assert result["above_minimum"] is passed
