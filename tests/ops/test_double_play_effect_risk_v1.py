"""I37. Isolated journal and original owners with synthetic, reproducible market packets."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal as D, localcontext

import pytest

from src.experiments import double_play_effect_risk_v1 as risk
from src.experiments.double_play_comparison_lock_v1 import sealed
from tests.ops import test_double_play_effect_costs_v1 as old

prior = old.prior
steps = old.steps
pin = old.pin
NS = old.NS


@pytest.fixture(scope="module")
def bundle():
    return old.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle, request):
    with contextmanager(old.trial.__wrapped__)(monkeypatch, bundle, request) as t:
        yield t


def inputs(t, **kwargs):
    a = prior.inputs(t, **kwargs)
    steps(a)[:] = [
        prior.step(i, *p) for i, p in enumerate([(121, 128), (112, 112), (128, 138), (122, 115)])
    ]
    return pin(a)


def body(a):
    return risk.evaluate(**pin(a))["body"]


def test_reached_effect_and_consumer_controls(trial):
    a = inputs(trial)
    original, journal = deepcopy(a), deepcopy(trial.body)
    report = risk.evaluate(**a)
    b = risk.verify(report, trusted=report["sha256"], **a)
    assert a == original and trial.body == journal
    assert b["costs"] == risk.costs.evaluate(**a)["sha256"]
    assert b["source"] == risk.effect.replay(**a)["sha256"]
    assert b["authority"] == "NONE" and b["independent_improvement"] is None
    assert not any(
        b[k]
        for k in (
            "trainable",
            "training_allowed",
            "productive_apply_authorized",
            "automatic_follow_up",
        )
    )
    assert b["protection_quality"] == "UNRESOLVED" and b["avoided_loss"] is None
    assert b["independent_regime_reference"] is None
    assert b["counts"] == dict(
        supplied=4,
        reviewed=4,
        frames=4,
        permission_stops=0,
        controls=8,
        consistent=4,
        valued_pairs=1,
        consistent_pairs=1,
        changed_pairs=1,
    )
    assert b["coverage"]["pre"]["test"]["status"] == "PASS"
    assert b["coverage"]["pre"]["counts"] == {"bull": 2, "bear": 2}
    assert b["coverage"]["market"]["counts"] == {"trending": 4}
    for key in ("market", "paired_market", "paired_pre"):
        assert b["coverage"][key]["test"]["status"] == "BLOCKED"
    assert b["coverage"]["paired_pre"]["counts"] == {"bull": 1}
    for i, r in enumerate(b["rows"]):
        c = r["context"]
        assert c["pre"] == ("bear" if i % 2 == 0 else "bull")
        assert c["mechanical"]["after"] == ("bull" if i % 2 == 0 else "bear")
        assert c["reference"] == [105, 128, 112, 138][i]
        assert c["mechanical"]["persisted"] == [121, 112, 128, 122][i]
        assert c["mechanical"]["counter"] == 16 and c["local"] == "MATCH"
        assert c["feature_count"] == 5 + 2 * i
        assert r["selected"] == "TURN" and r["stop"] is None
        assert r["fills"] == {"TURN": "FILLED", "CLOSE": "FILLED"}
        assert set(r["controls"]) == {"TURN", "CLOSE"}
        assert len({v["replay"] for v in r["controls"].values()}) == 2
        for control in r["controls"].values():
            assert control["status"] == "BLOCKED" and control["preceding_frames"] == i
        if i < 3:
            assert r["effect"] is r["with_branch"] is r["without_branch"] is None
    last = b["rows"][-1]
    assert (last["with_branch"], last["without_branch"], last["effect"]) == (
        "TURN",
        "CLOSE",
        "4.763",
    )
    assert last["branches"]["TURN"]["terminal"] == "61.599"
    assert last["branches"]["CLOSE"]["terminal"] == "56.836"


def test_original_synthetic_book_is_not_switch_evidence(trial):
    b = body(prior.inputs(trial))
    assert b["counts"]["consistent"] == b["counts"]["consistent_pairs"] == 0
    assert b["counts"]["valued_pairs"] == 1 and b["rows"][-1]["effect"] == "4.763"
    assert [r["context"]["mechanical"]["counter"] for r in b["rows"]] == [0, 0, 3, 0]
    assert all(r["context"]["local"] == "NO_SWITCH" for r in b["rows"])
    assert all(v["test"]["status"] == "BLOCKED" for v in b["coverage"].values())


@pytest.mark.parametrize(
    "distance,expected",
    [("16", "MATCH"), ("15.999999999999998", "MATCH"), ("15.9999999999999999", "PRECISION")],
)
def test_native_inclusive_trigger_and_precision(trial, distance, expected):
    a = inputs(trial)
    steps(a)[-1]["distance"] = distance
    r = body(a)["rows"][-1]
    assert r["context"]["local"] == expected
    assert r["context"]["consistent_prefix"] is (expected == "MATCH")


@pytest.mark.parametrize("mode", ["counter", "trigger", "mark", "precision"])
def test_failed_prefix_cannot_be_repaired_by_future_profit(trial, mode):
    a = inputs(trial)
    e = steps(a)[0]
    if mode == "counter":
        e["counter"] = "15"
    elif mode == "trigger":
        e["trigger"] = 629
    elif mode == "mark":
        e["exit"]["mark"] = "119"
    else:
        e["exit"]["mark"] = "121.00000000000000001"
    b = body(a)
    assert (
        b["rows"][0]["context"]["local"]
        == dict(
            counter="COUNTER_MISMATCH",
            trigger="UNBOUND_TRIGGER",
            mark="NO_SWITCH",
            precision="PRECISION",
        )[mode]
    )
    assert b["rows"][-1]["context"]["local"] == "MATCH"
    assert b["rows"][-1]["effect"] == "4.763"
    assert not b["counts"]["consistent_pairs"]


def test_market_mid_and_direction_are_distinct(trial):
    a = inputs(trial)
    # Mid 100 equals the first mid. The mark and consumed ask remain unchanged.
    steps(a)[0]["exit"]["book"]["bids"] = [["78", "5"]]
    b = body(a)
    first, second = b["rows"][:2]
    assert first["context"]["market"] == "ranging" and first["context"]["pre"] == "bear"
    assert first["context"]["mechanical"]["counter"] == 16
    assert first["context"]["market_changed"] is None
    assert second["context"]["market"] == "trending" and second["context"]["market_changed"]
    assert b["coverage"]["market"]["test"]["status"] == "PASS"
    assert b["coverage"]["paired_market"]["test"]["status"] == "BLOCKED"


def test_end_cannot_rewrite_switch_or_controls(trial):
    a = inputs(trial)
    good = body(a)
    steps(a)[-1]["events"] = [prior.previous.event(12, 932, 125)]
    loss = body(a)
    for x, y in zip(good["rows"], loss["rows"], strict=True):
        assert all(x[k] == y[k] for k in ("context", "frame", "selected", "permissions", "fills"))
    assert loss["rows"][-1]["effect"] == "-5.247"
    assert loss["coverage"] == good["coverage"]


def test_margin_uses_shocked_mark_and_signed_native_quantity(trial):
    b = body(inputs(trial))
    assert b["severity"] == 0.2 and b["max_drawdown_limit"] == 0.9 and b["minimum_share"] == 0.15
    for i, r in enumerate(b["rows"]):
        turn, close = (r["branches"][k] for k in ("TURN", "CLOSE"))
        assert turn["start"] == close["start"]
        for p in close["points"]:
            assert D(p["position"]) == D(p["maintenance"]) == D(p["shocked_maintenance"]) == 0
            assert p["equity"] == close["terminal"] and D(p["adverse"]) == D(p["equity"])
        for p in turn["points"]:
            pos = D(p["position"])
            mark = D(p["mark"])
            assert pos == (1 if i % 2 == 0 else -1)
            assert D(p["shocked_mark"]) == mark * (D("0.8") if pos > 0 else D("1.2"))
            assert D(p["adverse"]) == D(p["equity"]) - mark * D("0.2")
            assert D(p["shocked_maintenance"]) == D(p["shocked_mark"]) * D("0.02")
            assert not p["breached"]
    last = turn["points"][0]
    assert last["book_known_ns"] == 870 * NS and last["at_ns"] == 872 * NS
    assert D(last["adverse"]) == D("31.315") and D(last["shocked_maintenance"]) == D("2.928")
    assert turn["observations"]["stressed"]["max_dd"] == pytest.approx(1 - 31.315 / 57.957)


@pytest.mark.parametrize(
    "qty,status,breach", [(1, "PASS", False), (2, "FAIL", True), (3, "FAIL", True)]
)
def test_risk_shock_never_masquerades_as_a_real_veto(trial, qty, status, breach):
    a = inputs(trial)
    e = steps(a)[-1]
    e["target"] = e["guards"]["TURN"]["target"] = str(-qty)
    b = body(a)
    r = b["rows"][-1]
    turn = r["branches"]["TURN"]
    assert turn["test"]["status"] == status and turn["breach"] is breach
    assert r["branches"]["CLOSE"]["test"]["status"] == "PASS"
    assert (
        b["status"] == "REPLAYED"
        and r["selected"] == "TURN"
        and b["counts"]["permission_stops"] == 0
    )
    assert D(r["effect"]) == D("4.763") * qty
    if qty == 3:
        assert (
            D(turn["points"][0]["adverse"]) < 0 and turn["observations"]["stressed"]["max_dd"] > 1
        )


@pytest.mark.parametrize("role", ["TURN", "CLOSE", "BOTH"])
@pytest.mark.parametrize("index", [0, 3])
def test_actual_veto_is_absorbing_and_not_overridden(trial, role, index):
    a = inputs(trial)
    e = steps(a)[index]
    for k, g in e["guards"].items():
        if role in (k, "BOTH"):
            g["allowed"] = False
    snapshot = deepcopy(e)
    b = body(a)
    assert e == snapshot and b["status"] == "BLOCKED" and b["stop_before_frame"] == e["decision"]
    assert b["counts"]["permission_stops"] == 1 and b["counts"]["frames"] == index
    assert b["counts"]["controls"] == 2 * index
    assert b["counts"]["reviewed"] == index + 1
    r = b["rows"][-1]
    assert r["stop"] == "PERMISSION" and not all(r["permissions"].values())
    assert r["controls"] == r["fills"] == {}
    assert r["frame"] is r["effect"] is r["selected"] is r["risk_change"] is None
    assert b["avoided_loss"] is None


@pytest.mark.parametrize(
    "field,bad",
    [
        ("known", 871),
        ("known", 869),
        ("expires", 871),
        ("decision", "other"),
        ("position", "2"),
        ("target", "-1"),
        ("source", ""),
        ("allowed", 0),
    ],
)
def test_first_denial_cannot_hide_malformed_other_permission(trial, field, bad):
    a = inputs(trial)
    guard = steps(a)[-1]["guards"]
    guard["TURN"]["allowed"] = False
    guard["CLOSE"][field] = bad
    with pytest.raises(ValueError, match="PROTECTION|GUARD"):
        body(a)


@pytest.mark.parametrize(
    "cause",
    ["GAP", "TURN", "PROTECTION", "DEPTH", "WAIT", "LATE", "CAPITAL", "NO_FILL", "MAINTENANCE"],
)
def test_account_or_measurement_stop_has_no_attributed_risk_change(trial, cause):
    a = inputs(trial)
    e = steps(a)[-1]
    if cause in ("GAP", "TURN", "PROTECTION"):
        e["events"][0]["interruption"] = cause
    elif cause == "DEPTH":
        e["target"] = e["guards"]["TURN"]["target"] = "-2"
        e["events"][0]["market"]["book"]["asks"] = [["116", "1"]]
    elif cause == "WAIT":
        e.update(events=[], completed_ns=931 * NS)
    elif cause == "LATE":
        e.update(events=[prior.previous.event(12, 938, 115)], completed_ns=939 * NS)
    elif cause == "CAPITAL":
        e["target"] = e["guards"]["TURN"]["target"] = "-5"
        e["exit"]["book"]["bids"] = [["121", "6"]]
    elif cause == "NO_FILL":
        e["exit"]["book"]["bids"] = [["121", "1"]]
    else:
        e["events"] = [prior.previous.event(12, 932, 300)]
    b = body(a)
    assert b["counts"]["permission_stops"] == 0 and b["stop_before_frame"] is None
    r = b["rows"][-1]
    assert r["stop"] == ("CAPITAL_OR_ACCOUNTING" if cause == "CAPITAL" else cause)
    assert r["branches"] is r["effect"] is r["risk_change"] is None
    assert b["counts"]["valued_pairs"] == 0
    assert r["selected"] == (None if cause in ("CAPITAL", "NO_FILL") else "TURN")


@pytest.mark.parametrize(
    "trial,status",
    [((580, 570), "EXPIRED"), ((1100, 1100), "FUNDING_UNRESOLVED")],
    indirect=["trial"],
)
def test_stop_before_guard_is_not_a_permission_veto(trial, status):
    a = inputs(trial, deadline=625)
    b = body(a)
    assert b["status"] == status and b["stop_before_frame"] == "d1"
    assert not b["rows"] and b["counts"]["permission_stops"] == 0
    assert not b["counts"]["controls"]


def test_same_action_has_no_incremental_risk(trial):
    a = inputs(trial)
    steps(a)[1]["events"] = [prior.previous.event(8, 772, 105)]
    r = body(a)["rows"][-1]
    assert r["with_branch"] == r["without_branch"] == "TURN"
    assert r["risk_change"]["stress_drawdown_delta"] == 0
    assert D(r["risk_change"]["shortfall_delta"]) == 0 and D(r["effect"]) == 0


def test_shock_breach_and_effect_are_separate(trial):
    a = inputs(trial)
    e = steps(a)[-1]
    e["target"] = e["guards"]["TURN"]["target"] = "-2"
    r = body(a)["rows"][-1]
    assert (
        r["effect"] == "9.526"
        and r["risk_change"]["breach_with"]
        and not r["risk_change"]["breach_without"]
    )
    assert D(r["risk_change"]["shortfall_delta"]) == D("0.062")
    assert r["risk_change"]["stress_drawdown_delta"] > 0


def test_reversed_choices_keep_the_correct_sign(trial):
    a = prior.inputs(trial, initial_end=115)
    prior.delayed(a, 860 * NS)
    steps(a)[1]["events"] = [prior.previous.event(8, 772, 109)]
    e = steps(a)[-1]
    e["target"] = e["guards"]["TURN"]["target"] = "-5"
    e["exit"]["book"]["bids"] = [["121", "6"]]
    b = body(a)
    r = b["rows"][-1]
    assert b["status"] == "PAUSED" and r["with_branch"] == "CLOSE" and r["without_branch"] == "TURN"
    assert D(r["effect"]) < 0 and r["risk_change"]["stress_drawdown_delta"] < 0
    assert D(r["risk_change"]["shortfall_delta"]) < 0


def test_intermediate_mark_affects_exposure_and_later_extreme(trial):
    a = inputs(trial)
    steps(a)[0]["events"] = [prior.previous.event(6, 660, 130), prior.previous.event(7, 692, 128)]
    for e in steps(a)[1:]:
        for raw in [e["exit"], e["events"][0]["market"]]:
            raw["sequence"] += 1
            raw["source"] = risk.digest(["new", raw["sequence"]])
    b = body(a)
    assert len(b["rows"][0]["branches"]["TURN"]["points"]) == 3
    c = b["rows"][1]["context"]
    assert c["reference"] == 130 and c["mechanical"]["counter"] == 18
    assert c["local"] == "COUNTER_MISMATCH" and not b["counts"]["consistent_pairs"]


def test_follow_rebuilds_without_duplicating_or_relaxing_history(trial):
    a = inputs(trial)
    first = old.waiting(a)
    del first["saved"]
    damaged = deepcopy(a)
    damaged["saved"]["sha256"] = "bad"
    with localcontext() as ctx:
        ctx.prec = 7
        pending, recovered, again = list(risk.follow([first, damaged, a]))
    assert [x["recovery"] for x in (pending, recovered, again)] == [
        "MISSING",
        "CORRUPT",
        "VERIFIED",
    ]
    assert pending["report"]["body"]["status"] == "WAIT"
    assert (
        pending["report"]["body"]["rows"][-1]["context"]
        == again["report"]["body"]["rows"][-1]["context"]
    )
    assert recovered["report"] == again["report"] == risk.evaluate(**a)
    assert again["costs"]["sha256"] == again["report"]["body"]["costs"]
    changed = deepcopy(a)
    steps(changed)[0]["counter"] = "17"
    with pytest.raises(ValueError, match="I36_HISTORY"):
        list(risk.follow([a, pin(changed)]))


@pytest.mark.parametrize(
    "damage", ["anchor", "source", "continuation", "signal", "regime", "pressure", "veto", "result"]
)
def test_untrusted_or_resealed_evidence_cannot_be_credited(trial, damage):
    a = inputs(trial)
    b = body(a)
    r = b["rows"][-1]
    if damage == "anchor":
        a["trusted_first"] = "a" * 64
    elif damage == "source":
        a["proof"]["source"]["body"]["exit"]["mark"] = "101"
    elif damage == "continuation":
        steps(a)[0]["counter"] = "17"
    elif damage == "signal":
        r["context"]["mechanical"]["counter"] = 15
    elif damage == "regime":
        r["context"]["market"] = "ranging"
    elif damage == "pressure":
        r["branches"]["TURN"]["points"][0]["adverse"] = "500"
    elif damage == "veto":
        r["controls"]["TURN"]["status"] = "ALLOW"
    else:
        r["effect"] = "77"
    report = sealed(b)
    with pytest.raises(ValueError, match="SEAL|READBACK"):
        risk.verify(report, trusted=report["sha256"], **a)


def test_failed_intervention_is_rejected(monkeypatch, trial):
    a = inputs(trial)
    monkeypatch.setattr(risk.effect, "_allowed", lambda *args: True)
    with pytest.raises(ValueError, match="I37_VETO"):
        body(a)


@pytest.mark.parametrize(
    "minor,major,status", [(0, 10, "BLOCKED"), (2, 18, "FAIL"), (3, 17, "PASS")]
)
def test_regime_coverage_excludes_missing_labels(minor, major, status):
    rows = [
        dict(context=dict(market=m)) for m in ["ranging"] * minor + ["trending"] * major + [None]
    ]
    out = risk._coverage(rows, "market", risk.stress.sl04.canonical_robustness_policy_v1())
    assert out["missing"] == 1 and sum(out["counts"].values()) == minor + major
    assert out["test"]["status"] == status


@pytest.mark.parametrize("position,mark,maintenance", [(2, "80", "3.20"), (-2, "120", "4.80")])
@pytest.mark.parametrize("increment", ["0", "0.000000001", "-0.000000001"])
def test_shock_at_exact_maintenance_boundary(position, mark, maintenance, increment):
    contract = prior.previous.CONTRACT
    equity = D(40) + D(maintenance) + D(increment)
    p = risk._checkpoint(D(position), D(100), equity, contract, D("0.2"))
    assert D(p["shocked_mark"]) == D(mark)
    assert D(p["adverse"]) == D(maintenance) + D(increment)
    assert D(p["shocked_maintenance"]) == D(maintenance)
    assert p["breached"] is (D(increment) < 0)
    assert D(p["shortfall"]) == max(D(0), -D(increment))


def test_guard_withdrawal_cannot_be_hidden_by_later_bad_data(trial):
    a = inputs(trial)
    steps(a)[0]["guards"]["CLOSE"]["allowed"] = False
    steps(a)[1]["exit"]["book"] = {}
    b = body(a)
    assert b["stop_before_frame"] == "d1" and b["counts"]["reviewed"] == 1
    assert b["counts"]["frames"] == b["counts"]["valued_pairs"] == 0


def test_empty_stream_and_closed_origin_are_not_warmup_evidence(trial):
    assert list(risk.follow([])) == []
    b = body(inputs(trial, net="-0.4"))
    assert b["status"] == "PAUSED" and b["stop_before_frame"] is None
    assert b["rows"] == [] and b["coverage"]["pre"]["test"]["status"] == "BLOCKED"
