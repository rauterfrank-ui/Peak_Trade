"""Reconcile one stopped Slot 3 Demo session using its original OKX 50123 and private GETs."""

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
from src.ops.btc_demo_lane3_v2 import _demo_lane_root
from src.ops.execution_reconciliation_proof_store_v1 import (
    read_authenticated_execution_reconciliation_proof_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.slot3_demo_permission_rejection_v1 import (
    reconcile_permission_refusal_v1,
    released_permission_result_v1,
)


def reconcile(config, original_start, reservation_id):
    validate_btc_demo_host_config_v1(config)
    root = Path(config["testnet_root"])
    require_nonlive_write_paths_v1(root)
    bound = demo.configured_demo_bound_v1(config)
    lane = _demo_lane_root(root, bound=bound)
    journal = lane.parent / "budget-owner"
    if not (journal / "owner/reservations.sqlite3").is_file():
        raise ValueError("SLOT3_DEMO_ORIGINAL_JOURNAL_REQUIRED")
    policy_path = Path(config["entry_budget_policy_path"])
    if sha256(policy_path.read_bytes()).hexdigest() != config["entry_budget_policy_sha256"]:
        raise ValueError("SLOT3_DEMO_ORIGINAL_POLICY_REQUIRED")
    policy = replace(
        demo.load_slot_entry_budget_v1(policy_path),
        allowed_slot_ids=("LANE_3",),
        aggregate_reserved_notional_limit=Decimal(25),
    )
    bindings = {"LANE_3": bound}
    demo.require_btc_testnet_slot_scope_v1(policy, bindings)
    with ExitStack() as stack:
        stack.enter_context(
            exclusive_v1(root.parent / "slot3-demo-kill-switch/bounded-slot-host.lock")
        )
        stack.enter_context(exclusive_v1(root / "bounded-host.lock"))
        account = config["account_identity"]
        owner = demo.BtcDemoBudgetOwnerV3(
            durable_root=journal / "owner",
            durable_account_identity=account,
            durable_mode="recover",
            durable_lane_bindings=bindings,
            entry_budget_policy=policy,
        )
        stack.callback(owner.close)
        registration = demo.validate_session_control_v1(owner, owner._bounded_demo_session_control)
        if registration is None or registration.session_id != config["session_id"]:
            raise ValueError("SLOT3_DEMO_ORIGINAL_SESSION_REQUIRED")
        original_start.validate_v1(
            config=config, now_unix=time.time(), existing_registration=registration
        )
        done = released_permission_result_v1(owner)
        if done and done["reservation_id"] == reservation_id:
            return done
        links = owner.execution_links_v1(active_only=True)
        if set(links) != {reservation_id}:
            raise ValueError("SLOT3_DEMO_SINGLE_ORIGINAL_HOLD_REQUIRED")
        proof_root = lane / "authenticated-execution-proofs"
        # A final writer fence may follow the last completed GET proof.
        checksum = owner._store.head
        for seq in range(owner._store.sequence, 0, -1):
            if (proof_root / (checksum + ".json")).is_file():
                break
            checksum = owner._store.read_revision_v1(seq, checksum)["previous"]
        else:
            raise ValueError("SLOT3_DEMO_ORIGINAL_GET_PROOF_REQUIRED")
        proof = read_authenticated_execution_reconciliation_proof_v1(
            root=proof_root,
            budget_owner_root=journal / "owner",
            account=account,
            session_id=config["session_id"],
            reservation_id=reservation_id,
            revision_ref=(seq, checksum),
        )
        handle = stack.enter_context(macos_demo_signer_v1(config))
        transport = demo.FullCoreProductiveReadOnlyGetTransportV1(
            handle=handle,
            execution_environment="TESTNET",
            max_request_count=6,
        )
        if not reconcile_permission_refusal_v1(owner, proof, transport=transport):
            raise ValueError("SLOT3_DEMO_50123_RELEASE_UNPROVEN")
        return released_permission_result_v1(owner)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--original-start", type=Path, required=True)
    parser.add_argument("--reservation-id", required=True)
    args = parser.parse_args()
    result = reconcile(
        json.loads(args.config.read_bytes()),
        BtcDemoHostStartV1(**json.loads(args.original_start.read_bytes())),
        args.reservation_id,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
