"""One explicitly named local Demo trial. No implicit opt-in by instrument."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

ACTION = "START_SINGLE_BTC_DEMO_ENTRY_TRIAL_V1"
NATIVE = "BTC-USD_UM_XPERP-310328"
SESSION_HASH = "7d0872d3f9123b1eaffbe6b34a4da5ddc0d72b21a8d41787d39d34b086c5575d"
PROFILE = "btc_testnet_entry_only_v1"
SCALE = 0.2


def is_trial(session):
    return isinstance(session, str) and sha256(session.encode()).hexdigest() == SESSION_HASH


def trial_root(session):
    return Path.home() / ".local/state/peak_trade/slot3-einzelbetrieb" / session


def validate_start(start, config):
    chosen = is_trial(start.session_id)
    if chosen != (start.action == ACTION):
        raise ValueError("SLOT3_BTC_TRIAL_ACTION")
    if not chosen:
        return
    root = trial_root(start.session_id)
    receipt = config["fixed_pin"]["receipt"]
    if not (
        start.native_id == NATIVE
        and (start.lane_id, start.execution_environment) == ("LANE_3", "TESTNET")
        and config["testnet_root"] == str(root)
        and root.resolve() == root
        and receipt.get("manual_selection") == dict(native_id=NATIVE, testnet_root=str(root))
        and receipt["session"] == start.session_id
        and receipt["environment"] == "TESTNET"
        and receipt["lane"] == "LANE_3"
    ):
        raise ValueError("SLOT3_BTC_TRIAL_SCOPE")


def trial_bound(bound):
    from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1

    if type(bound) is not RankedDemoBoundV1:
        return False
    return is_trial(json.loads(bound.upstream_rank_order_witness)["session"])


def claim(root, start):
    if start.action == ACTION:
        # Exclusive, outside the per-run directory, even if a session is archived.
        marker = root.parent / (".consumed-" + SESSION_HASH)
        with marker.open("x") as stream:
            stream.write(start.digest_v1())


def validate_entry(bound, cycle_id, ledger, context):
    from src.ops.slot3_entry_probe_v1 import require_probe

    if context is None or not trial_bound(bound):
        raise ValueError("SLOT3_BTC_TRIAL_CARD")
    card, budget = context
    require_probe(card, bound, "LANE_3", budget)
    runtime = card.runtime
    reg = runtime.registration
    session = reg.session_id
    root = trial_root(session)
    if not (
        is_trial(session)
        and runtime.root == root
        and reg.native_id == NATIVE
        and cycle_id == card.observation.cycle_id + ":LANE_3"
        and cycle_id.startswith(session + ":market:")
        and ledger == root / "testnet-state/LANE_3/ddo/ddo_ledger_v0.jsonl"
        and runtime.owner._bounded_demo_session_control["phase"] == "RUNNING"
    ):
        raise ValueError("SLOT3_BTC_TRIAL_BINDING")
    marker = root.parent / (".consumed-" + SESSION_HASH)
    if marker.is_symlink() or marker.read_text() != reg.operator_start_digest:
        raise ValueError("SLOT3_BTC_TRIAL_CLAIM")


def direction(policy):
    return replace(
        policy,
        observe_signal_threshold=policy.observe_signal_threshold * SCALE,
        candidate_signal_threshold=policy.candidate_signal_threshold * SCALE,
        confirmation_signal_threshold=policy.confirmation_signal_threshold * SCALE,
    )
