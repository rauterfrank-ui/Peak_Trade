"""Start one ranked Slot 4 Shadow observation in a new session directory."""

import argparse
import os
import subprocess
from pathlib import Path
from time import time

from scripts.ops.independent_slot_selection_v1 import available_config
from scripts.ops.offline_schedule_case_v1 import session_lease
from scripts.ops import prepared_five_slot_run_v1 as runner
from src.ops.shadow_slot4_market_binding_v1 import valid_session
from scripts.ops.ranked_start_companion_v1 import RankedStartCompanion
from scripts.ops.run_i17_shadow_learning_companion_v1 import REAL_NETWORK_ENV
from scripts.ops.run_zkp_lane1_paper_v1 import _new_root
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.ranked_slot_run_source_v1 import (
    current_global_run_config_v1,
    read_ranked_run_slot_v1,
)
from src.ops.ranked_shadow_entry_selection_v1 import inspect_ranked_shadow_entry_selection_v1


def start(
    root,
    sources,
    *,
    duration,
    operator,
    approval,
    with_restart=False,
    expected_config_digest=None,
    websocket=False,
    funding_websocket=False,
):
    if (websocket or funding_websocket) and with_restart:
        # The restart journal only reproduces HTTP input, never a socket snapshot.
        raise ValueError("SLOT4_WS_RESTART_REPLAY_UNSUPPORTED")
    if websocket:
        from src.ops.ranked_shadow_ws_v1 import require_ws_environment

        require_ws_environment()
    _new_root(root)
    if not valid_session(root.name):
        raise ValueError("SLOT4_MARKET_SESSION_INVALID")
    runner.require_nonlive_write_paths_v1(root)
    if any(root.is_relative_to(path) or path.is_relative_to(root) for path in sources.values()):
        raise ValueError("SLOT4_SHADOW_N5_SOURCE_OVERLAP")
    code = runner.inspect_code_provenance_v1(runner.REPO)
    runner.require(code.working_tree_status == "CLEAN", "SLOT4_CLEAN_REVISION_REQUIRED")
    cfg = current_global_run_config_v1(
        dict(lane="LANE_4", surface="SHADOW", authority="NONE", session_id=root.name),
        revision=code.git_sha,
        **sources,
    )
    cfg = available_config(cfg, now=time())
    if expected_config_digest is not None and canonical_digest_v1(cfg) != expected_config_digest:
        raise ValueError("SLOT4_SCHEDULED_PUBLICATION_CHANGED")
    assignment = read_ranked_run_slot_v1(cfg)
    now = time()
    assignment.require_current_v1(now)
    assignment.require_current_v1(now + duration)
    cfg["shadow_entry_admission"] = dict(
        occupancy=assignment.reference(),
        selection_digest=assignment.selection.integrity_digest,
        selection_root=str(assignment.selection_root),
        ranking_root=str(sources["ranking_root"]),
        universe_root=str(sources["universe_root"]),
    )
    cfg["slot4_position_binding"] = dict(session_id=root.name, assignment=assignment.reference())
    runner.require(
        read_ranked_run_slot_v1(cfg).prepared_slot4_session == root.name,
        "SLOT4_PREPARED_POSITION_BINDING_MISMATCH",
    )
    with session_lease(4, cfg["native_instrument_id"], root) as lease:
        return _observe(
            root,
            cfg,
            code,
            duration,
            operator,
            approval,
            with_restart,
            websocket,
            funding_websocket,
            lease,
        )


def _observe(
    root, cfg, code, duration, operator, approval, with_restart, websocket, funding_websocket, lease
):
    root.mkdir(mode=0o700)
    profile = root / "slot-gebunden.json"
    immutable_json_v1(profile, cfg)
    check = inspect_ranked_shadow_entry_selection_v1(profile, now=time())
    runner.require(check["blockers"] == ["SHADOW_ENTRY_CAP24_MISSING"], str(check["blockers"]))
    evidence = root / "sources" / "shadow" / root.name / "evidence"
    evidence.parent.mkdir(parents=True)
    auth = root / "authorization"
    args = {
        "--ranked-slot-config": str(profile),
        "--expected-repository-sha": code.git_sha,
        "--evidence-root": str(evidence),
        "--preregistration": str(auth / "preregistration.json"),
        "--operator-go": str(auth / "operator_go.json"),
        "--authorization-artifact": str(auth / "authorization_artifact.json"),
        "--confirm-token-file": str(auth / "confirm-token"),
        "--fingerprint-ledger": str(auth / "fingerprints.jsonl"),
    }
    if not with_restart:
        args["--slot4-market-worker"] = None
    if funding_websocket:
        args["--slot4-funding-websocket"] = None
    if websocket:
        args["--slot4-websocket"] = None
    slot = dict(
        duration_seconds=duration,
        producer=dict(
            module=runner.MODULES["SHADOW"],
            mode="observe",
            arguments=args,
        ),
    )
    companion = RankedStartCompanion(root, operator, approval)
    plan = dict(repository_sha=code.git_sha)
    if with_restart:
        from uuid import uuid4
        from src.ops.ranked_shadow_slot4_scope_recovery_v1 import successor_profile

        # Issue a distinct one-use successor first. Only the original observer is dispatched.
        post = root / "successor"
        post.mkdir(mode=0o700)
        post_config = successor_profile(cfg, "slot4-" + uuid4().hex)
        post_profile = post / "slot-gebunden.json"
        immutable_json_v1(post_profile, post_config)
        post_args = dict(args)
        post_args["--ranked-slot-config"] = str(post_profile)
        post_args["--evidence-root"] = str(post / "evidence")
        post_slot = dict(slot, producer=dict(slot["producer"], arguments=post_args))
        issued = companion.authorize_shadow(plan, post_slot, post_config, post_profile, post)
        args["--restart-authorization"] = issued["arguments"]["--authorization-artifact"]
        args["--restart-confirm-token-file"] = issued["arguments"]["--confirm-token-file"]
    producer = companion.authorize_shadow(plan, slot, cfg, profile, root)
    immutable_json_v1(root / "producer-gebunden.json", producer)
    assignment = read_ranked_run_slot_v1(cfg)
    now = time()
    assignment.require_current_v1(now)
    assignment.require_current_v1(now + duration)
    return subprocess.run(
        runner.command(producer["module"], producer["arguments"], producer["mode"]),
        cwd=runner.REPO,
        env={**os.environ, "GIT_WORK_TREE": str(runner.REPO), REAL_NETWORK_ENV: "1"},
        pass_fds=(lease,),
        check=False,
    ).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", required=True, type=Path)
    for name in ("topology", "ranking", "universe"):
        parser.add_argument(f"--{name}-root", required=True, type=Path)
    parser.add_argument("--duration-seconds", required=True, type=int)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument(
        "--with-restart",
        action="store_true",
        help="Preauthorize one automatic recovery of a booked Slot 4 Shadow position within the original time limit.",
    )
    parser.add_argument(
        "--websocket",
        action="store_true",
        help="Nur Shadow 4 über öffentliche Mark-, Buch-, Index- und Tickerkanäle",
    )
    parser.add_argument(
        "--slot4-funding-websocket",
        action="store_true",
        help="Öffentliches WebSocket-Funding ab Bereitschaft des Shadow-4-Workers",
    )
    parser.add_argument("--expected-config-digest")
    args = parser.parse_args(argv)
    try:
        sources = {
            key: getattr(args, key).resolve(strict=True)
            for key in ("topology_root", "ranking_root", "universe_root")
        }
        return start(
            args.run_root,
            sources,
            duration=args.duration_seconds,
            operator=args.operator,
            approval=args.freigabe_identitaet,
            with_restart=args.with_restart,
            websocket=args.websocket,
            funding_websocket=args.slot4_funding_websocket,
            expected_config_digest=args.expected_config_digest,
        )
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"Slot 4 Shadow: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
