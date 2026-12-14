"""Branch B cost units, attribution and independence on isolated offline inputs."""

from decimal import Decimal

import pytest

from scripts.ops.slot_economics_comparison_v1 import (
    ShadowCosts,
    comparison_scope,
    paper_costs,
    screen_series,
)


def episode():
    return dict(
        currency="USDT",
        fees="0.02",
        slippage_in_fill="0.06",
        realized="0",
        funding_signed="-0.10",
        net="-0.12",
        fills=[
            dict(
                episode_fill_role="OPEN",
                fill_id="entry",
                episode_contracts="2",
                fee="0.01",
                slippage="0.04",
                notional="20",
                fill_event_at_utc="2026-01-01T00:00:00.999999Z",
            ),
            dict(
                episode_fill_role="CLOSE",
                fill_id="shared",
                episode_contracts="2",
                fee="0.01",
                slippage="0.02",
                notional="20",
                fill_event_at_utc="2026-01-01T00:00:01.000001Z",
            ),
        ],
        execution=dict(
            currency="USDT",
            settlement_currency="USDT",
            base_per_contract="1",
            tick_size="0.01",
            entry_limit_quote="25",
            opened_notional_quote="20",
            closed_notional_quote="20",
            fee_model="TAKER",
            fee_rate="0.0005",
            funding_model="SIGNED",
            entry=dict(price_source="BOOK_TICK_ROUNDED", book_side="ASK", book_contracts="2"),
            close=dict(price_source="BOOK_NET_DELTA_VWAP", book_side="BID", book_contracts="4"),
        ),
    )


def scope(row):
    return comparison_scope(
        dict(
            instrument="i",
            native="n",
            revision="r",
            returned_at=8000,
            source=dict(
                kind="SIMULATED_CLOSED_EPISODES",
                started_at=200,
                episodes=[dict(costs=paper_costs(row))],
            ),
        )
    )


def test_common_costs_do_not_make_independent_validation_or_a_return():
    e = episode()
    costs = paper_costs(e)
    assert costs["basis"]["duration_us"] == "2"
    assert Decimal(costs["fee_bps_on_turnover"]) == 5
    assert Decimal(costs["slippage_bps_on_turnover"]) == 15
    assert costs["funding_signed_quote"] == "-0.10"
    validation = dict(episode(), funding_signed="0.10", net="0.08")
    report = screen_series([2, 5], {2: scope(e), 5: scope(validation)})
    (pair,) = report["pairs"]
    assert pair["shared_cost_bases"] == [costs["basis_digest"]]
    assert pair["exclusions"] == []
    assert "POSSIBLE_SHARED_MARKET_INTERVAL" in pair["dependencies"]
    assert report["independent_validation"] is False
    assert report["capital_return"]["status"] == "UNAVAILABLE"
    assert report["metrics"] == ["fee_bps_on_turnover", "slippage_bps_on_turnover"]


@pytest.mark.parametrize(
    "change",
    [
        "currency",
        "settlement",
        "time",
        "pricing",
        "depth",
        "fee",
        "funding",
        "unit",
        "limit",
        "tick",
        "side",
        "revision",
        "native",
        "instrument",
        "family",
        "missing",
    ],
)
def test_no_pooling(change):
    row = episode()
    model = row["execution"]
    if change == "currency":
        row["currency"] = model["currency"] = "USD"
    if change == "settlement":
        model["settlement_currency"] = "USDC"
    if change == "time":
        row["fills"][1]["fill_event_at_utc"] = "2026-01-01T00:00:01.000002Z"
    if change == "pricing":
        model["entry"]["price_source"] = "BOOK_NET_DELTA_VWAP"
    if change == "depth":
        model["close"]["book_contracts"] = "5"
    if change == "fee":
        model["fee_rate"] = "0.001"
    if change == "funding":
        model["funding_model"] = "OTHER"
    if change == "unit":
        model["base_per_contract"] = "0.1"
    if change == "limit":
        model["entry_limit_quote"] = "21"
    if change == "tick":
        model["tick_size"] = "0.001"
    if change == "side":
        model["entry"]["book_side"] = "BID"
    if change == "missing":
        del row["fills"][1]["slippage"]
    other = scope(row)
    if change in {"revision", "native", "instrument", "family"}:
        other[change] = "different"
    (pair,) = screen_series([2, 5], {2: scope(episode()), 5: other})["pairs"]
    assert pair["exclusions"] and not pair["shared_cost_bases"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("net", "-0.18"),
        ("funding_signed", "0.10"),
        ("fees", "NaN"),
        ("slippage_in_fill", "0"),
        ("fee", "0.02"),
        ("notional", "0"),
        ("episode_fill_role", "OPEN"),
        ("fill_id", "entry"),
        ("fill_event_at_utc", "2026-01-01T00:00:00Z"),
    ],
)
def test_conflicting_episode_is_invalid(field, value):
    row = episode()
    target = row if field in row else row["fills"][1]
    target[field] = value
    with pytest.raises(ValueError, match="B_"):
        paper_costs(row)


def shadow(
    reader,
    count,
    position,
    cumulative,
    *,
    pricing="MARK_WITH_SLIPPAGE",
    fee_total=None,
    cause=None,
    limit="25",
):
    qty = 1 if cause else count
    fill = dict(
        notional=str(10 * qty),
        fee=str(Decimal("0.002") * qty),
        slippage_cost=str(Decimal("0.001") * qty),
        side="BUY" if count == 1 else "SELL",
        quantity_contracts=str(qty),
        quantity=str(qty),
    )
    total = qty if count == 1 else 1 + qty
    state = dict(
        fill_count=count,
        turnover_notional=str(10 * total),
        cumulative_fees=fee_total or str(Decimal("0.002") * total),
        cumulative_slippage=str(Decimal("0.001") * total),
        cumulative_funding=cumulative,
    )
    cycle = dict(
        fill=fill,
        portfolio_snapshot=dict(state=state, params=dict(funding_rate_per_interval="0.01")),
    )
    execution = dict(
        entry_limit_usdc=limit,
        position_after_at_mark_quote=str(10 * abs(Decimal(position))),
        currency="USD",
        settlement_currency="USDC",
        price_source=pricing,
        model_digest="m",
        fee_bps="2",
        fee_rounding=None,
    )
    action = dict(
        kind="ENTRY" if count == 1 else "NET_REVERSAL",
        after_contracts=position,
        opened_contracts=str(abs(Decimal(position))),
        closed_contracts="0" if count == 1 else "1",
    )
    if cause:
        action.update(kind="CLOSE", exit_cause=cause, time_exit_signal=True)
    return reader.observe(cycle, action, execution)


def test_shadow_signed_costs_and_distinct_price_models():
    reader = ShadowCosts()
    long = shadow(reader, 1, "1", "0.10")
    assert Decimal(long["funding_signed_quote"]) == Decimal("-0.10")
    book = shadow(ShadowCosts(), 1, "1", "0.10", pricing="BOOK_EXACT_VWAP")
    assert long["basis_digest"] != book["basis_digest"]
    assert reader.observe({}, {}, None) is None
    short = shadow(reader, 2, "-1", "0")
    assert Decimal(short["funding_signed_quote"]) == Decimal("0.10")
    assert reader.count == 2


@pytest.mark.parametrize(
    "count,funding,fees", [(2, "0.10", "0.004"), (1, "0", "0.002"), (1, "0.10", "0.004")]
)
def test_shadow_gap_or_wrong_accumulator(count, funding, fees):
    with pytest.raises(ValueError, match="B_SHADOW_"):
        shadow(ShadowCosts(), count, "1", funding, fee_total=fees)


def test_selected_exit_cause_and_effective_limit_separate_otherwise_equal_costs():
    a, b = ShadowCosts(), ShadowCosts()
    regular = shadow(a, 1, "1", "0.10")
    capped = shadow(b, 1, "1", "0.10", limit="10")
    assert regular["basis_digest"] != capped["basis_digest"]
    timed = shadow(a, 2, "0", "0.10", cause=dict(exit_class="time_exit", reason_code="time_limit"))
    risk = shadow(b, 2, "0", "0.10", cause=dict(exit_class="risk_exit", reason_code=None))
    assert timed["basis"]["exit_reason"] == "time_limit"
    assert risk["basis"]["exit_class"] == "risk_exit"
    assert timed["basis_digest"] != risk["basis_digest"]


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize(
    "interruption",
    [
        "expired-after-booking",
        "funding-handoff-long",
        "funding-handoff-short",
        "funding-stale-long",
        "funding-boundary-short",
    ],
)
def test_branch_b_reads_completed_slot2_archive(tmp_path, monkeypatch, capsys, interruption):
    """Reuse the frozen host scenario, then inspect its sealed archive separately."""
    from tests.ops import test_slot2_paper_v1 as host
    from tests.ops.slot_economics_execution_checks import (
        check_paper_execution,
        check_paper_capital,
    )

    host.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, interruption
    )
    root = tmp_path.resolve() / "paper" / "ake-session"
    row, returned = check_paper_execution(root, 2)
    check_paper_capital(root, row, returned, monkeypatch, tmp_path, 2)
