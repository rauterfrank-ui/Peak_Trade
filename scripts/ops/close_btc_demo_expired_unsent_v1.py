"""Settle a retained Slot-3 Demo entry after expiry using the original registration."""

import argparse
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import time
from types import SimpleNamespace

from scripts.ops.run_btc_demo_bounded_host_v1 import macos_demo_signer_v1
from src.ops import btc_demo_runtime_v1 as demo
from src.ops.btc_demo_bounded_host_v1 import (
    BtcDemoHostStartV1,
    atomic_write_json,
    exclusive_v1,
    validate_btc_demo_host_config_v1,
)
from src.ops.btc_demo_runtime_no_entry_v1 import confirm_no_entry_v1
from src.ops.btc_demo_unsent_entry_recovery_v1 import cancel_unsent_entry_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def close_expired_unsent_v1(config, operator_start, *, clock=time.time, end_pending=False):
    validate_btc_demo_host_config_v1(config)
    root = Path(config["testnet_root"])
    require_nonlive_write_paths_v1(root)
    journal = root / "testnet-state/budget-owner/owner/reservations.sqlite3"
    if not journal.is_file() or journal.resolve() != journal:
        raise ValueError("BTC_DEMO_ORIGINAL_JOURNAL_REQUIRED")
    if type(end_pending) is not bool:
        raise ValueError("BTC_DEMO_EXPLICIT_MODE_REQUIRED")
    bound = (
        demo.configured_demo_bound_v1(config)
        if end_pending
        else demo.fixed_demo_pin_v1(config["fixed_pin"])
    )
    policy_path = Path(config["entry_budget_policy_path"])
    if (
        not policy_path.is_absolute()
        or sha256(policy_path.read_bytes()).hexdigest() != config["entry_budget_policy_sha256"]
    ):
        raise ValueError("BTC_DEMO_RUNTIME_ORIGINAL_POLICY_CHANGED")
    policy = replace(
        demo.load_slot_entry_budget_v1(policy_path),
        allowed_slot_ids=("LANE_3",),
        aggregate_reserved_notional_limit=Decimal(25),
    )
    if end_pending and policy.require_xperp_liquidation_projection:
        raise ValueError(
            "BTC_DEMO_ADDITIONAL_LIQUIDATION_POLICY_REQUIRES_ITS_ORIGINAL_CUSTODY_BINDING"
        )
    demo.require_btc_testnet_slot_scope_v1(policy, {"LANE_3": bound})
    with ExitStack() as stack:
        stack.enter_context(exclusive_v1(root / "bounded-host.lock"))
        progress_path = root / "bounded-host-progress.json"
        if end_pending and (
            not progress_path.is_file() or progress_path.resolve() != progress_path
        ):
            raise ValueError("BTC_DEMO_ORIGINAL_PROGRESS_REQUIRED")
        progress = json.loads(progress_path.read_bytes())
        owner = demo.BtcDemoBudgetOwnerV3(
            durable_root=journal.parent,
            durable_account_identity=config["account_identity"],
            durable_mode="recover",
            durable_lane_bindings={"LANE_3": bound},
            entry_budget_policy=policy,
        )
        stack.callback(owner.close)
        control = owner._bounded_demo_session_control
        registration = demo.validate_session_control_v1(owner, control)
        if registration is None:
            raise ValueError("BTC_DEMO_RUNTIME_ORIGINAL_SESSION_REQUIRED")
        operator_start.validate_v1(
            config=config, now_unix=clock(), existing_registration=registration
        )
        if end_pending is True:
            from src.ops.btc_demo_session_pending_v1 import end_pending_session_v1

            return end_pending_session_v1(
                owner,
                registration,
                progress,
                now_utc=datetime.fromtimestamp(clock(), timezone.utc).isoformat(),
            )
        if (
            progress["status"] not in {"CLOSE_UNCONFIRMED_HOLD_RETAINED", "CONFIRMED_NO_ENTRY"}
            or progress["session_id"] != registration.session_id
            or progress["operator_start_digest"] != operator_start.digest_v1()
            or progress["registration_digest"] != registration.digest_v1()
            or not clock() >= datetime.fromisoformat(registration.deadline_utc).timestamp()
            or control["phase"] not in {"RUNNING", "COMPLETED_NO_ENTRY"}
        ):
            raise ValueError("BTC_DEMO_EXPIRED_RETAINED_SESSION_REQUIRED")
        links = owner.execution_links_v1(active_only=True)
        if not owner.execution_links_v1() or any(
            str(hold.reservation_id) not in links
            and (
                hold.state.value != "RELEASED"
                or hold.terminal_reason != "VERIFIED_UNSENT_DEMO_ENTRY"
            )
            for hold in owner._by_key.values()
        ):
            raise ValueError("BTC_DEMO_UNSENT_ENTRY_HISTORY_REQUIRED")
        runtime = SimpleNamespace(
            owner=owner,
            registration=registration,
            bound=bound,
            root=root,
            config=config,
            clock=clock,
        )
        if control["phase"] == "RUNNING":
            handle = stack.enter_context(macos_demo_signer_v1(config))

            def inventory():
                transport = demo.FullCoreProductiveReadOnlyGetTransportV1(
                    handle=handle, execution_environment="TESTNET", max_request_count=32
                )
                source = demo.K1AccountObservationSourceV1(
                    credential=handle,
                    transport=transport,
                    expected_account_identity=config["account_identity"],
                    session_id=registration.session_id,
                    clock=clock,
                    account_inventory_guard=True,
                    inventory_inst_type="FUTURES",
                    parallel_pending_reads=True,
                )
                stack.callback(source.close)
                return source

            if links:
                runtime.post_owner = demo.BtcDemoBoundedPostOwnerV1(
                    root=root / "testnet-state/LANE_3/bounded-post-owner",
                    registration=registration,
                    recover=True,
                )
                runtime.inventory = inventory()
                cancel_unsent_entry_v1(runtime, links, expired_close=True)
            runtime.inventory = inventory()
        result = confirm_no_entry_v1(runtime=runtime)
        if progress["status"] != result["status"]:
            row = dict(
                progress,
                status=result["status"],
                detail=None,
                result=result,
                observed_at_utc=datetime.fromtimestamp(clock(), timezone.utc).isoformat(),
            )
            atomic_write_json(path=root / "host-events/late-unsent-close.json", payload=row)
            atomic_write_json(path=progress_path, payload=row)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--operator-start", type=Path, required=True)
    args = parser.parse_args()
    result = close_expired_unsent_v1(
        json.loads(args.config.read_bytes()),
        BtcDemoHostStartV1(**json.loads(args.operator_start.read_bytes())),
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
