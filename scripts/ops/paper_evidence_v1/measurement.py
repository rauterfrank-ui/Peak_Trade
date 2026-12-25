"""Reconcile immutable Paper opening receipts before crediting a measurement."""

import json
from hashlib import sha256
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1


def opening(root, result, lane, native):
    hashes = {}

    def read(name):
        p = root / name
        require(p.resolve(strict=True) == p and p.stat().st_nlink == 1, "OPENING_PATH")
        data = p.read_bytes()
        hashes[name] = sha256(data).hexdigest()
        return json.loads(data)

    plan = read("opening-plan.json")
    receipt = read("opening-fill.json")
    decision = read(f"decisions/{int(plan['mark_event_unix'] * 1000)}.json")
    require(
        plan == dict(decision, authority="NONE", decision_cursor=plan["decision_cursor"])
        and plan["status"] == "SIMULATED_FILL_ADMITTED"
        and receipt["status"] == "FIRST_FILL_BOOKED"
        and receipt["authority"] == "NONE"
        and receipt["orders_sent"] == receipt["permits_created"] == 0
        and receipt["opening_plan_digest"] == canonical_digest_v1(plan)
        and receipt["lane_id"] == lane == plan["entry_review"]["lane_id"]
        and receipt["fill"] == plan["fill"]
        and receipt["fill"]["instrument_id"] == native == plan["entry_review"]["venue_native_id"]
        and receipt["fill"]["fill_id"] == "paper:" + canonical_digest_v1(plan["intent"])
        and receipt["decision_id"] == plan["decision_id"]
        and all(result[k] == v for k, v in receipt.items())
        and result.get("source_hashes", plan["source_hashes"]) == plan["source_hashes"]
        and result["entry_review"] == plan["entry_review"],
        "OPENING_BINDING",
    )
    return plan, hashes
