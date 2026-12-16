"""Tests for bounded GAP-001 rewire in run_promotion_proposal_cycle."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.meta.learning_loop.config_patch_manifest_v1 import (
    build_empty_config_patch_manifest_v1,
    compute_manifest_integrity,
    serialize_config_patch_manifest_v1,
)
from src.meta.learning_loop.models import ConfigPatch, PatchStatus


FIXED_NOW = datetime(2026, 6, 27, 12, 0, 0, tzinfo=timezone.utc)
MANIFEST_ID = "33333333-3333-4333-8333-333333333333"
LINEAGE_ID = "44444444-4444-4444-8444-444444444444"


def _load_promotion_cycle_module():
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "run_promotion_proposal_cycle.py"
    module_name = "run_promotion_proposal_cycle_under_test"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def promotion_cycle():
    return _load_promotion_cycle_module()


def _write_manifest(path: Path, *, patches: list[ConfigPatch]) -> None:
    manifest = build_empty_config_patch_manifest_v1(
        manifest_id=MANIFEST_ID,
        generated_at=FIXED_NOW,
        lineage_manifest_ref=LINEAGE_ID,
    )
    manifest.patches = patches
    manifest.integrity = compute_manifest_integrity(manifest)
    path.write_text(serialize_config_patch_manifest_v1(manifest), encoding="utf-8")


def test_load_patches_requires_manifest_by_default(promotion_cycle, tmp_path: Path) -> None:
    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=None,
        non_canonical_demo_legacy_patches=False,
    )
    assert result.patches == []
    assert result.input_references is None


def test_load_patches_uses_manifest_loader(promotion_cycle, tmp_path: Path) -> None:
    manifest_path = tmp_path / "promotion_input.json"
    _write_manifest(
        manifest_path,
        patches=[
            ConfigPatch(
                id="patch-1",
                target="research.offline.window_days",
                old_value=30,
                new_value=45,
                status=PatchStatus.APPLIED_OFFLINE,
                confidence_score=0.9,
            )
        ],
    )

    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=manifest_path,
        non_canonical_demo_legacy_patches=False,
    )

    assert len(result.patches) == 1
    assert result.patches[0].target == "research.offline.window_days"
    assert isinstance(result.patches[0], ConfigPatch)
    assert result.input_references is not None
    assert result.input_references.config_patch_manifest_id == MANIFEST_ID
    assert result.input_references.candidate_lineage_manifest_ref == LINEAGE_ID


def test_load_patches_empty_manifest_returns_empty_list(
    promotion_cycle,
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "empty.json"
    _write_manifest(manifest_path, patches=[])

    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=manifest_path,
        non_canonical_demo_legacy_patches=False,
    )

    assert result.patches == []
    assert result.input_references is not None
    assert result.input_references.config_patch_manifest_id == MANIFEST_ID


def test_demo_json_not_default_without_explicit_legacy_flag(
    promotion_cycle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    demo_path = tmp_path / "demo_patches_for_promotion.json"
    demo_path.write_text(
        json.dumps(
            [
                {
                    "id": "demo-1",
                    "target": "portfolio.leverage",
                    "new_value": 1.5,
                    "status": PatchStatus.APPLIED_OFFLINE.value,
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=None,
        non_canonical_demo_legacy_patches=False,
    )

    assert result.patches == []
    assert result.input_references is None


def test_non_canonical_demo_legacy_flag_is_explicit_only(
    promotion_cycle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    demo_dir = tmp_path / "reports" / "learning_snippets"
    demo_dir.mkdir(parents=True)
    demo_path = demo_dir / "demo_patches_for_promotion.json"
    demo_path.write_text(
        json.dumps(
            [
                {
                    "id": "demo-legacy-1",
                    "target": "research.offline.window_days",
                    "new_value": 45,
                    "status": PatchStatus.APPLIED_OFFLINE.value,
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=None,
        non_canonical_demo_legacy_patches=True,
    )

    assert len(result.patches) == 1
    assert result.patches[0].id == "demo-legacy-1"
    assert result.input_references is None


def test_invalid_manifest_returns_empty_without_demo_fallback(
    promotion_cycle,
    tmp_path: Path,
) -> None:
    bad_manifest = tmp_path / "bad.json"
    bad_manifest.write_text("{not-json", encoding="utf-8")

    result = promotion_cycle._load_patches_for_promotion(
        promotion_input_manifest=bad_manifest,
        non_canonical_demo_legacy_patches=False,
    )

    assert result.patches == []
    assert result.input_references is None


@pytest.mark.parametrize("mode", ["manual_only", "bounded_auto", "disabled"])
def test_console_matches_governance_audit_across_confidence_boundary(
    promotion_cycle, tmp_path, monkeypatch, capsys, mode
):
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", tmp_path)
    source = Path(__file__).resolve().parents[2] / "config/promotion_loop_config.toml"
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/promotion_loop_config.toml").write_bytes(source.read_bytes())
    target = Path("config/live_overrides/auto.toml")
    target.parent.mkdir()
    target.write_bytes(b"[auto_applied]\n")
    manifest = tmp_path / "input.json"
    scores = [None, 0.0, 0.749, 0.75, 0.751, 0.799, 0.8, 0.99]
    _write_manifest(
        manifest,
        patches=[
            ConfigPatch(
                id=f"case-{i}",
                target="research.offline.window_days",
                old_value=30,
                new_value=45,
                status=PatchStatus.APPLIED_OFFLINE,
                confidence_score=score,
            )
            for i, score in enumerate(scores)
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["cycle", "--promotion-input-manifest", str(manifest), "--auto-apply-mode", mode],
    )
    promotion_cycle.main()
    output = capsys.readouterr().out
    assert "Marked " not in output and "due to low confidence" not in output
    prefix = "[promotion_loop] Decision "
    console = [
        json.loads(line.removeprefix(prefix))
        for line in output.splitlines()
        if line.startswith(prefix)
    ]
    audit = Path("reports/promotion_audit/promotion_audit.jsonl")
    rows = [json.loads(line) for line in audit.read_text().splitlines()]
    assert [row["confidence_score"] for row in rows] == scores
    fields = (
        "patch_id",
        "confidence_score",
        "eligible_for_live",
        "decision_status",
        "decision_reasons",
        "safety_flags",
    )
    assert console == [{key: row[key] for key in fields} for row in rows]
    audit_prefix = "[promotion_loop] Audit "
    receipts = [
        json.loads(line.removeprefix(audit_prefix))
        for line in output.splitlines()
        if line.startswith(audit_prefix)
    ]
    assert len(receipts) == len(rows)
    with audit.open("rb") as stream:
        for receipt, row in zip(receipts, rows):
            assert receipt["patch_id"] == row["patch_id"]
            assert receipt["status"] == "VERIFIED"
            stream.seek(receipt["receipt"]["offset_bytes"])
            assert json.loads(stream.read(receipt["receipt"]["length_bytes"])) == row
    for row in rows:
        assert row["eligible_for_live"] is False
        assert row["decision_status"] == "REJECTED_BY_POLICY"
        assert row["decision_reasons"] == ["candidate not marked as eligible_for_live"]
    if mode == "bounded_auto":
        assert any("P0_GUARDRAIL" in flag for flag in rows[5]["safety_flags"])
        assert not rows[6]["safety_flags"]
    assert not Path("reports/live_promotion").exists()
    assert target.read_bytes() == b"[auto_applied]\n"


@pytest.mark.parametrize("collision", ["truncated", "manifest", "manifest_alias", "demo_alias"])
def test_console_preserves_rejection_when_audit_is_unconfirmed(
    promotion_cycle, tmp_path, monkeypatch, capsys, collision
):
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", tmp_path)
    monkeypatch.chdir(tmp_path)
    source = Path(__file__).resolve().parents[2] / "config/promotion_loop_config.toml"
    Path("config").mkdir()
    Path("config/promotion_loop_config.toml").write_bytes(source.read_bytes())
    manifest = tmp_path / "input.json"
    _write_manifest(
        manifest,
        patches=[
            ConfigPatch(
                id="unconfirmed",
                target="research.offline.window_days",
                old_value=30,
                new_value=45,
                status=PatchStatus.APPLIED_OFFLINE,
            )
        ],
    )
    log = Path("reports/promotion_audit/promotion_audit.jsonl")
    log.parent.mkdir(parents=True)
    if collision == "truncated":
        log.write_bytes(b'{"truncated":')
    elif collision == "demo_alias":
        demo = Path("reports/learning_snippets/demo_patches_for_promotion.json")
        demo.parent.mkdir()
        patches = json.loads(manifest.read_text())["patches"]
        log.write_bytes(json.dumps(patches).encode() + b"\n")
        demo.symlink_to(log.absolute())
    else:
        log.write_bytes(manifest.read_bytes().rstrip() + b"\n")
        if collision == "manifest_alias":
            manifest = tmp_path / "alias.json"
            manifest.symlink_to(log.absolute())
        else:
            manifest = log
    before = log.stat().st_ino, log.read_bytes()
    args = (
        ["--non-canonical-demo-legacy-patches"]
        if collision == "demo_alias"
        else ["--promotion-input-manifest", str(manifest)]
    )
    monkeypatch.setattr(sys, "argv", ["cycle", *args])
    promotion_cycle.main()
    output = capsys.readouterr().out
    assert '"decision_status": "REJECTED_BY_POLICY"' in output
    prefix = "[promotion_loop] Audit "
    receipts = [
        json.loads(line.removeprefix(prefix))
        for line in output.splitlines()
        if line.startswith(prefix)
    ]
    assert receipts == [{"patch_id": "unconfirmed", "status": "UNCONFIRMED", "receipt": None}]
    assert (log.stat().st_ino, log.read_bytes()) == before
    assert not Path("reports/live_promotion").exists()
    assert not Path("config/live_overrides").exists()
