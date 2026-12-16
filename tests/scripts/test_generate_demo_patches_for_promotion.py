"""Keep the optional legacy demo producer inside the learning report boundary."""

import json
import sys
from pathlib import Path

import pytest

from scripts import generate_demo_patches_for_promotion as demo
from scripts import run_promotion_proposal_cycle as cycle

DEFAULT = Path("reports/learning_snippets/demo_patches_for_promotion.json")


@pytest.fixture(autouse=True)
def checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", tmp_path)


def run_demo(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["generate_demo_patches_for_promotion.py", *args])
    demo.main()


@pytest.mark.parametrize(
    "target",
    [
        "config/live_overrides/auto.toml",
        "runtime/state.json",
        "reports/learning_snippets/not_json.toml",
        "reports/learning_manifests/demo.json",
    ],
)
def test_demo_refuses_other_destinations(monkeypatch, target):
    path = Path(target)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"untouched")
    with pytest.raises(SystemExit) as exc:
        run_demo(monkeypatch, "--output", target)
    assert exc.value.code
    assert path.read_bytes() == b"untouched"


def test_demo_refuses_foreign_working_directory(monkeypatch, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    with pytest.raises(SystemExit):
        run_demo(monkeypatch)
    assert not Path("reports").exists()


@pytest.mark.parametrize("redirect", ["parent", "link", "hardlink", "occupied"])
def test_demo_does_not_replace_existing_files(monkeypatch, tmp_path, redirect):
    protected = tmp_path / "config" / DEFAULT.name
    protected.parent.mkdir()
    protected.write_bytes(b"original")
    if redirect == "parent":
        DEFAULT.parent.parent.mkdir()
        DEFAULT.parent.symlink_to(protected.parent, target_is_directory=True)
    else:
        DEFAULT.parent.mkdir(parents=True)
        if redirect == "link":
            DEFAULT.symlink_to(protected)
        elif redirect == "hardlink":
            DEFAULT.hardlink_to(protected)
        else:
            DEFAULT.write_bytes(b"original")
    with pytest.raises(SystemExit):
        run_demo(monkeypatch)
    assert protected.read_bytes() == DEFAULT.read_bytes() == b"original"


def test_demo_preserves_raw_format_and_requires_explicit_reader(monkeypatch):
    patches = demo.build_demo_patches(variant="diverse", base_confidence=0.85)
    monkeypatch.setattr(demo, "build_demo_patches", lambda **kwargs: patches)
    run_demo(monkeypatch)
    original = DEFAULT.stat()
    run_demo(monkeypatch)
    assert DEFAULT.stat().st_mtime_ns == original.st_mtime_ns
    data = json.loads(DEFAULT.read_bytes())
    assert [row["id"] for row in data] == [p.id for p in patches]
    assert cycle._load_patches_for_promotion(promotion_input_manifest=None).patches == []
    loaded = cycle._load_patches_for_promotion(
        promotion_input_manifest=None, non_canonical_demo_legacy_patches=True
    )
    assert loaded.patches == patches
    assert loaded.input_references is None
