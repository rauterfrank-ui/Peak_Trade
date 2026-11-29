#!/usr/bin/env python3
"""Protect the recorded Live, Test and Learning source boundaries offline."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

MANIFEST = "docs/ops/specs/OPERATING_MODE_LEARNING_SEAL_V1.json"
POLICY = "docs/ops/specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md"
CHECKER = "scripts/ops/check_operating_boundaries_v1.py"
WORKFLOW = ".github/workflows/lint_gate.yml"
LINT_STEP = "      - name: Verify Live Test and Learning source boundaries"
CONTROLS = (MANIFEST, POLICY, CHECKER)
SCOPES = {"LIVE", "TEST", "LEARNING"}

# Read by the verifier loaded from the protected target revision. Both regular
# files must move together. The successor manifest changes only the three
# existing scope entries for the first-fill source.
FIRST_FILL_TRANSITION = {
    "src/ops/offline_first_entry_position_v2.py": (
        "323d7ed5fa6ddcb3c43f8490159d13f12142ca06d10fbd747ea90d8ea3cfb32a",
        "f1145bb9b77d89c5e9436dcdbe306e9cf1359695f1fc1aa8b7f7d2f3c1238b42",
    ),
    MANIFEST: (
        "e6cc5533f222818acbad7150ff0da9a907acb6cacce404b333c5ea73ea34c47f",
        "8dbb422161151ad48484698f61e61ad26a61f65872a13710acf2e139fe97c0a5",
    ),
}


def _git(root, *args):
    return subprocess.check_output(
        ["git", "--work-tree=" + str(root), "--literal-pathspecs", *args], cwd=root
    )


def _path(value):
    if not isinstance(value, str):
        return False
    path = PurePosixPath(value)
    return (
        bool(path.parts)
        and not path.is_absolute()
        and ".." not in path.parts
        and path.as_posix() == value
    )


def _manifest(raw):
    data = json.loads(raw)
    if (
        data.get("schema") != "peaktrade.operating_mode_learning_seal.v1"
        or data.get("runtime_authorization_effect") != "NONE"
        or data.get("claim_scope") != "SOURCE_BASELINE_AND_STATIC_DEPENDENCIES"
        or not re.fullmatch(r"[0-9a-f]{40}", data.get("source_commit", ""))
        or set(data.get("scopes", {})) != SCOPES
    ):
        raise ValueError("INVALID_OPERATING_BOUNDARY_MANIFEST")
    for name, scope in data["scopes"].items():
        if not scope.get("files") or not isinstance(scope.get("directories"), list):
            raise ValueError("EMPTY_OPERATING_BOUNDARY:" + name)
        if not all(_path(p) for p in scope["directories"]):
            raise ValueError("INVALID_OPERATING_DIRECTORY:" + name)
        for path, digest in scope["files"].items():
            if not _path(path) or (
                digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest)
            ):
                raise ValueError("INVALID_OPERATING_FILE:" + name)
    return data


def verify_content(root):
    manifest = _manifest((root / MANIFEST).read_bytes())
    errors = []
    for name, scope in manifest["scopes"].items():
        for rel, expected in scope["files"].items():
            path = root / rel
            if expected is None:
                if path.exists() or path.is_symlink():
                    errors.append(f"{name}: added package initializer: {rel}")
            elif path.resolve() != path or not path.is_file():
                errors.append(f"{name}: missing or redirected source: {rel}")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                errors.append(f"{name}: source changed: {rel}")
        for directory in scope["directories"]:
            for path in (root / directory).rglob("*.py"):
                if path.relative_to(root).as_posix() not in scope["files"]:
                    errors.append(
                        f"{name}: new source in protected package: {path.relative_to(root)}"
                    )
    return errors


def _lint_step(raw):
    lines = raw.decode().splitlines()
    if lines.count(LINT_STEP) != 1:
        return ()
    start = lines.index(LINT_STEP)
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("      - ")),
        len(lines),
    )
    return tuple(lines[start:end])


def _matches_first_fill_transition(root, commit):
    for path, (previous, successor) in FIRST_FILL_TRANSITION.items():
        candidate = root / path
        if candidate.resolve() != candidate or not candidate.is_file():
            return False
        if (
            candidate.stat().st_mode & 0o111
            or hashlib.sha256(candidate.read_bytes()).hexdigest() != successor
        ):
            return False
        if not _git(root, "ls-tree", commit, "--", path).startswith(b"100644 blob "):
            return False
        if hashlib.sha256(_git(root, "show", f"{commit}:{path}")).hexdigest() != previous:
            return False
    return True


def verify_base(root, base):
    commit = _git(root, "rev-parse", "--verify", base + "^{commit}").decode().strip()
    if not _git(root, "ls-tree", commit, "--", MANIFEST):
        errors = verify_content(root)
        if not _lint_step((root / WORKFLOW).read_bytes()):
            errors.append("MISSING_REQUIRED_LINT_STEP")
        return errors
    manifest = _manifest(_git(root, "show", f"{commit}:{MANIFEST}"))
    paths = set(CONTROLS)
    for scope in manifest["scopes"].values():
        paths.update(scope["files"])
        paths.update(scope["directories"])
    changed = _git(root, "diff", "--name-only", "--no-renames", "-z", commit, "--", *sorted(paths))
    changed_paths = {raw.decode() for raw in changed.split(b"\0") if raw}
    if FIRST_FILL_TRANSITION.keys() <= changed_paths and _matches_first_fill_transition(
        root, commit
    ):
        changed_paths.difference_update(FIRST_FILL_TRANSITION)
    errors = []
    for path in sorted(changed_paths):
        owners = [
            name
            for name, scope in manifest["scopes"].items()
            if path in scope["files"] or any(path.startswith(d + "/") for d in scope["directories"])
        ]
        errors.append(f"PROTECTED_CHANGE [{','.join(owners) or 'BOUNDARY_CONTROL'}]: {path}")
    # Also catch untracked files and filesystem redirection before local publication.
    errors.extend(verify_content(root))
    previous_step = _lint_step(_git(root, "show", f"{commit}:{WORKFLOW}"))
    workflow = root / WORKFLOW
    if (
        not workflow.is_file()
        or not previous_step
        or _lint_step(workflow.read_bytes()) != previous_step
    ):
        errors.append("PROTECTED_BOUNDARY_LINT_STEP: " + WORKFLOW)
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--base")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        errors = verify_base(root, args.base) if args.base else verify_content(root)
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        errors = [str(exc)]
    if errors:
        print("OPERATING_MODE_LEARNING_SEAL_V1=FAIL")
        print("\n".join(errors))
        return 1
    print("OPERATING_MODE_LEARNING_SEAL_V1=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
