"""Exact reviewed Funding bundle; original recovery and unrelated freezes stay."""

import hashlib
import json
from pathlib import Path
from runpy import run_path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
POLICY = run_path(str(ROOT / "docs/system_atlas/policy_projection.py"))
DELTAS = POLICY["ORDERED_FUNDING_EPISODE_DELTAS"]
LAW = json.loads((ROOT / "config/governance/current_law_impact_map_v1/source_v1.json").read_text())
FROZEN = LAW["baseline_sha"]
BASE = "304719c94030ff9aacdf2571e2ae56533f9e6a25"
ORDERED_FUNDING_SUCCESSOR = "e2abdf73876b6f093347b27c4145b86cb7fc16c6"
SCOPE_MARK_SUCCESSOR = "9a29abe83813bccfff1b78b6a636260daf6e1b3a"
NET_REVERSAL_BOOKING_SUCCESSOR = "78170916f5fd32267b54eb55b241fa65feb1486f"
RECONCILIATION_STARTUP = "src/ops/productive_reconciliation_runtime_binding_v1/startup_gate_v1.py"
BINDING = ROOT / "docs/system_atlas/source/development-binding-v1.json"
PRESERVED = (
    "src/ops/current_mf_n5_durable_lane_assignment_persistence_v1/persistence_v1.py",
    "src/ops/n1_standing_pre_external_runtime_supervisor_v1/startup_binding_v1.py",
    "src/ops/portfolio_capital_reservation_budget_v1/recovery_v1.py",
    "src/ops/productive_reconciliation_runtime_binding_v1/startup_gate_v1.py",
    "src/ops/mf_membership_selector_and_rotation_runtime_contract_v1.py",
)


def git_bytes(revision, path):
    return subprocess.check_output(["git", "show", revision + ":" + path], cwd=ROOT)


def policies():
    return POLICY["load_policies"](ROOT, LAW)


def seed(root, *, original=False):
    for path in DELTAS:
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(git_bytes(FROZEN if original else ORDERED_FUNDING_SUCCESSOR, path))


@pytest.mark.parametrize("original", [True, False], ids=["frozen-originals", "reviewed-successor"])
def test_original_and_exact_reviewed_bundle_are_admissible(tmp_path, original):
    seed(tmp_path, original=original)
    POLICY["validate_ordered_funding_episode_bundle"](tmp_path, policies())


@pytest.mark.parametrize("path", tuple(DELTAS))
@pytest.mark.parametrize("damage", ["partial", "unreviewed-rebound", "baseline-rebound"])
def test_other_bodies_or_partial_bundle_cannot_be_admitted_by_hash_rebinding(
    tmp_path, path, damage
):
    seed(tmp_path)
    rows = policies()
    if damage == "partial":
        (tmp_path / path).write_bytes(git_bytes(FROZEN, path))
    elif damage == "unreviewed-rebound":
        modified = (tmp_path / path).read_bytes() + b"\n# unreviewed change\n"
        (tmp_path / path).write_bytes(modified)
        # Even a perfectly rebound ordinary development row is not approval.
        binding = dict(
            path=path, before_sha256=DELTAS[path][0], sha256=hashlib.sha256(modified).hexdigest()
        )
        (tmp_path / "rebound-development.json").write_text(json.dumps(binding))
    else:
        for row in rows:
            if row["path"] == path:
                row["frozen_sha256"] = hashlib.sha256((tmp_path / path).read_bytes()).hexdigest()
    with pytest.raises(
        ValueError, match="ORDERED_FUNDING_EPISODE_(REVIEWED_BUNDLE_REQUIRED|BASELINE_INVALID)"
    ):
        POLICY["validate_ordered_funding_episode_bundle"](tmp_path, rows)


def test_actual_policy_inventory_accepts_reviewed_bundle_with_original_binding():
    result = POLICY["validate_policy_inventory"](ROOT, LAW)
    assert set(DELTAS) <= set(result["development_policy_files"])
    assert result["runtime_effect_inferred"] is False


@pytest.mark.parametrize("path", tuple(POLICY["CURRENT_SCOPE_MARK_ADMISSION_DELTAS"]))
@pytest.mark.parametrize("damage", ["partial", "unreviewed-rebound"])
def test_scope_source_successor_requires_the_complete_exact_reviewed_bundle(tmp_path, path, damage):
    for relative in POLICY["RESERVED_SLOT_ROTATION_DELTAS"]:
        source = ROOT / relative
        if source.is_file():
            destination = tmp_path / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(git_bytes(SCOPE_MARK_SUCCESSOR, relative))
    parent, _successor = POLICY["CURRENT_SCOPE_MARK_ADMISSION_DELTAS"][path]
    if damage == "partial":
        (tmp_path / path).write_bytes(git_bytes("9d2ff67b0ccfdc16d9641900a10f00b3c61eac67", path))
        assert hashlib.sha256((tmp_path / path).read_bytes()).hexdigest() == parent
    else:
        (tmp_path / path).write_bytes((tmp_path / path).read_bytes() + b"\n# unrelated successor\n")
    with pytest.raises(ValueError, match="RESERVED_SLOT_ROTATION_REVIEWED_BUNDLE_REQUIRED"):
        POLICY["validate_reserved_slot_rotation_bundle"](tmp_path, policies())


@pytest.mark.parametrize("path", tuple(DELTAS))
def test_actual_reader_rejects_missing_original_development_binding(monkeypatch, path):
    original = Path.read_bytes

    def read_bytes(target):
        raw = original(target)
        if target == BINDING:
            doc = json.loads(raw)
            doc["files"] = [row for row in doc["files"] if row["path"] != path]
            return json.dumps(doc).encode()
        return raw

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        POLICY["validate_policy_inventory"](ROOT, LAW)


def test_actual_reader_refuses_different_double_play_exit_policy(monkeypatch):
    path = ROOT / "src/trading/master_v2/double_play_entry_exit_policy_v0.py"
    original = Path.read_bytes

    def read_bytes(target):
        raw = original(target)
        return raw + b"\n# unrelated frozen change\n" if target == path else raw

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(ValueError, match="POLICY_SOURCE_DRIFT"):
        POLICY["validate_policy_inventory"](ROOT, LAW)


@pytest.mark.parametrize("path", PRESERVED)
def test_startup_topology_reconciliation_budget_and_reviewed_rotation_owner(path):
    # The Funding grant preserved these owners at its own reviewed revision.
    # Later separately reviewed changes do not rewrite that historical promise.
    assert git_bytes(ORDERED_FUNDING_SUCCESSOR, path) == git_bytes(BASE, path)
    # The later explicit rotation instruction extends the membership owner.
    # The original Funding grant alone still cannot admit that extension.
    rotation = POLICY["RESERVED_SLOT_ROTATION_DELTAS"]
    if path in rotation:
        POLICY["validate_reserved_slot_rotation_bundle"](
            ROOT, policies(), double_play=POLICY["_uses_double_play_policy_bundle"](ROOT)
        )
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == rotation[path][1]
    else:
        expected = git_bytes(BASE, path)
        # Exact source and integration pairs. Check every predecessor against
        # its historical bytes, then compare the checkout with the last merge.
        successors = []
        if path == POLICY["FIXED_RANK_PERSISTENCE"]:
            successors = [
                (
                    "0827c711946440103e309f6b0b191cf4d374754f",
                    "589d9ef3d63d6a06ea262d413008771d259ccf32",
                ),  # 7396
                (
                    "5a1acfc6e32034c9a60e5d683c8714b816a4740f",
                    "0c984524f3e63e7dcbcc9373235a03628aac94ae",
                ),  # 7401
            ]
        elif path in (
            RECONCILIATION_STARTUP,
            "src/ops/portfolio_capital_reservation_budget_v1/recovery_v1.py",
        ):
            if path == RECONCILIATION_STARTUP:
                expected = git_bytes(NET_REVERSAL_BOOKING_SUCCESSOR, path)
            successors = [
                (
                    "38e0aedf3966692e5ae34d6a9d2367383e321e40",
                    "a79a1c4f27de7300891769836bd6ceba3f35f044",
                )
            ]  # 7415
        for source, merge in successors:
            assert git_bytes(merge + "^1", path) == expected
            assert git_bytes(source, path) == git_bytes(merge, path) != expected
            expected = git_bytes(merge, path)
        assert (ROOT / path).read_bytes() == expected


def test_frozen_inventory_and_tags_remain_original():
    for path in (
        "docs/system_atlas/source/current-policies.jsonl.gz",
        "docs/system_atlas/source/current-model.json",
    ):
        assert (ROOT / path).read_bytes() == git_bytes(BASE, path)
    resolved = subprocess.check_output(
        ["git", "rev-parse", LAW["source_tag"] + "^{commit}"], cwd=ROOT, text=True
    ).strip()
    assert resolved == FROZEN
