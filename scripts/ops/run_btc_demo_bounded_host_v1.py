"""Prepare the Slot-3 host offline, or run an explicitly supplied fresh start.

The default path does not open credentials, network ports, a session or orders.
"""

import argparse
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

from src.ops.btc_demo_kill_switch_v1 import require_active_demo_gate_v1, slot3_demo_gate_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.btc_demo_bounded_host_v1 import (
    BtcDemoHostStartV1,
    SLOT3_EVENT_CONFIG,
    run_btc_demo_bounded_host_v1,
    validate_btc_demo_host_config_v1,
)
from src.ops.btc_demo_session_control_v1 import (
    CLOSE_CONFIRMATION_TIMEOUT_SECONDS,
    SLOT3_TESTNET_DURATION_SECONDS,
)
from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1, configured_demo_bound_v1
from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_baseline_v1 import (
    EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
    resolve_and_assert_live_post_execution_baseline_v1,
)
from src.ops.full_core_live_path_composition_root_v1.checkout_independent_credential_okx_venue_auth_headers_v1 import (
    bind_already_held_k1_venue_auth_session_v1,
    release_k1_venue_auth_session_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
    require_btc_testnet_slot_scope_v1,
)
from scripts.ops.check_n1_double_play_runtime_seal_v1 import verify_content

REPO = Path(__file__).resolve().parents[2]
DEMO_WS_PAUSED = "SLOT3_DEMO_WEBSOCKET_PAUSED"


def _session_store(config):
    return Path(config["testnet_root"]) / "testnet-state/budget-owner/owner/reservations.sqlite3"


def _demo_ws_recovery_candidate(config, bound):
    # This only preserves access to recovery. The owner still verifies the
    # original registration, account and start in start_or_recover_v1.
    from src.ops.btc_demo_lane3_v2 import _demo_lane_root

    store = _session_store(config)
    if not store.is_file() or store.resolve() != store or not store.stat().st_size:
        return False
    _demo_lane_root(config["testnet_root"], bound=bound)
    return True


def prepare_btc_demo_host_v1(config, *, require_integrated_source=False, funding_websocket=False):
    validate_btc_demo_host_config_v1(config)
    bound = configured_demo_bound_v1(config)
    path = Path(config["entry_budget_policy_path"])
    if (
        not path.is_absolute()
        or sha256(path.read_bytes()).hexdigest() != config["entry_budget_policy_sha256"]
    ):
        raise ValueError("BTC_DEMO_PREPARED_POLICY_SOURCE_CHANGED")
    policy = replace(
        load_slot_entry_budget_v1(path),
        allowed_slot_ids=("LANE_3",),
        aggregate_reserved_notional_limit=Decimal(25),
    )
    require_btc_testnet_slot_scope_v1(policy, {"LANE_3": bound})
    if policy.require_xperp_liquidation_projection:
        raise ValueError(
            "BTC_DEMO_ADDITIONAL_LIQUIDATION_POLICY_REQUIRES_ITS_ORIGINAL_CUSTODY_BINDING"
        )
    with slot3_demo_gate_v1(config) as gate:
        require_active_demo_gate_v1(gate)
    event_clock = config["schema"] == SLOT3_EVENT_CONFIG
    paused = (event_clock or funding_websocket) and not _demo_ws_recovery_candidate(config, bound)
    if paused and require_integrated_source:
        raise ValueError(DEMO_WS_PAUSED)
    blockers = verify_content(REPO)
    if paused:
        blockers.append(DEMO_WS_PAUSED)
    try:
        current = resolve_and_assert_live_post_execution_baseline_v1(
            declared_baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA
        )
        if current != config["repository_sha"]:
            blockers.append("BTC_DEMO_PREPARED_REPOSITORY_REVISION_CHANGED")
    except (ValueError, RuntimeError) as exc:
        blockers.append(type(exc).__name__ + ":" + str(exc))
    if event_clock:
        from importlib.util import find_spec

        if find_spec("websocket") is None:
            blockers.append("SLOT3_DEMO_WEBSOCKET_DEPENDENCY_REQUIRED")
    if require_integrated_source and blockers:
        raise ValueError("BTC_DEMO_SOURCE_INTEGRATION_REQUIRED:" + ";".join(blockers))
    return dict(
        status="PREPARED_NO_START" if not blockers else "PREPARED_SOURCE_INTEGRATION_PENDING",
        kill_switch_state_path=str(gate),
        lane_id="LANE_3",
        native_id=bound.venue_native_id,
        session_id=config["session_id"],
        config_digest=digest(config),
        repository_sha=config["repository_sha"],
        duration_seconds=SLOT3_TESTNET_DURATION_SECONDS,
        close_confirmation_tail_seconds=CLOSE_CONFIRMATION_TIMEOUT_SECONDS,
        initial_budget_usdc="25",
        policy_revision=policy.revision,
        source_blockers=blockers,
        credentials_accessed=False,
        account_read_performed=False,
        session_started=False,
        orders_sent=0,
        entry_waits_for_original_core=True,
        initial_direction_source="FINALIZED_PT1M_MARK_CLOSES",
        occupied_market_source="DEMO_PUBLIC_WS_MARK_AND_BOOKS5" if event_clock else "DEMO_REST",
    )


@contextmanager
def macos_demo_signer_v1(config):
    """Only the run branch reads the existing exact Demo Keychain fields."""
    values = {}
    for name, field in config["signer_fields"].items():
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                config["signer_service"],
                "-a",
                field,
                "-w",
            ],
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0 or not result.stdout.strip():
            values.clear()
            raise ValueError("BTC_DEMO_EXISTING_SIGNER_FIELD_UNAVAILABLE:" + field)
        values[name] = result.stdout.decode().strip()
    handle = bind_already_held_k1_venue_auth_session_v1(**values, execution_environment="TESTNET")
    values.clear()
    try:
        yield handle
    finally:
        release_k1_venue_auth_session_v1(handle)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--run", action="store_true")
    action.add_argument(
        "--prepare-event-clock",
        action="store_true",
        help="Print a Slot 3 v2 configuration and its offline preparation receipt.",
    )
    parser.add_argument(
        "--funding-websocket",
        action="store_true",
        help="Demo funding WebSocket for existing sessions only. New subscriptions are paused.",
    )
    parser.add_argument("--operator-start", type=Path)
    args = parser.parse_args(argv)
    config = json.loads(args.config.read_bytes())
    if args.funding_websocket and (
        not args.run or config["session_id"].lower().startswith("slot3-demo-scheduled-")
    ):
        parser.error("--funding-websocket requires an independent Demo run")
    if not args.run:
        if args.operator_start is not None:
            parser.error("--operator-start requires the explicit --run action")
        if args.prepare_event_clock:
            config = dict(config, schema=SLOT3_EVENT_CONFIG)
            receipt = prepare_btc_demo_host_v1(config)
            print(json.dumps(dict(prepared_config=config, preparation=receipt), sort_keys=True))
        else:
            print(json.dumps(prepare_btc_demo_host_v1(config), sort_keys=True))
        return 0
    if args.operator_start is None:
        parser.error("--run requires an explicit --operator-start record")
    require_nonlive_write_paths_v1(config["testnet_root"])
    prepare_btc_demo_host_v1(
        config, require_integrated_source=True, funding_websocket=args.funding_websocket
    )
    start = BtcDemoHostStartV1.from_record_v1(json.loads(args.operator_start.read_bytes()))
    # Recovery validates this same original start against the registered writer.
    if not _session_store(config).is_file():
        if config.get("schema") == SLOT3_EVENT_CONFIG or args.funding_websocket:
            raise ValueError(DEMO_WS_PAUSED)
        start.validate_v1(config=config, now_unix=time.time())
    from src.ops.independent_slot_occupancy_v1 import occupy

    bound = configured_demo_bound_v1(config)
    with occupy(3, bound.venue_native_id), macos_demo_signer_v1(config) as handle:
        runtime = BtcDemoRuntimeV1(config=config, signing_handle=handle)
        if args.funding_websocket:
            runtime.funding_websocket = True
        try:
            result = run_btc_demo_bounded_host_v1(runtime=runtime, operator_start=start)
            print(json.dumps(result, sort_keys=True))
            return 0 if result["status"] in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY"} else 2
        finally:
            runtime.close()


if __name__ == "__main__":
    sys.exit(main())
