"""Isolated portfolio trials. All prices, dates, risk budgets and policies are synthetic."""

from dataclasses import asdict
from decimal import Decimal as D
import json

import pytest

from src.experiments import double_play_synchronized_portfolio_v1 as study
from src.experiments.double_play_portfolio_v1 import digest
from tests.experiments import test_canonical_portfolio_learning_v1 as canon
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT


def inputs(*, capacity=0):
    profile = dict(
        reservation="INITIAL_AT_FILL_PLUS_ALLOWANCE",
        contracts={"TEST": CONTRACT.to_dict()},
        instruments=dict(a="TEST", b="TEST"),
        priority=["a", "b"],
        taker={"TEST": ".001"},
        currency="USD",
        pool=digest("account"),
        allocation=dict(a="100", b="100"),
        loss_limit="50",
        risk_policy=digest("risk"),
        slippage_model=digest("levels"),
        funding_model=digest("rates"),
        policy=asdict(
            canon._policy(min_capacity=capacity, max_pairwise_abs_correlation=1, max_turnover=5)
        ),
    )
    common = dict(
        profile=digest(profile),
        hypothesis=digest("both"),
        stride=10,
        count=3,
        parameters=dict(x="2"),
        **{k: profile[k] for k in ("pool", "allocation", "loss_limit", "currency")},
    )
    reg = dict(
        **common,
        authority="NONE",
        issued=5,
        attempts=2,
        phases=["rise", "drop"],
        single_receipts={},
        bounds=dict(x=["1", "3"]),
        plans={},
    )
    plans = {}
    tapes = {}
    for i, name in enumerate(reg["phases"]):
        start = 100 + i * 100
        plan = dict(
            **common,
            issued=10,
            trial=name,
            session=digest(["session", i]),
            phase=name,
            initial="200",
            start=start,
            phase_known=start - 5,
            rule="FIXED_CASH_NET_V1",
            funding_due={"TEST": start + 10},
            data=digest(["block", i]),
            identities={},
        )
        for key in ("a", "b"):
            identity = study.learning.canonical_record_payload_v1(
                canon._identity(
                    strategy_identity="strategy." + key,
                    dataset_digest=plan["data"],
                    portfolio_digest=common["profile"],
                    risk_policy_digest=profile["risk_policy"],
                    fee_model_digest=digest(profile["taker"]),
                    slippage_model_digest=profile["slippage_model"],
                    funding_model_digest=profile["funding_model"],
                )
            )
            plan["identities"][key] = identity
            reg["single_receipts"][key] = dict(
                component=key,
                known=1,
                profile=plan["profile"],
                strategy=identity["strategy_identity"],
                parameters=identity["strategy_params_digest"],
                core=identity["trading_decision_core_digest"],
                observation=asdict(canon._strategy_layer()),
            )
            prior = reg["single_receipts"][key]
            prior["source"] = digest(prior)
        plans[name] = plan
        reg["plans"][name] = digest(plan)
        tapes[name] = []
        for j, mark in enumerate([100, 104, 108] if not i else [100, 98, 95]):
            at = start + 10 * j
            q = dict(
                at=at,
                known=at,
                mark=str(mark),
                mark_time=at - 1,
                book_time=at - 1,
                expires=at + 1,
                source=digest(["market", at]),
                symbol="TEST",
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
                    decision=digest([at, key]),
                    experiment=identity["identity_digest"],
                    known=at,
                    target="1" if j < 2 else "0",
                    stop="90" if j < 2 else None,
                    allowance=dict(closing_fee=".2", closing_slippage=".3", funding=".5")
                    if j < 2
                    else dict(closing_fee="0", closing_slippage="0", funding="0"),
                )
                for key, identity in plan["identities"].items()
            }
            tapes[name].append(
                dict(
                    pool=plan["pool"],
                    currency=plan["currency"],
                    session=plan["session"],
                    data=plan["data"],
                    quotes={"TEST": q},
                    orders=orders,
                )
            )
    return dict(protocol=reg, profile=profile, plans=plans), tapes


def attest(spec, tapes):
    statements = {}
    for name, p in spec["plans"].items():
        projected = study._ledger(spec["profile"], p, tapes[name])
        statements[name] = dict(
            statement=study.statement(p, projected),
            known=p["start"] + 21,
            reconciled=True,
            source=digest(["attestation", name]),
        )
    return statements


def run(spec, tapes, statements=None):
    if statements is None:
        statements = attest(spec, tapes)
    return study.evaluate(
        spec,
        tapes,
        statements,
        trusted_spec=digest(spec),
        trusted_observations=digest(tapes),
        trusted_statements=digest(statements),
        known=250,
    )


def test_portfolio():
    spec, tapes = inputs()
    report = run(spec, tapes)
    b = report["body"]
    m = b["measured"]["body"]["results"]["rise"]
    assert D(m["arms"]["all"]["net"]) == D("9.384")
    assert b["status"] == "DIAGNOSTIC_ONLY"
    assert study.digest(json.loads(json.dumps(b))) == report["sha256"]
    joint = m["arms"]["all"]
    assert [D(joint[k]) for k in ("gross", "fees", "execution_cost", "funding_paid")] == [
        D(16),
        D(".416"),
        D(6),
        D(".2"),
    ]
    assert D(b["measured"]["body"]["results"]["drop"]["arms"]["all"]["net"]) == D("-16.590")
    for key in ("a", "b"):
        assert D(m["arms"][key]["net"]) == D("5.692")
        assert D(m["paired"]["body"]["contributions"][key]["net"]) == D("3.692")
    open_, hold, close = b["ledgers"]["rise"]["frames"]
    assert [D(f["arms"]["all"]["reserved"]) for f in (open_, hold, close)] == [22, 22, 0]
    assert D(hold["arms"]["all"]["members"]["a"]["account"]["margin"]) == D("10.4")
    assert D(open_["arms"]["all"]["free"]) == D("174.797")
    assert D(open_["arms"]["all"]["members"]["b"]["turnover"]) == 102
    assert D(open_["arms"]["a"]["members"]["b"]["turnover"]) == 101
    for name, p in b["portfolio"].items():
        r = p["record"]
        study.learning.validate_canonical_portfolio_learning_v1(r)
        assert not r["applied_allocation"] and r["strategy_and_portfolio_optimization_separated"]
        assert r["portfolio_metrics"]["capacity"] == pytest.approx(1 / 3)
        for ref in r["evidence_refs"]:
            part = p["experiments"][ref["ref"]]
            assert digest(part) == ref["digest"] and part["ledger"] == digest(b["ledgers"][name])
    index = {}

    def send():
        return study.deliver(index, report, trusted=report["sha256"], cutoff=251)

    assert all(added for _, added in send().values())
    assert not any(added for _, added in send().values())
    assert len(index) == 2 and not b["training_allowed"] and not b["search_allowed"]
    b["training_allowed"] = True
    with pytest.raises(ValueError, match="RETURN"):
        study.deliver({}, report, trusted=report["sha256"], cutoff=251)


@pytest.mark.parametrize(
    "bad",
    [
        "equity",
        "reserved",
        "loss",
        "free",
        "account",
        "currency",
        "session",
        "closed",
        "known",
        "hold",
        "source",
        "swap",
        "missing",
        "position",
        "fees",
        "funding",
        "decision",
        "depth",
        "execution",
        "time",
        "receipt",
        "duplicate",
        "cash",
    ],
)
def test_account_receipt_is_not_an_assertion_of_trust(bad):
    spec, tapes = inputs()
    statements = attest(spec, tapes)
    s = statements["rise"]
    a = s["statement"]
    point = a["points"][0]
    arm = point["arms"]["all"]
    member = arm["components"]["a"]
    if bad in ("equity", "reserved", "loss", "free"):
        arm[bad] = "0"
    if bad in ("account", "currency", "session"):
        a[bad] = "different"
    if bad == "closed":
        a["closed_at"] += 1
    if bad == "known":
        s["known"] = 119
    if bad == "hold":
        member["held"] = "0"
    if bad == "source":
        s["source"] = "missing"
    if bad == "swap":
        statements["rise"] = statements["drop"]
    if bad == "missing":
        del statements["drop"]
    if bad in ("position", "fees", "funding"):
        member["account"][bad] = "7"
    if bad == "decision":
        member["decision"] = digest("unrelated")
    if bad == "depth":
        point["depth"]["TEST/BUY"] = "4"
    if bad == "execution":
        member["execution"]["fill"]["fill_price"] = "99"
    if bad == "time":
        point["at"] += 1
    if bad == "receipt":
        s["reconciled"] = False
    if bad == "duplicate":
        s["source"] = statements["drop"]["source"]
    if bad == "cash":
        arm["equity"] = arm["free"] = "200"
        arm["reserved"] = "0"
    with pytest.raises(ValueError):
        run(spec, tapes, statements)


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "future",
        "stale",
        "knowledge",
        "slot",
        "funding",
        "delayed",
        "duplicate",
        "depth",
        "native",
        "price",
        "open",
        "allowance",
        "stop",
        "currency",
        "pool",
        "decision",
        "experiment",
        "book",
        "phase",
        "same_data",
        "parameters",
        "role",
        "prior",
        "missing_phase",
        "wrong_prior",
        "session",
        "mark",
        "known",
        "quote_id",
        "profile",
        "position",
        "liquidity",
        "source",
        "time",
        "foreign",
        "unknown",
    ],
)
def test_independent_rejections(bad):
    spec, tapes = inputs()
    s = attest(spec, tapes)
    p = spec["plans"]["rise"]
    reg = spec["protocol"]
    row = tapes["rise"][0]
    q = row["quotes"]["TEST"]
    h = tapes["rise"][1]["quotes"]["TEST"]
    a = row["orders"]["a"]
    if bad == "missing":
        tapes["rise"].pop()
    if bad == "future":
        q["mark_time"] += 2
    if bad == "stale":
        q["expires"] -= 2
    if bad == "knowledge":
        a["known"] -= 1
    if bad == "slot":
        del row["orders"]["a"]
    if bad == "funding":
        h["funding"] = None
    if bad == "delayed":
        h["funding"]["known"] += 1
    if bad == "duplicate":
        h["source"] = q["source"]
    if bad == "depth":
        q["book"]["asks"].pop()
    if bad == "native":
        a["target"] = ".5"
    if bad == "price":
        q["book"]["asks"][0][0] = "101.3"
    if bad == "open":
        tapes["rise"][-1]["orders"]["b"]["target"] = "1"
    if bad == "allowance":
        a["allowance"]["closing_fee"] = "-1"
    if bad == "stop":
        a["stop"] = "101"
    if bad == "currency":
        row["currency"] = "USDT"
    if bad == "pool":
        row["pool"] = digest("unrelated")
    if bad == "decision":
        a["decision"] = row["orders"]["b"]["decision"]
    if bad == "experiment":
        a["experiment"] = row["orders"]["b"]["experiment"]
    if bad == "book":
        q["book_time"] = 10
    if bad == "phase":
        p["phase_known"] = 101
    if bad == "same_data":
        p["data"] = spec["plans"]["drop"]["data"]
    if bad == "parameters":
        p["parameters"] = dict(x="1.5")
    if bad == "role":
        reg["authority"] = "LIVE"
    if bad == "prior":
        reg["single_receipts"]["a"]["known"] = 6
    if bad == "missing_phase":
        del tapes["drop"]
    if bad == "wrong_prior":
        reg["single_receipts"]["a"]["strategy"] = "unrelated"
    if bad == "session":
        row["session"] = digest("other")
    if bad == "mark":
        q["mark"] = "NaN"
    if bad == "known":
        q["known"] -= 1
    if bad == "quote_id":
        q["symbol"] = "OTHER"
    if bad == "profile":
        spec["profile"]["taker"]["TEST"] = "0"
    if bad == "position":
        tapes["rise"][1]["orders"]["a"]["target"] = "2"
    if bad == "liquidity":
        q["book"]["bids"][0][1] = "0"
    if bad == "source":
        a["decision"] = tapes["drop"][0]["orders"]["b"]["decision"]
    if bad == "time":
        q["at"] += 1
    if bad == "foreign":
        row["orders"]["c"] = a
    if bad == "unknown":
        a["status"] = "UNKNOWN"
    reg["plans"]["rise"] = digest(p)
    with pytest.raises(ValueError):
        run(spec, tapes, s)


def test_tampering_without_external_pin():
    spec, tapes = inputs()
    statements = attest(spec, tapes)
    pins = [digest(x) for x in (spec, tapes, statements)]
    tapes["rise"][0]["orders"]["a"]["allowance"] = "2"
    with pytest.raises(ValueError, match="SEAL"):
        study.evaluate(
            spec,
            tapes,
            statements,
            trusted_spec=pins[0],
            trusted_observations=pins[1],
            trusted_statements=pins[2],
            known=250,
        )


def test_no_variance_no_correlation():
    spec, tapes = inputs()
    for row in tapes["rise"]:
        row["orders"]["b"].update(
            target="0",
            allowance=dict(closing_fee="0", closing_slippage="0", funding="0"),
            stop=None,
        )
    b = run(spec, tapes)["body"]
    assert b["status"] == "BLOCKED" and b["portfolio"]["rise"] is None
    assert (
        b["measured"]["body"]["results"]["rise"]["paired"]["body"]["pairs"][0]["correlation"]
        is None
    )


def test_edge_keeps_negative_and_positive_trials():
    spec, tapes = inputs()
    spec["protocol"]["bounds"]["x"] = ["2", "3"]
    b = run(spec, tapes)["body"]
    assert b["status"] == "BLOCKED" and set(b["measured"]["body"]["results"]) == {"rise", "drop"}
    assert b["measured"]["body"]["edge_parameters"] == ["x"]


def test_competing_loss():
    spec, tapes = inputs()
    for row in tapes["rise"][:-1]:
        for order in row["orders"].values():
            order["stop"] = "74"
    b = run(spec, tapes)["body"]
    report = b["measured"]["body"]["results"]["rise"]
    assert all(report["arms"][k]["feasible"] for k in ("a", "b"))
    assert not report["arms"]["all"]["feasible"]
    assert b["status"] == "BLOCKED" and b["portfolio"]["rise"] is None


def test_short_and_long_consume_different_sides():
    spec, tapes = inputs()
    for row in tapes["rise"][:-1]:
        row["orders"]["a"].update(target="-1", stop="110")
    b = run(spec, tapes)["body"]
    d = b["measured"]["body"]["results"]["rise"]
    assert D(d["arms"]["all"]["funding_paid"]) == 0
    assert d["paired"]["body"]["series"][0]["arms"]["all"]["depth_left"] == {
        "TEST/BUY": "2",
        "TEST/SELL": "2",
    }


def test_portfolio_policy_reaches_reader_without_changing_strategy():
    b = run(*inputs(capacity=0.5))["body"]
    assert b["status"] == "BLOCKED" and b["measured"]["body"]["status"] == "DIAGNOSTIC_ONLY"
    r = b["portfolio"]["rise"]["record"]
    assert r["gate_failures"] == ["min_capacity"]
    assert all(
        m["strategy_layer_status"] == study.learning.STATUS_OBSERVED for m in r["member_results"]
    )


def test_one_missing_allowance_is_not_free():
    spec, tapes = inputs()
    del tapes["rise"][0]["orders"]["b"]["allowance"]["funding"]
    with pytest.raises(ValueError, match="ALLOWANCE"):
        run(spec, tapes)


def test_no_free_liquidity_from_shared_pool():
    spec, tapes = inputs()
    tapes["rise"][0]["quotes"]["TEST"]["book"]["asks"].pop()
    with pytest.raises(ValueError, match="SHARED_DEPTH"):
        run(spec, tapes)


def test_statement_may_not_move_money_between_members():
    spec, tapes = inputs()
    s = attest(spec, tapes)
    members = s["rise"]["statement"]["points"][0]["arms"]["all"]["components"]
    members["a"]["held"] = "12"
    members["b"]["held"] = "10"
    with pytest.raises(ValueError, match="ACCOUNT"):
        run(spec, tapes, s)


def test_replay_roundtrip(tmp_path):
    from scripts.ops import prepare_double_play_synchronized_portfolio_v1 as cli

    spec, tapes = inputs()
    proofs = attest(spec, tapes)
    files = []
    for i, x in enumerate((spec, tapes, proofs)):
        path = tmp_path / (str(i) + ".json")
        path.write_text(json.dumps(x, sort_keys=True))
        files.append(cli._read(path.resolve()))
    assert run(*files) == run(spec, tapes, proofs)
