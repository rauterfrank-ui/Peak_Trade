"""Contract tests for offline evaluation sizing contract v1 (STEP 29M)."""

from __future__ import annotations
from src.research.longer_chronological_pit_acquisition_v1.archive_root import (
    RUNTIME_EVIDENCE_20260520_REL,
    located_runtime_evidence_20260520,
)

import copy
import json
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from src.backtest.engine import BacktestEngine
from src.risk import RiskLimits, RiskLimitsConfig
from src.backtest.offline_evaluation_sizing_contract_v1 import (
    CONTRACT_OWNER,
    MACD_V1_CANONICAL_STOP_PCT,
    MACD_V1_CANONICAL_STOP_DERIVATION,
    OfflineEvaluationSizingError,
    OfflineSizingFeasibilityReasonCode,
    SizingReasonCode,
    assert_offline_evaluation_sizing_executable_for_evaluation_v1,
    bind_offline_evaluation_sizing_v1,
    compute_requested_notional_pct_v1,
    compute_sizing_contract_digest_v1,
    evaluate_offline_evaluation_sizing_entry_feasibility_from_cfg_v1,
    load_offline_evaluation_sizing_contract_v1,
    offline_evaluation_sizing_contract_requested,
    size_offline_evaluation_entry_v1,
)
from src.backtest import mv2_research_wiring_v1 as wiring
from src.backtest.step29m_macd_v1_economic_evaluation_admissibility_contract_v1 import (
    compute_evaluation_config_digest_v1,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
V1_CONFIG = (
    REPO_ROOT / "config/ops/step29m_okx_inst_eth_usdt_perp_macd_v1_economic_evaluation_v1.json"
)
V2_CONFIG = (
    REPO_ROOT / "config/ops/step29m_okx_inst_eth_usdt_perp_macd_v1_economic_evaluation_v2.json"
)
V3_CONFIG = (
    REPO_ROOT / "config/ops/step29m_okx_inst_eth_usdt_perp_macd_v1_economic_evaluation_v3.json"
)
PROGRESS_REGISTRY = REPO_ROOT / "docs/governance/PEAK_TRADE_AUTONOMY_RUNBOOK_PROGRESS_V1.md"
MACD_EVIDENCE = Path(
    str(
        located_runtime_evidence_20260520()
        / "implementation/step29m_macd_v1_real_admissible_futures_economic_evaluation_v1_20260701T161757Z"
    )
)
ROOT_CAUSE_EVIDENCE = Path(
    str(
        located_runtime_evidence_20260520()
        / "planning_or_validation/step29m_offline_sizing_admissibility_contradiction_root_cause_read_only_v1_20260701T223512Z"
    )
)
V2_EVIDENCE = Path(
    str(
        located_runtime_evidence_20260520()
        / "implementation/step29m_macd_v1_real_admissible_futures_economic_reevaluation_v2_20260701T212345Z"
    )
)
EXPECTED_CONFIG_V2_DIGEST = "8d160444d855b39d08231858fd325415ace8d9cceaa93f5215f7d9ca76b277f9"
EXPECTED_CONFIG_V3_DIGEST = "ceabf0206a35bb5cc0f3ced4bf8fb19f18139ace59fd56a90529f79607ac9d7c"
EXPECTED_V2_FILE_SHA256 = "0b34ee984c7dc9380c417a2eb66086a34a6a51391318496e166d364340cea6fe"
V3_RATIFIED_RISK_PER_TRADE = Decimal("0.005")
V3_RATIFIED_STOP_PCT = Decimal("0.025")
V3_RATIFIED_MAX_POSITION_PCT = Decimal("0.25")
V3_RATIFIED_OVERSIZE_POLICY = "REJECT_OVERSIZE"


def _base_sizing_section() -> dict:
    return {
        "sizing_contract_version": "offline_evaluation_sizing_contract_v1",
        "initial_equity": 10000.0,
        "risk_per_trade": 0.02,
        "stop_distance_policy": "FIXED_PCT_FROM_ENTRY_v1",
        "stop_pct": 0.08,
        "max_position_pct": 0.25,
        "oversize_policy": "REJECT_OVERSIZE",
        "quantity_rounding_policy": "NONE_v1",
        "minimum_quantity_policy": "REJECT_BELOW_MIN_NOTIONAL_v1",
        "minimum_notional_policy": "USE_RISK_MIN_POSITION_VALUE_v1",
        "instrument_metadata_source": "versioned_dataset_manifest_v1",
        "price_source": "bar_close_v1",
        "sizing_owner": CONTRACT_OWNER,
        "sizing_mode": "fixed_fractional_risk_per_trade_v1",
        "strategy_params_digest": "4742e4dbed66dd6a8078d09803234a468261ed444f16c533b8cd70f78f869c00",
        "dataset_digest": "39286384bb5baca27c93cae04716de9d8638ac62ab7d01a64c0a74c535e8d087",
        "config_digest": "",
    }


def _cfg_with_sizing(**overrides: object) -> dict:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    section = _base_sizing_section()
    section.update(overrides)
    body = {key: value for key, value in section.items() if key != "config_digest"}
    section["config_digest"] = compute_sizing_contract_digest_v1(
        load_offline_evaluation_sizing_contract_v1(
            {
                "offline_evaluation_sizing_contract_v1": body,
                "backtest": cfg["backtest"],
                "risk": cfg["risk"],
            }
        )
    )
    cfg["offline_evaluation_sizing_contract_v1"] = section
    return cfg


def _minimal_bars(count: int = 6) -> pd.DataFrame:
    idx = pd.date_range("2026-06-17", periods=count, freq="h", tz="UTC")
    close = [100.0 + i for i in range(count)]
    return pd.DataFrame(
        {
            "open": close,
            "high": [c + 1 for c in close],
            "low": [c - 1 for c in close],
            "close": close,
            "volume": [1000.0] * count,
        },
        index=idx,
    )


def _constant_signal_fn(signals: list[int]):
    def _fn(df: pd.DataFrame, params: dict) -> pd.Series:  # noqa: ARG001
        series = pd.Series(signals[: len(df)], index=df.index, dtype=int)
        if len(series) < len(df):
            padded = [0] * (len(df) - len(series)) + signals
            series = pd.Series(padded[: len(df)], index=df.index, dtype=int)
        return series

    return _fn


def test_v1_config_has_no_sizing_contract() -> None:
    cfg = json.loads(V1_CONFIG.read_text(encoding="utf-8"))
    assert not offline_evaluation_sizing_contract_requested(cfg)


def test_v2_config_file_digest_unchanged() -> None:
    import hashlib

    digest = hashlib.sha256(V2_CONFIG.read_bytes()).hexdigest()
    assert digest == EXPECTED_V2_FILE_SHA256


def test_v3_config_loads_with_ratified_values() -> None:
    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    assert cfg["config_schema_version"] == "step29m_macd_v1_economic_evaluation_admissibility_v3"
    sizing = cfg["offline_evaluation_sizing_contract_v1"]
    assert sizing["risk_per_trade"] == 0.005
    assert sizing["stop_pct"] == 0.025
    assert sizing["max_position_pct"] == 0.25
    assert sizing["oversize_policy"] == "REJECT_OVERSIZE"
    assert cfg["risk"]["risk_per_trade"] == 0.005


def test_v3_real_config_entry_feasibility_pass() -> None:
    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    assert compute_evaluation_config_digest_v1(cfg) == EXPECTED_CONFIG_V3_DIGEST
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    requested = (Decimal(str(contract.risk_per_trade)) / Decimal(str(contract.stop_pct))).quantize(
        Decimal("0.0000000001")
    )
    assert requested == Decimal("0.20")
    assert Decimal(str(contract.max_position_pct)) == V3_RATIFIED_MAX_POSITION_PCT
    headroom = V3_RATIFIED_MAX_POSITION_PCT - requested
    assert headroom == Decimal("0.05")
    feasibility = evaluate_offline_evaluation_sizing_entry_feasibility_from_cfg_v1(cfg)
    assert feasibility.schema_valid is True
    assert feasibility.entry_feasible is True
    assert feasibility.executable_for_economic_evaluation is True
    assert feasibility.reason_code is OfflineSizingFeasibilityReasonCode.OK
    assert feasibility.requested_notional_pct == pytest.approx(0.20)
    assert feasibility.max_position_pct == pytest.approx(0.25)


def test_v3_policy_drift_guard_risk_per_trade_not_above_ratified_cap() -> None:
    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    risk = Decimal(str(cfg["offline_evaluation_sizing_contract_v1"]["risk_per_trade"]))
    assert risk <= V3_RATIFIED_RISK_PER_TRADE
    assert Decimal(str(cfg["offline_evaluation_sizing_contract_v1"]["stop_pct"])) == (
        V3_RATIFIED_STOP_PCT
    )
    assert Decimal(str(cfg["offline_evaluation_sizing_contract_v1"]["max_position_pct"])) == (
        V3_RATIFIED_MAX_POSITION_PCT
    )
    assert cfg["offline_evaluation_sizing_contract_v1"]["oversize_policy"] == (
        V3_RATIFIED_OVERSIZE_POLICY
    )


def test_v2_real_config_entry_feasibility_total_rejection_invariant() -> None:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    assert compute_evaluation_config_digest_v1(cfg) == EXPECTED_CONFIG_V2_DIGEST
    feasibility = evaluate_offline_evaluation_sizing_entry_feasibility_from_cfg_v1(cfg)
    assert feasibility.schema_valid is True
    assert feasibility.entry_feasible is False
    assert feasibility.executable_for_economic_evaluation is False
    assert (
        feasibility.reason_code
        is OfflineSizingFeasibilityReasonCode.TOTAL_ENTRY_REJECTION_CONFIG_INVARIANT
    )
    assert feasibility.requested_notional_pct == pytest.approx(0.8)
    assert feasibility.max_position_pct == pytest.approx(0.25)
    assert cfg["offline_evaluation_sizing_contract_v1"]["risk_per_trade"] == 0.02
    assert cfg["offline_evaluation_sizing_contract_v1"]["stop_pct"] == 0.025
    assert cfg["offline_evaluation_sizing_contract_v1"]["max_position_pct"] == 0.25


def test_reject_oversize_boundary_at_max_position_pct_is_feasible() -> None:
    cfg = _cfg_with_sizing(stop_pct=0.08, oversize_policy="REJECT_OVERSIZE")
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    feasibility = evaluate_offline_evaluation_sizing_entry_feasibility_from_cfg_v1(cfg)
    assert compute_requested_notional_pct_v1(contract) == pytest.approx(0.25)
    assert feasibility.entry_feasible is True
    assert feasibility.executable_for_economic_evaluation is True


def test_assert_executable_raises_for_real_v2_config() -> None:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    with pytest.raises(
        OfflineEvaluationSizingError,
        match="TOTAL_ENTRY_REJECTION_CONFIG_INVARIANT",
    ):
        assert_offline_evaluation_sizing_executable_for_evaluation_v1(cfg)


def test_feasibility_check_does_not_mutate_config() -> None:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    before = json.dumps(cfg, sort_keys=True)
    with pytest.raises(OfflineEvaluationSizingError):
        assert_offline_evaluation_sizing_executable_for_evaluation_v1(cfg)
    assert json.dumps(cfg, sort_keys=True) == before


def test_per_entry_sizer_unchanged_for_infeasible_v2_config() -> None:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    outcome = size_offline_evaluation_entry_v1(
        contract=contract,
        equity=10000.0,
        entry_price=100.0,
        cfg=cfg,
    )
    assert not outcome.accepted
    assert outcome.reason_code is SizingReasonCode.REQUESTED_NOTIONAL_EXCEEDS_MAX_POSITION


def test_v2_config_has_explicit_sizing_contract() -> None:
    cfg = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    assert offline_evaluation_sizing_contract_requested(cfg)
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    assert contract.stop_pct == MACD_V1_CANONICAL_STOP_PCT
    assert contract.stop_pct_derivation_ref == MACD_V1_CANONICAL_STOP_DERIVATION
    assert contract.oversize_policy == "REJECT_OVERSIZE"
    assert contract.config_digest == compute_sizing_contract_digest_v1(contract)


def test_missing_stop_pct_blocks_contract_load() -> None:
    section = _base_sizing_section()
    section.pop("stop_pct")
    cfg = {
        "offline_evaluation_sizing_contract_v1": section,
        "backtest": {"initial_cash": 10000},
        "risk": {},
    }
    with pytest.raises(OfflineEvaluationSizingError, match="MISSING_STOP_PCT"):
        load_offline_evaluation_sizing_contract_v1(cfg)


def test_missing_oversize_policy_blocks_contract_load() -> None:
    section = _base_sizing_section()
    section.pop("oversize_policy")
    cfg = {
        "offline_evaluation_sizing_contract_v1": section,
        "backtest": {"initial_cash": 10000},
        "risk": {},
    }
    with pytest.raises(OfflineEvaluationSizingError, match="MISSING_OVERSIZE_POLICY"):
        load_offline_evaluation_sizing_contract_v1(cfg)


def test_unknown_sizing_field_fail_closed() -> None:
    section = _base_sizing_section()
    section["mystery_field"] = True
    cfg = {
        "offline_evaluation_sizing_contract_v1": section,
        "backtest": {"initial_cash": 10000},
        "risk": {},
    }
    with pytest.raises(OfflineEvaluationSizingError, match="unknown_sizing_fields"):
        load_offline_evaluation_sizing_contract_v1(cfg)


@pytest.mark.parametrize(
    "field,value",
    [
        ("stop_pct", 0.0),
        ("stop_pct", -0.01),
        ("risk_per_trade", 0.0),
        ("max_position_pct", 1.5),
    ],
)
def test_invalid_sizing_values_rejected(field: str, value: float) -> None:
    section = _base_sizing_section()
    section[field] = value
    cfg = {
        "offline_evaluation_sizing_contract_v1": section,
        "backtest": {"initial_cash": 10000.0},
        "risk": {"min_position_value": 10.0, "min_stop_distance": 0.0001},
    }
    with pytest.raises(OfflineEvaluationSizingError):
        load_offline_evaluation_sizing_contract_v1(cfg)


def test_reject_oversize_produces_structured_reason() -> None:
    cfg = _cfg_with_sizing(stop_pct=0.02, oversize_policy="REJECT_OVERSIZE")
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    outcome = size_offline_evaluation_entry_v1(
        contract=contract,
        equity=10000.0,
        entry_price=100.0,
        cfg=cfg,
    )
    assert not outcome.accepted
    assert outcome.reason_code is SizingReasonCode.REQUESTED_NOTIONAL_EXCEEDS_MAX_POSITION


def test_cap_policy_caps_to_max_without_increasing_risk() -> None:
    cfg = _cfg_with_sizing(stop_pct=0.02, oversize_policy="CAP_TO_MAX_POSITION_PCT")
    contract = load_offline_evaluation_sizing_contract_v1(cfg)
    outcome = size_offline_evaluation_entry_v1(
        contract=contract,
        equity=10000.0,
        entry_price=100.0,
        cfg=cfg,
    )
    assert outcome.accepted
    assert outcome.capped
    assert outcome.effective_notional == pytest.approx(2500.0)
    assert outcome.reason_code is SizingReasonCode.POSITION_CAPPED_TO_MAX_POSITION


def test_admissible_entry_fixture_executes_trade_path() -> None:
    cfg = _cfg_with_sizing(stop_pct=0.10, oversize_policy="REJECT_OVERSIZE")
    engine_cfg = copy.deepcopy(cfg)
    bind_offline_evaluation_sizing_v1(
        engine_cfg,
        strategy_params_digest=cfg["offline_evaluation_sizing_contract_v1"][
            "strategy_params_digest"
        ],
        dataset_digest=cfg["offline_evaluation_sizing_contract_v1"]["dataset_digest"],
    )
    engine = BacktestEngine(
        use_execution_pipeline=False,
        risk_limits=RiskLimits(RiskLimitsConfig(max_position_pct=25.0)),
    )
    engine.config = engine_cfg
    result = engine.run_realistic(
        df=_minimal_bars(),
        strategy_signal_fn=_constant_signal_fn([0, 1, 0, -1, 0, 0]),
        strategy_params={"stop_pct": cfg["offline_evaluation_sizing_contract_v1"]["stop_pct"]},
        symbol="inst-eth-usdt-perp",
        explicit_zero_cost_non_economic=True,
        fee_bps=10.0,
        slippage_bps=5.0,
    )
    assert result.stats["total_trades"] >= 1


def test_engine_blocks_missing_stop_pct_when_contract_bound() -> None:
    cfg = _cfg_with_sizing()
    engine_cfg = copy.deepcopy(cfg)
    bind_offline_evaluation_sizing_v1(
        engine_cfg,
        strategy_params_digest=cfg["offline_evaluation_sizing_contract_v1"][
            "strategy_params_digest"
        ],
        dataset_digest=cfg["offline_evaluation_sizing_contract_v1"]["dataset_digest"],
    )
    engine = BacktestEngine(
        use_execution_pipeline=False,
        risk_limits=RiskLimits(RiskLimitsConfig(max_position_pct=25.0)),
    )
    engine.config = engine_cfg
    with pytest.raises(Exception, match="MISSING_STOP_PCT"):
        engine.run_realistic(
            df=_minimal_bars(3),
            strategy_signal_fn=_constant_signal_fn([0, 1, 0]),
            strategy_params={},
            symbol="inst-eth-usdt-perp",
            explicit_zero_cost_non_economic=True,
            fee_bps=10.0,
            slippage_bps=5.0,
        )


def test_runtime_engine_default_stop_pct_unchanged_without_contract() -> None:
    engine = BacktestEngine(use_execution_pipeline=False)
    engine.config = {
        "backtest": {"initial_cash": 10000.0},
        "risk": {
            "risk_per_trade": 0.02,
            "max_position_size": 0.25,
            "min_position_value": 10.0,
            "min_stop_distance": 0.0001,
        },
    }
    result = engine.run_realistic(
        df=_minimal_bars(4),
        strategy_signal_fn=_constant_signal_fn([0, 1, 0, -1]),
        strategy_params={},
        symbol="inst-eth-usdt-perp",
        explicit_zero_cost_non_economic=True,
        fee_bps=10.0,
        slippage_bps=5.0,
    )
    assert "total_trades" in result.stats


def test_mv2_wiring_emits_sizing_provenance_when_contract_bound() -> None:
    cfg = _cfg_with_sizing(stop_pct=0.08)
    cfg["economic_evaluation_v1"] = {
        "strategy_id": "ma_crossover",
        "strategy_version": "v1",
        "strategy_params": {"fast_period": 10, "slow_period": 30},
        "engine_signal_source": "mv2_decision_replay_series",
        "walk_forward": {"bind": True},
        "monte_carlo": {"bind": True},
        "stress": {"bind": True},
    }
    bars = _minimal_bars(35)
    bars["volatility_estimate"] = 0.2
    result = wiring.run_mv2_research_backtest_wiring_v1(
        bars,
        strategy_id="ma_crossover",
        cfg=cfg,
        instrument_id="inst-eth-usdt-perp",
        explicit_zero_cost_non_economic=True,
    )
    prov = result.sizing_provenance
    assert prov["sizing_contract_version"] == "offline_evaluation_sizing_contract_v1"
    assert prov["runtime_sizing_policy_unchanged"] is True
    assert prov["entry_candidate_count"] == (
        prov["entry_sizing_pass_count"] + prov["entry_sizing_reject_count"]
    )


def test_mv2_wiring_v3_near_twenty_percent_entry_executes_trade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """~20% notional (v3 policy) must pass sizing and bound RiskLimits via MV2 wiring."""
    from src.backtest import strategy_signal_binding_v1 as signal_binding
    from src.backtest.strategy_signal_binding_v1 import (
        SignalAlignmentStatus,
        SignalContractStatus,
        StrategyExecutionStatus,
        StrategySignalBindingResultV1,
        StrategySignalProvenanceV1,
    )

    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    cfg["economic_evaluation_v1"] = {
        "strategy_id": "ma_crossover",
        "strategy_params": {"fast_period": 2, "slow_period": 3},
    }
    bars = _minimal_bars(6)
    bars["volatility_estimate"] = 0.2
    bars["mark_price"] = bars["close"]
    bars["index_price"] = bars["close"]
    bars["best_bid"] = bars["close"] - 0.05
    bars["best_ask"] = bars["close"] + 0.05
    bars["spread"] = 0.1
    bars["funding_rate"] = 0.0001
    bars["is_final"] = True
    impulse = pd.Series([0, 1, 1, 0, 0, 0], index=bars.index, dtype=int)
    effective_params, strategy_params_digest = signal_binding.resolve_effective_strategy_params_v1(
        "ma_crossover",
        {"fast_period": 2, "slow_period": 3},
    )
    strategy_signal_digest = signal_binding.compute_strategy_signal_digest_v1(
        impulse,
        strategy_id="ma_crossover",
        strategy_params_digest=strategy_params_digest,
    )
    provenance = StrategySignalProvenanceV1(
        configured_strategy_id="ma_crossover",
        executed_strategy_id="ma_crossover",
        strategy_version="v1",
        strategy_owner="src.strategies.ma_crossover",
        configured_strategy_params={"fast_period": 2, "slow_period": 3},
        effective_strategy_params=effective_params,
        strategy_params_digest=strategy_params_digest,
        strategy_execution_status=StrategyExecutionStatus.EXECUTED,
        strategy_signal_source="canonical_strategy_signal_series",
        strategy_signal_digest=strategy_signal_digest,
        strategy_signal_count=len(impulse),
        strategy_nonzero_signal_count=int((impulse != 0).sum()),
        strategy_signal_transition_count=2,
        engine_signal_source="configured_strategy_signal",
        engine_signal_digest=strategy_signal_digest,
        engine_input_nonzero_signal_count=int((impulse != 0).sum()),
        signal_alignment_status=SignalAlignmentStatus.ALIGNED,
        signal_contract_status=SignalContractStatus.PASS,
        all_flat_signal_reason=signal_binding.AllFlatSignalReason.NONE,
    )

    def _fake_execute(
        bars_in: pd.DataFrame,
        *,
        strategy_id: str,
        cfg: dict,
    ) -> StrategySignalBindingResultV1:
        return StrategySignalBindingResultV1(signals=impulse, provenance=provenance)

    monkeypatch.setattr(
        wiring,
        "execute_configured_strategy_signal_series_v1",
        _fake_execute,
    )
    result = wiring.run_mv2_research_backtest_wiring_v1(
        bars,
        strategy_id="ma_crossover",
        cfg=cfg,
        instrument_id="inst-eth-usdt-perp",
        explicit_zero_cost_non_economic=True,
    )
    prov = result.sizing_provenance
    assert prov["entry_sizing_pass_count"] == 1
    assert result.backtest_result.stats["total_trades"] >= 1
    assert wiring.build_mv2_research_risk_limits_v1(cfg).config.max_position_pct == pytest.approx(
        25.0
    )


def test_v2_config_digest_differs_from_v1() -> None:
    v1 = json.loads(V1_CONFIG.read_text(encoding="utf-8"))
    v2 = json.loads(V2_CONFIG.read_text(encoding="utf-8"))
    assert compute_evaluation_config_digest_v1(v1) != compute_evaluation_config_digest_v1(v2)


def test_macd_v1_evaluation_evidence_remains_immutable() -> None:
    if not MACD_EVIDENCE.is_dir():
        pytest.skip("macd evidence archive not present locally")
    summary_path = MACD_EVIDENCE / "EVALUATION_RUN_SUMMARY.json"
    before = summary_path.read_text(encoding="utf-8")
    assert "REAL_EVALUATION_PERFORMED" in before
    assert summary_path.read_text(encoding="utf-8") == before


def _historical_reference(evidence: Path) -> str:
    # Step 29M records provenance in the original layout. Never open that path.
    relative = evidence.relative_to(located_runtime_evidence_20260520())
    stamp = Path(RUNTIME_EVIDENCE_20260520_REL).name
    return f"/Users/frnkhrz/Documents/Peak_Trade_runtime_evidence_archive_{stamp}/{relative.as_posix()}"


def test_registry_v2_reevaluation_complete() -> None:
    import re

    text = PROGRESS_REGISTRY.read_text(encoding="utf-8")
    start = text.index("#### RUNBOOK_STEP_29M — Economic Viability Evidence v1")
    end = text.index("#### RUNBOOK_STEP_29N — Promotion Economic Gate Binding v1", start)
    section = text[start:end]

    def field(name: str) -> str:
        match = re.search(
            rf"\| `{re.escape(name)}` \| `([^`]*)`(?: <!--.*?-->)? \|",
            section,
        )
        assert match, name
        return match.group(1)

    assert field("REAL_EVALUATION_ATTEMPTED") == "true"
    assert field("REAL_EVALUATION_PERFORMED") == "true"
    assert field("REAL_ADMISSIBLE_FUTURES_EVIDENCE_BOUND") == "true"
    assert field("REAL_EVALUATION_INPUT_STATUS") == (
        "REGISTERED_POLICY_RATIFIED_STRATEGY_FLEET_EVALUATION_COMPLETE"
    )
    assert field("ECONOMIC_VALIDITY_RESULT") == "FAILED"
    assert field("PROFITABILITY_CLAIM_ALLOWED") == "false"
    assert field("LAST_EVALUATED_CONFIG_VERSION") == "v1"
    assert field("NEXT_EVALUATION_CONFIG_VERSION") == "v1"
    assert field("NEXT_EVALUATION_CONFIG_STATUS") == "TERMINAL_NEGATIVE_EVIDENCE_REGISTERED"
    assert field("POLICY_INVARIANT") == "risk_per_trade <= max_position_pct * stop_pct"
    assert field("OPERATOR_POLICY_DECISION") == (
        "AUTHORIZE_BOUNDED_MULTI_CANDIDATE_FUTURES_RESEARCH_FLEET_V0"
    )
    assert field("ECONOMIC_REEVALUATION_ALLOWED") == "false"
    assert field("V2_CONFIG_DISPOSITION") == "RETAIN_AS_NEGATIVE_INFEASIBILITY_FIXTURE"
    assert field("RUNBOOK_STEP_29M_COMPLETE") == "true"
    assert _historical_reference(MACD_EVIDENCE) == field("INVALIDATED_EVALUATION_REF")
    assert _historical_reference(V2_EVIDENCE) == field("INVALIDATED_V2_EVALUATION_REF")
    assert _historical_reference(ROOT_CAUSE_EVIDENCE) == field("ROOT_CAUSE_EVIDENCE_REF")
    assert field("NEXT_EVALUATION_CONFIG_PATH").replace("&#47;", "/") == (
        "config/ops/step29m_okx_inst_eth_usdt_perp_vol_breakout_v1_economic_evaluation_v1.json"
    )
    assert field("STEP29M_REGISTERED_STRATEGY_FLEET_STATUS") == (
        "EVALUATION_FLEET_COMPLETE_NO_ECONOMIC_VALIDITY_PASS"
    )


@pytest.mark.parametrize("policy", ["REJECT_OVERSIZE", "CAP_TO_MAX_POSITION_PCT"])
@pytest.mark.parametrize("price", [4.086, 4.3363, 4.3467])
def test_at_limit_fraction_is_admitted_without_capping(price, policy):
    cfg = _cfg_with_sizing(stop_pct=0.02, risk_per_trade=0.005, oversize_policy=policy)
    decision = size_offline_evaluation_entry_v1(
        contract=load_offline_evaluation_sizing_contract_v1(cfg),
        equity=10000.0,
        entry_price=price,
        cfg=cfg,
    )
    assert decision.accepted and not decision.capped
    assert decision.requested_notional == 2500
    assert decision.size * price <= decision.effective_notional <= 2500
    assert decision.effective_notional == pytest.approx(2500)
