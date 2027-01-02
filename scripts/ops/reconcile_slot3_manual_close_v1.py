"""Book a previously filled manual Demo close against its original stopped session."""

import argparse
from contextlib import ExitStack
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import time

from scripts.ops.run_btc_demo_bounded_host_v1 import macos_demo_signer_v1
from src.ops import btc_demo_runtime_v1 as demo
from src.ops.btc_demo_bounded_host_v1 import (
    BtcDemoHostStartV1,
    exclusive_v1,
    validate_btc_demo_host_config_v1,
)
from src.ops.btc_demo_manual_close_v1 import MANUAL_CLOSED, book_manual_close_v1, need
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def reconcile(config, start, close_order_id):
    validate_btc_demo_host_config_v1(config)
    root = Path(config["testnet_root"])
    require_nonlive_write_paths_v1(root)
    journal = root / "testnet-state/budget-owner/owner"
    need((journal / "reservations.sqlite3").is_file(), "ORIGINAL_STORE_REQUIRED")
    policy_path = Path(config["entry_budget_policy_path"])
    need(
        sha256(policy_path.read_bytes()).hexdigest() == config["entry_budget_policy_sha256"],
        "POLICY_MISMATCH",
    )
    bound = demo.configured_demo_bound_v1(config)
    policy = replace(
        demo.load_slot_entry_budget_v1(policy_path),
        allowed_slot_ids=("LANE_3",),
        aggregate_reserved_notional_limit=Decimal(25),
    )
    demo.require_btc_testnet_slot_scope_v1(policy, {"LANE_3": bound})
    with ExitStack() as stack:
        stack.enter_context(
            exclusive_v1(root.parent / "slot3-demo-kill-switch/bounded-slot-host.lock")
        )
        stack.enter_context(exclusive_v1(root / "bounded-host.lock"))
        owner = demo.BtcDemoBudgetOwnerV3(
            durable_root=journal,
            durable_account_identity=config["account_identity"],
            durable_mode="recover",
            durable_lane_bindings={"LANE_3": bound},
            entry_budget_policy=policy,
        )
        stack.callback(owner.close)
        control = owner._bounded_demo_session_control
        reg = demo.validate_session_control_v1(owner, control)
        need(reg is not None, "REGISTRATION_REQUIRED")
        start.validate_v1(config=config, now_unix=time.time(), existing_registration=reg)
        from src.ops.btc_demo_session_pending_v1 import ENDED_PENDING

        need(control["phase"] != ENDED_PENDING, "PENDING_END_REQUIRES_ORIGINAL_RECONCILIATION")
        handle = (
            None
            if control["phase"] == MANUAL_CLOSED
            else stack.enter_context(macos_demo_signer_v1(config))
        )
        book_manual_close_v1(owner, close_order_id=close_order_id, signing_handle=handle)
        return owner.bounded_demo_session_result_v1()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--original-start", required=True, type=Path)
    parser.add_argument("--close-order-id", required=True)
    args = parser.parse_args()
    result = reconcile(
        json.loads(args.config.read_bytes()),
        BtcDemoHostStartV1(**json.loads(args.original_start.read_bytes())),
        args.close_order_id,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
