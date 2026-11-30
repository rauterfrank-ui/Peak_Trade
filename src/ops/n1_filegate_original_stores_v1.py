"""Read-only N1 Filegate origin binding for the single-slot LIVE deployment."""

from hashlib import sha256
import json
from pathlib import Path

from src.ops.filegate_recovery_authority_v1 import FilegateRecoveryScopeV1
from src.ops.portfolio_capital_reservation_budget_v1 import durable_store_v1 as store
from src.ops.portfolio_capital_reservation_budget_v1.slot_loss_budget_v1 import (
    SlotCapitalAllocationV1,
)

_ALLOCATION = "initial-slot-allocation-owner-source.json"
_HOST = "portfolio_budget_host_v1"
_OWNER_ROOT = Path(_HOST, "owner")


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("N1_ORIGINAL_ALLOCATION_DUPLICATE_FIELD")
        result[key] = value
    return result


def _scope(root, host, account, instrument, revision_digest):
    allocation_path = root / _ALLOCATION
    if not root.is_absolute() or allocation_path.resolve(strict=True) != allocation_path:
        raise ValueError("N1_ORIGINAL_ALLOCATION_PATH_INVALID")
    raw = allocation_path.read_bytes()
    allocation_hash = sha256(raw).hexdigest()
    source = json.loads(raw, object_pairs_hook=_unique_fields)
    revision = store.read_budget_revision_read_only_v1(
        root / _OWNER_ROOT, account_identity=account, sequence=1, expected_digest=revision_digest
    )
    state = revision["state"]
    allocation = state["slot_capital_allocation"]
    declaration = SlotCapitalAllocationV1.from_dict_v1(allocation["declaration"]).to_dict_v1()
    bindings = state["lane_bindings"]
    lane = bindings["LANE_1"]
    amounts = declaration["initial_usdc_by_slot"]
    if (
        revision["previous"] != ""
        or allocation["schema"] != "live_slot_capital_allocation.v1"
        or declaration["account_identity"] != account
        or source["account_identity_sha256"] != sha256(account.encode()).hexdigest()
        or declaration["source_ref"] != "sha256:" + allocation_hash
        or set(amounts) != {"LANE_1"}
        or source["approved_usdc_by_slot"] != amounts
        or set(bindings) != {"LANE_1"}
        or lane["lane_id"] != "LANE_1"
        or source["instrument"] != instrument
        or lane["bound"]["venue_native_id"] != instrument
        or not source["selection_id"]
        or source["selection_id"] != lane["bound"]["selection_id"]
        or source["orders_allowed"] is not False
        or source["permits_allowed"] is not False
    ):
        raise ValueError("N1_ORIGINAL_STORES_BINDING_MISMATCH")
    manifest = {
        "schema": "n1_filegate_original_stores.v1",
        "account": account,
        "environment": "LIVE",
        "host": str(host),
        "instruments": [instrument],
        "allocation": {"path": _ALLOCATION, "sha256": allocation_hash},
        "budget": {
            "path": (_OWNER_ROOT / "reservations.sqlite3").as_posix(),
            "owner": store.OWNER,
            "schema": store.SCHEMA,
            "sequence": 1,
            "digest": revision["digest"],
        },
    }
    scope = FilegateRecoveryScopeV1(
        account, "LIVE", str(host), (instrument,), store.digest(manifest)
    )
    scope.binding_v1()
    return scope


def read_n1_filegate_origin_v1(
    private_store_root: Path,
    *,
    account_identity,
    native_instrument_id,
    expected_revision_one_digest,
):
    """Bind the canonical deployment path and the independently pinned first revision."""
    return _scope(
        private_store_root,
        private_store_root / _HOST,
        account_identity,
        native_instrument_id,
        expected_revision_one_digest,
    )


def verify_n1_filegate_origin_copy_v1(
    copy_root: Path, *, expected_scope, expected_revision_one_digest
):
    """Recompute using the original host identity even when the replica is elsewhere."""
    expected_scope.binding_v1()
    if len(expected_scope.instruments) != 1:
        raise ValueError("N1_ORIGINAL_STORES_SINGLE_INSTRUMENT_REQUIRED")
    actual = _scope(
        copy_root,
        expected_scope.host,
        expected_scope.account,
        expected_scope.instruments[0],
        expected_revision_one_digest,
    )
    if actual != expected_scope:
        raise ValueError("N1_ORIGINAL_STORES_COPY_MISMATCH")
    return actual.original_stores_sha256
