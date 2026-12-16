"""The offline lineage writers must never replace unrelated evidence."""

import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.governance.promotion_loop.candidate_lineage_manifest_v1 import (
    LineageRef,
    LineageRefType,
    LineageRelation,
)

ROOT = Path("reports/lineage_refs")
KINDS = ["backtest", "var_suite", "comparison", "experiment"]


@pytest.fixture(params=KINDS)
def write(request, monkeypatch, tmp_path):
    kind = request.param
    module = importlib.import_module(
        f"src.governance.promotion_loop.{kind}_lineage_ref_producer_v1"
    )
    writer = getattr(module, f"write_{kind}_lineage_ref_v1_atomic")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.chdir(checkout)
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", checkout)

    def publish(path, key="original", *, strict=True):
        ref = LineageRef(
            ref_type=LineageRefType(kind),
            ref_id=key,
            relation=LineageRelation.SOURCES,
            owner_domain="research",
            required=False,
            digest="a" * 64,
        )
        return writer(ref, path, fail_closed_if_exists=strict)

    return publish


@pytest.mark.parametrize(
    "path",
    [
        "config/override.toml",
        "runtime/state.json",
        "other.json",
        ROOT / "../other.json",
        ROOT / "x.toml",
    ],
)
def test_refuses_foreign_destinations(write, path):
    with pytest.raises(ValueError):
        write(path)
    assert not Path(path).exists()


def test_refuses_a_different_checkout(write, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        write(ROOT / "one.json")
    assert not ROOT.exists()


@pytest.mark.parametrize("kind", ["parent", "file", "hardlink"])
def test_redirected_targets_are_untouched(write, tmp_path, kind):
    marker = tmp_path / "source.json"
    marker.write_bytes(b"untouched")
    ROOT.mkdir(parents=True)
    target = ROOT / "study" / marker.name
    if kind == "parent":
        target.parent.symlink_to(tmp_path, target_is_directory=True)
    else:
        target.parent.mkdir()
        if kind == "file":
            target.symlink_to(marker)
        else:
            os.link(marker, target)
    with pytest.raises((ValueError, OSError)):
        write(target, strict=False)
    assert marker.read_bytes() == b"untouched"
    assert target.samefile(marker)


def test_same_bytes_replay_requires_explicit_opt_in_and_never_replaces(write):
    target = ROOT / "one.json"
    assert write(target) == target
    before = target.stat(), target.read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        write(target)
    assert write(target, strict=False) == target
    with pytest.raises(ValueError):
        write(target, "different", strict=False)
    assert (target.stat().st_ino, target.read_bytes()) == (before[0].st_ino, before[1])
    assert list(ROOT.iterdir()) == [target]


def test_foreign_legacy_tmp_name_is_ignored(write, tmp_path):
    ROOT.mkdir(parents=True)
    marker = tmp_path / "marker"
    marker.write_bytes(b"unchanged")
    legacy = ROOT / "one.json.tmp"
    legacy.symlink_to(marker)
    written = write(ROOT / "one.json")
    assert marker.read_bytes() == b"unchanged"
    assert legacy.is_symlink() and written.is_file() and not written.is_symlink()


def test_late_collision_leaves_the_winner_untouched(write, monkeypatch):
    original = os.link
    target = ROOT / "one.json"

    def collide(*args, **kwargs):
        target.write_bytes(b"other writer")
        return original(*args, **kwargs)

    monkeypatch.setattr(os, "link", collide)
    with pytest.raises(ValueError, match="already exists"):
        write(target)
    assert target.read_bytes() == b"other writer"
    assert list(ROOT.iterdir()) == [target]


def test_competing_writers_publish_exactly_once(write):
    target = ROOT / "one.json"

    def attempt(key):
        try:
            write(target, key)
        except ValueError:
            return None
        return key

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [v for v in pool.map(attempt, ["first", "second"]) if v]
    assert len(winners) == 1
    assert winners[0] in target.read_text()
    assert list(ROOT.iterdir()) == [target]
