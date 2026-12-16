"""Step 17 uses local, synthetic data and the actual GVEF evaluator."""

from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path

import pytest

from scripts.ops import prepare_double_play_challenger_v1 as cli
from src.experiments import double_play_challenger_v1 as review
from tests.ops.test_double_play_robustness_v1 import paired


def claim_and_trace():
    req = dict(
        baseline=dict(immediate_reopen="ALWAYS"),
        candidate=dict(immediate_reopen="ONLY_POSITIVE_EXPECTED_NET"),
    )
    assignment = review.plans.reopening._gvef_input(req)
    trace = cli.g.ReplayTraceV1.model_validate(assignment["trace"])
    claim = dict(
        session="session",
        baseline=review.digest("a"),
        candidate=review.digest("b"),
        paths={k: review.digest(k) for k in (*review.ROLES, "original")},
        review="registration",
        dataset=review.digest("prices"),
        source=dict(tree=cli.source_tree_digest_v1()),
        evaluator=assignment["evaluator"],
        costs="paper",
        horizon=60,
        target="net",
        currency="USD",
        question="reopen",
    )
    return claim, trace


@pytest.fixture(scope="module")
def evaluated():
    claim, trace = claim_and_trace()
    pair = dict(
        split=dict(session=claim["session"]),
        review=claim,
        arms={k: dict(identity=dict(git_sha="a" * 40)) for k in review.ROLES},
    )
    before = Path.cwd()
    receipt = cli.independent(
        trace, claim, pair, 0, "2026-01-01T00:00:00Z", claim["source"]["tree"]
    )
    assert Path.cwd() == before
    return receipt, claim, trace


def test_mechanism_does_not_certify_economics(evaluated):
    summary = review.validate_receipt(*evaluated)
    assert summary["status"] == "PASS" and summary["economic_status"] == "BLOCKED"
    assert summary["scope"] == "OPT_PARAMETER_AND_NO_APPLY"
    assert {v["domain"] for v in summary["excluded"]} == set(review.EXCLUDED)


def reseal(receipt):
    system, domain = receipt["system"], receipt["domain"]
    system["plan_id"] = domain["plan_id"] = review.binding_digest_v1("plan.v1", system["plan"])
    key = review.binding_digest_v1("domain", domain)
    receipt["domain_id"] = system["domains"][review.DOMAIN]["receipt_id"] = key
    receipt["system_id"] = review.binding_digest_v1("system", system)


@pytest.mark.parametrize(
    "change",
    ["swap", "order", "domain", "repeat", "economics", "path", "missing", "apply", "label"],
)
def test_even_rehashed_misbound_receipts_are_rejected(evaluated, change):
    receipt, claim, trace = evaluated
    receipt = deepcopy(receipt)
    domain = receipt["domain"]
    system = receipt["system"]
    ctx = domain["context"]
    if change == "swap":
        ctx["baseline_identity"], ctx["candidate_identity"] = (
            ctx["candidate_identity"],
            ctx["baseline_identity"],
        )
    elif change == "order":
        domain["calls"].reverse()
    elif change == "domain":
        required = system["plan"]["required"][0]
        required.update(domain="self_learning", requirement_id=review.CONTRACTS["self_learning"][0])
        domain["requirement"] = required
    elif change == "missing":
        system["plan"]["not_required"].pop()
    elif change == "repeat":
        domain["calls"].pop()
    elif change == "economics":
        system["economic_quality"]["status"] = "PASS"
    elif change == "apply":
        system["productive_apply_authorized"] = True
    elif change == "label":
        domain["calls"][0]["result"]["verdict"] = "FAIL"
    else:
        ctx["config_identity"]["config_digest"] = review.digest("different")
    reseal(receipt)
    with pytest.raises(ValueError, match="CHALLENGER"):
        review.validate_receipt(receipt, claim, trace)


@pytest.mark.parametrize("incomplete", [False, True])
def test_sl06_pair_without_any_ranking(incomplete, monkeypatch):
    arms, spec, account, when = paired(incomplete)
    spec["session"] = "paper"
    proof = dict(arms=arms, comparison=review.stress.compare(arms, spec, account, when))
    claim = {k: a["sl04"]["experiment_id"] for k, a in arms.items()}
    claim.update(session="paper", paths=dict(original="archived"))
    monkeypatch.setattr(
        review.sl06, "_rank_comparable_subset", lambda **kw: pytest.fail("unwanted ranking")
    )
    result = review.pair_check(claim, spec, account, proof)
    assert result["ranking"] is result["scores"] is None and not result["swapped"]
    assert result["status"] == ("REJECTED_COMPARABILITY" if incomplete else "INSUFFICIENT_EVIDENCE")
    assert result["original"] == "archived"
    claim["baseline"], claim["candidate"] = claim["candidate"], claim["baseline"]
    with pytest.raises(ValueError, match="RANKING"):
        review.pair_check(claim, spec, account, proof)


def fill():
    return dict(
        quantity="2",
        side="SELL",
        fee="0.198",
        notional="198",
        mark_price="100",
        slippage_cost="2",
        fill_price="99",
        instrument_id="TEST",
    )


@pytest.mark.parametrize(
    "field", ["fee", "notional", "mark_price", "slippage_cost", "fill_price", "quantity"]
)
def test_missing_cost_is_not_zero(field):
    data = fill()
    del data[field]
    with pytest.raises(ValueError, match="COST_MISSING"):
        review.cost(data, D(1), D(".001"), "TEST")


def test_cash_charges_fee_once_and_keeps_slippage_in_the_price():
    assert review.cost(fill(), D(1), D(".001"), "TEST") == (-2, D("197.802"), D(".198"))
    with pytest.raises(ValueError, match="COST"):
        review.cost(dict(fill(), fee="0"), D(1), D(".001"), "TEST")


def test_endpoint_is_mandatory_and_fee_credit_can_exceed_observed_advantage():
    accounts = dict(baseline=dict(net=None, fees="2"), candidate=dict(net="2", fees="0.5"))
    assert review.net_effect(accounts, dict(comparison=dict(status="UNPAIRED")))["delta"] is None
    accounts["baseline"]["net"] = "1"
    result = review.net_effect(accounts, dict(comparison=dict(status="DIAGNOSTIC_ONLY", delta="1")))
    assert result["before_fees"] == "-0.5" and result["economic_confirmation"] == "BLOCKED"


def feedback():
    claim = dict(
        session="s",
        baseline="a",
        candidate="b",
        paths=dict(original="o"),
        currency="USD",
        horizon=dict(forecast_seconds=60),
        question="q",
        review="binding",
    )
    judgements = dict(
        mechanism=dict(economic_status="BLOCKED"),
        decision_fidelity={},
        protection={},
        execution={},
        net_effect={},
    )
    match = dict(
        champion="a",
        challenger="b",
        ranking=None,
        original="o",
        swapped=False,
        exclusions=["NO_UNSEEN_PERIOD"],
        status="INSUFFICIENT_EVIDENCE",
    )
    rows = [
        dict(
            status="LOSS",
            delta="-0.01",
            window="MEASURED",
            decision="1",
            reason="ISOLATED_WINDOW_ONLY",
            reached=False,
        ),
        dict(status="INSUFFICIENT_EVIDENCE", reason="LATE", decision="2", reached=True),
    ]
    return dict(
        claim=claim,
        judgements=judgements,
        match=match,
        cases=rows,
        authority="NONE",
        productive_apply_authorized=False,
    )


def test_feedback_retains_loss_and_unknown_as_distinct_and_non_trainable():
    result = feedback()
    index = review.learning_input(result, review.digest(result))
    assert index["outcomes"]["LOSS"][0]["delta"] == "-0.01"
    assert not index["outcomes"]["LOSS"][0]["reached"]
    assert index["outcomes"]["INSUFFICIENT_EVIDENCE"][0]["delta"] is None
    assert not index["trainable"] and index["recipient"] == "SELF_LEARNING"


@pytest.mark.parametrize(
    "change", ["relabel", "duplicate", "unmeasured", "drop", "swap", "authority"]
)
def test_learning_consumer_rejects_misleading_labels(change):
    result = feedback()
    anchor = review.digest(result)
    if change == "relabel":
        result["cases"][0]["status"] = "WIN"
    elif change == "duplicate":
        result["cases"] *= 2
    elif change == "unmeasured":
        result["cases"][1]["delta"] = "0"
    elif change == "drop":
        result["cases"].pop()
    elif change == "swap":
        result["match"]["swapped"] = True
    else:
        result["productive_apply_authorized"] = True
    with pytest.raises(ValueError, match="CHALLENGER"):
        review.learning_input(result, anchor if change == "drop" else review.digest(result))


def test_close_prevents_later_decisions():
    row = dict(role="EXIT", decision="id")
    assert review.verify_action("candidate", row, dict(action="PAUSED"), {}, D(0), False, True)
    with pytest.raises(ValueError, match="ACTION"):
        review.verify_action("candidate", row, dict(action="TURN"), {}, D(0), False, True)


def test_veto_cannot_be_turned_into_a_booked_reversal():
    row = dict(role="EXIT", decision="id", old="1", cohort="EXIT_VETO")
    with pytest.raises(ValueError, match="ACTION"):
        review.verify_action(
            "baseline", row, dict(action="TURN", decision="id", fill={}), {}, D(1), False, True
        )


def windows(previous, actual):
    sources = []
    forecast = []
    choice = "TURN" if previous > 0 else "CLOSE"
    for i, net in enumerate((previous, actual)):
        at = 1 + 100 * i
        entry = dict(decision=str(i), side="LONG", nominal="100", observed=at)
        row = dict(
            role="EXIT",
            cohort="COMMON_EXIT",
            target="1",
            mark="100",
            stamp=at + 1,
            observed=at,
            decision=str(i),
            windows={
                "60": dict(
                    status="MEASURED",
                    known_at=at + 62,
                    turn_minus_exit=str(net),
                    exit_minus_hold="1",
                    flows=dict(H="-1", S="0", U=str(net)),
                )
            },
        )
        frozen = dict(
            sha256=review.digest(entry),
            body=dict(entry=entry, horizon_seconds=60, training=[dict(decision="0")] if i else []),
        )
        read = dict(
            candidate=choice if i else None,
            baseline="TURN",
            read_net_quote=str(D(previous) / 100 * 100) if i else None,
        )
        sources.append(row)
        forecast.append(
            dict(
                fill=at + 1,
                frozen=frozen,
                choices=dict(base=read),
                scores=dict(base=dict(delta=str(-net if choice == "CLOSE" else 0))),
            )
        )
    return dict(rows=sources, unit="1"), dict(horizons={"60": dict(rows=forecast)})


@pytest.mark.parametrize(
    "prior,actual,expected",
    [(1, -2, "TIE"), (-1, 2, "LOSS"), (-1, -2, "WIN"), (0, 2, "LOSS"), (-1, 0, "TIE")],
)
def test_pre_fill_forecast_kept_separate_from_the_later_outcome(prior, actual, expected):
    rows = review.choices(*windows(prior, actual), 60)
    assert rows["0"]["status"] == "INSUFFICIENT_EVIDENCE" and "delta" not in rows["0"]
    assert rows["1"]["status"] == expected
    assert rows["1"]["choice"] == ("TURN" if prior > 0 else "CLOSE")


@pytest.mark.parametrize("known", [101, 102])
def test_label_known_at_or_after_the_packet_is_not_training(known):
    comparison, forecast = windows(1, 2)
    comparison["rows"][0]["windows"]["60"]["known_at"] = known
    with pytest.raises(ValueError, match="FORECAST"):
        review.choices(comparison, forecast, 60)
