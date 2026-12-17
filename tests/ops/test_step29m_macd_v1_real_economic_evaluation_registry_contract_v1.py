"""Registry contract for STEP 29M macd v1 real economic evaluation v2 reevaluation and v3 policy."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from src.research.longer_chronological_pit_acquisition_v1.archive_root import (
    RUNTIME_EVIDENCE_20260520_REL,
    located_runtime_evidence_20260520,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PROGRESS_REGISTRY = REPO_ROOT / "docs" / "governance" / "PEAK_TRADE_AUTONOMY_RUNBOOK_PROGRESS_V1.md"
V2_CONFIG = (
    REPO_ROOT / "config/ops/step29m_okx_inst_eth_usdt_perp_macd_v1_economic_evaluation_v2.json"
)
V3_CONFIG = (
    REPO_ROOT / "config/ops/step29m_okx_inst_eth_usdt_perp_macd_v1_economic_evaluation_v3.json"
)
POLICY_DECISION_EVIDENCE = Path(
    str(
        located_runtime_evidence_20260520()
        / "planning_or_validation/step29m_read_only_policy_owner_and_sizing_contract_decision_v0_20260701T235959Z"
    )
)
EXPECTED_V2_FILE_SHA256 = "0b34ee984c7dc9380c417a2eb66086a34a6a51391318496e166d364340cea6fe"
EXPECTED_V3_CONFIG_DIGEST = "ceabf0206a35bb5cc0f3ced4bf8fb19f18139ace59fd56a90529f79607ac9d7c"
MACD_V3_EVIDENCE_DIR = Path(
    str(
        located_runtime_evidence_20260520()
        / "economic/step29m_macd_v1_real_admissible_futures_economic_reevaluation_v3_after_risk_limits_rewire_single_rerun_v0_20260701T225645Z"
    )
)
V2_EVIDENCE_DIR = Path(
    str(
        located_runtime_evidence_20260520()
        / "implementation/step29m_macd_v1_real_admissible_futures_economic_reevaluation_v2_20260701T212345Z"
    )
)
INVALIDATED_EVIDENCE_DIR = Path(
    str(
        located_runtime_evidence_20260520()
        / "implementation/step29m_macd_v1_real_admissible_futures_economic_evaluation_v1_20260701T161757Z"
    )
)


def _read_registry() -> str:
    assert PROGRESS_REGISTRY.is_file()
    return PROGRESS_REGISTRY.read_text(encoding="utf-8")


def _field_value(text: str, field: str) -> str:
    match = re.search(rf"\| `{re.escape(field)}` \| `([^`]*)` \|", text)
    assert match, f"missing registry field: {field}"
    return match.group(1)


def _step_29m_section(text: str) -> str:
    start = text.index("#### RUNBOOK_STEP_29M — Economic Viability Evidence v1")
    end = text.index("#### RUNBOOK_STEP_29N — Promotion Economic Gate Binding v1", start)
    return text[start:end]


def test_macd_v1_real_evaluation_registry_truth_v3_canonical_and_fleet_complete() -> None:
    text = _read_registry()
    section = _step_29m_section(text)
    for scope in (text, section):
        assert _field_value(scope, "REAL_EVALUATION_PERFORMED") == "true"
        assert _field_value(scope, "REAL_ADMISSIBLE_FUTURES_EVIDENCE_BOUND") == "true"
        assert _field_value(scope, "ECONOMIC_VALIDITY_RESULT") == "FAILED"
        assert _field_value(scope, "PROFITABILITY_CLAIM_ALLOWED") == "false"
        assert (
            _field_value(scope, "REAL_EVALUATION_INPUT_STATUS")
            == "REGISTERED_POLICY_RATIFIED_STRATEGY_FLEET_EVALUATION_COMPLETE"
        )
        assert _field_value(scope, "MACD_V1_CONFIG_V3_STATUS") == (
            "TECHNICALLY_VALID_ECONOMIC_POLICY_FAIL"
        )
        assert _field_value(scope, "STEP29M_REGISTERED_STRATEGY_FLEET_STATUS") == (
            "EVALUATION_FLEET_COMPLETE_NO_ECONOMIC_VALIDITY_PASS"
        )


def test_macd_v1_real_evaluation_evidence_ref_bound() -> None:
    section = _step_29m_section(_read_registry())
    # The registry preserves the original reference even when the data root is relocated.
    stamp = Path(RUNTIME_EVIDENCE_20260520_REL).name
    for field, directory in (
        ("MACD_V1_CONFIG_V3_REAL_EVALUATION_EVIDENCE_REF", MACD_V3_EVIDENCE_DIR),
        ("MACD_V1_REAL_EVALUATION_EVIDENCE_REF", MACD_V3_EVIDENCE_DIR),
        ("INVALIDATED_EVALUATION_REF", INVALIDATED_EVIDENCE_DIR),
        ("INVALIDATED_V2_EVALUATION_REF", V2_EVIDENCE_DIR),
    ):
        relative = directory.relative_to(located_runtime_evidence_20260520())
        expected = f"/Users/frnkhrz/Documents/Peak_Trade_runtime_evidence_archive_{stamp}/{relative.as_posix()}"
        assert _field_value(section, field) == expected
    for field in ("INVALIDATED_EVALUATION_STATUS", "INVALIDATED_V2_EVALUATION_STATUS"):
        assert _field_value(section, field) == "TECHNICALLY_REPRODUCIBLE_ECONOMICALLY_INVALIDATED"


def test_macd_v1_v3_policy_binding_and_historical_fleet_unchanged() -> None:
    from src.backtest.offline_evaluation_sizing_contract_v1 import (
        load_offline_evaluation_sizing_contract_v1,
    )
    from src.backtest.step29m_macd_v1_economic_evaluation_admissibility_contract_v1 import (
        compute_evaluation_config_digest_v1,
    )

    section = _step_29m_section(_read_registry())
    # The generic operator decision is scoped to MA crossover. It cannot authorize MACD.
    assert _field_value(section, "OPERATOR_POLICY_DECISION_SCOPE") == (
        "STEP29M_MA_CROSSOVER_V1_OKX_INST_ETH_USDT_PERP"
    )
    assert _field_value(section, "OPERATOR_POLICY_DECISION") == (
        "AUTHORIZE_BOUNDED_MULTI_CANDIDATE_FUTURES_RESEARCH_FLEET_V0"
    )
    assert _field_value(section, "REAL_EVALUATION_INPUT_STATUS") == (
        "REGISTERED_POLICY_RATIFIED_STRATEGY_FLEET_EVALUATION_COMPLETE"
    )
    assert (
        _field_value(section, "MACD_V1_CONFIG_V3_STATUS")
        == "TECHNICALLY_VALID_ECONOMIC_POLICY_FAIL"
    )
    assert _field_value(section, "RUNTIME_AUTHORITY_GRANTED") == "false"
    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    assert compute_evaluation_config_digest_v1(cfg) == EXPECTED_V3_CONFIG_DIGEST
    sizing = load_offline_evaluation_sizing_contract_v1(cfg)
    risk = Decimal(str(sizing.risk_per_trade))
    stop = Decimal(str(sizing.stop_pct))
    cap = Decimal(str(sizing.max_position_pct))
    assert risk == Decimal(_field_value(section, "V3_RISK_PER_TRADE"))
    assert stop == Decimal(_field_value(section, "V3_STOP_PCT"))
    assert cap == Decimal(_field_value(section, "V3_MAX_POSITION_PCT"))
    assert sizing.oversize_policy == _field_value(section, "V3_OVERSIZE_POLICY")
    assert risk <= cap * stop
    assert risk / stop == Decimal(_field_value(section, "V3_REQUESTED_NOTIONAL_PCT"))
    assert cap - risk / stop == Decimal(
        _field_value(section, "V3_FEASIBILITY_HEADROOM_PCT_OF_EQUITY")
    )
    assert _field_value(section, "POLICY_INVARIANT") == (
        "risk_per_trade <= max_position_pct * stop_pct"
    )
    assert _field_value(section, "HISTORICAL_FLEET_RESULTS_UNCHANGED") == "true"
    assert _field_value(section, "ECONOMIC_REEVALUATION_ALLOWED") == "false"
    assert _field_value(section, "PROFITABILITY_CLAIM_ALLOWED") == "false"
    assert _field_value(section, "V2_CONFIG_DISPOSITION") == (
        "RETAIN_AS_NEGATIVE_INFEASIBILITY_FIXTURE"
    )
    assert _field_value(section, "V3_RISK_PER_TRADE") == "0.005"
    assert _field_value(section, "V3_REQUESTED_NOTIONAL_PCT") == "0.20"
    assert _field_value(section, "V3_FEASIBILITY_HEADROOM_PCT_OF_EQUITY") == "0.05"


def test_v2_config_file_digest_unchanged_for_negative_fixture() -> None:
    digest = hashlib.sha256(V2_CONFIG.read_bytes()).hexdigest()
    assert digest == EXPECTED_V2_FILE_SHA256


def test_v3_config_path_exists_with_expected_digest() -> None:
    assert V3_CONFIG.is_file()
    from src.backtest.step29m_macd_v1_economic_evaluation_admissibility_contract_v1 import (
        compute_evaluation_config_digest_v1,
    )

    cfg = json.loads(V3_CONFIG.read_text(encoding="utf-8"))
    assert compute_evaluation_config_digest_v1(cfg) == EXPECTED_V3_CONFIG_DIGEST


def test_macd_v1_real_evaluation_evidence_manifest_immutable() -> None:
    if not V2_EVIDENCE_DIR.is_dir():
        pytest.skip("MACD V2 original evaluation archive not present locally")
    summary = json.loads(
        (V2_EVIDENCE_DIR / "EVALUATION_RUN_SUMMARY.json").read_text(encoding="utf-8")
    )
    assert summary["REAL_EVALUATION_PERFORMED"] is True
    assert summary["ECONOMIC_VALIDITY_RESULT"] == "FAIL"
    assert summary["PROFITABILITY_CLAIM_ALLOWED"] is False
    assert summary["MANIFEST_VERIFY_RC"] == 0
    assert summary["LAST_EVALUATED_CONFIG_VERSION"] == "v2"
