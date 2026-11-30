"""Offline binding and separation proof for the Cap 7.2 simulated port."""

from __future__ import annotations

from typing import Any

from src.ops.single_future_stateful_no_order_runtime_activation_v1.simulated_execution_port_v1 import (
    SimulatedExecutionPortV1,
    construct_simulated_execution_port_v1,
    prove_execution_port_separation_v1,
    refuse_real_execution_adapter_construction_v1,
)

from .constants_v1 import (
    EXCHANGE_CREDENTIAL_ACCESS_REACHABLE,
    EXCHANGE_ORDER_SUBMIT_REACHABLE,
    EXECUTION_PORT_CONTRACT_VERSION,
    LIVE_EXECUTION_PORT_DECLARED,
    LIVE_EXECUTION_REACHABLE,
    NO_EXECUTION_ADAPTER_DECISION_AUTHORITY,
    REAL_EXECUTION_ADAPTER_CONSTRUCTED,
    SIMULATED_EXECUTION_PORT_RETAINED,
    SIMULATED_EXECUTION_PORT_SOLE_REACHABLE,
    TESTNET_EXECUTION_PORT_DECLARED,
    TESTNET_EXECUTION_REACHABLE,
)
from .execution_ports_v1 import (
    ExecutionPortConstructionForbiddenError,
    SimulatedExecutionPortContractDeclarationV1,
    declare_testnet_execution_port_v1,
    declare_live_execution_port_v1,
    construct_testnet_execution_port_v1,
    construct_live_execution_port_v1,
)


def bind_simulated_execution_port_v1() -> SimulatedExecutionPortV1:
    """Retain existing Cap 7.2 SimulatedExecutionPort as sole reachable port."""
    return construct_simulated_execution_port_v1()


def prove_mode_specific_execution_boundary_v1() -> dict[str, Any]:
    simulated = SimulatedExecutionPortContractDeclarationV1()
    testnet = declare_testnet_execution_port_v1()
    live = declare_live_execution_port_v1()
    port = bind_simulated_execution_port_v1()
    separation = prove_execution_port_separation_v1()

    testnet_construct_blocked = False
    try:
        construct_testnet_execution_port_v1()
    except ExecutionPortConstructionForbiddenError:
        testnet_construct_blocked = True

    live_construct_blocked = False
    try:
        construct_live_execution_port_v1()
    except ExecutionPortConstructionForbiddenError:
        live_construct_blocked = True

    real_construct_blocked = False
    try:
        refuse_real_execution_adapter_construction_v1()
    except Exception:
        real_construct_blocked = True

    ok = all(
        [
            simulated.REACHABLE is True,
            simulated.CONSTRUCTIBLE is True,
            testnet.REACHABLE is False,
            testnet.CONSTRUCTIBLE is False,
            live.REACHABLE is False,
            live.CONSTRUCTIBLE is False,
            isinstance(port, SimulatedExecutionPortV1),
            port.REAL_EXECUTION_ADAPTER_CONSTRUCTED is False,
            port.EXCHANGE_ORDER_SUBMIT_REACHABLE is False,
            port.EXCHANGE_CREDENTIAL_ACCESS_REACHABLE is False,
            testnet_construct_blocked,
            live_construct_blocked,
            real_construct_blocked,
            separation.get("ok") is True,
            NO_EXECUTION_ADAPTER_DECISION_AUTHORITY is True,
        ]
    )
    return {
        "ok": ok,
        "contract_version": EXECUTION_PORT_CONTRACT_VERSION,
        "SIMULATED_EXECUTION_PORT_RETAINED": SIMULATED_EXECUTION_PORT_RETAINED,
        "SIMULATED_EXECUTION_PORT_SOLE_REACHABLE": SIMULATED_EXECUTION_PORT_SOLE_REACHABLE,
        "TESTNET_EXECUTION_PORT_DECLARED": TESTNET_EXECUTION_PORT_DECLARED,
        "TESTNET_EXECUTION_REACHABLE": TESTNET_EXECUTION_REACHABLE,
        "LIVE_EXECUTION_PORT_DECLARED": LIVE_EXECUTION_PORT_DECLARED,
        "LIVE_EXECUTION_REACHABLE": LIVE_EXECUTION_REACHABLE,
        "REAL_EXECUTION_ADAPTER_CONSTRUCTED": REAL_EXECUTION_ADAPTER_CONSTRUCTED,
        "EXCHANGE_ORDER_SUBMIT_REACHABLE": EXCHANGE_ORDER_SUBMIT_REACHABLE,
        "EXCHANGE_CREDENTIAL_ACCESS_REACHABLE": EXCHANGE_CREDENTIAL_ACCESS_REACHABLE,
        "testnet_construction_blocked": testnet_construct_blocked,
        "live_construction_blocked": live_construct_blocked,
        "real_adapter_construction_blocked": real_construct_blocked,
        "simulated_port_kind": port.PORT_KIND,
        "NO_EXECUTION_ADAPTER_DECISION_AUTHORITY": True,
        "CORE_LOGIC_CHANGE": False,
        "separation_proof": separation,
    }
