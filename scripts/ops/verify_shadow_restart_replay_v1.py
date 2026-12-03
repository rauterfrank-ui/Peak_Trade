"""Read back a prepared Slot 4 observation against a separate offline replay."""

import argparse
import json
from pathlib import Path

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CAPABILITY_ID,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_lock_v1 import (
    SessionLockV1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    require_i17_shadow_instrument_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import verify_ranked_first_hit_replay_v1
from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1


def verify_prepared_replay(profile, root, replay):
    config = json.loads(profile.read_bytes())
    session = config["session_id"]
    instrument = require_i17_shadow_instrument_v1((config["native_instrument_id"],))
    slot = read_ranked_shadow_profile_v1(profile, instrument, session)
    with SessionLockV1(root / "session.lock", session, CAPABILITY_ID).hold_interrupted():
        path = root / "ranked_shadow_restart_preparation_v1.json"
        if path != path.resolve() or replay != replay.resolve():
            raise ValueError("SHADOW_RESTART_PREPARATION_PATH_INVALID")
        preparation = json.loads(path.read_bytes())
        marks, cycles = (
            [json.loads(row) for row in (root / name).read_bytes().splitlines()]
            for name in ("market_data_sequence.jsonl", "bridge_cycle_ledger.jsonl")
        )
        if (
            preparation["schema"] != "ranked_shadow_restart_preparation_v1"
            or preparation["session_id"] != session
            or preparation["original_evidence_root"] != str(root)
            or preparation["assignment"] != slot.reference()
            or preparation["runtime_authorization_effect"] != "NONE"
            or preparation["prefix_sha256"] != canonical_digest_v1(dict(marks=marks, cycles=cycles))
        ):
            raise ValueError("SHADOW_RESTART_PREPARATION_CHANGED")
        pending = preparation["pending_market_sequence"]
        report = verify_ranked_first_hit_replay_v1(
            root, replay, slot, session, len(cycles), pending_mark=pending is not None
        )
        if preparation["first_hit"] != report["receipt"] or pending != report.get(
            "pending_market_sequence"
        ):
            raise ValueError("SHADOW_RESTART_PREPARATION_CHANGED")
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ranked-slot-config", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--replay-evidence-root", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        report = verify_prepared_replay(
            args.ranked_slot_config, args.evidence_root, args.replay_evidence_root
        )
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Shadow restart replay stopped: {exc}\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
