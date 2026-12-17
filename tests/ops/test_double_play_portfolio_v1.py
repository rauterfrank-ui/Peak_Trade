"""SL09 resource reconciliation and synchronized controls."""

from decimal import Decimal as D

import pytest

from src.experiments import double_play_portfolio_v1 as study
from src.experiments.double_play_portfolio_v1 import digest


def fixture():
    common = dict(currency="USD", pool="pool")
    plan = dict(
        **common,
        rule="FIXED_CASH_NET_V1",
        allocation=dict(a="50", b="50"),
        data="archive",
        initial="100",
        loss_limit="6",
        issued=1,
        start=2,
        stride=1,
        count=3,
    )
    frames = []
    for t, (a, b) in enumerate([(0, 0), (-10, 1), (5, 2)], 2):
        paths = {}
        for arm in ("all", "a", "b"):
            ref = f"{t}:{arm}"
            members = {
                k: dict(
                    **common,
                    id=k,
                    known=t,
                    receipt=ref + k,
                    allocation="50",
                    held="12",
                    loss="4",
                    demand=dict(book="6"),
                    turnover="20",
                    cumulative_net=str(v),
                )
                for k, v in (("a", a), ("b", b))
                if k != arm
            }
            equity = 100 + sum(int(v["cumulative_net"]) for v in members.values())
            n = len(members)
            paths[arm] = dict(
                receipt=ref,
                members=members,
                market=str(t),
                removed=None if arm == "all" else arm,
                reserved=str(n * 12),
                free=str(equity - n * 12),
                equity=str(equity),
                loss=str(n * 4),
            )
        frames.append(dict(**common, time=t, market=str(t), depth=dict(book="10"), arms=paths))
    return plan, dict(
        plan=digest(plan), independent_receipt="independent", frames=frames, authority="NONE"
    )


def run(plan, ledger):
    return study.paired_series(
        plan, ledger, trusted_plan=digest(plan), trusted_ledger=digest(ledger)
    )


def test_positive_result_increases_portfolio_drawdown():
    p, l = fixture()
    record = run(p, l)
    body = record["body"]
    assert record["sha256"] == digest(body)
    assert body["contributions"]["a"] == dict(net="5", additional_drawdown="0.09")
    assert body["net"] == "7" and body["effective_members"] == "2" and body["authority"] == "NONE"
    joint = body["series"][1]["arms"]["all"]
    assert joint["risk_left"] == "-2" and joint["depth_left"] == {"book": "-2"}
    assert joint["free"] == "67" and body["turnover"] == "120"
    assert D(body["pairs"][0]["covariance"]) > 0


@pytest.mark.parametrize(
    "key,value",
    [
        ("known", 3),
        ("pool", "other"),
        ("currency", "USDT"),
        ("id", "b"),
        ("held", "-1"),
        ("loss", "-1"),
        ("turnover", "-1"),
        ("demand", dict(book="-1")),
        ("demand", dict(other="1")),
        ("cumulative_net", "NaN"),
        ("allocation", "49"),
        ("receipt", "2:allb"),
    ],
)
def test_bad_member_even_when_repinned(key, value):
    p, l = fixture()
    l["frames"][0]["arms"]["all"]["members"]["a"][key] = value
    with pytest.raises(ValueError):
        run(p, l)


@pytest.mark.parametrize(
    "key,value",
    [
        ("market", "wrong"),
        ("reserved", "25"),
        ("free", "88"),
        ("loss", "9"),
        ("equity", "101"),
        ("removed", "a"),
        ("members", {}),
        ("receipt", ""),
    ],
)
def test_resource_or_control_mismatch(key, value):
    p, l = fixture()
    l["frames"][0]["arms"]["all"][key] = value
    with pytest.raises(ValueError):
        run(p, l)


@pytest.mark.parametrize(
    "key,value",
    [
        ("time", 1),
        ("pool", "other"),
        ("currency", "EUR"),
        ("depth", {}),
        ("depth", dict(book="0")),
        ("arms", {}),
    ],
)
def test_no_interpolation(key, value):
    p, l = fixture()
    l["frames"][0][key] = value
    with pytest.raises(ValueError):
        run(p, l)


@pytest.mark.parametrize(
    "key,value",
    [
        ("initial", "200"),
        ("rule", "other"),
        ("issued", 2),
        ("count", 1),
        ("stride", 0),
        ("allocation", dict(a="100")),
        ("loss_limit", "-1"),
    ],
)
def test_bad_plan(key, value):
    p, l = fixture()
    p[key] = value
    l["plan"] = digest(p)
    with pytest.raises(ValueError):
        run(p, l)


def test_tampering():
    p, l = fixture()
    anchor = digest(l)
    l["frames"].pop()
    with pytest.raises(ValueError, match="PLAN"):
        study.paired_series(p, l, trusted_plan=digest(p), trusted_ledger=anchor)
    with pytest.raises(ValueError, match="GRID"):
        run(p, l)


def test_separate_even_with_overlap_and_equal_currency():
    x = dict(
        session="one",
        currency="USD",
        opening_strategy=dict(strategy_id="same"),
        start=1,
        end=4,
        samples=[dict(known=2)],
    )
    b = study.boundaries([x, dict(x, session="two", start=2)])
    assert b["combined"] is None and b["pairs"][0]["overlap_seconds"] == "2"


def test_tick_for_liquidity_not_vwap():
    policy = dict(days=30, slippage="50", spread="25", adv="0.1")
    row = dict(
        side="BUY",
        quantity_contracts="2",
        ask_contracts="2",
        bid_contracts="4",
        risk_admitted=True,
        reason_codes=[],
        open_price_usd="100.1",
        book_event_unix=8,
        adv_days=30,
        adv_usd="10000",
        spread_bps="1",
        slippage_bps="10",
        adv_participation="0.02002",
    )
    book = dict(qty="2", change="2", price="100.01", mark="100", time=9)
    assert study.liquidity(row, book, D(1), "USD", policy, D(".1"))["depth_fraction"] == "1"
    for change in (
        dict(book_event_unix=10),
        dict(adv_participation="0.02"),
        dict(ask_contracts="1"),
        dict(bid_contracts="1"),
        dict(open_price_usd="100.01"),
        dict(risk_admitted=False),
    ):
        with pytest.raises(ValueError):
            study.liquidity(dict(row, **change), book, D(1), "USD", policy, D(".1"))


def event(**change):
    v = dict(
        model="LANE_2_SIMULATED_INITIAL_MARGIN_AT_FILL_V1",
        session="s",
        lane="LANE_2",
        native="x",
        currency="USD",
        instrument="symbol",
        selection="sel",
        fill="first",
        sequence=1,
        decision="d",
        accounting_digest="acc",
        authority="NONE",
        effective_at="1",
        reason="RESERVE",
        previous=None,
        prior_id=None,
        before="0",
        after="2",
        equity="20",
        free_at_fill="18",
    )
    v.update(change)
    v["active_id"] = digest({k: v[k] for k in ("model", "session", "selection", "fill")})
    return dict(v, event_digest=digest(v))


def test_replace_does_not_stack():
    contract = dict(symbol="x", quote_currency="USD", contract_size="1", initial_margin_rate=".1")
    book = dict(n=0, time=1, decision="d", fill="first", mark="10", target="-2", accounting="acc")
    book["equity"] = "20"
    first = event()
    assert study.margin(first, book, contract, "s", None)["utilization"] == "0.1"
    book.update(n=1, time=2, fill="next", target="3")
    kw = dict(
        fill="next",
        sequence=2,
        effective_at="2",
        reason="REPLACE",
        before="2",
        after="3",
        prior_id=first["active_id"],
        previous=first["event_digest"],
        free_at_fill="17",
    )
    assert study.margin(event(**kw), book, contract, "s", first)["utilization"] == "0.15"
    for change in (
        dict(before="0"),
        dict(free_at_fill="15"),
        dict(after="5"),
        dict(reason="RESERVE"),
        dict(prior_id="other"),
        dict(currency="USDT"),
        dict(accounting_digest="other"),
    ):
        with pytest.raises(ValueError):
            study.margin(event(**dict(kw, **change)), book, contract, "s", first)
