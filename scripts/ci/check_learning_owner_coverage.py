"""Verify the final, sole-owner CODEOWNERS rules against the sealed learning inventory."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEAL = "docs/ops/specs/OPERATING_MODE_LEARNING_SEAL_V1.json"
OWNER = "@rauterfrank-ui"
MARKER = "# Learning cycle: sole owner (last matching rules take precedence)."
DIRECTORIES = {
    ".github",
    "scripts/ci",
    "scripts/governance",
    "src/research",
    "src/meta",
    "src/evaluation",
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
    "docs/system_atlas/current_atlas.py",
    "docs/system_atlas/source/development-binding-v1.json",
    "scripts/ops/check_operating_boundaries_v1.py",
    "docs/ops/specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md",
    "docs/ops/specs/OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md",
    "docs/LEARNING_PROMOTION_LOOP_V1_ARCHITECTURE.md",
    "AGENTS.md",
    "pyproject.toml",
    "uv.lock",
    "scripts/pt",
    "scripts/pt-bootstrap",
}
# Cover both existing and newly introduced named contracts across packages.
TERMS = ("learning", "gvef", "ddo", "golden_vector", "offline_research", "ada_window")


def required_rules():
    scope = json.loads((ROOT / SEAL).read_text())["scopes"]["LEARNING"]
    directories = DIRECTORIES.union(scope["directories"])
    paths = set(scope["files"]).union(CONTROLS)
    rules = {f"/{directory}/" for directory in directories}
    rules.update(
        f"/{path}"
        for path in paths
        if not any(path.startswith(directory + "/") for directory in directories)
    )
    for term in TERMS:
        rules.update((f"*{term}*", f"*{term.upper()}*"))
    return rules


def verify():
    content = (ROOT / ".github/CODEOWNERS").read_text()
    if content.count(MARKER) != 1:
        raise ValueError("Missing or ambiguous sole-owner section")
    protected = content.split(MARKER)[1].splitlines()
    rules = set()
    for line in filter(str.strip, protected):
        pattern, *owners = line.split()
        if owners != [OWNER]:
            raise ValueError(f"Invalid learning owner for {pattern}")
        rules.add(pattern)
    missing = required_rules() - rules
    if missing:
        raise ValueError(f"Missing owner rules: {sorted(missing)}")
    print(f"Verified {len(rules)} sole-owner patterns")


if __name__ == "__main__":
    verify()
