"""I36. Synthetic windows over the original isolated read, journal and account owners."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal as D, localcontext

import pytest

from src.experiments import double_play_effect_costs_v1 as costs
from src.experiments.double_play_comparison_lock_v1 import sealed
from tests.ops import test_double_play_outcome_effect_v1 as prior

NS = prior.NS


@pytest.fixture(scope="module")
def bundle():
    return prior.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle, request):
    with contextmanager(prior.trial.__wrapped__)(monkeypatch, bundle, request) as t:
        yield t


def steps(a):
    return a["continuation"]["body"]["steps"]


def pin(a):
    tape = sealed(a["continuation"]["body"])
    return dict(a, continuation=tape, trusted_continuation=tape["sha256"])


def body(a):
    return costs.evaluate(**pin(a))["body"]


def last(a):
    return body(a)["rows"][-1]["result"]


def test_read_through_every_window(trial):
    a = prior.inputs(trial)
    original, journal = deepcopy(a), deepcopy(trial.body)
    report = costs.evaluate(**a)
    b = costs.verify(report, trusted=report["sha256"], **a)
    assert a == original and trial.body == journal
    assert b["source"] == prior.effect.replay(**a)["sha256"]
    assert b["authority"] == "NONE" and b["independent_improvement"] is None
    assert not b["trainable"] and not b["training_allowed"] and not b["productive_apply_authorized"]
    assert b["currency"] == "USD" and b["horizon_seconds"] == 60
    assert b["counts"] == dict(
        supplied=4,
        frames=4,
        measured=4,
        paired=1,
        valued_pairs=1,
        changed=1,
        available_pairs=dict(fee=1, slippage=1, spread=1, liquidity=0),
    )
    one, two, three, four = b["rows"]
    assert [r["used"] for r in b["rows"]] == [False, True, False, True]
    for r in (one, two, three):
        result = r["result"]
        assert (
            not r["paired"]
            and result["weight"] is result["effect"] is result["effect_components"] is None
        )
        assert all(v["effect"] is None for v in result["scenarios"].values())
    assert two["included"] == "TURN" and two["omitted"] is None
    result = four["result"]
    assert result["weight"] == 1 and result["known_ns"] == 935 * NS
    assert len(set(result["fills"].values())) == 3
    assert result["components"] == result["effect_components"]
    assert {k: D(v) for k, v in result["components"].items()} == dict(
        mark=7, entry_execution=-1, end_execution=-1, fees=D("-0.237"), funding=0
    )
    assert result["effect"] == result["turn_minus_close"] == "4.763"
    assert result["scenarios"]["liquidity"] == dict(
        unavailable=["turn", "end", "close"], turn_minus_close=None, effect=None
    )


@pytest.mark.parametrize(
    "price,net,fee,tick",
    [
        (115, "4.763", "4.526", "2.763"),
        (119, "0.759", "0.518", "-1.241"),
        (125, "-5.247", "-5.494", "-7.247"),
    ],
)
def test_isolated_shocks_never_change_forecast_or_fills(trial, price, net, fee, tick):
    a = prior.inputs(trial)
    before = body(a)["rows"][-1]
    steps(a)[-1]["events"] = [prior.previous.event(12, 932, price)]
    after = body(a)["rows"][-1]
    assert before["frame"] == after["frame"]
    result = after["result"]
    for k in ("turn", "close"):
        assert result["fills"][k] == before["result"]["fills"][k]
    assert result["effect"] == net
    for axis, value in (("fee", fee), ("spread", tick), ("slippage", tick)):
        assert result["scenarios"][axis] == dict(
            unavailable=[], effect=value, turn_minus_close=value
        )


def test_native_depth_shared_reduction_and_repricing(trial):
    a = prior.inputs(trial)
    e = steps(a)[-1]
    e["target"] = e["guards"]["TURN"]["target"] = "-2"
    e["exit"]["book"]["bids"] = [["121", "1"], ["120", "3"]]
    e["events"][0]["market"]["book"]["asks"] = [["116", "1"], ["118", "2"]]
    r = last(a)
    # 121 + 2*120 - 121 - (116+118). Thinning removes the best price on both sides.
    assert D(r["account_minus_cash"]) == D("-1e-25")
    assert D(r["effect"]) == 6 - D("0.474")
    assert D(r["scenarios"]["liquidity"]["effect"]) == 4 - D("0.476")
    assert D(r["components"]["entry_execution"]) == -4
    assert D(r["components"]["end_execution"]) == -4


def test_missing_depth_of_only_turn_is_not_zero(trial):
    a = prior.inputs(trial)
    e = steps(a)[-1]
    e["exit"]["book"]["bids"].append(["120", "1"])
    e["events"][0]["market"]["book"]["asks"].append(["117", "1"])
    r = last(a)
    assert r["scenarios"]["liquidity"] == dict(
        unavailable=["turn"], turn_minus_close=None, effect=None
    )


def test_favorable_fill_survives_adverse_only_slippage_field(trial):
    a = prior.inputs(trial)
    steps(a)[-1]["exit"]["book"] = dict(bids=[["124", "5"]], asks=[["125", "5"]])
    r = last(a)
    assert D(r["components"]["entry_execution"]) == 2
    assert D(r["effect"]) == D("7.760")


def test_same_action_with_nonzero_reopen_value(trial):
    a = prior.inputs(trial)
    steps(a)[1]["events"] = [prior.previous.event(8, 772, 105)]
    r = last(a)
    assert r["weight"] == 0 and D(r["turn_minus_close"]) > 0
    assert D(r["effect"]) == 0 and all(D(v) == 0 for v in r["effect_components"].values())
    assert D(r["scenarios"]["fee"]["effect"]) == 0
    assert r["scenarios"]["liquidity"]["effect"] is None


def test_included_close_reverses_every_component(trial):
    a = prior.inputs(trial, initial_end=115)
    prior.delayed(a, 860 * NS)
    steps(a)[1]["events"] = [prior.previous.event(8, 772, 109)]
    b = body(a)
    r = b["rows"][-1]["result"]
    assert b["status"] == "PAUSED"
    assert r["weight"] == -1 and D(r["effect"]) == D("-4.763")
    for k, v in r["components"].items():
        assert D(v) == -D(r["effect_components"][k])
    assert D(r["scenarios"]["fee"]["effect"]) == D("-4.526")


@pytest.mark.parametrize(
    "stop", ["TURN", "PROTECTION", "GAP", "WAIT", "END", "LATE", "DEPTH", "MAINTENANCE"]
)
def test_open_pair_never_supplies_a_zero(stop, trial):
    a = prior.inputs(trial)
    e = steps(a)[-1]
    if stop in ("TURN", "PROTECTION", "GAP"):
        e["events"][0]["interruption"] = stop
    elif stop in ("WAIT", "END"):
        e.update(events=[], completed_ns=(931 if stop == "WAIT" else 937) * NS)
    elif stop == "LATE":
        e.update(events=[prior.previous.event(12, 938, 115)], completed_ns=939 * NS)
    elif stop == "DEPTH":
        e["target"] = e["guards"]["TURN"]["target"] = "-2"
        e["events"][0]["market"]["book"]["asks"] = [["116", "1"]]
    else:
        e["events"] = [prior.previous.event(12, 932, 300)]
    b = body(a)
    assert b["status"] == stop and b["rows"][-1]["result"] is None
    assert b["counts"]["paired"] == 1 and b["counts"]["valued_pairs"] == 0
    assert b["counts"]["measured"] == 3 and not any(b["counts"]["available_pairs"].values())


@pytest.mark.parametrize("cause", ["TURN", "CLOSE", "DEPTH", "FUNDING", "PAUSED", "EMPTY"])
def test_supplied_is_not_reached(cause, trial):
    a = prior.inputs(
        trial,
        deadline=900 if cause == "FUNDING" else 1150,
        net="-0.4" if cause == "PAUSED" else "0.4",
    )
    e = steps(a)[-1]
    if cause in ("TURN", "CLOSE"):
        e["guards"][cause]["allowed"] = False
    if cause == "DEPTH":
        e["exit"]["book"]["bids"] = [["121", "1"]]
    if cause == "EMPTY":
        steps(a).clear()
    b = body(a)
    assert b["counts"]["supplied"] == len(steps(a))
    assert b["status"] == dict(
        DEPTH="NO_FILL", PAUSED="PAUSED", FUNDING="FUNDING_UNRESOLVED", EMPTY="NO_LATER_EXIT"
    ).get(cause, "BLOCKED")
    assert b["counts"]["valued_pairs"] == 0
    assert b["counts"]["frames"] == (
        0 if cause in ("PAUSED", "EMPTY") else 4 if cause in ("DEPTH", "FUNDING") else 3
    )


def waiting(a):
    pending = deepcopy(a)
    steps(pending)[-1].update(events=[], completed_ns=931 * NS)
    return pin(pending)


def test_automatic_followup_idempotence_and_recovery(trial):
    a = prior.inputs(trial)
    first = deepcopy(a)
    steps(first).clear()
    prefix = deepcopy(a)
    steps(prefix).pop()
    stream = [pin(first), pin(prefix), waiting(a), a, a]
    original, journal = deepcopy(stream), deepcopy(trial.body)
    updates = list(costs.follow(iter(stream)))
    assert all(x["recovery"] == "VERIFIED" for x in updates)
    reports = [x["report"]["body"] for x in updates]
    assert [r["status"] for r in reports] == [
        "NO_LATER_EXIT",
        "REPLAYED",
        "WAIT",
        "REPLAYED",
        "REPLAYED",
    ]
    assert [r["counts"]["valued_pairs"] for r in reports] == [0, 0, 0, 1, 1]
    assert reports[2]["rows"][-1]["frame"] == reports[3]["rows"][-1]["frame"]
    assert reports[1]["rows"] == reports[3]["rows"][:-1]
    assert updates[-1] == updates[-2]
    assert trial.body == journal and stream == original


@pytest.mark.parametrize(
    "damage", ["missing", "amount", "seal", "malformed", "nan", "wrong_session"]
)
def test_rebuild_derived_copy_only(trial, damage):
    a = prior.inputs(trial)
    damaged = deepcopy(a)
    saved = damaged["saved"]
    if damage == "missing":
        del damaged["saved"]
    elif damage == "amount":
        saved["body"]["measurement"]["turn_minus_close"] = "999"
        damaged["saved"] = sealed(saved["body"])
    elif damage == "seal":
        saved["sha256"] = "0" * 64
    elif damage == "wrong_session":
        saved["body"]["session"] = "wrong"
    elif damage == "malformed":
        damaged["saved"] = {"bad": object()}
    else:
        saved["body"]["forecast"] = float("nan")
    with localcontext() as ctx:
        ctx.prec = 7
        out = next(costs.follow([damaged]))
    assert out["saved"] == a["saved"] and out["report"] == costs.evaluate(**a)
    assert out["recovery"] == ("MISSING" if damage == "missing" else "CORRUPT")
    assert damaged.get("saved") != out["saved"]


@pytest.mark.parametrize(
    "damage",
    ["anchor", "contract", "costs", "market", "followup", "continuation", "guard", "horizon"],
)
def test_source_damage_is_never_repaired(trial, damage):
    a = prior.inputs(trial)
    del a["saved"]
    if damage == "anchor":
        a["trusted_first"] = "a" * 64
    elif damage == "contract":
        from dataclasses import replace

        a["proof"]["contract"] = replace(a["proof"]["contract"], contract_size=D(2))
    elif damage == "costs":
        a["proof"]["costs"]["taker"] = "0.01"
    elif damage == "market":
        steps(a)[-1]["exit"]["mark"] = "121"
    elif damage == "followup":
        a["proof"]["followup"]["body"]["events"][-1]["market"]["mark"] = "101"
    elif damage == "continuation":
        a["trusted_continuation"] = "f" * 64
    elif damage == "guard":
        steps(a)[-1]["guards"]["TURN"]["allowed"] = False
    else:
        a["continuation"]["body"]["horizon_seconds"] = 180
        a = pin(a)
    with pytest.raises(ValueError):
        next(costs.follow([a]))


@pytest.mark.parametrize(
    "damage",
    [
        "retroactive",
        "changed_entry",
        "changed_history",
        "truncated",
        "clock",
        "origin",
        "stop",
        "completed",
    ],
)
def test_no_rewriting_a_stream(trial, damage):
    a = prior.inputs(trial)
    old = waiting(a)
    reason = "PENDING"
    if damage == "retroactive":
        steps(old)[-1]["completed_ns"] = 932 * NS
    elif damage == "changed_entry":
        steps(old)[-1]["counter"] = "17"
    elif damage == "changed_history":
        steps(old)[0]["counter"] = "17"
        reason = "HISTORY"
    elif damage == "truncated":
        steps(a).pop()
        reason = "HISTORY"
    elif damage == "clock":
        a["proof"]["as_of_ns"] -= 1
        reason = "STREAM"
    elif damage == "origin":
        a["trusted_first"] = "f" * 64
        reason = "STREAM"
    elif damage == "stop":
        steps(old)[-1]["completed_ns"] = 937 * NS
        reason = "STOPPED"
    elif damage == "completed":
        old = deepcopy(a)
        steps(a)[-1]["events"] = [prior.previous.event(12, 932, 125)]
        reason = "HISTORY"
    it = costs.follow([pin(old), pin(a)])
    next(it)
    with pytest.raises(ValueError, match="I36_" + reason):
        next(it)


def test_no_wait_with_future_tail(trial):
    a = waiting(prior.inputs(trial))
    steps(a).append(prior.step(4, 115, 110))
    with pytest.raises(ValueError, match="WAIT_TAIL"):
        body(a)


def test_positive_bid_at_tick_floor_does_not_authorize_zero_price(trial):
    a = prior.inputs(trial)
    steps(a)[-1]["events"][0]["market"]["book"]["bids"] = [["1", "1"]]
    result = last(a)
    assert result["scenarios"]["spread"]["unavailable"] == ["end"]
    assert result["scenarios"]["fee"]["effect"] == "4.526"


@pytest.mark.parametrize("field", ["position", "levels", "cash", "price", "fee"])
def test_cannot_disguise_a_discrepancy_as_rounding(trial, monkeypatch, field):
    a = prior.inputs(trial)
    e = steps(a)[-1]
    e["target"] = e["guards"]["TURN"]["target"] = "-2"
    e["exit"]["book"]["bids"] = [["121", "1"], ["120", "3"]]
    original = costs.effect._value

    def changed(branches, point, end, path, step, completed):
        if step["decision"] == "d4":
            receipt = step["executions"]["TURN"]
            if field == "cash":
                branches["TURN"].realized_pnl += D("1e-24")
            elif field == "levels":
                receipt["levels"][0][0] = "122"
            elif field == "position":
                step["before"]["position"] = "2"
            elif field == "fee":
                receipt["fill"]["fee"] = "0.360"
            else:
                receipt["fill"]["fill_price"] = "120.333"
        return original(branches, point, end, path, step, completed)

    monkeypatch.setattr(costs.effect, "_value", changed)
    with pytest.raises(ValueError, match="I35_(VWAP|RECONCILIATION)"):
        body(a)


@pytest.mark.parametrize("field", ["effect", "counts", "scenarios", "source", "authority"])
def test_resealed_report_needs_full_reproduction(trial, field):
    a = prior.inputs(trial)
    r = body(a)
    if field in ("effect", "scenarios"):
        r["rows"][-1]["result"][field] = None
    else:
        r[field] = None
    other = sealed(r)
    with pytest.raises(ValueError, match="I36_READBACK"):
        costs.verify(other, trusted=other["sha256"], **a)
