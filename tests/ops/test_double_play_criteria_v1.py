"""Offline criterion selection and isolated native account receipts. All parameters are synthetic."""

from contextlib import ExitStack
from copy import deepcopy
from fractions import Fraction
import pytest
from src.experiments import double_play_criteria_v1 as c
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_independent_effect_v1 as native
from tests.ops.test_double_play_test_recovery_v1 import OWNER

NS = native.NS


def design():
    return dict(alpha=".05", variants=4, budget=2, alternative=".8", power=".8", capacity=120)


def mandate(contract=None):
    params = design()
    windows = [native.prior.window(i + 5, 400 + 100 * i) for i in range(c.size(**params)["blocks"])]
    scope = digest(contract)
    return dict(
        question=c.registration.REOPEN,
        instrument="TEST",
        currency="USD",
        model=digest("model"),
        contract=scope,
        risk_policy=contract["risk_policy"] if contract else digest("risk"),
        issued_ns=299 * NS,
        expiry_ns=4000 * NS,
        basis=digest("test protocol"),
        embargo_ns=NS,
        floor="0",
        coverage=".8",
        max_loss="4",
        stress_floor=".25",
        design=params,
        history=[],
        regimes=["early", "late"],
        windows=windows,
    )


@pytest.fixture(scope="module")
def proof():
    return native.proof.__wrapped__()


def economic_mandate(contract=None, n=31, regimes=("early",)):
    m = mandate(contract)
    m["design"].update(variants=1, budget=1, capacity=512)
    m["regimes"] = list(regimes)
    m["windows"] = [native.prior.window(i + 5, 400 + 100 * i) for i in range(n)]
    m["expiry_ns"] = (500 + 100 * n) * NS
    limits = dict(
        raw_loss_bound="150",
        threshold="4",
        gain=".75",
        probability_limit=".01",
        contribution_limit="1",
    )
    m["economics"] = dict(
        basis=digest("external loss support"),
        known_ns=298 * NS,
        contract=m["contract"],
        risk_policy=m["risk_policy"],
        currency=m["currency"],
        duration_ns=69 * NS,
        min_span_ns=3000 * NS,
        candidate=dict(limits),
        delta=dict(limits),
    )
    return m


@pytest.mark.parametrize("mode", ["screen", "economics", "unsupported", "different_duration"])
def test_registered_native_account_reaches_isolated_loop(monkeypatch, proof, mode):
    prior = native.prior
    original = prior.Run.freeze
    register = prior.reg.Trial.register
    series = {}
    with ExitStack() as stack:

        def precommit(run):
            run.clock[0] = 299
            pair = sealed(run.spec["pair"])
            root, head = stack.enter_context(
                loop.journal.sandbox(pair, trusted_pair=pair["sha256"], owner=OWNER)
            )
            request = mandate(run.contract) if mode == "screen" else economic_mandate(run.contract)
            if mode == "different_duration":
                request["economics"]["duration_ns"] += 1
            req = sealed(request)
            args = dict(mandate=req, trusted_mandate=req["sha256"])
            first = loop.advance(root, expected=head, research=args)
            plan = first["receipt"]["body"]["plan"]
            series.update(
                root=root,
                head=head,
                args=dict(args, trusted_previous=first["receipt"]["sha256"]),
                plan=plan,
            )
            return original(run)

        def apply(t, previous=None):
            p = series["plan"]["body"]
            t.r.update(criteria=p["criteria"], expires_ns=p["request"]["expiry_ns"])
            return register(t, previous)

        monkeypatch.setattr(prior.Run, "freeze", precommit)
        monkeypatch.setattr(prior.reg.Trial, "register", apply)
        run, inputs = native.sample(monkeypatch, proof, single=False)
        _, report = c.effect.measure(**inputs)
        assert set(report["body"]["unmet"]) == {"SESSIONS", "SAMPLE_CAPACITY"}
        peer = sealed(
            dict(
                plan=series["plan"]["sha256"],
                report=report["sha256"],
                basis=digest("peer"),
                regime="early",
                regime_known_ns=413 * NS,
                known_ns=484 * NS,
                risk="PASS",
                costs="PASS",
                independent="PASS",
            )
        )
        if mode != "screen":
            peer = sealed(
                dict(
                    peer["body"],
                    support="UNKNOWN" if mode == "unsupported" else "PASS",
                    stationarity="PASS",
                )
            )
        measurement = dict(
            report=report,
            trusted_report=report["sha256"],
            inputs=inputs,
            review=peer,
            trusted_review=peer["sha256"],
        )
        head = series["head"]

        def tick(**kw):
            return loop.advance(series["root"], expected=head, research=dict(series["args"], **kw))

        if mode == "different_duration":
            with pytest.raises(ValueError, match="DURATION"):
                tick(measurement=measurement)
            return
        for key, bad in (
            ("regime_known_ns", 415 * NS),
            ("known_ns", 485 * NS),
            ("report", digest("foreign")),
        ):
            other = sealed(dict(peer["body"], **{key: bad}))
            with pytest.raises(ValueError, match="PEER"):
                tick(measurement=dict(measurement, review=other, trusted_review=other["sha256"]))
        result = tick(measurement=measurement)
        if mode == "unsupported":
            assert result["action"] == "STOP_UNVERIFIED_ECONOMICS" and result["authority"] == "NONE"
            return
        assert result["action"] == "WAIT_FOR_REGISTERED_BLOCK"
        b = result["receipt"]["body"]["result"]["body"]
        assert b["blocks"] == b["wins"] == 1 and b["needed"] == 31
        if mode == "economics":
            assert b["economics"] is None
            assert b["observations"][0]["body"]["accounts"] == report["body"]["costs"]
            assert (
                result["receipt"]["body"]["plan"]["body"]["methods"]["uncertainty_method"][
                    "comparisons"
                ]
                == 7
            )
        assert b["observations"][0]["body"]["net"] == "7.115"
        assert not b["registration_allowed"] and b["independent_improvement"] is None
        with pytest.raises(ValueError):
            tick(measurement=measurement)
        ack = result["receipt"]["sha256"]
        assert tick(trusted_previous=ack, measurement=measurement) == result
        assert tick(trusted_previous=ack) == result
        assert len(loop.journal.history(series["root"], expected=head)) == 1
        tampered = deepcopy(report["body"])
        tampered["account_delta"] = "70"
        with pytest.raises(ValueError):
            tick(trusted_previous=ack, measurement=dict(measurement, report=sealed(tampered)))


def panel(r=None):
    """Numerical controls downstream of native intake, never registrations."""
    plan = c._build(r or mandate())["body"]
    samples = []
    plan_id = digest(plan)
    for i, w in enumerate(plan["request"]["windows"]):
        samples.append(
            sealed(
                dict(
                    plan=plan_id,
                    index=i,
                    window=w,
                    known_ns=w["end_ns"] - 1,
                    session=f"scheduled-{i + 1000}-s5",
                    net="1",
                    primary="MEASURED",
                    regime="early" if i % 2 == 0 else "late",
                    shadow=[digest(["shadow", i])],
                    shadow_run=str(200000 + i),
                    origin=dict(
                        generation=digest("source"),
                        development=[digest("training")],
                        development_runs=["101", "102"],
                        shadow_start=w["start_ns"] - 10 * NS,
                        shadow_end=w["start_ns"] - 2 * NS,
                        sources=[digest(["raw", i])],
                        shadow_result=digest(["signal", i]),
                        shadow_order=digest(["four", i]),
                        captures=digest(["capture", i]),
                    ),
                    risk="PASS",
                    costs="PASS",
                    independent="PASS",
                    coverage=dict(reached=5, filled=4, changed=True),
                    unmet=["SESSIONS", "SAMPLE_CAPACITY"],
                    **{k: digest([k, i]) for k in ("report", "order", "tape", "review")},
                    **c.LIMITS,
                )
            )
        )
    return plan, samples


def edit(rows, i, **kw):
    rows[i] = sealed(dict(rows[i]["body"], **kw))


def verdict(p, rows, now=None):
    now = now or rows[-1]["body"]["known_ns"]
    return c._evaluate(p, rows, now)["body"]


def test_gate_requires_last_account_and_independent_adjudication():
    p, rows = panel()
    for n in range(1, len(rows)):
        b = verdict(p, rows[:n])
        assert b["next_step"] == "WAIT_FOR_REGISTERED_BLOCK" and b["p_value"] is None
        assert b["blocks"] == n
    b = verdict(p, rows)
    assert b["screen_passed"] and b["economics"] is None
    assert b["next_step"] == "HOLD_ECONOMIC_MANDATE"
    assert b["stressed_mean"] == "3/4" and Fraction(b["p_value"]) == Fraction(1, 2**31)
    assert b["independent_improvement"] is None and not b["productive_apply_authorized"]


@pytest.mark.parametrize("wins", [22, 23])
def test_exact_discrete_boundary_and_ties(wins):
    p, rows = panel()
    for i in range(len(rows) - wins):
        edit(rows, i, net="0")
    result = verdict(p, rows)
    if wins == 22:
        assert result["next_step"] == "STOP_FUTILITY"
    else:
        assert (
            result["wins"] == wins
            and result["screen_passed"]
            and result["next_step"] == "HOLD_ECONOMIC_MANDATE"
        )


@pytest.mark.parametrize(
    "field,bad,status",
    [
        ("risk", "FAIL", "STOP_RISK"),
        ("risk", "UNKNOWN", "STOP_RISK"),
        ("independent", "UNKNOWN", "STOP_UNVERIFIED"),
        ("costs", "UNKNOWN", "STOP_UNVERIFIED"),
        ("primary", "FUNDING_UNRESOLVED", "STOP_NO_PAIRED_CHANGE"),
        ("net", None, "STOP_INCOMPLETE"),
        ("net", "-4.00000000001", "STOP_LOSS"),
        ("coverage", dict(reached=1001, filled=800, changed=True), "STOP_COVERAGE"),
        ("coverage", dict(reached=20, filled=20, changed=False), "STOP_NO_PAIRED_CHANGE"),
    ],
)
def test_positive_tail_never_repairs_a_veto(field, bad, status):
    p, rows = panel()
    edit(rows, 1, **{field: bad})
    edit(rows, -1, net="100000")
    assert verdict(p, rows)["next_step"] == status


@pytest.mark.parametrize("kind", ["early_gain", "costs", "regime", "missing"])
def test_mean_and_count_can_be_misleading(kind):
    p, rows = panel()
    for i in range(31):
        if kind == "missing":
            edit(rows, i, regime="early")
        elif kind == "costs":
            edit(rows, i, net=".25")
        elif kind == "regime":
            edit(
                rows,
                i,
                regime="late" if i in (0, 15) else "early",
                net="-1" if i in (0, 15) else "1",
            )
        else:
            edit(rows, i, net="6" if i < 15 else (".1" if i < 30 else "-1"))
    b = verdict(p, rows)
    assert b["wins"] >= 23
    assert b["next_step"] == ("MISSING_REGIME" if kind == "missing" else "REVIEW_COSTS_OR_REGIME")


@pytest.mark.parametrize("field", ["order", "session", "review", "tape", "report"])
def test_reuse(field):
    p, rows = panel()
    edit(rows, -1, **{field: rows[0]["body"][field]})
    with pytest.raises(ValueError, match="REUSE"):
        verdict(p, rows)


@pytest.mark.parametrize(
    "fault",
    [
        "embargo",
        "same_data",
        "same_group",
        "future",
        "wrong_scope",
        "wrong_sign",
        "authority",
        "short",
    ],
)
def test_reject_leakage_and_retroactive_controls(fault):
    r = mandate()
    w = r["windows"]
    h = dict(
        contract=r["contract"],
        known_ns=100 * NS,
        data=digest("history"),
        groups=[digest("dep")],
        shortfall=".5",
    )
    r["history"] = [h]
    if fault == "embargo":
        w[1]["start_ns"] = w[0]["end_ns"] + NS
    if fault == "same_data":
        w[1]["data"] = w[0]["data"]
    if fault == "same_group":
        h["groups"] = w[1]["groups"]
    if fault == "future":
        h["known_ns"] = r["issued_ns"]
    if fault == "wrong_scope":
        h["contract"] = digest("different leverage")
    if fault == "wrong_sign":
        h["shortfall"] = "-.05"
    if fault == "authority":
        r["productive_apply_authorized"] = True
    if fault == "short":
        w[0]["end_ns"] = w[0]["start_ns"] + 59 * NS
    with pytest.raises(ValueError):
        c._build(r)


def test_next_development_calibration_only_tightens_stress():
    r = mandate()
    p, rows = panel(r)
    for i in range(31):
        edit(rows, i, net=".5")
    assert verdict(p, rows)["next_step"] == "HOLD_ECONOMIC_MANDATE"
    r = deepcopy(r)
    r["history"] = [
        dict(
            data=digest(i + 100),
            groups=[digest(["h", i])],
            contract=r["contract"],
            known_ns=(i + 1) * NS,
            shortfall=x,
        )
        for i, x in enumerate([".1", ".6", ".2"])
    ]
    q, new = panel(r)
    for i in range(31):
        edit(new, i, net=".5")
    assert q["methods"]["cost_stress"]["extra"] == ".6"
    assert verdict(q, new)["next_step"] == "REVIEW_COSTS_OR_REGIME"
    assert verdict(p, rows)["next_step"] == "HOLD_ECONOMIC_MANDATE"


@pytest.mark.parametrize(
    "variants,budget,n,k", [(1, 1, 18, 13), (2, 1, 20, 15), (4, 2, 31, 23), (16, 2, 37, 28)]
)
def test_minimum_n_and_multiplicity(variants, budget, n, k):
    # Independent reference by probability convolution, without factorials
    # or the production upper-tail implementation.
    def step(v, p):
        return [a * (1 - p) + b * p for a, b in zip(v + [0], [0] + v, strict=True)]

    d = dict(design(), variants=variants, budget=budget)
    result = c.size(**d)
    assert result["blocks"] == n and result["wins"] == k
    alpha = Fraction(1, 20 * variants * budget)
    null = alt = [Fraction(1)]
    for i in range(1, n + 1):
        null = step(null, Fraction(1, 2))
        alt = step(alt, Fraction(4, 5))
        cutoff = next(j for j in range(i + 2) if sum(null[j:]) <= alpha)
        power = sum(alt[cutoff:])
        if i < n:
            assert power < Fraction(4, 5)
    assert cutoff == k and Fraction(result["power"]) == power >= Fraction(4, 5)
    assert Fraction(result["size"]) == sum(null[k:]) <= alpha
    with pytest.raises(ValueError, match="CAPACITY"):
        c.size(**dict(d, capacity=n - 1))


@pytest.mark.parametrize(
    "key,bad",
    [
        ("power", "NaN"),
        ("alpha", "-0.1"),
        ("alternative", "0.5"),
        ("variants", True),
        ("budget", 0),
        ("power", "Infinity"),
        ("capacity", False),
    ],
)
def test_bad_plan(key, bad):
    with pytest.raises(ValueError):
        c.size(**dict(design(), **{key: bad}))


def test_clock_stops_missing_window_and_cannot_reopen(monkeypatch):
    p = mandate()
    now = [p["issued_ns"]]
    monkeypatch.setattr(c.registration, "time_ns", lambda: now[0])
    plan = c.propose(sealed(p), trusted=digest(p))

    def advance(**kw):
        return c.advance(plan, trusted=plan["sha256"], **kw)

    first = advance()
    now[0] = p["windows"][0]["end_ns"]
    stopped = advance(previous=first, trusted_previous=first["sha256"])
    assert stopped["body"]["next_step"] == "MISSED_WINDOW"
    now[0] = p["issued_ns"]
    with pytest.raises(ValueError, match="CLOCK"):
        advance(previous=stopped, trusted_previous=stopped["sha256"])


def test_expiry_and_backdating(monkeypatch):
    p, rows = panel()
    expiry = p["request"]["expiry_ns"]
    assert verdict(p, rows, expiry)["next_step"] == "EXPIRED"
    monkeypatch.setattr(c.registration, "time_ns", lambda: expiry)
    with pytest.raises(ValueError, match="LATE"):
        c.propose(sealed(p["request"]), trusted=digest(p["request"]))


def test_one_nanosecond_and_no_credit_after_expiry(monkeypatch):
    p, rows = panel()
    r = p["request"]
    first = r["windows"][0]
    assert verdict(p, [], first["end_ns"] - 1)["next_step"] == "WAIT_FOR_REGISTERED_BLOCK"
    assert verdict(p, [], first["end_ns"])["next_step"] == "MISSED_WINDOW"
    now = [r["expiry_ns"]]
    monkeypatch.setattr(c.registration, "time_ns", lambda: now[0])
    plan = sealed(p)
    expired = c.advance(plan, trusted=plan["sha256"])
    now[0] -= 1
    with pytest.raises(ValueError, match="CLOCK"):
        c.advance(
            plan, trusted=plan["sha256"], previous=expired, trusted_previous=expired["sha256"]
        )


def test_control_resealing_and_mixed_currencies(monkeypatch):
    r = mandate()
    monkeypatch.setattr(c.registration, "time_ns", lambda: r["issued_ns"])
    p = c.propose(sealed(r), trusted=digest(r))
    changed = deepcopy(p["body"])
    changed["criteria"]["minimum_net_improvement"]["value"] = "10"
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        c.advance(sealed(changed), trusted=digest(changed))
    prior = c.advance(p, trusted=p["sha256"])
    q = c._build(dict(r, currency="USDT"))
    with pytest.raises(ValueError, match="PARENT"):
        c.advance(q, trusted=q["sha256"], previous=prior, trusted_previous=prior["sha256"])


def test_duplicate_blocks_do_not_increase_effective_count():
    p, rows = panel()
    assert verdict(p, rows[:1])["blocks"] == 1
    with pytest.raises(ValueError, match="OBSERVATION"):
        verdict(p, [rows[0], rows[0]])
    with pytest.raises(ValueError, match="OBSERVATION"):
        verdict(p, [rows[1], rows[0]], p["request"]["expiry_ns"] - 1)


@pytest.mark.parametrize("kind", ["shadow_run", "shadow"])
def test_shadow_cannot_be_recycled_in_another_paper_block(kind):
    p, rows = panel()
    edit(rows, 1, **{kind: rows[0]["body"][kind]})
    with pytest.raises(ValueError, match="DEPENDENT"):
        verdict(p, rows)


@pytest.mark.parametrize(
    "slot,role", [("4", "train"), ("4", "independent"), ("5", "validation"), ("5", "development")]
)
def test_holdout_cannot_reappear_under_a_new_data_name(slot, role):
    r = mandate()
    orders = {k: {"body": {"request": {"windows": {}}}} for k in ("4", "5")}
    orders[slot]["body"]["request"]["windows"][role] = dict(
        data=digest("renamed"), groups=r["windows"][-1]["groups"], end_ns=10 * NS
    )
    with pytest.raises(ValueError, match="PANEL_LEAKAGE"):
        c._exclude_panel_inputs(r, orders)
