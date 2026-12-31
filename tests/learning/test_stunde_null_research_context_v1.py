"""Synthetic future clock, one public instrument, five views and a separate SL09 protocol."""

from copy import deepcopy
from dataclasses import asdict, replace
import math
import pandas as pd
import pytest

from src.learning import stunde_null_research_context_v1 as x
from tests.learning import test_stunde_null_research_review_v1 as prior
from tests.learning.test_stunde_null_research_review_v1 import (
    NOW,
    iso,
    family as family,
    approved as approved,
    case as case,
    env as env,
    five as five,
    n1_path_reservation as n1_path_reservation,
)
from tests.ops import test_double_play_synchronized_portfolio_v1 as sync

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
digest = x.digest
sealed = x.sealed


def portfolio(symbol):
    # Generate fresh I13 observations. The two strategies use a separate synthetic pool.
    p = x.portfolio
    h = p.digest
    canon = sync.canon
    profile = dict(
        reservation="INITIAL_AT_FILL_PLUS_ALLOWANCE",
        contracts={symbol: replace(sync.CONTRACT, symbol=symbol, quote_currency="USDT").to_dict()},
        instruments=dict(a=symbol, b=symbol),
        priority=["a", "b"],
        taker={symbol: ".001"},
        currency="USDT",
        pool=h(["pool", symbol]),
        allocation=dict(a="100", b="100"),
        loss_limit="50",
        risk_policy=h("risk"),
        slippage_model=h("levels"),
        funding_model=h("rates"),
        policy=asdict(
            canon._policy(min_capacity=0, max_pairwise_abs_correlation=1, max_turnover=5)
        ),
    )
    common = dict(
        profile=h(profile),
        hypothesis=h(["both", symbol]),
        stride=10,
        count=3,
        parameters=dict(x="2"),
        **{k: profile[k] for k in ("pool", "allocation", "loss_limit", "currency")},
    )
    reg = dict(
        **common,
        authority="NONE",
        issued=NOW + 38,
        attempts=2,
        phases=["rise", "drop"],
        single_receipts={},
        bounds=dict(x=["1", "3"]),
        plans={},
    )
    plans = {}
    tapes = {}
    for i, (name, marks) in enumerate(
        zip(reg["phases"], ([100, 104, 108], [100, 98, 95]), strict=True)
    ):
        start = NOW + 200 + i * 100
        plan = dict(
            **common,
            issued=NOW + 40,
            trial=name,
            session=h([symbol, "session", start]),
            phase=name,
            initial="200",
            start=start,
            phase_known=start - 5,
            rule="FIXED_CASH_NET_V1",
            funding_due={symbol: start + 10},
            data=h([symbol, start, marks]),
            identities={},
        )
        for key in ("a", "b"):
            identity = p.learning.canonical_record_payload_v1(
                canon._identity(
                    strategy_identity="strategy." + key,
                    dataset_digest=plan["data"],
                    portfolio_digest=common["profile"],
                    risk_policy_digest=profile["risk_policy"],
                    fee_model_digest=h(profile["taker"]),
                    slippage_model_digest=profile["slippage_model"],
                    funding_model_digest=profile["funding_model"],
                )
            )
            plan["identities"][key] = identity
            single = dict(
                component=key,
                known=NOW + 1,
                profile=plan["profile"],
                strategy=identity["strategy_identity"],
                parameters=identity["strategy_params_digest"],
                core=identity["trading_decision_core_digest"],
                observation=asdict(canon._strategy_layer()),
            )
            reg["single_receipts"][key] = dict(single, source=h(single))
        plans[name] = plan
        reg["plans"][name] = h(plan)
        tapes[name] = []
        for j, mark in enumerate(marks):
            at = start + 10 * j
            q = dict(
                at=at,
                known=at,
                mark=str(mark),
                mark_time=at - 1,
                book_time=at - 1,
                expires=at + 1,
                source=h([symbol, at]),
                symbol=symbol,
                funding=None,
                book=dict(
                    asks=[[str(mark + 1), "1"], [str(mark + 2), "2"]],
                    bids=[[str(mark - 1), "1"], [str(mark - 2), "2"]],
                ),
            )
            if j == 1:
                q["funding"] = dict(
                    event=at, known=at, preceding_mark="100", realized_rate=".001", next=at + 100
                )
            orders = {
                key: dict(
                    decision=h([symbol, at, key]),
                    experiment=ident["identity_digest"],
                    known=at,
                    target="1" if j < 2 else "0",
                    stop="90" if j < 2 else None,
                    allowance=dict(closing_fee=".2", closing_slippage=".3", funding=".5")
                    if j < 2
                    else dict(closing_fee="0", closing_slippage="0", funding="0"),
                )
                for key, ident in plan["identities"].items()
            }
            tapes[name].append(
                dict(
                    pool=plan["pool"],
                    currency=plan["currency"],
                    session=plan["session"],
                    data=plan["data"],
                    quotes={symbol: q},
                    orders=orders,
                )
            )
    return dict(protocol=reg, profile=profile, plans=plans), tapes


def freeze(c, design):
    return x.freeze(
        c.result,
        c.orders,
        design,
        result_pin=c.result["sha256"],
        design_pin=design["sha256"],
        run=c.run,
    )


@pytest.fixture
def study(family):
    c = family
    c.result = prior.review(c)
    symbol = c.scope["native"]
    spec, tapes = portfolio(symbol)
    labels = {
        k: dict(value=v, event=iso(30), known=iso(40), source=digest(["label", k]))
        for k, v in zip(
            x.regimes.REQUIRED_REGIME_FAMILIES,
            (
                "trend",
                "low",
                "bull",
                "liquid",
                "narrow",
                "positive",
                "normal",
                "risk-on",
                "stable",
                "regular",
            ),
            strict=True,
        )
    }
    d = dict(
        native=symbol,
        start=iso(120),
        end=iso(120 + 959 * 60),
        labels=labels,
        forecast={"source": digest("forecast"), "known": iso(41), "class": "bull"},
        reference=digest("separate marks"),
        execution=digest("execution"),
        portfolio=x.portfolio.digest(spec),
    )
    c.spec = sealed(d)
    c.lease = freeze(c, c.spec)
    c.clock.now = NOW + 58000
    c.bars.index = pd.date_range(d["start"], periods=960, freq="min")
    c.bars["decision_time"] = c.bars.index
    prices = [100 + 0.01 * i + 4 * math.sin(i / 15) + 0.25 * math.sin(i / 7) for i in range(960)]
    for k in ("open", "close", "mark_price", "index_price"):
        c.bars[k] = prices
    c.bars["low"] = c.bars.close - 0.5
    c.bars["high"] = c.bars.close + 0.5
    args = x.forward_args(c.lease["body"], c.bars, c.cfg, c.scope["instrument"])
    data = dict(
        instrument=symbol,
        source=d["execution"],
        known=iso(57730),
        receipt=prior.measure(c, args),
        failures=[False] * 960,
        reference=dict(
            source=d["reference"],
            instrument=symbol,
            start=d["start"],
            end=d["end"],
            known=iso(57725),
            first_mark=100,
            last_mark=111,
        ),
    )
    bundle = dict(spec=spec, tapes=tapes, statements=sync.attest(spec, tapes), known=NOW + 350)
    c.obs = sealed(dict(lock=c.lease["sha256"], regime=data, portfolio=bundle))
    return c


def check(c, observation=None, cutoff=57900):
    m = c.obs if observation is None else observation
    return x.evaluate(
        c.lease,
        m,
        lock_pin=c.lease["sha256"],
        observation_pin=m["sha256"],
        cutoff=iso(cutoff),
        bars=c.bars,
        cfg=c.cfg,
    )


def test_combined(study):
    c = study
    result = check(c)
    b = result["body"]
    views = [
        x.read_role(
            result,
            c.result,
            c.orders,
            result_pin=c.result["sha256"],
            out_pin=result["sha256"],
            slot=i,
            run=c.run,
        )["body"]
        for i in x.SLOTS
    ]
    assert (
        len({v["result"] for v in views}) == 1 and len({v["role"]["session"] for v in views}) == 5
    )
    assert (
        b["regime"]["direction"]["quality"] == "CORRECT"
        and len(b["regime"]["record"]["regime_slices"]) == 10
    )
    assert b["regime"]["windows"] == 1 and b["regime"]["experiment"] != b["parent"]["primary"]
    assert b["portfolio"]["status"] == "DIAGNOSTIC_ONLY"
    assert b["action"] == "HOLD" and b["authority"] == "NONE"

    for name, p in b["portfolio"]["phases"].items():
        assert p["path"][0]["gross_notional"] == "200"
        assert p["path"][0]["largest_loss_share"] == "0.5"
        assert p["path"][-1]["net_notional"] == "0" and p["path"][-1]["largest_loss_share"] is None
        assert p["record"]["applied_allocation"] is False
        assert p["paired"]["net"] == {"rise": "9.384", "drop": "-16.590"}[name]
    with pytest.raises(ValueError):
        x.read_role(
            result,
            c.result,
            c.orders,
            result_pin=c.result["sha256"],
            out_pin=result["sha256"],
            slot=True,
            run=c.run,
        )
    with pytest.raises(ValueError):
        x.read_role(
            result,
            c.result,
            c.orders,
            result_pin=digest("foreign"),
            out_pin=result["sha256"],
            slot=3,
            run=c.run,
        )
    with (
        prior.gap.x.gate.offline_test_intake_v1("TESTNET"),
        pytest.raises(ValueError, match="OFFLINE"),
    ):
        check(c)


def test_late_labels_and_reused_references(study):
    c = study
    c.clock.now = NOW + 45
    for change in (
        lambda d: d.update(start=iso(45)),
        lambda d: d["labels"].pop("FUNDING_REGIME"),
        lambda d: d["labels"]["BULL_BEAR"].update(known=iso(46)),
        lambda d: d["labels"]["VOLATILITY"].update(event=iso(42)),
        lambda d: d["forecast"].update(known=iso(46)),
        lambda d: d.update(reference=d["forecast"]["source"]),
        lambda d: d.update(reference=d["labels"]["TREND_RANGE"]["source"]),
        lambda d: d.update(native="OTHER-USDT-SWAP"),
    ):
        d = deepcopy(c.spec["body"])
        change(d)
        with pytest.raises(ValueError):
            freeze(c, sealed(d))


def test_measurement_time_and_separate_outcome(study):
    c = study
    for change in (
        lambda d: d.update(instrument="OTHER-USDT-SWAP"),
        lambda d: d.update(known=iso(57719)),
        lambda d: d["reference"].update(known=iso(57900)),
        lambda d: d["reference"].update(source=c.spec["body"]["execution"]),
        lambda d: d["reference"].update(start=iso(121)),
        lambda d: d["receipt"].update(parameters={"fast_window": 5, "slow_window": 50}),
        lambda d: d["failures"].pop(),
    ):
        data = deepcopy(c.obs["body"])
        change(data["regime"])
        with pytest.raises(ValueError):
            check(c, sealed(data))
    with pytest.raises(ValueError):
        check(c, cutoff=57730)
    with pytest.raises(ValueError):
        check(c, cutoff=58001)
    data = deepcopy(c.obs["body"])
    data["portfolio"] = None
    data["regime"]["reference"]["last_mark"] = 99
    other = check(c, sealed(data))["body"]
    assert other["regime"]["direction"]["quality"] == "INCORRECT"
    assert other["portfolio"]["status"] == "UNBOUND_ALLOCATION_POLICY_AND_MEMBER_OBSERVATIONS"
    data["regime"]["reference"]["last_mark"] = 100
    assert check(c, sealed(data))["body"]["regime"]["status"] == "FLAT_MARK_WINDOW"
    data["regime"] = None
    assert check(c, sealed(data))["body"]["regime"]["status"] == "INSUFFICIENT_EVIDENCE"
    c.bars.iloc[1, c.bars.columns.get_loc("close")] += 1
    with pytest.raises(ValueError):
        check(c)


def test_portfolio_reconciliation(study):
    c = study
    for change in (
        lambda d: d["spec"]["profile"]["allocation"].update(a="101"),
        lambda d: d["statements"]["rise"].update(reconciled=False),
        lambda d: d["statements"]["drop"].update(known=NOW + 180),
        lambda d: d["tapes"]["rise"][0]["orders"].pop("b"),
        lambda d: d["tapes"]["drop"][0].update(pool=digest("foreign")),
        lambda d: d["tapes"]["drop"][1]["orders"]["a"].update(known=NOW + 311),
        lambda d: d["tapes"]["drop"][1]["quotes"][c.scope["native"]].update(mark="101"),
        lambda d: d["tapes"]["rise"].pop(),
    ):
        data = deepcopy(c.obs["body"])
        data["regime"] = None
        change(data["portfolio"])
        with pytest.raises(ValueError):
            check(c, sealed(data))
    with pytest.raises(ValueError):
        check(c, sealed(dict(c.obs["body"], regime=None)), cutoff=350)


def test_legacy_panel_is_readable_without_imputing_a_window(tmp_path):
    import json

    owner = x.panel
    old = dict(supplemental={"aggregate_status": "BLOCKED"})
    current = dict(supplemental={"observations": {"walk_forward_windows": [{}]}})
    rolling = dict(supplemental={"observations": {"rolling_holdout_returns": [0.0]}})
    legacy = dict(trials=[old, old])
    source = deepcopy(legacy)
    assert owner.panel_window_status(None) == "NO_PANEL"
    assert owner.panel_window_status(legacy) == "LEGACY_NO_OBSERVATIONS"
    assert not owner._has_windows(dict(trials=[rolling]))
    assert owner._has_windows(dict(trials=[current]))
    for bad in (
        [old, current],
        [current, rolling],
        [],
        [{"supplemental": {"observations": None}}],
        [{"supplemental": {"observations": {"walk_forward_windows": []}}}],
    ):
        with pytest.raises(ValueError):
            owner._has_windows(dict(trials=bad))
    with pytest.raises(ValueError, match="LEGACY_NO_OBSERVATIONS"):
        owner._has_windows(legacy)
    assert legacy == source
    work = tmp_path.resolve() / "legacy-research"
    work.mkdir()
    path = work / "chain.json"
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    body = dict(research_panel=legacy)
    original = json.dumps(dict(body=body, sha256=digest_v1(body)))
    path.write_text(original)
    with pytest.raises(ValueError, match="LEGACY_NO_OBSERVATIONS"):
        owner.bind_study(
            path.parent, kind="portfolio", data={}, source_digest=digest("x"), known_at=iso(0)
        )
    assert path.read_text() == original and list(path.parent.iterdir()) == [path]


def test_forward_turnover_counts_both_sides_of_reversal():
    clock = pd.date_range("2023-11-13", periods=3, freq="min", tz="UTC")
    bars = pd.DataFrame(dict(close=[100, 80, 85]), index=clock)
    for side in (1, -1):
        run = prior._round_trips(clock, (0, 1, 2 * side), (1, 2, -3 * side))
        assert x._gross_turnover(run, bars) == 2 * (100 + 80) + 3 * (80 + 85)
