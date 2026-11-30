"""Registration and first-attempt evidence for a newly provisioned N1 authority."""

from hashlib import sha256
from pathlib import Path
import json

from src.ops.filegate_recovery_authority_v1 import FilegateAuthorityError
from src.ops.n1_filegate_original_stores_v1 import read_n1_filegate_origin_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import (
    require_budget_head_read_only_v1,
)


HOST_MARKER = "n1_first_host_registration.json"


def first_host_digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def require_initial_sources(reg, scope, *, starting=False, registering=False):
    if scope["environment"] != "LIVE" or len(scope["instruments"]) != 1:
        raise FilegateAuthorityError("N1_FIRST_HOST_SCOPE_INVALID")
    paths = [Path(reg[name]) for name in ("state_root", "lane_root", "lock_root")]
    host = Path(scope["host"])
    roots = [*paths, host.parent, Path(reg["authority_root"]), Path(reg["state_path"]).parent]
    if any(
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not path.is_dir()
        or any(path.is_relative_to(other) for other in roots[:i] + roots[i + 1 :])
        for i, path in enumerate(roots)
    ):
        raise FilegateAuthorityError("N1_FIRST_HOST_ROOTS_INVALID")
    allowed = {"host_controller.lock", "host_restart_state_v1.json"} if starting else set()
    if not registering:
        allowed.add(HOST_MARKER)
        marker = paths[0] / HOST_MARKER
        if marker.is_symlink() or json.loads(marker.read_bytes()) != reg:
            raise FilegateAuthorityError("N1_FIRST_HOST_MARKER_MISMATCH")
    if any(entry.name not in allowed for entry in paths[0].iterdir()) or any(
        any(path.iterdir()) for path in paths[1:]
    ):
        raise FilegateAuthorityError("N1_FIRST_HOST_PRIOR_STATE")
    receipt = paths[0] / "host_restart_state_v1.json"
    if receipt.exists():
        state = json.loads(receipt.read_bytes())
        if (
            receipt.is_symlink()
            or state["status"] != "READY"
            or state["attempts"] != 0
            or state["cycles_used"] != 0
            or state["previous"] is not None
            or state["binding"] != reg["bounds_digest"]
        ):
            raise FilegateAuthorityError("N1_FIRST_HOST_PRIOR_STATE")
    origin = read_n1_filegate_origin_v1(
        host.parent,
        account_identity=scope["account"],
        native_instrument_id=scope["instruments"][0],
        expected_revision_one_digest=reg["budget_revision"],
    )
    if origin.binding_v1() != scope:
        raise FilegateAuthorityError("N1_FIRST_HOST_ORIGIN_CHANGED")
    require_budget_head_read_only_v1(
        host / "owner", account_identity=scope["account"], expected_digest=reg["budget_revision"]
    )


def require_first_stop(binding, head):
    reg = binding["first_host"]
    stop = head["stop"]
    if (
        head["generation"] != 1
        or not stop
        or stop["stop_id"] != reg["registration_id"]
        or stop["causes"] != ["R03"]
        or head["projection"]["trigger_reason"] != "FILEGATE_PROVISIONED_BLOCKED"
    ):
        raise FilegateAuthorityError("N1_FIRST_HOST_NOT_INITIAL_STOP")
    require_initial_sources(reg, binding["scope"])
    return first_host_digest(reg)
