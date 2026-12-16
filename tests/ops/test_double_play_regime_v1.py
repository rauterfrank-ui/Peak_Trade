"""SL08 decision-time boundaries and separate protection evidence."""

import gzip
import json

import pytest

from scripts.ops.prepare_double_play_regime_v1 import load, report
from src.experiments import double_play_regime_v1 as study
from src.experiments.double_play_regime_v1 import digest


def evaluate(answer="STOP", danger=True, change=None):
    state = dict(active=True, known=8, expires=10, answer=answer, key="d", source="switch")
    ref = dict(danger=danger, known=9, expires=11, independent=True, key="d", source="oracle")
    ref.update(change or {})
    return study.protection(
        "d",
        10,
        response=state,
        reference=ref,
        trusted_response=digest(state),
        trusted_reference=digest(ref),
    )


@pytest.mark.parametrize(
    "answer,danger,label",
    [
        ("STOP", True, "JUSTIFIED_STOP"),
        ("STOP", False, "FALSE_ALARM"),
        ("ALLOW", True, "MISSED_DANGER"),
        ("ALLOW", False, "CORRECT_RELEASE"),
    ],
)
def test_answer_is_not_enforcement(answer, danger, label):
    v = evaluate(answer, danger)
    assert v["quality"] == label and v["blocked_action"] is v["damage"] is None


@pytest.mark.parametrize(
    "change",
    [
        dict(key="other"),
        dict(known=11),
        dict(expires=9),
        dict(independent=False),
        dict(source="switch"),
        dict(danger=1),
        dict(known=True),
    ],
)
def test_bad_reference(change):
    with pytest.raises(ValueError, match="REFERENCE"):
        evaluate(change=change)


def test_missing_or_untrusted():
    assert study.protection("d", 10)["quality"] == "UNRESOLVED"
    state = dict(active=True, known=8, expires=10, answer="STOP", key="d", source="switch")
    assert (
        study.protection("d", 10, response=state, trusted_response=digest(state))["quality"]
        == "UNRESOLVED"
    )
    with pytest.raises(ValueError):
        study.protection("d", 10, response=state, trusted_response="forged")


def test_enforcement_and_loss_need_distinct_links():
    v = evaluate(danger=False)
    b = dict(
        key="d",
        response=v["response_digest"],
        blocked=True,
        action="TURN",
        consumer_receipt="consumer",
    )
    args = dict(block=b, trusted_block=digest(b))
    result = study.intervention(v, "d", **args)
    assert result["blocked_action"] == "TURN" and result["damage"] is None
    impact = dict(
        block=digest(b),
        currency="USD",
        matched_inputs=True,
        changed=["enforcement"],
        complete=True,
        baseline_receipt="a",
        blocked_receipt="b",
        permitted_net="1.25",
        stopped_net="-0.25",
    )
    assert (
        study.intervention(v, "d", **args, impact=impact, trusted_impact=digest(impact))["damage"][
            "signed_loss"
        ]
        == "1.50"
    )
    impact["changed"].append("fees")
    with pytest.raises(ValueError, match="IMPACT"):
        study.intervention(v, "d", **args, impact=impact, trusted_impact=digest(impact))
    with pytest.raises(ValueError, match="BLOCK"):
        study.intervention(evaluate("ALLOW"), "d", **args)


def row():
    return dict(
        decision="d",
        decision_time="1970-01-01T00:01:04Z",
        mark_time=62,
        mark_received="1970-01-01T00:01:03Z",
        mark="100",
        valid_until=64,
        market_context="m",
        market_regime="ranging",
        regime_pre="bear",
        side="short",
        side_in="short_armed",
        episode="e",
        entry_time=60,
        entry_price="99",
        contracts="-1",
        previous_snapshot="s",
        confirmation_in="c",
        L6_sigma=0.01,
        L8_reference_before=99,
        L8_reference_after=99,
        L9_counter=1,
        distance=1,
        c1_open=0,
        card="p",
        phase="mechanical_step",
        replay_side="short_armed",
        L7_valid=True,
        exit_inputs=dict(
            existing_position_side="short",
            safety_mode="normal",
            trading_gate="entry_allowed",
            safety_exit_signal=False,
            hard_risk_reduction_signal=False,
            data_integrity_state="trusted",
            clock_trust_valid=True,
            strategy_invalidation_signal=True,
        ),
        regime_post="bull",
        reference_persisted=100,
        side_out="long",
        L10_reset=True,
        snapshot="next",
        confirmation_out="c",
        composition="no_action",
        outcome="exit",
        direct_flip=False,
        observation="duplicate",
        strategy_advance=False,
        survival=None,
        suitability=None,
        assessment=None,
        reasons=["strategy_invalidation_exit"],
        seal_id="a",
        signal=dict(triggered=True, reason_code="l10_scope_switch_exit:a"),
        exit_input_digest="input",
        without_L10=dict(outcome="hold", reasons=["existing_short_hold"]),
    )


def test_equal_distance_and_no_lookahead():
    r = row()
    ctx = study.before(r)
    assert ctx["switch"] and ctx["market_regime"] == "ranging" and ctx["regime_pre"] == "bear"
    assert study.before(dict(r, regime_post="bear", fill_price="999", outcome="hold")) == ctx
    act = study.decision(r, ctx)
    assert act["control"]["result"]["outcome"] == "hold"
    assert act["survival"] == act["suitability"] == "NOT_REEVALUATED"


@pytest.mark.parametrize(
    "change",
    [
        dict(c1_open=4),
        dict(mark_time=64),
        dict(valid_until=63),
        dict(side="long"),
        dict(regime_pre="bull"),
        dict(L7_valid=False),
        dict(L8_reference_after=100),
        dict(distance=2),
        dict(L9_counter=0),
        dict(L6_sigma=0),
        dict(entry_time=63),
        dict(confirmation_out="new"),
        dict(strategy_advance=True),
        dict(survival=True),
        dict(suitability=True),
        dict(direct_flip=True),
        dict(regime_post="bear"),
        dict(without_L10=dict(outcome="exit")),
        dict(reference_persisted=99),
    ],
)
def test_corrupt_chain(change):
    r = dict(row(), **change)
    with pytest.raises(ValueError):
        study.decision(r, study.before(r))


@pytest.mark.parametrize("switch,value", [(True, "-2"), (False, "2")])
def test_exit_only_same_position(switch, value):
    leg = dict(change="1", side="BUY")
    w = dict(
        exit_status="BOOK_ONLY",
        status="BLOCKED",
        target_time=100,
        book_time=101,
        receipt=102,
        legs=dict(close=dict(leg, net="-12"), hold=dict(leg, net="-10")),
        exit_minus_hold="-2",
    )
    assert study.observed_control(w, switch, 40)["chosen_exit_effect"] == value
    w["legs"]["hold"]["side"] = "SELL"
    with pytest.raises(ValueError, match="POSITION"):
        study.observed_control(w, switch, 40)


@pytest.mark.parametrize("status", ["END", "LATE", "DEPTH", "FUNDING_UNRESOLVED"])
def test_missing_never_zero(status):
    w = dict(exit_status=status, status=status, target_time=100)
    assert study.observed_control(w, False, 40)["chosen_exit_effect"] is None


def test_resealed_or_changed_input(tmp_path):
    p = tmp_path / "test.gz"
    body = dict(authority="NONE", productive_apply_authorized=False)
    anchor = digest(body)
    p.write_bytes(gzip.compress(json.dumps(study.sealed(body)).encode()))
    assert report(p, anchor) == body
    body["other"] = 1
    p.write_bytes(gzip.compress(json.dumps(study.sealed(body)).encode()))
    with pytest.raises(ValueError, match="REPORT"):
        report(p, anchor)
    with pytest.raises(ValueError, match="ARCHIVE"):
        load(p, anchor)


def test_drawdown_uses_previous_fill_and_running_peak():
    r = dict(row(), contracts="-1")
    b = dict(
        episode_after="e",
        time=60,
        target="-1",
        price="99",
        equity="101",
        floating="1",
        accounting="receipt",
    )
    sample = study.drawdown(r, b, 1, 100)
    assert sample == dict(equity="99", high="100", fraction="0.01", source="receipt")
    assert study.drawdown(dict(r, mark="98"), b, 1, 100)["high"] == "101"
    with pytest.raises(ValueError, match="BOOKING"):
        study.drawdown(r, dict(b, time=63), 1, 100)
