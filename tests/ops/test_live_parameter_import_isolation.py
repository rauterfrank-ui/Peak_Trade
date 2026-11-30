"""Live contracts and the live HTTP client can load without test execution."""

import subprocess
import sys
from pathlib import Path
from textwrap import dedent


def test_live_contracts_import_without_test_execution():
    root = Path(__file__).resolve().parents[2]
    probe = dedent(
        """
        import sys

        class BlockTestExecution:
            def find_spec(self, fullname, path, target=None):
                if any(mode in fullname.lower() for mode in ("paper", "shadow", "testnet")):
                    raise AssertionError(fullname)
                if "decision_to_simulated_economics_runtime_bridge" in fullname:
                    raise AssertionError(fullname)
                if fullname.endswith(".simulated_execution_port_v1"):
                    raise AssertionError(fullname)
                if fullname.startswith(("src.backtest", "backtest.")) or fullname.endswith(
                    "canonical_volatility_numeric_max_age_parameter_research_execution_v1.runner_v1"
                ):
                    raise AssertionError(fullname)

        sys.meta_path.insert(0, BlockTestExecution())
        from src.ops.section_11_13_5_live_canary_minimum_exposure_v1 import http_client_v1
        from src.ops.capability_11_1_execution_domain_and_order_lifecycle_contracts_v1 import execution_ports_v1
        from src.ops.capability_11_2_credential_authorization_and_account_identity_boundary_v1 import account_identity_boundary_v1
        assert not execution_ports_v1.declare_live_execution_port_v1().REACHABLE
        try:
            execution_ports_v1.construct_live_execution_port_v1()
        except execution_ports_v1.ExecutionPortConstructionForbiddenError:
            pass
        else:
            raise AssertionError("unadmitted live port constructed")
        from src.ops.feature_regime_pipeline_v1 import compute_feature_regime_from_mid_prices_v1
        from src.ops import master_v2_replay_configuration_v1 as config
        assert compute_feature_regime_from_mid_prices_v1([100, 101, 102]).regime_id == "trending"
        assert config._strategy_registry().entries[0].strategy_id == "strat-momentum-v1"
        assert config._default_policies().entry_exit.policy_version == config._policy_versions()["entry_exit"]
        from src.orders.base import OrderRequest
        from src.governance.f1_m9_productive_runtime_threshold_consumer_wiring_v1 import (
            consumer_wiring_authorized_v1,
        )
        """
    )
    subprocess.run([sys.executable, "-B", "-c", probe], cwd=root, check=True)


def test_native_instrument_mapping_runs_without_test_modes():
    root = Path(__file__).resolve().parents[2]
    probe = dedent(
        """
        import sys

        class BlockTestModes:
            def find_spec(self, fullname, path, target=None):
                if any(mode in fullname.lower() for mode in ("paper", "shadow", "testnet")):
                    raise AssertionError(fullname)

        sys.meta_path.insert(0, BlockTestModes())
        from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1 import (
            resolve_okx_venue_instrument_mapping_v1,
        )

        native = "ETH-USD_UM_XPERP-310404"
        mapping = resolve_okx_venue_instrument_mapping_v1(
            canonical_instrument_id=native,
            instruments_inventory=[{"instId": native, "instType": "FUTURES", "state": "live"}],
        )
        assert (mapping.venue_instrument_id, mapping.settlement_currency) == (native, "USD")
        """
    )
    subprocess.run([sys.executable, "-B", "-c", probe], cwd=root, check=True)


def test_proposal_ingress_uses_the_economic_gate_refusal_vocabulary():
    from src.governance import promotion_economic_gate_contract_v1 as ingress
    from src.governance.promotion_loop import promotion_economic_gate_v1 as gate

    for name in (
        "AUTHORITY_EFFECT_NONE",
        "REASON_DEPLOYMENT_ACTIVATION_FORBIDDEN",
        "REASON_RUNTIME_AUTHORITY_REQUEST_FORBIDDEN",
    ):
        assert getattr(ingress, name) == getattr(gate, name)


def test_ingress_contract_layers_match_offline_fences():
    from src.governance import observation_proposal_contract_layers_v1 as ingress
    from src.governance import offline_observation_proposal_contract_fences_v1 as fences

    assert ingress.CONTRACT_LAYERS == fences.CONTRACT_LAYERS
