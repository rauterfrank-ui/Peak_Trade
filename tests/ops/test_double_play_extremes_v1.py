"""Synthetic fixed panels. No production thresholds or market sources."""

from fractions import Fraction as F
from math import comb

import pytest

from src.experiments import double_play_extremes_v1 as e
from tests.ops import test_double_play_criteria_v1 as t


@pytest.mark.parametrize("n", [1, 2, 7, 31, 83])
@pytest.mark.parametrize("alpha", [F(1, 20), F(1, 2080)])
def test_exact_endpoints_bracket_independent_fraction_sum(n, alpha):
    for k in sorted({0, 1, n // 2, n - 1, n}):
        u = e.upper(n, k, alpha)

        def cdf(x):
            return sum(comb(n, j) * x**j * (1 - x) ** (n - j) for j in range(k + 1))

        if k == n:
            assert u == 1
        else:
            assert cdf(u) <= alpha < cdf(u - F(1, e.GRID))


def test_unseen_loss_still_has_positive_upper_bound():
    a = e.extremes([F(1)] * 31, threshold=4, bound=150, alpha=F(1, 20))
    assert a["events"] == 0 and a["mean_loss_when_extreme"] is None
    assert F(".092") < F(a["probability_upper"]) < F(".093")
    assert F(a["loss_contribution_upper"]) > 13


def test_inclusive_extreme_vs_impossible_loss():
    a = e.extremes([F(-4), F(-150), F("-3.99")], threshold=4, bound=150, alpha=F(1, 20))
    assert a["events"] == 2 and a["mean_loss_when_extreme"] == "77"
    with pytest.raises(ValueError, match="SUPPORT_BREACH"):
        e.extremes([F("-150.00000000001")], threshold=4, bound=150, alpha=F(1, 20))


@pytest.mark.parametrize("n,k", [(0, 0), (1, 2), (2, -1), (True, 0), (1, False)])
def test_invalid_sample(n, k):
    with pytest.raises(ValueError, match="COUNT"):
        e.upper(n, k, F(1, 20))


def axis(bound="150", threshold="4", gain="1", prob=".01", budget="1", floor="0"):
    return dict(
        bound=bound,
        threshold=threshold,
        gain=gain,
        probability_limit=prob,
        contribution_limit=budget,
        floor=floor,
    )


def test_all_wins_but_expected_value_unresolved_and_tail_too_large():
    a = e.estimate([F(1)] * 31, axis(), F(1, 20))
    assert a["stressed_mean"] == "1" and F(a["net_lower"]) < 0
    assert not a["net_ok"] and not a["tail_ok"]
    assert e._ideal_count(axis(), F(1, 20), 120) is None


def test_minimum_best_case_is_sharp():
    p = axis(bound="10", prob=".1")
    n = e._ideal_count(p, F(1, 20), 512)
    assert n == 32
    for blocks in (n - 1, n):
        a = e.estimate([F(1)] * blocks, p, F(1, 20))
        assert (a["net_ok"] and a["tail_ok"]) == (blocks == n)


def test_large_winner_cannot_buy_confidence():
    p = axis(bound="5", prob=".2")
    a = e.estimate([F(-1)] * 30 + [F(100000)], p, F(1, 20))
    assert F(a["stressed_mean"]) > 0 and not a["net_ok"] and a["tail_ok"]


def test_contribution_and_probability_are_distinct():
    for prob, budget in [(".5", ".01"), (".01", "150")]:
        a = e.estimate([F(1)] * 31, axis(prob=prob, budget=budget), F(1, 20))
        assert not a["tail_ok"]


def test_exact_discrete_coverage_by_enumeration():
    # Exhaust every possible count for an independent two-point experiment.
    n = 31
    for prob in map(F, (".001", ".01", ".1", ".3", ".55", ".99")):
        missed = F(0)
        for losses in range(n + 1):
            xs = [F(-150)] * losses + [F(1)] * (n - losses)
            a = e.estimate(xs, axis(), F(1, 60))
            if F(a["net_lower"]) > 1 - 151 * prob or F(a["probability_upper"]) < prob:
                missed += comb(n, losses) * prob**losses * (1 - prob) ** (n - losses)
        assert missed <= F(1, 20)


def set_account(rows, i, candidate="1", delta="1", **kw):
    from decimal import Decimal

    costs = dict(
        currency="USD",
        arms=dict(
            candidate=dict(net=candidate),
            baseline=dict(net=str(Decimal(candidate) - Decimal(delta))),
        ),
    )
    t.edit(
        rows,
        i,
        net=delta,
        accounts=costs,
        support_check="PASS",
        support="PASS",
        stationarity="PASS",
        **kw,
    )


def bind_limits(r, contract=None):
    spec = t.native.prior.paper.CONTRACT.to_dict()
    if contract is None:
        spec.update(contract_size=".015")
        contract = dict(
            instrument=r["instrument"],
            currency=r["currency"],
            spec=t.digest(spec),
            risk_policy=r["risk_policy"],
            taker=".001",
        )
        r["contract"] = r["economics"]["contract"] = t.digest(contract)
    proof = dict(
        contract=contract,
        spec=spec,
        basis=t.digest("fixture external limits"),
        known_ns=280 * t.NS,
        through_ns=r["expiry_ns"],
        duration_ns=69 * t.NS,
        quantity="1",
        max_exits=1,
        low="95",
        high="125",
        max_mark="125",
        funding_abs_sum=".002",
    )
    r["economics"].update(support_proof=proof, basis=t.digest(proof))
    return proof


def series(n=31, regimes=("early",), wide=False, **options):
    r = t.economic_mandate(n=n, regimes=regimes)
    if not wide:
        for key in e.AXES:
            r["economics"][key].update(
                raw_loss_bound="2",
                threshold="1",
                probability_limit=".2",
                contribution_limit=".5",
                **options,
            )
    bind_limits(r)
    p, rows = t.panel(r)
    for i in range(n):
        set_account(rows, i, regime=regimes[i % len(regimes)])
    return p, rows


def test_disjoint_alpha_and_fixed_power():
    m = t.economic_mandate()
    m["design"].update(variants=4, budget=2)
    with pytest.raises(ValueError, match="ECONOMIC_POWER"):
        t.c._build(m)
    m = t.economic_mandate(n=100, regimes=("early", "late"))
    m["design"].update(variants=4, budget=2)
    plan = t.c._build(m)["body"]
    method = plan["methods"]["uncertainty_method"]
    assert F(method["alpha"]) == F(1, 20 * 8 * 13)
    assert method["blocks"] == 100 and F(method["power"]) >= F(4, 5)
    assert method["economics"]["axes"]["delta"]["best_case_blocks_per_regime"] is None


@pytest.mark.parametrize(
    "key,value",
    [
        ("basis", None),
        ("known_ns", 300 * t.NS),
        ("duration_ns", 82 * t.NS),
        ("min_span_ns", 3000 * t.NS + 1),
        ("currency", "USDT"),
        ("contract", t.digest("other")),
        ("risk_policy", t.digest("other")),
        ("candidate", None),
        ("extra", True),
    ],
)
def test_bad_bound_evidence(key, value):
    m = t.economic_mandate()
    m["economics"][key] = value
    with pytest.raises(ValueError, match="ECONOMICS"):
        t.c._build(m)


@pytest.mark.parametrize(
    "key,value",
    [
        ("raw_loss_bound", "0"),
        ("gain", "NaN"),
        ("probability_limit", "1"),
        ("contribution_limit", "-1"),
        ("threshold", "151"),
        ("threshold", True),
    ],
)
def test_invalid_amount(key, value):
    m = t.economic_mandate()
    m["economics"]["delta"][key] = value
    with pytest.raises(ValueError):
        t.c._build(m)


@pytest.mark.parametrize(
    "key,value,action",
    [
        ("support", "UNKNOWN", "STOP_UNVERIFIED_ECONOMICS"),
        ("stationarity", "FAIL", "STOP_UNVERIFIED_ECONOMICS"),
        ("accounts", None, "STOP_ACCOUNT_SCOPE"),
        ("net", "1.00001", "STOP_ACCOUNT_SCOPE"),
        ("independent", "FAIL", "STOP_UNVERIFIED"),
    ],
)
def test_bad_assumption_or_ledger(key, value, action):
    p, rows = series()
    t.edit(rows, 1, **{key: value})
    b = t.verdict(p, rows)
    assert b["next_step"] == action and b["economics"] is None


def test_bound_violation_cannot_be_clipped():
    p, rows = series()
    set_account(rows, 10, candidate="-2.00001")
    assert t.verdict(p, rows)["next_step"] == "STOP_SUPPORT_BREACH"


def test_reference_loses_more_but_candidate_still_loses():
    p, rows = series()
    for i in range(31):
        set_account(rows, i, candidate="-.1")
    b = t.verdict(p, rows)
    assert b["screen_passed"] and b["next_step"] == "HOLD_NET_EXPECTATION"
    assert b["economics"]["failures"] == [dict(regime="early", axis="candidate", check="net_ok")]


def test_both_arms_make_money_but_difference_is_uncertain():
    p, rows = series()
    for i in range(31):
        set_account(rows, i, candidate="2", delta=".26")
    b = t.verdict(p, rows)
    assert b["next_step"] == "HOLD_NET_EXPECTATION"
    assert b["economics"]["failures"] == [dict(regime="early", axis="delta", check="net_ok")]


def test_two_regimes_separately_and_no_optional_stopping():
    p, rows = series(200, ("early", "late"))
    early = t.verdict(p, rows[:-1])
    assert early["next_step"] == "WAIT_FOR_REGISTERED_BLOCK" and early["economics"] is None
    b = t.verdict(p, rows)
    assert b["next_step"] == "REQUIRE_INDEPENDENT_ADJUDICATION"
    for r in b["economics"]["by_regime"].values():
        assert r["delta"]["stressed_mean"] == r["candidate"]["stressed_mean"] == "3/4"
        assert F(r["delta"]["net_lower"]) > 0
    for i in range(1, 200, 2):
        set_account(rows, i, candidate=".2")
    bad = t.verdict(p, rows)
    assert bad["next_step"] == "HOLD_NET_EXPECTATION"
    assert bad["economics"]["failures"] == [dict(regime="late", axis="candidate", check="net_ok")]


def test_no_pooling_scarce_regime():
    p, rows = series(100, ("early", "late"))
    for i in range(99):
        t.edit(rows, i, regime="early")
    b = t.verdict(p, rows)
    assert b["next_step"] == "HOLD_EXTREME_RISK"
    assert b["economics"]["by_regime"]["late"]["candidate"]["blocks"] == 1


@pytest.mark.parametrize("wide", [False, True])
def test_journal_whole_panel_after_intake(monkeypatch, wide):
    # Simulate only the native observation supplier. Use the actual persistent
    # loop, chronological controls, pinned receipts, final readback and retries.
    p, rows = series(wide=wide)
    m = t.sealed(p["request"])
    pair = t.sealed(t.native.prior.lock.setup(5)[0])
    clock = [p["request"]["issued_ns"]]
    monkeypatch.setattr(t.c.registration, "time_ns", lambda: clock[0])
    monkeypatch.setattr(t.loop.CLOCK, "time_ns", lambda: clock[0])
    monkeypatch.setattr(t.c, "observe", lambda plan, *, trusted, inputs, item: item)
    args = dict(mandate=m, trusted_mandate=m["sha256"])
    with t.loop.journal.sandbox(pair, trusted_pair=pair["sha256"], owner=t.OWNER) as (root, head):

        def tick(**kw):
            return t.loop.advance(root, expected=head, research=dict(args, **kw))

        current = tick()
        for row in rows:
            assert current["action"] == "WAIT_FOR_REGISTERED_BLOCK"
            args["trusted_previous"] = current["receipt"]["sha256"]
            clock[0] = row["body"]["known_ns"]
            data = dict(state={"body": {"spec": {"pair": pair["body"]}}}, registrations={})
            current = tick(measurement=dict(inputs=data, item=row))
        assert current["authority"] == "NONE"
        assert current["action"] == (
            "HOLD_EXTREME_RISK" if wide else "REQUIRE_INDEPENDENT_ADJUDICATION"
        )
        record = current["receipt"]["body"]["result"]["body"]
        assert (
            record["independent_improvement"] is None and not record["productive_apply_authorized"]
        )
        assert record["economics"] == t.verdict(p, rows)["economics"]
        assert tick(trusted_previous=current["receipt"]["sha256"]) == current
        assert len(t.loop.journal.history(root, expected=head)) == 1
        with pytest.raises(ValueError):
            tick()


def test_absolute_deterioration_despite_positive_relative_gain():
    p, rows = series(100, gain="8")
    for i in range(100):
        set_account(rows, i, candidate="8.25" if i < 50 else "0", delta="8.25")
    b = t.verdict(p, rows)
    assert b["next_step"] == "HOLD_ABSOLUTE_DETERIORATION"
    assert F(b["economics"]["worst_net_lower"]["candidate"]) > 0
    assert b["economics"]["candidate_by_half"] == ["8", "-1/4"]
