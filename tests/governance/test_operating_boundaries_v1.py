"""Attempts to cross or rewrite a protected source boundary fail closed."""

import hashlib
import json
import os
import subprocess

import pytest

from scripts.ops import check_operating_boundaries_v1 as boundary


@pytest.fixture
def sealed(tmp_path):
    def write(path, body):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)

    def git(*args):
        env = dict(os.environ)
        for key in ("GIT_WORK_TREE", "GIT_DIR", "GIT_INDEX_FILE"):
            env.pop(key, None)
        return subprocess.check_output(
            ["git", *args],
            cwd=tmp_path,
            env=env,
            text=True,
        ).strip()

    git("init", "-q")
    scopes = {}
    shared = "src/shared.py"
    write(shared, "parameter = 1\n")
    for name in sorted(boundary.SCOPES):
        directory = "src/" + name.lower()
        file = directory + "/owner.py"
        write(file, "authority = 'original_owner'\n")
        scopes[name] = {
            "directories": [directory],
            "files": {
                file: hashlib.sha256((tmp_path / file).read_bytes()).hexdigest(),
                shared: hashlib.sha256((tmp_path / shared).read_bytes()).hexdigest(),
                directory + "/__init__.py": None,
            },
        }
    manifest = dict(
        schema="peaktrade.operating_mode_learning_seal.v1",
        runtime_authorization_effect="NONE",
        claim_scope="SOURCE_BASELINE_AND_STATIC_DEPENDENCIES",
        source_commit="a" * 40,
        scopes=scopes,
    )
    write(boundary.MANIFEST, json.dumps(manifest))
    for path in (boundary.CHECKER, boundary.POLICY, boundary.WORKFLOW):
        write(path, "original control\n")
    write(boundary.WORKFLOW, boundary.LINT_STEP + "\n        run: original checker\n")
    git("add", ".")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.test",
        "commit",
        "-qm",
        "baseline",
    )
    return tmp_path, write, git, manifest


def test_unrelated_work_preserves_all_three_scopes(sealed):
    root, write, _, _ = sealed
    write("src/other/feature.py", "feature = 1\n")
    assert boundary.verify_content(root) == boundary.verify_base(root, "HEAD") == []


@pytest.fixture
def first_fill_transition(sealed, monkeypatch):
    root, write, git, manifest = sealed
    source = "src/shared.py"
    original = (root / source).read_bytes()
    old_manifest = (root / boundary.MANIFEST).read_bytes()
    successor = b"parameter = 2\n"
    for scope in manifest["scopes"].values():
        scope["files"][source] = hashlib.sha256(successor).hexdigest()
    new_manifest = json.dumps(manifest).encode()
    transition = {
        source: (original, successor),
        boundary.MANIFEST: (old_manifest, new_manifest),
    }
    monkeypatch.setattr(
        boundary,
        "FIRST_FILL_TRANSITION",
        {
            path: (hashlib.sha256(old).hexdigest(), hashlib.sha256(new).hexdigest())
            for path, (old, new) in transition.items()
        },
    )
    for path, (_, new) in transition.items():
        (root / path).write_bytes(new)
    return root, write, git, transition


def test_exact_first_fill_transition_still_protects_other_files(first_fill_transition):
    root, write, _, _ = first_fill_transition
    assert boundary.verify_base(root, "HEAD") == []
    write(boundary.CHECKER, "changed control\n")
    assert boundary.verify_base(root, "HEAD") == [
        f"PROTECTED_CHANGE [BOUNDARY_CONTROL]: {boundary.CHECKER}"
    ]


@pytest.mark.parametrize("path", ["src/shared.py", boundary.MANIFEST])
def test_first_fill_transition_requires_exact_pair(first_fill_transition, path):
    root, _, _, transition = first_fill_transition
    target = root / path
    old, new = transition[path]
    for content in (old, new + b" "):
        target.write_bytes(content)
        assert boundary.verify_base(root, "HEAD")
    target.write_bytes(new)
    target.chmod(0o755)
    assert boundary.verify_base(root, "HEAD")


def test_first_fill_transition_cannot_be_reversed(first_fill_transition):
    root, _, git, transition = first_fill_transition
    git("add", ".")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.test",
        "commit",
        "-qm",
        "adopt reviewed source and manifest",
    )
    assert boundary.verify_base(root, "HEAD") == []
    for path, (old, _) in transition.items():
        (root / path).write_bytes(old)
    assert boundary.verify_base(root, "HEAD")


def test_explicit_checkout_does_not_inherit_a_foreign_worktree(sealed, monkeypatch, tmp_path):
    root, _, _, _ = sealed
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    monkeypatch.setenv("GIT_WORK_TREE", str(foreign))
    assert boundary.verify_base(root, "HEAD") == []


@pytest.mark.parametrize("scope", sorted(boundary.SCOPES))
def test_resealed_semantic_change_cannot_replace_trusted_baseline(sealed, scope):
    root, write, _, manifest = sealed
    path = "src/" + scope.lower() + "/owner.py"
    write(path, "authority = 'foreign_owner'\n")
    assert boundary.verify_content(root)
    manifest["scopes"][scope]["files"][path] = hashlib.sha256(
        (root / path).read_bytes()
    ).hexdigest()
    write(boundary.MANIFEST, json.dumps(manifest))
    assert boundary.verify_content(root) == []
    errors = boundary.verify_base(root, "HEAD")
    assert any(scope in error and path in error for error in errors)
    assert any(boundary.MANIFEST in error for error in errors)


def test_common_core_change_reports_every_affected_scope(sealed):
    root, write, _, _ = sealed
    write("src/shared.py", "parameter = 2\n")
    errors = boundary.verify_base(root, "HEAD")
    assert any(
        all(name in error for name in boundary.SCOPES) and "src/shared.py" in error
        for error in errors
    )


@pytest.mark.parametrize("path", ["src/test/new_adapter.py", "src/test/__init__.py"])
def test_new_test_code_cannot_enter_a_protected_package(sealed, path):
    root, write, _, _ = sealed
    write(path, "replacement = True\n")
    assert boundary.verify_content(root)
    assert boundary.verify_base(root, "HEAD")


@pytest.mark.parametrize("path", boundary.CONTROLS)
def test_boundary_controls_are_protected_by_the_target_commit(sealed, path):
    root, write, git, _ = sealed
    if path == boundary.MANIFEST:
        data = json.loads((root / path).read_bytes())
        data["scopes"]["LIVE"]["files"].pop("src/shared.py")
        write(path, json.dumps(data))
    else:
        write(path, "disabled\n")
    git("add", ".")
    assert any(path in error for error in boundary.verify_base(root, "HEAD"))


def test_lint_integration_cannot_be_removed_or_changed(sealed):
    root, write, _, _ = sealed
    write(boundary.WORKFLOW, boundary.LINT_STEP + "\n        run: true\n")
    assert any("PROTECTED_BOUNDARY_LINT_STEP" in e for e in boundary.verify_base(root, "HEAD"))


def test_unrelated_lint_step_can_change(sealed):
    root, write, _, _ = sealed
    original = (root / boundary.WORKFLOW).read_text()
    write(boundary.WORKFLOW, "      - name: Other work\n        run: check\n" + original)
    assert boundary.verify_base(root, "HEAD") == []


def test_same_bytes_through_symlink_still_fail(sealed):
    root, _, _, _ = sealed
    file = root / "src/test/owner.py"
    original = file.read_bytes()
    file.unlink()
    target = root / "external.py"
    target.write_bytes(original)
    file.symlink_to(target)
    assert any("redirected" in error for error in boundary.verify_content(root))


@pytest.mark.parametrize("path", ["../escape.py", "/absolute.py", "src/../escape.py"])
def test_manifest_paths_cannot_escape_the_checkout(sealed, path):
    _, _, _, manifest = sealed
    manifest["scopes"]["LIVE"]["files"][path] = "a" * 64
    with pytest.raises(ValueError, match="INVALID_OPERATING_FILE"):
        boundary._manifest(json.dumps(manifest))
