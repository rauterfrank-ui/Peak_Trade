"""Offline E2E contract test: Learning-Bridge → ConfigPatchManifest → Promotion artifacts (GAP-007)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import pytest

from scripts import run_learning_apply_cycle as preview
from scripts import run_learning_manifest_bridge_v1 as bridge
from scripts import run_promotion_proposal_cycle as promotion
from src.core.peak_config import (
    load_config,
    load_config_with_bounded_live,
    load_config_with_live_overrides,
)
from src.governance.promotion_loop import (
    build_promotion_candidates_from_patches,
    build_promotion_proposals,
    filter_candidates_for_live,
    materialize_promotion_proposals,
)
from src.governance.promotion_loop.models import DecisionStatus
from src.governance.promotion_loop.policy import AutoApplyPolicy
from src.governance.promotion_loop.proposal_input_refs_v1 import (
    apply_promotion_input_references_to_proposal,
    promotion_input_references_from_manifest,
)
from src.meta.learning_loop.config_patch_manifest_v1 import load_promotion_input_from_manifest_path
from src.meta.learning_loop.emitter import emit_learning_snippet
from src.meta.learning_loop.manifest_bridge_v1 import (
    LearningManifestBridgeError,
    produce_config_patch_manifest_v1_from_paths,
)
from src.meta.learning_loop.models import PatchStatus


FIXED_NOW = datetime(2026, 6, 27, 16, 0, 0, tzinfo=timezone.utc)
MANIFEST_ID = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
LINEAGE_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff"


def _write_learning_input(path: Path) -> None:
    payload = {
        "patches": [
            {
                "id": "e2e-patch-1",
                "target": "research.offline.window_days",
                "old_value": 30,
                "new_value": 45,
                "status": PatchStatus.APPLIED_OFFLINE.value,
                "reason": "offline e2e contract",
                "source_experiment_id": "exp-e2e-1",
                "confidence_score": 0.91,
            }
        ]
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture(autouse=True)
def _isolated_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", tmp_path)


@pytest.mark.parametrize("fmt", ["json", "jsonl"])
@pytest.mark.parametrize("mode", ["disabled", "manual_only", "bounded_auto"])
def test_unmodified_cli_patch_ends_at_a_verified_rejection(
    tmp_path, monkeypatch, capsys, fmt, mode
):
    """Run both snippet consumers without granting eligibility in the test."""
    monkeypatch.chdir(tmp_path)
    config = Path("config")
    live = config / "live_overrides/auto.toml"
    live.parent.mkdir(parents=True)
    live.write_text("[auto_applied]\n'research.offline.window_days' = 93\n")
    base = config / "config.toml"
    base.write_text("[research.offline]\nwindow_days = 30\n")
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(base.absolute()))
    (config / "bounded_live.toml").write_text("[bounded_live]\nprobe = true\n")
    safety = config / "promotion_loop_config.toml"
    safety.write_bytes((Path(__file__).resolve().parents[2] / safety).read_bytes())

    def snapshot():
        return {p: p.read_bytes() if p.is_file() else None for p in config.rglob("*")}

    before = snapshot()
    source = tmp_path / "input.json"
    _write_learning_input(source)
    (patch,) = json.loads(source.read_bytes())["patches"]
    snippet = emit_learning_snippet([patch], fmt=fmt)
    original = snippet.read_bytes()

    monkeypatch.setattr(sys, "argv", ["run_learning_apply_cycle.py", "--dry-run"])
    assert preview.main() == 0
    plan = capsys.readouterr().out
    assert "research.offline.window_days = 45" in plan
    assert "patches_planned=1 patches_written=0" in plan
    monkeypatch.setattr(sys, "argv", ["run_learning_apply_cycle.py"])
    assert preview.main() == 1
    assert preview.LEARNING_APPLY_WRITE_FORBIDDEN in capsys.readouterr().out
    assert snapshot() == before

    manifest = Path("reports/learning_manifests/proposal.json")
    assert (
        bridge.main(
            [
                "--input-path",
                str(snippet),
                "--output-path",
                str(manifest),
                "--manifest-id",
                MANIFEST_ID,
                "--lineage-manifest-ref",
                LINEAGE_ID,
                "--generated-at",
                FIXED_NOW.isoformat(),
            ]
        )
        == 0
    )
    serialized = manifest.read_bytes()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_promotion_proposal_cycle.py",
            "--promotion-input-manifest",
            str(manifest),
            "--auto-apply-mode",
            mode,
        ],
    )
    promotion.main()
    output = capsys.readouterr().out.splitlines()

    def event(kind):
        prefix = f"[promotion_loop] {kind} "
        (line,) = [line for line in output if line.startswith(prefix)]
        return json.loads(line.removeprefix(prefix))

    decision = event("Decision")
    assert decision["patch_id"] == patch["id"]
    assert decision["confidence_score"] == patch["confidence_score"]
    assert decision["eligible_for_live"] is False
    assert decision["decision_status"] == "REJECTED_BY_POLICY"
    assert decision["decision_reasons"] == ["candidate not marked as eligible_for_live"]
    audit = event("Audit")
    assert audit["patch_id"] == patch["id"] and audit["status"] == "VERIFIED"
    receipt = audit["receipt"]
    log = Path("reports/promotion_audit/promotion_audit.jsonl")
    assert receipt["path"] == str(log)
    record = log.read_bytes()
    assert receipt["offset_bytes"] == 0 and receipt["length_bytes"] == len(record)
    assert sha256(record).hexdigest() == receipt["sha256"]
    row = json.loads(record)
    assert row["mode"] == mode
    assert {k: row[k] for k in decision} == decision
    for key in ("source_experiment_id", "target", "old_value", "new_value"):
        assert row[key] == patch[key]

    assert snippet.read_bytes() == original and manifest.read_bytes() == serialized
    assert not Path("reports/live_promotion").exists()
    assert load_config().get(patch["target"]) == patch["old_value"]
    forced = load_config_with_live_overrides(
        base, auto_overrides_path=live, force_apply_overrides=True
    )
    assert forced.get(patch["target"]) == patch["old_value"]
    bounded = load_config_with_bounded_live()
    assert bounded.get("bounded_live.probe") is True
    assert bounded.get(patch["target"]) == patch["old_value"]
    assert snapshot() == before


def test_offline_learning_to_promotion_e2e_contract(tmp_path: Path) -> None:
    input_path = tmp_path / "learning_input.json"
    manifest_path = tmp_path / "reports/learning_manifests/promotion_input_manifest.json"
    proposal_root = tmp_path / "reports" / "live_promotion"
    live_override_path = tmp_path / "config" / "live_overrides" / "auto.toml"

    _write_learning_input(input_path)
    produce_config_patch_manifest_v1_from_paths(
        input_path=input_path,
        output_path=manifest_path,
        manifest_id=MANIFEST_ID,
        lineage_manifest_ref=LINEAGE_ID,
        generated_at=FIXED_NOW,
    )

    promotion_input = load_promotion_input_from_manifest_path(manifest_path)
    refs = promotion_input_references_from_manifest(promotion_input.manifest)
    patches = promotion_input.patches
    assert len(patches) == 1

    candidates = build_promotion_candidates_from_patches(patches)
    assert len(candidates) == 1
    candidates[0].eligible_for_live = True

    decisions = filter_candidates_for_live(candidates, safety_config=None, mode="manual_only")
    accepted = [d for d in decisions if d.status is DecisionStatus.ACCEPTED_FOR_PROPOSAL]
    assert len(accepted) == 1

    proposals = build_promotion_proposals(accepted, proposal_id_prefix="offline_e2e")
    assert len(proposals) == 1
    proposal = proposals[0]
    apply_promotion_input_references_to_proposal(proposal, refs)

    materialize_promotion_proposals(proposals, proposal_root)

    meta_path = proposal_root / proposal.proposal_id / "proposal_meta.json"
    meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
    meta_fields = meta_payload["meta"]
    assert meta_fields["config_patch_manifest_id"] == MANIFEST_ID
    assert meta_fields["candidate_lineage_manifest_ref"] == LINEAGE_ID
    assert "patches" not in meta_fields
    assert "config_patch_manifest" not in meta_fields

    from src.governance.promotion_loop.engine import apply_proposals_to_live_overrides

    applied = apply_proposals_to_live_overrides(
        proposals,
        policy=AutoApplyPolicy(mode="manual_only"),
        live_override_path=live_override_path,
    )
    assert applied is None
    assert not live_override_path.exists()


def test_offline_e2e_patch_empty_manifest_produces_zero_proposals(tmp_path: Path) -> None:
    input_path = tmp_path / "empty_input.json"
    manifest_path = tmp_path / "reports/learning_manifests/empty_manifest.json"
    input_path.write_text(json.dumps({"patches": []}), encoding="utf-8")

    produce_config_patch_manifest_v1_from_paths(
        input_path=input_path,
        output_path=manifest_path,
        manifest_id=MANIFEST_ID,
        lineage_manifest_ref=LINEAGE_ID,
        generated_at=FIXED_NOW,
    )

    promotion_input = load_promotion_input_from_manifest_path(manifest_path)
    candidates = build_promotion_candidates_from_patches(promotion_input.patches)
    assert candidates == []

    decisions = filter_candidates_for_live(candidates, safety_config=None, mode="manual_only")
    proposals = build_promotion_proposals(decisions)
    assert proposals == []


def test_offline_e2e_rejects_forbidden_strategy_target_at_bridge(tmp_path: Path) -> None:
    input_path = tmp_path / "forbidden_input.json"
    manifest_path = tmp_path / "reports/learning_manifests/forbidden_manifest.json"
    payload = {
        "patches": [
            {
                "id": "bad-patch",
                "target": "strategy.selection.mode",
                "new_value": "bull",
                "status": PatchStatus.APPLIED_OFFLINE.value,
            }
        ]
    }
    input_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises((LearningManifestBridgeError, Exception)):
        produce_config_patch_manifest_v1_from_paths(
            input_path=input_path,
            output_path=manifest_path,
            manifest_id=MANIFEST_ID,
            lineage_manifest_ref=LINEAGE_ID,
            generated_at=FIXED_NOW,
        )
