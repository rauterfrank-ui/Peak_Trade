"""Price, state, funding clock and pair ordering for the offline holdout contract."""

from copy import deepcopy
import hashlib
import json

import pandas as pd
import pytest

from scripts.ops.independent_learning_economics_v1 import (
    _market_inputs,
    _measure,
    _pair_delta,
    _require_minute_measurement,
)


def test_previous_position_owns_return_and_settlement_and_both_sides_pay_costs():
    index = pd.date_range("2026-11-28T07:58Z", periods=5, freq="min")
    bars = pd.DataFrame({"close": [70, 100, 110, 120, 130], "mark_price": 105.0}, index=index)
    target = pd.Series([1, 1, 0, 0, 0], index=index)
    terms = {"initial_equity_usdt": 10000, "slippage_bps": 5, "half_spread_bps": 5, "fee_bps": 10}
    events = {index[1]: 0.5, index[2]: -0.01}
    arm, flow = _measure(bars, target, 0.1, events, terms)
    assert arm["gross_pnl_usdt"] == pytest.approx(2)
    assert arm["funding_usdt"] == pytest.approx(0.105)
    assert arm["slippage_usdt"] == pytest.approx(0.011)
    assert arm["half_spread_cost_usdt"] == pytest.approx(0.011)
    fees = 0.1 * (100 * 1.001 + 120 * 0.999) * 0.001
    assert arm["fees_usdt"] == pytest.approx(fees)
    assert arm["net_pnl_usdt"] == pytest.approx(2 + 0.105 - fees - 0.022)
    assert arm["net_return_fraction"] == pytest.approx(arm["net_pnl_usdt"] / 10000)
    assert _pair_delta(flow, flow * 0)["window_ordering"] == "REFERENCE_HIGHER"
    assert _pair_delta(flow * 0, flow)["window_ordering"] == "CANDIDATE_HIGHER"
    assert _pair_delta(flow, flow)["paired_hour_bootstrap_95pct_usdt"] == [0, 0]


def test_terminal_liquidation_and_positive_funding_debit():
    index = pd.date_range("2026-11-28T15:58Z", periods=3, freq="min")
    bars = pd.DataFrame({"close": 100.0, "mark_price": 110.0}, index=index)
    terms = {"initial_equity_usdt": 1000, "slippage_bps": 0, "half_spread_bps": 0, "fee_bps": 10}
    arm, _ = _measure(bars, pd.Series(1, index=index), 0.1, {index[-1]: 0.01}, terms)
    assert arm["modeled_position_changes"] == 2
    assert arm["net_pnl_usdt"] == pytest.approx(-0.13)


def test_settled_rates_and_native_multiplier_are_bound(tmp_path):
    start = pd.Timestamp("2026-11-28", tz="UTC")
    rates = [
        {"fundingTime": stamp.value // 1_000_000, "fundingRate": "0.5", "realizedRate": "0.01"}
        for stamp in pd.date_range(start, periods=3, freq="8h")
    ]
    instrument = {
        "instId": "ETH-USDT-SWAP",
        "uly": "ETH-USDT",
        "settleCcy": "USDT",
        "ctType": "linear",
        "ctValCcy": "ETH",
        "ctVal": "0.1",
        "ctMult": "1",
        "minSz": "0.01",
        "lotSz": "0.01",
    }

    def write(rows):
        pages = []
        for name, data in (("funding_p0000.json", rows), ("instrument_p0000.json", [instrument])):
            raw = json.dumps({"data": data}).encode()
            (tmp_path / name).write_bytes(raw)
            pages.append({"name": name, "sha256": hashlib.sha256(raw).hexdigest()})
        return {"start": str(start), "pages": pages}

    quantity, events, instrument_id = _market_inputs(tmp_path, write(rates))
    assert instrument_id == "okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap"
    assert quantity == 0.1 and list(events.values()) == [0.01] * 3
    with pytest.raises(ValueError, match="SCHEDULE"):
        _market_inputs(tmp_path, write(rates[1:]))
    with pytest.raises(ValueError, match="SETTLED_FUNDING"):
        _market_inputs(tmp_path, write(rates + rates[:1]))
    invalid = deepcopy(rates)
    invalid[0]["realizedRate"] = "nan"
    with pytest.raises(ValueError, match="SETTLED_FUNDING"):
        _market_inputs(tmp_path, write(invalid))
    manifest = write(rates)
    (tmp_path / "funding_p0000.json").write_text("{}")
    with pytest.raises(ValueError, match="MARKET_PAGE_CHANGED"):
        _market_inputs(tmp_path, manifest)


@pytest.mark.parametrize("freq", ["h", "2min"])
def test_rejects_a_different_window_unit(freq):
    stamps = pd.date_range("2026-09-01", periods=4, freq=freq, tz="UTC")
    with pytest.raises(ValueError, match="SAME_MINUTE_CADENCE"):
        _require_minute_measurement({"equity": [{"timestamp": str(ts)} for ts in stamps]})


@pytest.mark.parametrize("pnl", [-12.5, 1e-12])
def test_direct_assessment_rejects_return_fraction_in_usdt_field(pnl):
    from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
        EvaluationBindingError,
        _validate_arm_pnl_units,
    )

    equity = 10000.0
    fraction = pnl / equity
    arm = {"net_pnl_usdt": pnl, "net_return_fraction": fraction}
    _validate_arm_pnl_units(arm, equity)
    arm["net_pnl_usdt"] = fraction
    with pytest.raises(EvaluationBindingError, match="MODELED_PAIR_PNL_UNIT_MISMATCH"):
        _validate_arm_pnl_units(arm, equity)


def test_cost_evidence_distinguishes_zero_signed_funding_and_missing_values():
    from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
        EvaluationBindingError,
        _require_cost_value,
    )

    assert _require_cost_value({"fees_usdt": 0}, "fees_usdt") == 0
    assert _require_cost_value({"funding_usdt": -1}, "funding_usdt", signed=True) == -1
    for fields in ({}, {"fees_usdt": None}, {"fees_usdt": False}, {"fees_usdt": float("nan")}):
        with pytest.raises(
            EvaluationBindingError, match="MODELED_PAIR_COST_BASIS_INVALID:fees_usdt"
        ):
            _require_cost_value(fields, "fees_usdt")


@pytest.mark.parametrize("role", ["reference", "candidate"])
def test_direct_assessment_pins_each_artifact_to_archived_plan(tmp_path, role):
    from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
        EvaluationBindingError,
        EvaluationReceiptArchiveV1,
        offline_pair_assessment_v1,
    )
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1

    plan = {"receipt_id": "original", "reference": "first", "candidate": "next"}
    publish_v1(tmp_path / "economic-plan.json", plan)
    archive = EvaluationReceiptArchiveV1(tmp_path / "gvef/evidence")
    arms = {key: {"original_artifact_id": plan[key]} for key in ("reference", "candidate")}
    report = {"plan_digest": digest_v1(plan), "receipt_id": plan["receipt_id"], "arms": arms}
    arms[role]["original_artifact_id"] = "foreign"
    with pytest.raises(EvaluationBindingError, match="MODELED_PAIR_GENERATION_MISMATCH"):
        offline_pair_assessment_v1(archive, report, "2026-12-03T00:00:00Z")
