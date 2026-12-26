"""Prepare, start or resume an independent N5-bound Paper session for LANE_5."""

import argparse
from pathlib import Path

from scripts.ops.independent_slot_selection_v1 import available_config
from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.ranked_slot_run_source_v1 import (
    current_global_run_config_v1,
    read_ranked_paper_slot_v1,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    start = commands.add_parser("start")
    resume = commands.add_parser("resume", help="Continue the original session and its window")
    resume.add_argument("--run-root", type=Path, required=True, help="Existing Paper session path")
    for cmd in (prepare, start):
        cmd.add_argument("--run-root", type=Path, required=True, help="New isolated session path")
    for name in ("topology", "ranking", "universe"):
        prepare.add_argument(f"--{name}-root", type=Path, required=True)
    start.add_argument("--duration-seconds", type=int, required=True)
    args = parser.parse_args(argv)
    root = args.run_root
    try:
        state = root.with_name(root.name + "-entry") / root.name
        inputs = root.with_name(root.name + "-inputs")
        require_nonlive_write_paths_v1(root, inputs, state.parent)
        profile = state / "slot-gebunden.json"
        if args.command == "resume":
            paper._isolated_root(root)
            return paper.main(
                ["resume", "--run-root", str(root), "--slot-config", str(profile)],
                standalone_lane="LANE_5",
            )
        paper._new_root(root)
        if inputs.exists():
            raise ValueError("SLOT5_PAPER_SESSION_ALREADY_OBSERVED")
        if args.command == "start":
            # Only the binding producer's original output for this session is admissible.
            return paper.main(
                [
                    "run",
                    "--run-root",
                    str(root),
                    "--slot-config",
                    str(profile),
                    "--card-cap24-evidence-root",
                    str(state / "cap24" / "LANE_5"),
                    "--duration-seconds",
                    str(args.duration_seconds),
                ],
                standalone_lane="LANE_5",
            )

        roots = {
            f"{name}_root": getattr(args, f"{name}_root").resolve(strict=True)
            for name in ("topology", "ranking", "universe")
        }
        if any(
            out.is_relative_to(src) or src.is_relative_to(out)
            for out in (root, inputs, state.parent)
            for src in roots.values()
        ):
            raise ValueError("SLOT5_PAPER_N5_SOURCE_OVERLAP")
        cfg = current_global_run_config_v1(
            dict(
                lane="LANE_5",
                surface="PAPER_EXCHANGE",
                authority="NONE",
                session_id=root.name,
                independent_slot5_session=root.name,
            ),
            **roots,
            revision=inspect_code_provenance_v1(paper.REPO).git_sha,
        )
        cfg = available_config(cfg)
        assignment, slot = read_ranked_paper_slot_v1(cfg)
        cfg["paper_entry_admission"] = dict(
            occupancy=assignment.reference(),
            selection_root=str(assignment.selection_root),
            selection_digest=assignment.selection.integrity_digest,
            ranking_root=str(roots["ranking_root"]),
            universe_root=str(roots["universe_root"]),
        )
        profile = entry.bind_paper_entry(
            cfg, assignment, slot, target=root, state=state, binding_state=state
        )
        print(profile)
        return 0
    except (OSError, KeyError, ValueError, TypeError, RuntimeError) as exc:
        parser.exit(2, f"Slot 5 Paper: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
