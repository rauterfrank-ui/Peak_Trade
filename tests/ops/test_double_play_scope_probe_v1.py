"""One-factor scope, protection, timing, pricing and frozen ancestor controls."""

from decimal import Decimal as D
import gzip
import json
import math
import pytest

from scripts.ops import prepare_double_play_scope_probe_v1 as reader
from src.experiments import double_play_scope_probe_v1 as study
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from tests.trading.master_v2.test_double_play_entry_exit_policy_v0 import _policy_input

ee = study.ee


@pytest.mark.parametrize("regime", ["bull", "bear"])
@pytest.mark.parametrize("anchor", [0.0007, 100, 123456.78])
def test_frozen_probe_matches_reference_layers_at_float_boundaries(regime, anchor):
    from src.ops.bounded_peaktrade_system_composition_v1 import paper_switch_review_v1 as owner

    state = owner.NakedRegimeV1(regime)
    previous = owner.RunningReferenceStateV1("t", anchor)
    for mark in (
        anchor / 2,
        math.nextafter(anchor, 0),
        anchor,
        math.nextafter(anchor, math.inf),
        anchor * 2,
    ):
        ref = owner.apply_l8_running_reference_step_v1(
            owner.RunningReferenceStepInputV1(state, mark, previous)
        ).state
        cm = owner.apply_l9_counter_move_v1(
            owner.CounterMoveInputV1(state, mark, ref)
        ).counter_move.cm_t
        threshold = cm or math.ulp(anchor)
        for distance in (
            math.nextafter(threshold, 0),
            threshold,
            math.nextafter(threshold, math.inf),
        ):
            out = owner.apply_l10_bull_bear_switch_v1(
                owner.BullBearSwitchInputV1(state, cm, distance, mark, ref)
            )
            assert study.mechanical("t", regime, anchor, mark, distance) == dict(
                extreme=ref.reference_price_r_t,
                counter=cm,
                distance=distance,
                switch=out.switch_condition_met,
                after=out.regime_post.value,
                persisted=out.persisted_r_t,
            )


def test_frozen_probe_rejects_unknown_regime():
    with pytest.raises(ValueError):
        study.mechanical("t", "unknown", 100, 99, 1)


@pytest.mark.parametrize("regime,price,after", [("bull", 98.0, "bear"), ("bear", 102.0, "bull")])
@pytest.mark.parametrize("toward,turn", [(0, True), (2, True), (math.inf, False)])
def test_real_extreme_and_inclusive_switch(regime, price, after, toward, turn):
    row = study.mechanical("t", regime, 100, price, math.nextafter(2.0, toward))
    assert row["switch"] is turn
    assert row["counter"] == 2
    assert row["after"] == (after if turn else regime)
    assert row["persisted"] == (price if turn else 100)


@pytest.mark.parametrize("regime,price", [("bull", 102), ("bear", 98)])
def test_new_extreme_no_counter(regime, price):
    row = study.mechanical("t", regime, 100, price, 1)
    assert row["extreme"] == price and row["counter"] == 0 and not row["switch"]


@pytest.mark.parametrize("bad", [0, -1, None, True, math.nan, math.inf])
def test_bad_proposal(bad):
    with pytest.raises(ValueError):
        study.mechanical("t", "bull", 100, 99, bad)


@pytest.mark.parametrize(
    "side,price,expected",
    [("long", 300, True), ("short", 1, False), ("long", 299.99, False), ("short", 99, True)],
)
def test_absolute_price_distance(side, price, expected):
    row = dict(side=side, entry_price="299" if price == 99 else "100", mark=price)
    assert study.protect(row, study.exits.FROZEN_PROFIT_PROTECTION_DISTANCE).triggered is expected


def test_mandatory_controls_and_direction():
    policy = ee.DoublePlayEntryExitPolicyV0()
    flat = _policy_input()
    assert study.decide(flat, policy).decision_outcome.value == "enter_long"
    alt = study.change(flat, "direction_state", ee.EntryExitDirectionState.SHORT_ARMED)
    assert study.decide(alt, policy).decision_outcome.value == "no_action"
    with pytest.raises(ValueError):
        study.change(flat, "direction_state", flat.direction_state)
    data = _policy_input(
        venue_flat=False,
        position_state=ee.PositionState.OPEN_FULL,
        existing_position_side=ee.ExistingPositionSide.LONG,
    )
    assert len(study.mandatory(data, policy)) == 6


def test_g17_population_and_nonfinal_bar():
    rows = [[str(60000 * (k + 1)), 0, 0, 0, str(100 + k), "1"] for k in range(61)]
    logs = [math.log((k + 1) / k) for k in range(100, 160)]
    import statistics

    assert reader.sigma(
        dict(data=list(reversed(rows)) + [["3720000", 0, 0, 0, "999", "0"]]), 3660
    ) == pytest.approx(statistics.pstdev(logs))
    with pytest.raises(ValueError):
        reader.sigma(dict(data=rows[:-1]), 3660)
    rows[2] = rows[3]
    with pytest.raises(ValueError):
        reader.sigma(dict(data=rows), 3660)


@pytest.mark.parametrize("position,amount,gross", [("2", "1970", "-30"), ("-2", "2030", "-30")])
def test_book_two_levels_and_fees(position, amount, gross):
    book = PaperBookV1(bids=((D(99), D(1)), (D(98), D(1))), asks=((D(101), D(1)), (D(102), D(1))))
    q = study.close_quote(book, D(position), D(10), D(100), D(".001"))
    assert D(q["gross"]) == D(gross) and D(q["turnover"]) == D(amount)
    assert D(q["net"]) == D(gross) - (D(2000) + D(amount)) * D(".001")
    assert study.close_quote(book, D(3), D(10), D(100), D(0)) == dict(status="DEPTH")


def test_first_only_and_missing_follow_up():
    row = dict(
        episode="a",
        decision="first",
        changed=["one_d"],
        quote=dict(status="BOOK_ONLY", net="1"),
        windows={key: dict(exit_status="LATE") for key in ("30", "60", "180")},
    )
    second = dict(row, decision="later", quote=dict(status="BOOK_ONLY", net="-2"))
    other = dict(second, episode="b", quote=dict(status="DEPTH"))
    report = study.first_hits([row, second, other])["one_d"]
    assert report["episodes"] == 2 and report["positive"] == 1 and report["depth_missing"] == 1
    assert report["nonpositive"] == 0 and report["versus_hold"]["60"]["unknown"] == 2


def test_timing_review_never_replaces_fill():
    r = dict(
        decision="d",
        mark=98,
        counter=2,
        L9_counter=2,
        distance=2,
        contracts="1",
        regime_pre="bull",
        exit_inputs=dict(instrument_id="test"),
    )
    a = dict(
        event=10,
        stamp=11,
        received="1970-01-01T00:00:11Z",
        status="REVERSAL_BLOCKED",
        reasons=["spread"],
        review=None,
        receipt="a",
        inputs=dict(book="a", mark="x"),
        mark="98",
        liquidity=None,
    )
    review = dict(
        event=12, reference=100, distance=2, counter_move=1, mark_sha256="y", confirmed=False
    )
    b = dict(
        a,
        event=12,
        stamp=13,
        received="1970-01-01T00:00:13Z",
        status="NET_REVERSAL_BOOKED",
        inputs=dict(book="b", mark="y"),
        review=review,
        mark="99",
        receipt="b",
        reasons=[],
    )
    f = dict(
        event_time_unix=13, fill_id="f", quantity="2", fee=".2", notional="200", slippage_cost="1"
    )
    t = dict(
        decision="d",
        trigger_mark=98,
        trigger_time=10,
        counter=2,
        distance="2",
        reference=100,
        current="1",
        target="-1",
        attempts=[a, b],
        fee_rate=".001",
        fill=f,
        costs=dict(net_fee=".2", net_slippage="1"),
        confirmation=dict(fill_id="f", decision_id="d", binding_digest="proof"),
    )
    book = dict(decision="d", stamp=13, book_sha256="b")
    result = study.retry(r, t, book)
    assert result["comparison"] == "VETO" and result["first_signal_difference"] == 1
    assert result["fill"] == f and result["attempts"][0]["comparison"] == "SAME_BLOCK"
    for field, value in (
        ("confirmed", True),
        ("event", 10),
        ("reference", 99),
        ("mark_sha256", "x"),
    ):
        bad = dict(t, attempts=[a, dict(b, review=dict(review, **{field: value}))])
        with pytest.raises(ValueError):
            study.retry(r, bad, book)
    with pytest.raises(ValueError):
        study.retry(r, t, dict(book, stamp=11))


def test_changed_ancestor_rejected(tmp_path):
    p = tmp_path / "Schritt-30-test.json.gz"
    p.write_bytes(gzip.compress(json.dumps(dict(body={}, sha256="0" * 64)).encode()))
    with pytest.raises(ValueError):
        reader.prepare(tmp_path, "0" * 64)


@pytest.mark.parametrize("change", ["spread", "admission", "price", "amount", "time", "source"])
def test_fill_requires_original_book_and_risk(change, tmp_path):
    from hashlib import sha256

    folder = "b" * 32
    path = tmp_path / "public" / folder / "book.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"data": [dict(bids=[["99", "1"]], asks=[["101", "1"]], ts="1000")]})
    )
    h = sha256(path.read_bytes()).hexdigest()
    info = dict(
        book_sha256=h,
        book_event_unix=1,
        spread_bps="200",
        risk_admitted=True,
        side="BUY",
        quantity_contracts="1",
        reason_codes=[],
    )
    a = dict(folder=folder, inputs=dict(book=h), stamp=2, liquidity=info)
    contract = dict(tick_size="1", min_qty="1", contract_size="10")
    f = dict(side="BUY", quantity="1", fill_price="101", notional="1010")
    reader.execution_book(tmp_path, a, contract, f)
    if change == "spread":
        info["spread_bps"] = "100"
    elif change == "admission":
        info["risk_admitted"] = False
    elif change == "price":
        f["fill_price"] = "100"
    elif change == "amount":
        f["notional"] = "101"
    elif change == "time":
        a["stamp"] = 0
    else:
        path.write_text("{}")
    with pytest.raises(ValueError):
        reader.execution_book(tmp_path, a, contract, f)
