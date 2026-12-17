"""Ehlers causal recurrence, interval attribution, funding and raw execution controls."""

from decimal import Decimal as D
import math
import pytest
from src.experiments import double_play_ehlers_v1 as e
from scripts.ops import prepare_double_play_ehlers_v1 as reader
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1

M = e.MINUTE
BOOK = PaperBookV1(
    bids=((D("9.9"), D(1)), (D("9.8"), D(2))), asks=((D("10.1"), D(1)), (D("10.2"), D(2)))
)
TERMS = dict(unit=D(10), tick=D(".1"), fee=D(".0005"), legacy=False)


@pytest.mark.parametrize("period", [4, 6, 8])
def test_causal_recurrence_and_real_output(period):
    x = [100 + math.sin(i) for i in range(104)]
    line, native = e.smoother(x, period)
    theta = math.sqrt(2) * math.pi / period
    a = math.exp(-theta)
    b = 2 * a * math.cos(theta)
    y = [x[0]]
    for i in range(1, len(x)):
        y.append(
            (1 - b + a * a) * (x[i] + x[i - 1]) / 2 + b * y[-1] - a * a * (y[-2] if i > 1 else 0)
        )
    assert y == pytest.approx(line, abs=1e-11, rel=0)
    assert e.smoother(x + [1, 999], period)[0][:104] == line
    assert native == int(x[-1] > line[-1])


@pytest.mark.parametrize("bad", [[1] * 99, [1] * 99 + [0], [1] * 99 + [math.inf]])
def test_incomplete_or_invalid(bad):
    with pytest.raises(ValueError):
        e.smoother(bad, 6)


def test_native_flat_vs_short_and_clock():
    bars = {i * M: 100 for i in range(1, 101)}
    bars[100 * M] = 95
    q = e.freeze(bars, 101 * M, -2, "test")["body"]
    assert q["age_ms"] == 0 and q["modes"]["6"]["native_long"] == 0
    assert q["modes"]["6"]["confirm"]
    assert not e.freeze(bars, 101 * M, 2, "test")["body"]["modes"]["6"]["confirm"]
    with pytest.raises(ValueError):
        e.freeze(bars, 101 * M - 1, -1, "test")
    del bars[M * 50]
    with pytest.raises(ValueError, match="CLOCK"):
        e.freeze(bars, 101 * M, -1, "test")


def test_zero_moves_delay_and_next_turn_cutoff():
    assert e.turns([0, 1, 1, 1, 0, 0, 2]) == [(4, -1), (6, 1)]
    a = e.timing([1, 2, 1, 0, 1, 0], [1, 2, 3, 2, 1, 0])
    assert [r["delay"] for r in a["matches"]] == [1, None, None]
    assert a["missed"] == 2
    assert e.timing([1, 2, 3], [1, 2, 1])["unpaired"] == [2]


@pytest.mark.parametrize("side,price", [(1, "10.2"), (-1, "9.8")])
def test_old_grid_vs_vwap_and_fees(side, price):
    new = e.trade(BOOK, 2 * side, **TERMS)
    old = e.trade(BOOK, 2 * side, **dict(TERMS, legacy=True))
    assert old["price"] == D(price) and old["rounded"] and not new["rounded"]
    assert new["turnover"] == D(200) + side * 3 and new["fee"] == new["turnover"] * D(".0005")
    assert old["cash"] < new["cash"]
    with pytest.raises(ValueError, match="DEPTH"):
        e.trade(BOOK, 4 * side, **TERMS)


def events():
    return [dict(book=BOOK, time=i * 60, mark=D(10), target=q) for i, q in enumerate([1, -1, 1], 1)]


def test_funding_only_during_held_exposure():
    flow = [dict(time=150, per_contract=D("-.03"))]
    a = e.path(events(), [1, -1, 0], TERMS, flow)
    b = e.path(events(), [1, 0, 0], TERMS, flow)
    assert a["rows"][-1]["funding"] == D(".03") and not b["rows"][-1]["funding"]
    assert a["rows"][1]["fill"]["change"] == -2 and b["rows"][1]["fill"]["change"] == -1
    assert b["rows"][2]["fill"]["fee"] == 0 and a["mark_value"] == 0
    with pytest.raises(ValueError):
        e.path(events(), [1, -1, 0], TERMS, flow * 2)
    with pytest.raises(ValueError):
        e.path(events(), [1, -1, 0], TERMS, [dict(flow[0], time=120)])


def test_compare_no_lookahead_and_no_last_reopen():
    rows = events()
    for i, r in enumerate(rows):
        r.update(
            trigger=None,
            execution=e.sealed(
                dict(
                    target=r["target"],
                    known_ms=r["time"] * 1000,
                    modes={str(p): dict(confirm=p == 6) for p in e.PERIODS},
                )
            ),
        )
    report = e.compare(rows, TERMS, [])
    assert report["variants"]["trigger"] is None
    v = report["variants"]["execution"]
    assert v["6"]["chosen"] == [1] and v["6"]["path"] == report["all_closed"]
    assert v["4"]["path"] == report["pause"] and v["6"]["effects"][0]["false_alarm"]
    assert v["6"]["effects"][0]["marginal"] == v["6"]["vs_pause"]
    rows[1]["execution"]["body"]["target"] = 1
    with pytest.raises(ValueError, match="SEAL"):
        e.compare(rows, TERMS, [])


def test_untrusted_raw(tmp_path):
    p = tmp_path.resolve() / "book"
    p.write_bytes(b"edited")
    with pytest.raises(ValueError, match="HASH"):
        reader.pinned(p, "0" * 64)
