"""Mode-specific execution port contracts for Cap 11.1 (scaffolding only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from src.ops.capability_11_1_execution_domain_and_order_lifecycle_contracts_v1.constants_v1 import (
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE,
    EXCHANGE_ORDER_SUBMIT_REACHABLE,
    EXECUTION_PORT_CONTRACT_VERSION,
    LIVE_EXECUTION_PORT_DECLARED as LIVE_EXECUTION_PORT_DECLARED,
    LIVE_EXECUTION_REACHABLE as LIVE_EXECUTION_REACHABLE,
    NO_EXECUTION_ADAPTER_DECISION_AUTHORITY as NO_EXECUTION_ADAPTER_DECISION_AUTHORITY,
    REAL_EXECUTION_ADAPTER_CONSTRUCTED,
    SIMULATED_EXECUTION_PORT_OWNER,
    SIMULATED_EXECUTION_PORT_RETAINED as SIMULATED_EXECUTION_PORT_RETAINED,
    SIMULATED_EXECUTION_PORT_SOLE_REACHABLE as SIMULATED_EXECUTION_PORT_SOLE_REACHABLE,
    TESTNET_EXECUTION_PORT_DECLARED as TESTNET_EXECUTION_PORT_DECLARED,
    TESTNET_EXECUTION_REACHABLE as TESTNET_EXECUTION_REACHABLE,
)


class ExecutionPortConstructionForbiddenError(RuntimeError):
    """Raised when Cap 11.1 forbids constructing Testnet/Live/real ports."""


@runtime_checkable
class ExecutionPortContractV1(Protocol):
    """Narrow mode-specific execution boundary contract.

    Adapters translate intent into mode-specific side effects only. They must
    never own decision, alpha, risk, safety, accounting, portfolio,
    reconciliation, or authorization authority.
    """

    PORT_KIND: str
    EXECUTION_MODE: str
    CONSTRUCTIBLE: bool
    REACHABLE: bool
    REAL_EXECUTION_ADAPTER_CONSTRUCTED: bool
    EXCHANGE_ORDER_SUBMIT_REACHABLE: bool
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE: bool
    ADAPTER_DECISION_AUTHORITY: bool
    ADAPTER_ALPHA_AUTHORITY: bool
    ADAPTER_RISK_AUTHORITY: bool
    ADAPTER_SAFETY_AUTHORITY: bool
    ADAPTER_ACCOUNTING_AUTHORITY: bool
    ADAPTER_PORTFOLIO_AUTHORITY: bool
    ADAPTER_RECONCILIATION_AUTHORITY: bool
    ADAPTER_AUTHORIZATION_AUTHORITY: bool


@dataclass(frozen=True)
class SimulatedExecutionPortContractDeclarationV1:
    PORT_KIND: str = "SIMULATED_EXECUTION_PORT_V1"
    EXECUTION_MODE: str = "SIMULATED"
    CONSTRUCTIBLE: bool = True
    REACHABLE: bool = True
    REAL_EXECUTION_ADAPTER_CONSTRUCTED: bool = False
    EXCHANGE_ORDER_SUBMIT_REACHABLE: bool = False
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE: bool = False
    ADAPTER_DECISION_AUTHORITY: bool = False
    ADAPTER_ALPHA_AUTHORITY: bool = False
    ADAPTER_RISK_AUTHORITY: bool = False
    ADAPTER_SAFETY_AUTHORITY: bool = False
    ADAPTER_ACCOUNTING_AUTHORITY: bool = False
    ADAPTER_PORTFOLIO_AUTHORITY: bool = False
    ADAPTER_RECONCILIATION_AUTHORITY: bool = False
    ADAPTER_AUTHORIZATION_AUTHORITY: bool = False
    OWNER: str = SIMULATED_EXECUTION_PORT_OWNER
    CONTRACT_VERSION: str = EXECUTION_PORT_CONTRACT_VERSION


@dataclass(frozen=True)
class TestnetExecutionPortContractDeclarationV1:
    """Declaration-only Testnet port. Construction permanently forbidden in 11.1."""

    PORT_KIND: str = "TESTNET_EXECUTION_PORT_V1_DECLARATION_ONLY"
    EXECUTION_MODE: str = "TESTNET"
    CONSTRUCTIBLE: bool = False
    REACHABLE: bool = False
    REAL_EXECUTION_ADAPTER_CONSTRUCTED: bool = False
    EXCHANGE_ORDER_SUBMIT_REACHABLE: bool = False
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE: bool = False
    ADAPTER_DECISION_AUTHORITY: bool = False
    ADAPTER_ALPHA_AUTHORITY: bool = False
    ADAPTER_RISK_AUTHORITY: bool = False
    ADAPTER_SAFETY_AUTHORITY: bool = False
    ADAPTER_ACCOUNTING_AUTHORITY: bool = False
    ADAPTER_PORTFOLIO_AUTHORITY: bool = False
    ADAPTER_RECONCILIATION_AUTHORITY: bool = False
    ADAPTER_AUTHORIZATION_AUTHORITY: bool = False
    CONTRACT_VERSION: str = EXECUTION_PORT_CONTRACT_VERSION


@dataclass(frozen=True)
class LiveExecutionPortContractDeclarationV1:
    """Declaration-only Live port. Bare construction remains fail-closed."""

    PORT_KIND: str = "LIVE_EXECUTION_PORT_V1_DECLARATION_ONLY"
    EXECUTION_MODE: str = "LIVE"
    CONSTRUCTIBLE: bool = False
    REACHABLE: bool = False
    REAL_EXECUTION_ADAPTER_CONSTRUCTED: bool = False
    EXCHANGE_ORDER_SUBMIT_REACHABLE: bool = False
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE: bool = False
    ADAPTER_DECISION_AUTHORITY: bool = False
    ADAPTER_ALPHA_AUTHORITY: bool = False
    ADAPTER_RISK_AUTHORITY: bool = False
    ADAPTER_SAFETY_AUTHORITY: bool = False
    ADAPTER_ACCOUNTING_AUTHORITY: bool = False
    ADAPTER_PORTFOLIO_AUTHORITY: bool = False
    ADAPTER_RECONCILIATION_AUTHORITY: bool = False
    ADAPTER_AUTHORIZATION_AUTHORITY: bool = False
    CONTRACT_VERSION: str = EXECUTION_PORT_CONTRACT_VERSION


@dataclass(frozen=True)
class LiveExecutionPortV1:
    """Fail-closed or send-capable LiveExecutionPort. Constructed != send != POST."""

    PORT_KIND: str = "LIVE_EXECUTION_PORT_V1"
    EXECUTION_MODE: str = "LIVE"
    CONSTRUCTIBLE: bool = True
    REACHABLE: bool = False
    REAL_EXECUTION_ADAPTER_CONSTRUCTED: bool = False
    EXCHANGE_ORDER_SUBMIT_REACHABLE: bool = False
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE: bool = False
    ADAPTER_DECISION_AUTHORITY: bool = False
    ADAPTER_ALPHA_AUTHORITY: bool = False
    ADAPTER_RISK_AUTHORITY: bool = False
    ADAPTER_SAFETY_AUTHORITY: bool = False
    ADAPTER_ACCOUNTING_AUTHORITY: bool = False
    ADAPTER_PORTFOLIO_AUTHORITY: bool = False
    ADAPTER_RECONCILIATION_AUTHORITY: bool = False
    ADAPTER_AUTHORIZATION_AUTHORITY: bool = False
    SUBMISSION_AUTHORIZED: bool = False
    WIRE_SEND_OCCURRED: bool = False
    POST_COUNT: int = 0
    SEND_SEAM_PRESENT: bool = False
    SEND_CAPABLE: bool = False
    EXTERNAL_EFFECT_AUTHORIZED: bool = False
    CREDENTIAL_HANDLE_BOUND: bool = False
    TRANSPORT_BOUND: bool = False
    MATERIAL_LOADED: bool = False
    CONTRACT_VERSION: str = EXECUTION_PORT_CONTRACT_VERSION


def declare_testnet_execution_port_v1() -> TestnetExecutionPortContractDeclarationV1:
    return TestnetExecutionPortContractDeclarationV1()


def declare_live_execution_port_v1() -> LiveExecutionPortContractDeclarationV1:
    return LiveExecutionPortContractDeclarationV1()


def construct_testnet_execution_port_v1(*_args: Any, **_kwargs: Any) -> None:
    raise ExecutionPortConstructionForbiddenError(
        "TESTNET_EXECUTION_PORT_CONSTRUCTION_FORBIDDEN_IN_CAPABILITY_11_1"
    )


def construct_live_execution_port_v1(*_args: Any, **kwargs: Any) -> LiveExecutionPortV1:
    admission = kwargs.get("construction_admission")
    send_capable = kwargs.get("send_capable") is True or (
        admission is not None and getattr(admission, "send_capable", False) is True
    )
    credential_handle_bound = kwargs.get("credential_handle_bound") is True
    transport_bound = kwargs.get("transport_bound") is True
    if (
        admission is not None
        and getattr(admission, "constructible", False) is True
        and getattr(admission, "constructed", False) is False
        and getattr(admission, "productive_resources_requested", False) is not True
    ):
        if send_capable is True:
            return LiveExecutionPortV1(
                PORT_KIND="SEND_CAPABLE_LIVE_EXECUTION_PORT_V1",
                REACHABLE=True,
                EXCHANGE_ORDER_SUBMIT_REACHABLE=True,
                EXCHANGE_CREDENTIAL_ACCESS_REACHABLE=credential_handle_bound is True,
                SEND_SEAM_PRESENT=True,
                SEND_CAPABLE=True,
                CREDENTIAL_HANDLE_BOUND=credential_handle_bound is True,
                TRANSPORT_BOUND=transport_bound is True,
                MATERIAL_LOADED=False,
                EXTERNAL_EFFECT_AUTHORIZED=False,
                WIRE_SEND_OCCURRED=False,
                POST_COUNT=0,
            )
        return LiveExecutionPortV1()
    raise ExecutionPortConstructionForbiddenError(
        "LIVE_EXECUTION_PORT_CONSTRUCTION_FORBIDDEN_IN_CAPABILITY_11_1"
    )


def __getattr__(name: str):
    if name in {
        "SimulatedExecutionPortV1",
        "construct_simulated_execution_port_v1",
        "prove_execution_port_separation_v1",
        "refuse_real_execution_adapter_construction_v1",
        "bind_simulated_execution_port_v1",
        "prove_mode_specific_execution_boundary_v1",
    }:
        from . import simulated_port_proof_v1

        return getattr(simulated_port_proof_v1, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
