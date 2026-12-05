"""One persistent safety state shared by Slot-3 Demo sessions under one slot root."""

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path

from src.ops.full_core_live_path_composition_root_v1.durable_filegate_join_v1 import (
    read_durable_filegate_join_evidence_v1,
)
from src.ops.gates.risk_gate import KILL_SWITCH_STATE_PATH_ENV_VARS
from src.ops.managed_filegate_v1 import ROOT_ENV, managed_filegate_configured_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
)
from src.risk_layer.kill_switch.persistence import StatePersistence
from src.risk_layer.kill_switch.state import KillSwitchState


def slot3_demo_gate_path_v1(testnet_root):
    return Path(testnet_root).parent / "slot3-demo-kill-switch" / "state.json"


@contextmanager
def slot3_demo_gate_v1(config):
    from src.ops.btc_demo_bounded_host_v1 import validate_btc_demo_host_config_v1

    validate_btc_demo_host_config_v1(config)
    root = Path(config["testnet_root"])
    path = slot3_demo_gate_path_v1(root)
    directory = path.parent
    if root == directory or ROOT_ENV in os.environ or managed_filegate_configured_v1(path):
        raise ValueError("BTC_DEMO_KILL_SWITCH_SCOPE_CONFLICT")
    require_nonlive_write_paths_v1(directory)
    for name in KILL_SWITCH_STATE_PATH_ENV_VARS:
        if os.environ.get(name) and os.environ[name] != str(path):
            raise ValueError("BTC_DEMO_KILL_SWITCH_PATH_CONFLICT")
    primary = KILL_SWITCH_STATE_PATH_ENV_VARS[0]
    prior = os.environ.get(primary)
    os.environ[primary] = str(path)
    try:
        yield path
    finally:
        if prior is None:
            del os.environ[primary]
        else:
            os.environ[primary] = prior


def require_active_demo_gate_v1(path):
    evidence = read_durable_filegate_join_evidence_v1(state_path=str(path))
    if (
        evidence.evidence_status != "TRUSTED_PRESENT"
        or evidence.state_name != "ACTIVE"
        or evidence.blocked is not False
        or evidence.boolean_reader_blocked is not False
        or os.environ.get("PEAK_KILL_SWITCH") == "1"
    ):
        raise ValueError(
            f"BTC_DEMO_KILL_SWITCH_BLOCKED:{evidence.evidence_status}:{evidence.state_name}"
        )


def write_demo_gate_v1(config, *, initialize=False, stop_reason=None):
    if initialize == (stop_reason is not None) or (
        stop_reason is not None and not stop_reason.strip()
    ):
        raise ValueError("BTC_DEMO_KILL_SWITCH_ACTION_REQUIRED")
    with slot3_demo_gate_v1(config) as path:
        # A previous directory, even with a lost state file, is never reinitialized.
        if initialize and os.environ.get("PEAK_KILL_SWITCH") == "1":
            raise ValueError("BTC_DEMO_EMERGENCY_STOP")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=not initialize)
        with exclusive_v1(path.parent / "writer.lock"):
            store = StatePersistence(str(path))
            if initialize:
                if path.exists():
                    raise ValueError("BTC_DEMO_KILL_SWITCH_ALREADY_PRESENT")
                store.save(KillSwitchState.ACTIVE)
                require_active_demo_gate_v1(path)
            else:
                current = store.load() if path.is_file() else None
                if not isinstance(current, dict) or current.get("state") != "KILLED":
                    store.save(KillSwitchState.KILLED, datetime.now(timezone.utc), stop_reason)
                if (
                    read_durable_filegate_join_evidence_v1(state_path=str(path)).state_name
                    != "KILLED"
                ):
                    raise ValueError("BTC_DEMO_KILL_SWITCH_STOP_UNCONFIRMED")
            return str(path)
