"""Classify a PR against the Live and Learning inventories on its trusted base."""

import argparse
import fnmatch
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEAL = "docs/ops/specs/OPERATING_MODE_LEARNING_SEAL_V1.json"
N1 = "docs/ops/specs/N1_DOUBLE_PLAY_RUNTIME_SEAL_V1.json"
ATLAS = "docs/system_atlas/source/development-binding-v1.json"
# GitHub enforces these paths independently of the workflow being reviewed.
OWNERS = ("/.github/", "/scripts/ci/check_learning_owner_coverage.py")
DIRECTORIES = {
    "src/live",
    "src/execution",
    "src/risk",
    "src/governance",
    "src/research",
    "src/meta",
    "src/evaluation",
    "scripts/ci",
    "scripts/governance",
    "tests/learning",
    "tests/experiments",
    "tests/evaluation",
    "docs/runbooks/canonical",
    "research/ada_window",
    "config/research",
    "docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04",
}
CONTROLS = {
    SEAL,
    N1,
    "docs/system_atlas/current_atlas.py",
    "docs/system_atlas/policy_projection.py",
    "docs/ops/specs/PR_7437_SOURCE_TRANSITION_V1.json",
    "scripts/ops/check_operating_boundaries_v1.py",
    "scripts/ops/check_n1_double_play_runtime_seal_v1.py",
    "docs/ops/specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md",
    "docs/ops/specs/N1_DOUBLE_PLAY_RUNTIME_SEAL_V1.md",
    "docs/ops/specs/OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md",
    "docs/LEARNING_PROMOTION_LOOP_V1_ARCHITECTURE.md",
    "AGENTS.md",
    "pyproject.toml",
    "uv.lock",
    "scripts/pt",
    "scripts/pt-bootstrap",
}
# Dedicated Slot 2 sources at the protected GitHub baseline. Compare Git tree entries
# to cover executable bits, symlinks, deletions and renames as well as file contents.
SLOT2_BASELINE = "e303584e52c3320dd27b75b4410fab9febf57137"
SLOT2_TEST = "tests/ops/test_slot2_paper_v1.py"
# PR 7649 adds post-funding WAIT and exact book-turnover assertions. Accept
# only this additional regular-file tree entry, never arbitrary test drift.
SLOT2_TEST_ENTRY = f"100644 blob 86fea06868fe86fb2c00549a8f45204f8039c4ba\t{SLOT2_TEST}\0".encode()
# PR 7705 also checks exact turnover on the opening fill before both funding events.
SLOT2_OPENING_TEST_ENTRY = (
    f"100644 blob 13661c82a923b126b80327936faa89e9a5722f52\t{SLOT2_TEST}\0".encode()
)
# PR 7715 isolates the historical booking comparison. Pin the test and
# the fixture it imports together, including both file modes.
SLOT2_COMPARISON_TEST_ENTRY = (
    f"100644 blob c79ed70a8b3206cb08c7702796b2d4ae23293d3a\t{SLOT2_TEST}\0".encode()
)
SLOT2_COMPARISON_FIXTURE = "tests/ops/_historical_slot_survival_v1.py"
SLOT2_COMPARISON_FIXTURE_ENTRY = (
    f"100644 blob 2ab533ec73f12e60aec0ee7ede636c7bc167ce1d\t{SLOT2_COMPARISON_FIXTURE}\0".encode()
)
# E4 (#7804): the same test, the measured-replay fixture and its exact
# replay source. This only admits the comparison to personal owner review.
SLOT2_E4_FIXTURE_ENTRY = (
    f"100644 blob 621f882c9565481b79638ae869d44533909615fb\t{SLOT2_COMPARISON_FIXTURE}\0".encode()
)
SLOT2_E4_REPLAY = "src/trading/master_v2/integrated_offline_trading_logic_replay_v1.py"
SLOT2_E4_REPLAY_ENTRY = (
    f"100644 blob f3a0f60a67ee8832f8fb5bebe39bdf659758b3c7\t{SLOT2_E4_REPLAY}\0".encode()
)
SLOT2_FROZEN = (
    "scripts/ops/slot2_paper_v1.py",
    "src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_funding_v1.py",
    SLOT2_TEST,
)
SLOT2_SHARED_FILES = {
    "docs/ops/runbooks/UP_PAPER_MEASUREMENT_V1.md",
    "scripts/ops/prepare_ranked_paper_entry_v1.py",
    "scripts/ops/publish_n5_retained_generation_v1.py",
    "scripts/ops/run_zkp_lane1_paper_v1.py",
    "src/ops/mf_membership_context_artifact_contract_v1.py",
    "src/ops/ranked_slot_run_source_v1.py",
}
SLOT2_SHARED_DIRECTORIES = {
    "src/ops/bounded_peaktrade_system_composition_v1",
    "src/ops/current_mf_n5_ranking_domain_occupied_lane_cap23_n1_produce_join_v1",
    "src/ops/current_mf_n5_durable_lane_assignment_persistence_v1",
    "src/ops/current_mf_n5_isolated_lane_instance_topology_v1",
    "src/ops/governed_futures_universe_producer_v1",
    "src/ops/productive_futures_ranking_producer_v1",
    "src/ops/single_selected_future_policy_v1",
    "src/ops/single_selected_future_runtime_binding_v1",
    "src/ops/exit_policy_producer_binding_v1",
    "src/ops/productive_futures_accounting_runtime_binding_v1",
    "src/trading/master_v2",
}
TERMS = ("learning", "gvef", "ddo", "golden_vector", "offline_research", "ada_window")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def read(revision, path):
    return json.loads(git("show", f"{revision}:{path}"))


def protected_paths(base):
    scopes = read(base, SEAL)["scopes"]
    paths = CONTROLS | SLOT2_SHARED_FILES
    directories = DIRECTORIES | SLOT2_SHARED_DIRECTORIES | {".github"}
    for scope in (scopes["LIVE"], scopes["LEARNING"], read(base, N1)):
        paths.update(scope["files"])
        directories.update(scope["directories"])
    return paths, directories


def protected(path, files, directories):
    return (
        path in files
        or any(parent.as_posix() in directories for parent in Path(path).parents)
        or any(term in path.lower() for term in TERMS)
        or any(fnmatch.fnmatchcase(path, rule.lstrip("/")) for rule in OWNERS)
    )


def only_companion_hashes(base, head, changes):
    """Allow only hash rows for unprotected files actually changed by this PR."""
    before, after = read(base, ATLAS), read(head, ATLAS)
    old_rows, new_rows = before.pop("files"), after.pop("files")
    if before != after:
        return False

    def indexed(rows):
        result = {row["path"]: row for row in rows}
        if len(result) != len(rows):
            raise ValueError("Duplicate Atlas path")
        return result

    old, new = indexed(old_rows), indexed(new_rows)
    for path in old.keys() | new.keys():
        if old.get(path) == new.get(path):
            continue
        if path not in changes or path == ATLAS or path not in new:
            return False
        previous = old.get(path, {"path": path, "before_sha256": None})
        expected = dict(previous, sha256=hashlib.sha256(git("show", f"{head}:{path}")).hexdigest())
        if new[path] != expected:
            return False
    return True


def needs_review(base, head):
    drift = git("diff", "--no-renames", "--name-only", SLOT2_BASELINE, head, "--", *SLOT2_FROZEN)
    if drift:
        entry = git("ls-tree", "-z", head, "--", SLOT2_TEST)
        fixture = git("ls-tree", "-z", head, "--", SLOT2_COMPARISON_FIXTURE)
        comparison = entry == SLOT2_COMPARISON_TEST_ENTRY and (
            fixture == SLOT2_COMPARISON_FIXTURE_ENTRY
            or (
                fixture == SLOT2_E4_FIXTURE_ENTRY
                and git("ls-tree", "-z", head, "--", SLOT2_E4_REPLAY) == SLOT2_E4_REPLAY_ENTRY
            )
        )
        if drift != f"{SLOT2_TEST}\n".encode() or not (
            entry in (SLOT2_TEST_ENTRY, SLOT2_OPENING_TEST_ENTRY) or comparison
        ):
            raise ValueError("Slot 2 Paper freeze: " + drift.decode().strip())
    ancestor = git("merge-base", base, head).decode().strip()
    raw = git("diff", "--no-renames", "--name-only", "-z", ancestor, head)
    changes = {name.decode() for name in raw.split(b"\0") if name}
    if SLOT2_TEST in changes:
        return True
    files, directories = protected_paths(base)
    if any(protected(path, files, directories) for path in changes - {ATLAS}):
        return True
    return ATLAS in changes and not only_companion_hashes(ancestor, head, changes)


def verify():
    lines = (ROOT / ".github/CODEOWNERS").read_text().splitlines()
    rules = [line.split() for line in lines if line.strip() and not line.startswith("#")]
    if rules != [[path, "@rauterfrank-ui"] for path in OWNERS]:
        raise ValueError("Owner gate controls must require Frank's review")
    protected_paths("HEAD")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", nargs=2, metavar=("BASE", "HEAD"))
    args = parser.parse_args()
    if args.compare:
        print("true" if needs_review(*args.compare) else "false")
    else:
        verify()
