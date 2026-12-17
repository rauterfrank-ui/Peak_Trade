"""Step 15. Use the actual Paper accounting engine with synthetic inputs."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D

import pytest

from scripts.ops.prepare_double_play_paths_v1 import check_rules
from src.experiments import double_play_paths_v1 as study
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
from tests.ops.test_scheduled_double_play_v1 import point


def account(side="BUY"):
    contract = ContractMetadataV1("FUT", D(1), D(1), D(1), "USD", D(".1"), D(".02"), D(10))
    result = study.pc.ProductiveFuturesAccountingSessionV1(contract, D(100))
    fill = study.pc.SimulatedFillInputV1(
        fill_id="opening",
        instrument_id="FUT",
        side=side,
        quantity=D(2),
        mark_price=D(100),
        fill_price=D(100),
        fee=D(".2"),
        slippage_cost=D(0),
        notional=D(200),
        event_time_unix=1,
    )
    receipt = result.apply_fill(fill)
    return result, fill, receipt


def context():
    a, f, r = account()
    cap = dict(
        accounting_digest=r.accounting_output_digest,
        selection="bound",
        before="0",
        after="20",
        free_at_fill="79.8",
        fill=f.fill_id,
        equity="99.8",
    )
    costs = dict(
        next_funding_unix=900,
        closing_fee_allowance=".2",
        closing_slippage_allowance=".1",
        funding_allowance=".3",
        loss_with_costs="20.8",
    )
    first = replace(point(10, 110, old=2, target=-1, switch=True), stamp=11)
    booking = dict(
        accounting=r.accounting_output_digest,
        fill=f.fill_id,
        equity="99.8",
        fees_total=".2",
        target="2",
    )
    return dict(
        identity="s",
        contract=a.contract,
        initial=D(100),
        binding=dict(selection="bound", native="FUT"),
        capital=cap,
        opening=dict(
            fill=f.to_dict(),
            episode_id="open",
            costs=costs,
            c1_publication=dict(cursor_digest="init"),
        ),
        books=[booking],
        points=[first, point(20, 99), point(30, 104)],
        markets=["m1", "m2", "m3"],
        cycles=[dict(old_cursor="init", new_cursor="next", epoch=2, scope="test")],
        turns={
            "10": (
                dict(
                    attempts=[
                        dict(status="REVERSAL_BLOCKED", stamp=5, mark="98", reasons=["WIDE"]),
                        {},
                    ]
                ),
                None,
            )
        },
        signals={"10": dict(candidate="CLOSE", session="s", packet="pkt")},
        seed=0,
    )


@pytest.mark.parametrize("role", ["candidate", "pause"])
def test_full_close_releases_only_after_kernel_and_then_ignores_original(role):
    c = context()
    x = study.run(c, role)
    event = x["events"][0]
    assert event["waiting"][0]["account"]["position"] == "2"
    assert D(event["waiting"][0]["account"]["booked_margin"]) == 20
    assert event["confirmation"]["fill"]["reduce_only"] is True
    assert D(event["confirmation"]["fill"]["quantity"]) == 2
    assert D(event["confirmation"]["fill"]["fee"]) == D(".218")
    assert D(x["net"]) == D("17.582")
    assert [r["action"] for r in x["events"]] == ["CLOSE", "PAUSED", "PAUSED"]
    for row in x["events"]:
        state = row["account"]
        assert row["episode"] is row["trading_cursor"] is state["stop"] is None
        assert (
            state["position"]
            == state["booked_margin"]
            == state["exit_and_funding_allowance"]
            == "0"
        )
        assert state["free"] == state["equity"]
        assert row["obligation"] == "NONE"
        assert row["cursor"] == study.digest({k: v for k, v in row.items() if k != "cursor"})
    assert x["activity"] == dict(fills=2, market_seconds="10", margin_seconds="200.0")
    c["points"][1] = replace(
        c["points"][1],
        old=D(-99),
        target=D(999),
        decision="foreign",
        episode="other",
        switched=True,
    )
    assert x == study.run(c, role)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_terminal_copy_uses_own_sign_quantity_and_full_depth(side):
    a, f, _ = account(side)
    p = point(10, 100)
    p = replace(
        p,
        book=replace(
            p.book, bids=((D(99), D(1)), (D(97), D(5))), asks=((D(101), D(1)), (D(103), D(5)))
        ),
    )
    before = deepcopy(a.to_durable_dict())
    trial, proof = study.liquidate(a, p, dict(native="FUT"), p.observed, valuation=True)
    assert a.to_durable_dict() == before and study.signed(trial) == 0
    assert proof["kind"] == "END_VALUATION" and len(proof["levels"]) == 2
    price = D(98 if side == "BUY" else 102)
    assert D(proof["fill"]["fill_price"]) == price
    assert D(proof["equity"]) == D("99.8") - 4 - 2 * price * p.fee


def test_veto_and_mandatory_exit_preserve_open_obligations():
    c = context()
    hold = study.run(c, "hold")
    assert hold["status"] == "MANDATORY_EXIT"
    c["signals"].clear()
    x = study.run(c, "baseline")
    assert x["status"] == "VETO_PENDING" and x["terminal"] is None and x["net"] is None
    assert x["events"][-1]["account"]["position"] == "2"
    assert x["events"][-1]["account"]["stop"] is not None
    assert study.effect(x, hold)["status"] == "UNPAIRED"


@pytest.mark.parametrize("reason", ["CLOSE_DEPTH", "FUNDING_UNRESOLVED", "END_DEPTH"])
def test_no_fictitious_close(reason):
    c = context()
    p = c["points"][0]
    if reason == "FUNDING_UNRESOLVED":
        c["points"][0] = replace(p, deadline=800)
    elif reason == "END_DEPTH":
        c["points"] = [replace(p, switched=False, book=replace(p.book, bids=()))]
    else:
        c["points"][0] = replace(p, book=replace(p.book, bids=((D(109), D(1)),)))
    result = study.run(c, "candidate")
    assert result["status"] == reason and result["net"] is None
    assert D(result["events"][-1]["account"]["booked_margin"]) == 20
    assert result["activity"]["fills"] == 1


@pytest.mark.parametrize(
    "field",
    [
        "after",
        "before",
        "accounting_digest",
        "selection",
        "free_at_fill",
        "equity",
        "fill",
        "cursor",
        "time",
        "episode",
        "pending",
    ],
)
def test_invalid_state_never_released(field):
    c = context()
    if field == "cursor":
        c["cycles"][0]["old_cursor"] = "wrong"
    elif field == "time":
        c["points"][1] = replace(c["points"][1], observed=11)
    elif field == "episode":
        c["opening"]["episode_id"] = "wrong"
    elif field == "pending":
        c["turns"]["10"][0]["attempts"][0]["stamp"] = 11
    else:
        c["capital"][field] = "1"
    with pytest.raises(ValueError):
        study.run(c, "candidate")


def test_no_forecast_only_shared_prefix_not_a_model_decision():
    missing = dict(candidate=None)
    assert study.policy("candidate", missing, False, 0) == ("PREFIX", None, False)
    assert study.policy("candidate", missing, True, 0) == ("NO_FORECAST", None, True)
    assert study.policy("baseline", missing, True, 0) == ("TURN", None, True)
    assert study.policy("original", None, False, 0)[0] == "TURN"


def test_coin_does_not_read_outcome_or_predicted_direction():
    x = dict(candidate="TURN", session="s", packet="p")
    a = study.policy("random", x, False, 0)
    b = study.policy("random", dict(x, candidate="CLOSE", net=100), False, 0)
    assert a == b and a[1] == study.digest(dict(seed=0, session="s", packet="p"))


def test_end_before_action_and_influence_on_intervals_only():
    c = context()
    candidate = study.run(c, "candidate")
    base = deepcopy(candidate)
    base["events"][0]["account"]["equity"] = "120.582"
    base["events"][1].update(action="TURN", fill={})
    base["events"][1]["account"]["equity"] = "116.582"
    base["terminal"]["equity"] = "118.582"
    base["net"] = "18.582"
    r = study.effect(base, candidate)
    assert D(r["delta"]) == -1
    assert D(r["largest"]["delta"]) == 4
    assert D(r["without_largest"]) == -5
    base["events"][1]["market"] = "not-the-same-book"
    with pytest.raises(ValueError, match="PAIR"):
        study.effect(base, candidate)


@pytest.mark.parametrize("change", ["rehashed", "anchor", "time", "spec"])
def test_no_retrospective_change_to_sealed_rules(change):
    spec = study.rules()
    body = dict(spec=deepcopy(spec), issued_ns=1)
    anchor = study.digest(body)
    saved = dict(body=body, sha256=anchor)
    check_rules(saved, spec, anchor, 2)
    if change == "rehashed":
        body["spec"]["close"] = "REOPEN"
        saved["sha256"] = study.digest(body)
    if change == "spec":
        spec["close"] = "REOPEN"
    with pytest.raises(ValueError, match="RULES"):
        check_rules(
            saved, spec, "other" if change == "anchor" else anchor, 1 if change == "time" else 2
        )
