"""Step 32. Exchange units, gaps, boundaries and paired diagnostics."""

from decimal import Decimal as D
import pytest
from src.experiments import double_play_market_flow_v1 as flow
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1

M = flow.MINUTE
END = 121 * M


def bar(i=120):
    return [str(i * M), "10", "13", "8", "11", "4", "40", "420", "1"]


def windows(bars, tape=None):
    return flow.windows("UP", bars, END, END + 1, D(10), tape)


def tape():
    buy = dict(instId="UP", tradeId="a", ts=END - M, side="buy", sz="3", px="10", known=END)
    sell = dict(buy, tradeId="b", ts=END - 1, side="sell", sz="1", px="12")
    return dict(
        symbol="UP",
        receipt="r",
        start=END - M,
        end=END,
        known=END,
        complete=True,
        trades=[buy, sell, buy.copy()],
    )


def test_common_cutoff_prior_and_finality():
    bars = [bar(k) for k in range(120, 0, -1)]
    for key, w in windows([bar(121)[:-1] + ["0"]] + bars).items():
        assert w["start"] == END - int(key) * M and w["end"] == END
        assert w["contracts"] == 4 * int(key) and w["base"] == 40 * int(key)
        assert w["quote"] == 420 * int(key) and w["relative_quote"] == 1
        assert (w["body"], w["span"], w["upper"], w["lower"]) == (1, 5, 2, 2)
        assert w["vwap"] == D("10.5") and w["pressure"] is None
    assert windows(bars[:-1])["60"]["relative_quote"] is None
    assert windows(bars[1:])["1"]["status"] == "GAP"


@pytest.mark.parametrize(
    "k,v",
    [
        (0, "1"),
        (0, str(END)),
        (1, "14"),
        (2, "9"),
        (3, "0"),
        (4, "NaN"),
        (5, "-1"),
        (6, "41"),
        (7, "521"),
        (8, "yes"),
    ],
)
def test_bad_row(k, v):
    a = bar()
    a[k] = v
    with pytest.raises(ValueError):
        windows([a])


def test_reject_mark_duplicate_and_future():
    for bars in ([bar()[:5] + ["1"]], [bar(), bar()]):
        with pytest.raises(ValueError):
            windows(bars)
    with pytest.raises(ValueError):
        flow.windows("UP", [bar()], END, END - 1, D(10))


def test_trade_ids_cash_and_sign():
    t = tape()
    a = windows([bar()], t)["1"]
    assert a["pressure"] == D(".5") and a["flow"]["buyer_share"] == D(".75")
    assert a["flow"]["buy"] == 3 and a["flow"]["sell"] == 1
    t["trades"][1]["side"] = "buy"
    assert windows([bar()], t)["1"]["pressure"] == 1
    t["trades"][1]["px"] = "11"
    assert windows([bar()], t)["1"]["pressure"] is None


@pytest.mark.parametrize(
    "changes",
    [
        dict(complete=False),
        dict(known=END + 2),
        dict(start=END - M + 1),
        dict(receipt=""),
        dict(trades=[]),
        dict(symbol="OTHER"),
    ],
)
def test_missing_pressure(changes):
    assert windows([bar()], dict(tape(), **changes))["1"]["pressure"] is None


@pytest.mark.parametrize(
    "changes",
    [
        dict(instId="other"),
        dict(side="sell"),
        dict(ts=END),
        dict(known=END + 1),
        dict(px="9"),
        dict(sz="0"),
    ],
)
def test_conflicting_trade(changes):
    t = tape()
    t["trades"][-1].update(changes)
    with pytest.raises(ValueError):
        windows([bar()], t)


def test_zero_volume_is_unknown():
    a = bar()[:5] + ["0", "0", "0", "1"]
    w = windows([a], dict(tape(), trades=[]))["1"]
    assert w["flow"]["status"] == "ZERO" and w["pressure"] is None and w["vwap"] is None
    assert windows([bar(), [str(119 * M)] + a[1:]])["1"]["relative_quote"] is None


def test_book_two_legs_no_invented_depth():
    book = PaperBookV1(bids=((D(9), D(2)),), asks=((D(11), D(1)), (D(12), D(3))))
    q = flow.depth(book, D(-1), D(2), D(10))
    assert q["spread_bp"] == 2000 and q["close"]["turnover"] == 110
    assert q["reverse"]["turnover"] == 350 and q["return_leg"]["turnover"] == 180
    assert flow.depth(book, D(3), None, D(10))["close"]["vwap"] is None


@pytest.mark.parametrize("side", [1, -1])
def test_funding_known_payment_only(side):
    f = dict(
        method="current_period",
        fundingRate=".01",
        minFundingRate="-.01",
        maxFundingRate=".01",
        prevFundingTime=END - M,
        fundingTime=END + 5 * M,
        nextFundingTime=END + 60 * M,
    )
    out = flow.funding(f, END, D(side), D(10), D(20))
    assert out["period_ms"] == 6 * M and out["estimated_cost"] == {
        "1": 0,
        "5": 2 * side,
        "15": 2 * side,
        "60": None,
    }
    with pytest.raises(ValueError):
        flow.funding(f, END + 5 * M, D(side), D(10), D(20))


def test_gap_even_when_aggregate_matches():
    assert windows([bar()], dict(tape(), gaps=[(END - 10, END - 1)]))["1"]["pressure"] is None


def example(i, pressure, advantage):
    name = str(i)
    row = dict(
        decision=name,
        known=f"1970-01-01T00:00:0{i}Z",
        position=D(1),
        depth=dict(spread_bp=D(2), bid_contracts=D(10), ask_contracts=D(20)),
        counter_d=D(".5"),
        basis_bp=D(1),
        funding=dict(rate=D(0)),
        windows={"1": dict(pressure=pressure)},
    )
    source = dict(
        episode=name, decision=name, side="long", counter_d=".5", known_ns=i * 10**9, cash_d="2"
    )
    label = dict(
        confirmed=True,
        signal=name,
        confirmation=name,
        known_ns=i * 10**9 + 1,
        close_advantage=str(advantage),
        hold_extra=str(-advantage),
    )
    return row, dict(
        decision=name, guard=name, forecast=dict(body=dict(source=source)), label=label
    )


def test_paired_pressure_and_outcome_separation():
    rows, labels = zip(example(1, D(-1), -1), example(2, D(1), 1), example(3, D(1), 1))
    first = flow.compare(rows, labels)["pairs"][-1]
    result = first["frozen"]["body"]["forecasts"]["pressure1"]
    assert result["base"]["parents"] == ["1", "2"] and result["plus"]["parents"] == ["2"]
    assert first["errors"]["pressure1"]["plus"] < first["errors"]["pressure1"]["base"]
    labels[-1]["label"].update(close_advantage="-1", hold_extra="1")
    second = flow.compare(rows, labels)["pairs"][-1]
    assert first["frozen"] == second["frozen"] and first["errors"] != second["errors"]
    labels[1]["label"]["known_ns"] = 3 * 10**9
    third = flow.compare(rows, labels)["pairs"][-1]
    assert third["frozen"]["body"]["forecasts"]["pressure1"]["base"]["parents"] == ["1"]


def test_missing_flow_or_invalid_identity():
    rows, labels = zip(example(1, None, 1), example(2, None, -1))
    assert "pressure1" not in flow.compare(rows, labels)["pairs"][-1]["errors"]
    labels[-1]["forecast"]["body"]["source"]["side"] = "short"
    with pytest.raises(ValueError, match="MATCH"):
        flow.compare(rows, labels)
