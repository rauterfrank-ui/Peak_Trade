"""Settlement-free, read-only comparisons. No relaxed entry gate in these tests."""

import json
from dataclasses import replace
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from src.experiments.slot_entry_economics_v1 import _windows, compare_entry_card_v1
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as paper
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.instrument_card_stream_v1 import paper_budget_source_v1, shadow_budget_source_v1
from src.ops.master_v2_card_precheck_v1 import EntryCardV1
from tests.ops.test_instrument_card_stream_v1 import SOPH, HardenedBridgeSessionStateV2, bound
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market


def _card(m=None):
    m = m or _market()
    host = SimpleNamespace(
        slot=m.slot,
        bound=bound(m),
        accounting=paper.ProductiveFuturesAccountingSessionV1(m.native_contract, D("25")),
        budget=paper.load_slot_entry_budget_v1(REPO / paper._BUDGET_POLICY),
    )
    budget = paper_budget_source_v1(lambda: host)(market=m, now=m.observed_unix)
    return EntryCardV1(host.bound, m, budget)


def _run(card, side="BUY", quantity=D(2), minutes=3):
    return compare_entry_card_v1(
        card,
        now=card.market.observed_unix,
        side=side,
        quantity_contracts=quantity,
        horizon_minutes=minutes,
    )["body"]


def test_separate_risk_paths_and_equality():
    # A single jump, a monotonic streak and two declines with partial recovery.
    prices = tuple(map(D, [100, 90, 90, 90, 90, 84, 81, 81, 81, 75, 77, 73, 71]))
    rows, ratios = _windows(prices, minutes=4, sign=1, distance_fraction=D("0.10"))
    assert [r["start"] for r in rows] == [0, 4, 8]
    assert ratios == dict(step=D(2) / 3, run=D(1) / 3, drawdown=D(0))
    assert rows[-1]["drawdown"] == D(10) / 81
    assert rows[-1]["run"] < D("0.10")
    assert rows[0]["gross"] == D("-0.1")


def test_second_price_level_changes_cost_without_changing_gross_signal():
    card = _card()
    small = _run(card, quantity=D(5))
    large = _run(card, quantity=D(7))
    assert large["windows"] == small["windows"]
    assert D(large["entry_turnover_quote"]) == (5 * D("0.03351") + 2 * D("0.03352")) * 10
    assert D(large["exit_proxy_quote"]) == (5 * D("0.03349") + 2 * D("0.03348")) * 10
    assert large["roundtrip_fraction"] > small["roundtrip_fraction"]
    assert large["net_fraction"] < small["net_fraction"]


def test_incomplete_oldest_window_is_excluded():
    result = _run(_card(), minutes=7)
    assert result["first_used_bar"] == result["first_bar"] + 4 * 60
    assert result["window_count"] == 8
    assert result["windows"][-1]["end"] == 60


def test_paper_native_contracts_costs_and_adverse_margin():
    card = _card()
    original = json.dumps(card.budget, sort_keys=True)
    buy = _run(card)
    sell = _run(card, "SELL")
    assert buy == _run(card)
    assert len(buy["windows"]) == 20
    assert buy["window_count"] == 20
    assert buy["margin_proxy_available"] and not buy["metric_inputs"]["data_completeness_complete"]
    assert buy["windows_above_cost"] == sum(
        float(w["gross"]) > buy["roundtrip_fraction"] for w in buy["windows"]
    )
    assert buy["cost_inputs"]["expected_gross_edge"] > 0
    assert sell["cost_inputs"]["expected_gross_edge"] == -buy["cost_inputs"]["expected_gross_edge"]
    assert (
        buy["metric_inputs"]["sequence_survival_ratio"]
        > sell["metric_inputs"]["sequence_survival_ratio"]
    )
    assert D(buy["notional_quote"]) == D("0.6700")
    assert D(buy["costs_quote"]["entry_fee"]) == D("0.03351") * 20 * paper.PAPER_FEE_RATE
    assert D(buy["costs_quote"]["exit_fee"]) == D("0.03349") * 20 * paper.PAPER_FEE_RATE
    assert D(buy["costs_quote"]["expected_entry_slippage"]) == D("0.00020")
    assert D(buy["costs_quote"]["expected_exit_slippage"]) == D("0.00020")
    assert D(buy["costs_quote"]["expected_funding_cost"]) == 0
    assert D(buy["gross_quote"]) - D(buy["total_cost_quote"]) == D(buy["net_quote"])
    assert buy["net_fraction"] == pytest.approx(
        float(D(buy["net_quote"]) / D(buy["notional_quote"]))
    )
    assert sell["net_fraction"] < 0 < buy["net_fraction"]
    assert D(buy["stress_mark"]) < card.market.mark < D(sell["stress_mark"])
    assert (
        _run(card, quantity=D(4))["metric_inputs"]["liquidation_buffer_ratio"]
        < buy["metric_inputs"]["liquidation_buffer_ratio"]
    )
    assert buy["reasons"] == ["UNVALIDATED_HISTORICAL_ESTIMATE"]
    for row in [buy, sell]:
        assert row["authority"] == "NONE" and row["productive_entry_admitted"] is False
    assert json.dumps(card.budget, sort_keys=True) == original
    assert _run(card, minutes=4)["windows"] != buy["windows"]


@pytest.mark.parametrize("qty", [D("0"), D("0.5"), D("NaN"), D("Infinity"), D("120"), True, 1.0])
def test_bad_quantity_or_insufficient_book(qty):
    with pytest.raises(ValueError):
        _run(_card(), quantity=qty)


@pytest.mark.parametrize("minutes", [0, -1, True, 1.5, 20, 61])
def test_invalid_horizon_or_funding_boundary(minutes):
    with pytest.raises(ValueError):
        _run(_card(), minutes=minutes)


def test_card_integrity_and_clocks():
    card = _card()
    m = card.market
    for invalid in [
        replace(card, bound=replace(card.bound, venue_native_id="OTHER")),
        replace(card, market=replace(m, mark=m.mark * 2)),
        replace(card, budget=dict(card.budget, available_for_new_entry="20")),
        replace(card, budget=dict(card.budget, source_digest="a" * 64)),
    ]:
        with pytest.raises(ValueError):
            _run(invalid)
    for t in (m.observed_unix - 1, m.observed_unix + 60, float("nan")):
        with pytest.raises(ValueError):
            compare_entry_card_v1(
                card, now=t, side="SELL", quantity_contracts=D(1), horizon_minutes=3
            )


def test_shadow_uses_own_portfolio():
    m = _market(slot=SOPH)
    state = HardenedBridgeSessionStateV2(
        instrument_id=m.slot.instrument_id, venue_instrument_id=m.slot.native_id
    )
    budget = shadow_budget_source_v1(state, repo=REPO)(market=m, now=m.observed_unix)
    card = EntryCardV1(bound(m), m, budget)
    before = state.portfolio.snapshot()
    result = _run(card)
    assert result["inputs"]["mode"] == "SHADOW"
    assert D(result["inputs"]["fee"]) == state.portfolio.model.params.fee_rate_bps / 10000
    assert state.portfolio.snapshot() == before
    with pytest.raises(ValueError, match="SHADOW_CAPITAL"):
        _run(replace(card, budget=dict(budget, available_for_new_entry="20")))


def test_ranked_shadow_retains_missing_tier(tmp_path, monkeypatch):
    from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowFirstPurchaseV1
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    original = RankedShadowFirstPurchaseV1.publish_entry_card_v1
    comparisons = []

    def capture(self, *args, **kwargs):
        card = original(self, *args, **kwargs)
        comparisons.append(
            compare_entry_card_v1(
                card, now=self.clock(), side="BUY", quantity_contracts=D("0.2"), horizon_minutes=3
            )
        )
        return card

    monkeypatch.setattr(RankedShadowFirstPurchaseV1, "publish_entry_card_v1", capture)
    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "UP")
    row = dict(
        ranked._perp(scope.native_id, base="UP", ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    cfg, assignment = ranked.ranked_config(tmp_path, monkeypatch, row, scope)
    _, state, _ = ranked.exercise_ranked_entry(
        tmp_path, cfg, assignment, row, short=False, start=ranked.OBSERVED_UNIX, price=D("2")
    )
    assert state.venue_flat and not state.fill_ledger and comparisons
    for evidence in comparisons:
        result = evidence["body"]
        assert evidence["sha256"] == canonical_digest_v1(result)
        assert "MAINTENANCE_TIER_UNPROVEN" in result["reasons"]
        assert result["metric_inputs"]["liquidation_buffer_ratio"] is None
        assert result["metric_inputs"]["data_completeness_complete"] is False


def test_archived_evidence_and_tampering(tmp_path, monkeypatch):
    from scripts.ops import compare_slot_entry_economics_v1 as cli
    from tests.ops.test_instrument_card_stream_v1 import UP_PAPER_SLOT, InstrumentCardStreamV1

    card = _card(_market(slot=UP_PAPER_SLOT))
    m = card.market
    stream = InstrumentCardStreamV1(
        root=tmp_path,
        bound=card.bound,
        lane_id=m.slot.lane_id,
        source_mode="PAPER",
        session_id=tmp_path.name,
        budget_source=lambda **kw: card.budget,
    )
    body = stream.update_v1(m, now=m.observed_unix)
    directory = stream.root / "versions" / body["version"]
    profile = dict(
        instrument_binding=card.bound.to_dict(),
        contract=m.native_contract.to_dict(),
        entry_budget=card.budget["original_snapshot"]["entry_budget"],
        fee_rate=str(paper.PAPER_FEE_RATE),
    )
    profile_file = tmp_path / "paper-profile.json"
    profile_file.write_text(json.dumps(profile))
    monkeypatch.setattr(cli, "read_recorded_paper_slot_v1", lambda profile: m.slot)

    def compare():
        return cli.compare_archived_entry_v1(
            directory, side="SELL", quantity_contracts=D(2), horizon_minutes=3
        )

    result = compare()
    assert result == compare()
    assert result["sha256"] == canonical_digest_v1(result["body"])
    assert result["body"]["comparison"]["body"] == _run(card, "SELL")
    for path in (
        profile_file,
        directory / "market.json",
        directory / "source-receipts.json",
        stream.root / "sources" / m.source_hashes["book"],
    ):
        raw = path.read_bytes()
        if path == profile_file:
            path.write_text(json.dumps(dict(profile, fee_rate="0")))
        elif path.name == "market.json":
            path.write_text(json.dumps(dict(json.loads(raw), sha256="0" * 64)))
        elif path.name == "source-receipts.json":
            receipts = json.loads(raw)
            receipts["book"]["endpoint"] = "changed"
            path.write_text(json.dumps(receipts))
        else:
            path.write_bytes(raw + b" ")
        with pytest.raises(ValueError, match="COMPARISON"):
            compare()
        path.write_bytes(raw)
