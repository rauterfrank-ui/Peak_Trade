"""Exercise both offline writers against an isolated checkout."""

import os
from pathlib import Path

import pytest

from src.meta.learning_loop import learning_output_v1 as outputs
from src.meta.learning_loop.emitter import emit_learning_snippet
from src.meta.learning_loop.manifest_bridge_v1 import (
    build_config_patch_manifest_v1_from_learning_input,
    write_config_patch_manifest_v1_atomic,
)
from tests.meta.test_learning_manifest_bridge_v1 import FIXED_NOW, MANIFEST_ID, LINEAGE_ID


def _write(kind, path, value=1):
    if kind == "learning_snippets":
        return emit_learning_snippet({"new_value": value}, out_path=path)
    manifest = build_config_patch_manifest_v1_from_learning_input(
        {"patches": []},
        manifest_id=MANIFEST_ID,
        lineage_manifest_ref=LINEAGE_ID,
        generated_at=FIXED_NOW,
        generated_by=f"test-case-{value}",
    )
    return write_config_patch_manifest_v1_atomic(manifest, path)


@pytest.fixture(params=["learning_snippets", "learning_manifests"])
def kind(request):
    return request.param


@pytest.mark.parametrize(
    "target",
    [
        "config/live_overrides/auto.toml",
        "config/profile.json",
        "runtime/state.json",
        "../outside.json",
    ],
)
def test_foreign_target_unchanged(tmp_path, kind, target, monkeypatch):
    base = tmp_path / "checkout"
    base.mkdir()
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", base)
    path = base / target
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"untouched")
    with pytest.raises(ValueError):
        _write(kind, path)
    assert path.read_bytes() == b"untouched"


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", root)
    monkeypatch.chdir(root)
    return root


def test_identical_retries_and_changed_content(checkout, kind):
    target = checkout / "reports" / kind / "study" / "one.json"
    assert _write(kind, target) == target
    before = target.read_bytes()
    info = target.stat()
    assert _write(kind, target) == target
    with pytest.raises(ValueError, match="conflict"):
        _write(kind, target, 2)
    assert os.path.samestat(info, target.stat())
    assert info.st_mtime_ns == target.stat().st_mtime_ns
    assert target.read_bytes() == before and list(target.parent.iterdir()) == [target]


def test_wrong_report_directory_and_form_are_rejected(checkout, kind):
    other = "learning_manifests" if kind == "learning_snippets" else "learning_snippets"
    for name in (
        f"{other}/case.json",
        f"{kind}/case.toml",
        f"{kind}/case.jsonl",
        f"{kind}/../case.json",
    ):
        with pytest.raises(ValueError):
            _write(kind, checkout / "reports" / name)
    assert not (checkout / "reports").exists()


@pytest.mark.parametrize("redirect", ["reports", "folder", "target", "hardlink"])
def test_redirect_cannot_modify_other_files(checkout, kind, redirect):
    outside = checkout / "config"
    outside.mkdir()
    original = outside / "one.json"
    original.write_bytes(b"untouched")
    reports = checkout / "reports"
    target = reports / kind / original.name
    if redirect == "reports":
        reports.symlink_to(outside, target_is_directory=True)
    elif redirect == "folder":
        reports.mkdir()
        target.parent.symlink_to(outside, target_is_directory=True)
    else:
        target.parent.mkdir(parents=True)
        if redirect == "target":
            target.symlink_to(original)
        else:
            target.hardlink_to(original)
    with pytest.raises(ValueError):
        _write(kind, target)
    assert original.read_bytes() == b"untouched"
    assert list(outside.iterdir()) == [original]


def test_old_temporary_name_is_never_used(checkout, kind):
    marker = checkout / "marker"
    marker.write_bytes(b"untouched")
    target = checkout / "reports" / kind / "case.json"
    target.parent.mkdir(parents=True)
    old = target.with_suffix(".json.tmp")
    old.symlink_to(marker)
    _write(kind, target)
    assert old.is_symlink() and marker.read_bytes() == b"untouched"


def test_failed_publication_cleans_only_own_file(checkout, kind, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("injected failure")

    target = checkout / "reports" / kind / "case.json"
    with monkeypatch.context() as mp:
        mp.setattr(os, "link", fail)
        with pytest.raises(ValueError, match="refused"):
            _write(kind, target)
    assert not list(target.parent.iterdir())
    assert _write(kind, target) == target


def test_concurrent_publication_cannot_be_overwritten(checkout, kind, monkeypatch):
    target = checkout / "reports" / kind / "case.json"
    link = os.link

    def publish_first(*args, **kwargs):
        target.write_bytes(b"competing writer")
        return link(*args, **kwargs)

    monkeypatch.setattr(os, "link", publish_first)
    with pytest.raises(ValueError, match="conflict"):
        _write(kind, target)
    assert target.read_bytes() == b"competing writer"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize(
    "relative",
    [
        "config/auto/example.toml",
        "runtime/example.json",
        "reports/learning_snippets/../../config/example.json",
        "reports/learning_manifests/example.jsonl",
        "reports/lineage_manifests/example.jsonl",
        "reports/lineage_refs/example.toml",
        "reports/live_promotion/other.json",
        "reports/promotion_audit/promotion_audit.jsonl",
    ],
)
def test_internal_file_publisher_rechecks_its_own_scope(checkout, relative):
    with pytest.raises(ValueError):
        outputs._publish_once(checkout / relative, b"example", allow_identical=False)
    assert not list(checkout.iterdir())


@pytest.mark.parametrize(
    "relative",
    [
        "config/auto",
        "runtime",
        "reports/learning_snippets/../other",
        "reports/live_promotion/foreign",
        "reports/promotion_audit/foreign",
    ],
)
def test_internal_directory_opener_rejects_before_creating_any_component(checkout, relative):
    with pytest.raises(ValueError):
        with outputs._directory(Path(relative)):
            pass
    assert not list(checkout.iterdir())


def test_internal_directory_opener_rejects_absolute_path(checkout, tmp_path):
    outside = tmp_path / "outside"
    with pytest.raises(ValueError):
        with outputs._directory(outside):
            pass
    assert not outside.exists()


def test_default_and_foreign_working_directory(checkout, monkeypatch):
    name = emit_learning_snippet({"new_value": 1})
    assert name == Path("reports/learning_snippets/learning_snippet.json")
    assert name.is_file()
    with pytest.raises(ValueError):
        emit_learning_snippet({}, stem="../other")
    with pytest.raises(ValueError):
        emit_learning_snippet({}, stem="other", fmt="toml")
    monkeypatch.chdir(checkout.parent)
    with pytest.raises(ValueError):
        emit_learning_snippet({})
    assert not (checkout.parent / "reports").exists()


def test_cli_refuses_to_replace_its_input(checkout, capsys):
    from scripts.run_learning_manifest_bridge_v1 import EXIT_BRIDGE_ERROR, main

    source = checkout / "reports/learning_manifests/input.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(b'{"patches":[]}')
    result = main(
        [
            "--input-path",
            str(source),
            "--output-path",
            str(source),
            "--manifest-id",
            MANIFEST_ID,
            "--lineage-manifest-ref",
            LINEAGE_ID,
        ]
    )
    assert result == EXIT_BRIDGE_ERROR
    assert "conflict" in capsys.readouterr().err
    assert source.read_bytes() == b'{"patches":[]}'


def test_identical_linked_content_is_not_accepted_as_own_evidence(checkout, kind):
    source = checkout / "reports" / kind / "source.json"
    _write(kind, source)
    target = source.with_name("redirected.json")
    target.hardlink_to(source)
    with pytest.raises(ValueError, match="conflict"):
        _write(kind, target)
    assert source.samefile(target)


def test_nested_symlink_cannot_escape_after_parent_creation(checkout, kind):
    base = checkout / "reports" / kind
    base.mkdir(parents=True)
    elsewhere = checkout / "config"
    elsewhere.mkdir()
    (base / "study").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(ValueError):
        _write(kind, base / "study" / "new" / "case.json")
    assert not list(elsewhere.iterdir())
