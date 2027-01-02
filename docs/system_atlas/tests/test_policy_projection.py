"""Frozen policy references and retired-map boundaries, without trading effects."""

from copy import deepcopy
import hashlib
import json
import subprocess
from pathlib import Path
from runpy import run_path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
PROJECTION = run_path(str(ROOT / "docs/system_atlas/policy_projection.py"))
ATLAS = run_path(str(ROOT / "docs/system_atlas/current_atlas.py"))
LAW = json.loads((ROOT / "config/governance/current_law_impact_map_v1/source_v1.json").read_bytes())
SCOPE = json.loads((ROOT / "docs/system_atlas/source/documentation-cleanup.json").read_bytes())


def test_frozen_policy_sources_and_reference_targets_are_valid():
    result = PROJECTION["validate_policy_inventory"](ROOT, LAW)
    assert result["policy_files"] == 780
    assert result["static_reference_sites"] == 9940
    assert result["runtime_effect_inferred"] is False


@pytest.mark.parametrize(
    "source",
    [
        "src/ops/btc_demo_entry_submit_v1.py",
        "scripts/ops/run_btc_demo_bounded_host_v1.py",
        "src/ops/btc_demo_bounded_host_v1.py",
        "src/ops/btc_demo_bounded_post_owner_v1.py",
        "src/ops/btc_demo_entry_c1_source_v1.py",
        "src/ops/btc_demo_entry_reservation_v1.py",
        "src/ops/btc_demo_offline_trading_host_v1.py",
        "src/ops/btc_demo_runtime_no_entry_v1.py",
        "src/ops/btc_demo_runtime_v1.py",
        "src/ops/btc_demo_budget_owner_v3.py",
        "src/ops/btc_demo_session_close_reconciliation_v1.py",
        "src/ops/btc_demo_session_close_submit_v1.py",
        "src/ops/btc_demo_session_close_v1.py",
        "src/ops/btc_demo_session_control_v1.py",
        "src/ops/btc_demo_net_reversal_pretrade_v1.py",
        "src/ops/slot3_demo_mark_stream_v1.py",
        "src/ops/slot3_demo_observation_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/capital_admission_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/current_productive_double_play_reversal_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/fresh_pretrade_runtime_get_v1.py",
        "src/trading/master_v2/naked_mv2_dp_explicit_layered_core_v1/durable_state_v1.py",
        "src/ops/portfolio_capital_reservation_budget_v1/position_close_quote_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/current_productive_post_budget_admission_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/envelope_bound_external_effect_send_seam_v1.py",
        "src/ops/btc_demo_net_reversal_financials_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/current_productive_shared_post_owner_authority_v1.py",
        "src/ops/portfolio_capital_reservation_budget_v1/contract_v1.py",
    ],
)
@pytest.mark.parametrize("rebound", [False, True])
def test_testnet_preparation_rejects_unreviewed_source_even_with_rebound_atlas(
    monkeypatch, source, rebound
):
    source_path = ROOT / source
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    original = Path.read_bytes
    changed = original(source_path) + b"\n# unreviewed TESTNET successor\n"
    binding = json.loads(original(binding_path))
    if rebound:
        next(row for row in binding["files"] if row["path"] == source)["sha256"] = hashlib.sha256(
            changed
        ).hexdigest()

    def read(path):
        if path == source_path:
            return changed
        if path == binding_path and rebound:
            return json.dumps(binding).encode()
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="DOUBLE_PLAY_POLICY_REVIEWED_BUNDLE_REQUIRED"):
        PROJECTION["_uses_double_play_policy_bundle"](ROOT)


@pytest.mark.parametrize("source", sorted(PROJECTION["SLOT3_DEMO_WS_PAUSE_DELTAS"]))
def test_slot3_demo_ws_pause_rejects_mixed_bundle(monkeypatch, source):
    original = Path.read_bytes

    def read(path):
        data = original(path)
        return data + b"\n# divergent demo pause\n" if path == ROOT / source else data

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="DOUBLE_PLAY_POLICY_REVIEWED_BUNDLE_REQUIRED:" + source):
        PROJECTION["_uses_double_play_policy_bundle"](ROOT)


@pytest.mark.parametrize("source", sorted(PROJECTION["SLOT3_PENDING_END_DELTAS"]))
def test_slot3_pending_end_rejects_mixed_bundle(monkeypatch, source):
    original = Path.read_bytes

    def read(path):
        data = original(path)
        return data + b"\n# divergent pending end\n" if path == ROOT / source else data

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="DOUBLE_PLAY_POLICY_REVIEWED_BUNDLE_REQUIRED:" + source):
        PROJECTION["_uses_double_play_policy_bundle"](ROOT)


@pytest.mark.parametrize("source", sorted(PROJECTION["INDEX_PRICE_OBSERVATION_DELTAS"]))
def test_index_observation_rejects_mixed_bundle(monkeypatch, source):
    original = Path.read_bytes

    def read(path):
        data = original(path)
        return data + b"\n# divergent index observation\n" if path == ROOT / source else data

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="REVIEWED_BUNDLE_REQUIRED"):
        double_play = PROJECTION["_uses_double_play_policy_bundle"](ROOT)
        PROJECTION["validate_reserved_slot_rotation_bundle"](ROOT, double_play=double_play)


@pytest.mark.parametrize("replace_publisher", [False, True])
def test_shadow_slot4_rotation_rejects_mixed_generations(monkeypatch, replace_publisher):
    path = (
        next(iter(PROJECTION["SHADOW_SLOT4_PUBLICATION_DELTAS"]))
        if replace_publisher
        else PROJECTION["FIXED_RANK_PERSISTENCE"]
    )
    predecessor = subprocess.check_output(["git", "show", "a401ff8f6:" + path], cwd=ROOT)
    read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: predecessor if p == ROOT / path else read(p))
    with pytest.raises(ValueError, match="RESERVED_SLOT_ROTATION_REVIEWED_BUNDLE_REQUIRED"):
        PROJECTION["validate_reserved_slot_rotation_bundle"](ROOT, double_play=True)


@pytest.mark.parametrize(
    ("source", "error"),
    [
        (
            "src/ops/current_mf_n5_full_autonomy_productive_runtime_orchestrator_v1/orchestrator_v1.py",
            "RESERVED_SLOT_ROTATION_REVIEWED_BUNDLE_REQUIRED",
        ),
        (
            "src/governance/governed_runtime_primary_to_offline_observation_projection_v1.py",
            "POLICY_SOURCE_DRIFT",
        ),
    ],
)
def test_instrument_input_successor_rejects_different_rebound_bytes(monkeypatch, source, error):
    source_path = ROOT / source
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    original = Path.read_bytes
    changed = original(source_path) + b"\n# unreviewed source change\n"
    binding = json.loads(original(binding_path))
    next(row for row in binding["files"] if row["path"] == source)["sha256"] = hashlib.sha256(
        changed
    ).hexdigest()

    def read(path):
        if path == source_path:
            return changed
        if path == binding_path:
            return json.dumps(binding).encode()
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match=error):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


@pytest.mark.parametrize("field", ["before_sha256", "sha256"])
def test_rebound_ci_seal_requires_its_exact_development_hash(monkeypatch, field):
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    binding = json.loads(binding_path.read_bytes())
    row = next(
        row
        for row in binding["files"]
        if row["path"] == "config/governance/clean_core_seal_manifest_v1.json"
    )
    row[field] = "0" * 64
    original = Path.read_bytes

    def read(path):
        return json.dumps(binding).encode() if path == binding_path else original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_rebound_ci_seal_still_rejects_unbound_working_bytes(monkeypatch):
    seal = ROOT / "config/governance/clean_core_seal_manifest_v1.json"
    original = Path.read_bytes

    def read(path):
        raw = original(path)
        return raw + b" " if path == seal else raw

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


@pytest.mark.parametrize("field", ["before_sha256", "sha256"])
def test_selection_policy_delta_requires_its_exact_development_hash(monkeypatch, field):
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    binding = json.loads(binding_path.read_bytes())
    row = next(
        row
        for row in binding["files"]
        if row["path"] == "src/ops/single_selected_future_policy_v1/selection_v1.py"
    )
    row[field] = "0" * 64
    original = Path.read_bytes

    def read(path):
        return json.dumps(binding).encode() if path == binding_path else original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_selection_policy_delta_still_rejects_unbound_working_bytes(monkeypatch):
    source = ROOT / "src/ops/single_selected_future_policy_v1/selection_v1.py"
    original = Path.read_bytes

    def read(path):
        raw = original(path)
        return raw + b" " if path == source else raw

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_reviewed_development_policies_are_explicit_in_validation_result():
    result = PROJECTION["validate_policy_inventory"](ROOT, LAW)
    reviewed = {
        "config/governance/clean_core_seal_manifest_v1.json",
        "src/ops/single_selected_future_policy_v1/selection_v1.py",
        "config/governance/technical_canonical_wiring_authorization_v1.json",
        *PROJECTION["ORDERED_FUNDING_EPISODE_DELTAS"],
        *PROJECTION["RESERVED_SLOT_ROTATION_DELTAS"],
        *PROJECTION["MANAGED_FILEGATE_OWNER_DELTAS"],
        *PROJECTION["OPT_GOVERNANCE_HANDOFF_RETIREMENT_DELTAS"],
        *PROJECTION["DOUBLE_PLAY_POLICY_DELTAS"],
        *PROJECTION["ROTATION_SLOT_CAPITAL_DELTAS"],
        *PROJECTION["CAP23_SELECTION_VALIDITY_POLICY_DELTAS"],
        *PROJECTION["G2_ARCHIVE_PROJECTION_DELTAS"],
        *PROJECTION["EXECUTION_AUTHORITY_AUDIT_DELTAS"],
        *PROJECTION["OWNER_ADJUDICATION_DELTAS"],
        *PROJECTION["D01_D02_ADJUDICATION_DELTAS"],
        *PROJECTION["DECISION_ATTRIBUTION_LEARNING_DELTAS"],
        *PROJECTION["OFFLINE_PROMOTION_EVIDENCE_DELTAS"],
        *PROJECTION["OFFLINE_LEARNING_WRITER_DELTAS"],
        *PROJECTION["P5_ARTIFACT_ADMISSION_DELTAS"],
        *PROJECTION["P5_BINDING_CONTEXT_ADMISSION_DELTAS"],
    }
    frozen = {row["path"] for row in PROJECTION["load_policies"](ROOT, LAW)}
    assert set(result["development_policy_files"]) == reviewed & frozen


@pytest.mark.parametrize(
    "relative",
    sorted(
        PROJECTION["OFFLINE_PROMOTION_EVIDENCE_DELTAS"]
        | PROJECTION["OFFLINE_LEARNING_WRITER_DELTAS"]
    ),
)
def test_offline_publisher_rejects_rehashed_source(monkeypatch, relative):
    source = ROOT / relative
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    native = Path.read_bytes
    changed = native(source) + b"\n# different offline publisher\n"
    binding = json.loads(native(binding_path))
    row = next(r for r in binding["files"] if r["path"] == relative)
    row["sha256"] = hashlib.sha256(changed).hexdigest()

    def read(path):
        if path == source:
            return changed
        if path == binding_path:
            return json.dumps(binding).encode()
        return native(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_SOURCE_DRIFT:" + relative):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_attribution_handoff_has_exact_development_admission_without_runtime_grant():
    result = PROJECTION["validate_policy_inventory"](ROOT, LAW)
    assert (
        "src/governance/unified_blueprint_decision_attribution_evidence_v1.py"
        in result["development_policy_files"]
    )
    assert result["runtime_effect_inferred"] is False


@pytest.mark.parametrize(
    "fault", ["different_source_rehashed", "missing_row", "wrong_parent", "wrong_authority"]
)
def test_attribution_handoff_rejects_other_or_unbound_source(monkeypatch, fault):
    source = ROOT / "src/governance/unified_blueprint_decision_attribution_evidence_v1.py"
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    native = Path.read_bytes
    changed = native(source) + b"\n# different attribution implementation\n"
    binding = json.loads(native(binding_path))
    row = next(
        row for row in binding["files"] if row["path"] == source.relative_to(ROOT).as_posix()
    )
    if fault == "different_source_rehashed":
        row["sha256"] = hashlib.sha256(changed).hexdigest()
    elif fault == "missing_row":
        binding["files"].remove(row)
    elif fault == "wrong_parent":
        row["before_sha256"] = "0" * 64
    else:
        binding["authority"] = "TRADING"

    def read(path):
        if path == source and fault == "different_source_rehashed":
            return changed
        if path == binding_path:
            return json.dumps(binding).encode()
        return native(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    reason = (
        "POLICY_SOURCE_DRIFT"
        if fault == "different_source_rehashed"
        else "POLICY_DEVELOPMENT_BINDING_INVALID"
    )
    with pytest.raises(ValueError, match=reason):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_attribution_hardening_preserves_frozen_inventories_and_authority_constants():
    import ast

    source = "src/governance/unified_blueprint_decision_attribution_evidence_v1.py"
    original = subprocess.check_output(
        ["git", "show", LAW["baseline_sha"] + ":" + source], cwd=ROOT
    )

    def constants(raw):
        return [
            ast.dump(node)
            for node in ast.parse(raw).body
            if isinstance(node, (ast.Assign, ast.AnnAssign))
        ]

    assert constants(original) == constants((ROOT / source).read_bytes())
    for path in (
        "docs/system_atlas/source/current-model.json",
        "docs/system_atlas/source/current-policies.jsonl.gz",
        "docs/system_atlas/source/policy-inventory.json",
        "config/governance/unified_blueprint_phase_14_decision_attribution_v1.json",
    ):
        assert (ROOT / path).read_bytes() == subprocess.check_output(
            ["git", "show", "HEAD:" + path], cwd=ROOT
        )


@pytest.mark.parametrize(
    "path",
    sorted(
        PROJECTION["DOUBLE_PLAY_POLICY_DELTAS"].keys()
        | (
            PROJECTION["DIRECT_REVERSAL_POLICY_DELTAS"].keys()
            - {PROJECTION["DIRECT_REVERSAL_SOURCE"]}
        )
        | PROJECTION["ROTATION_SLOT_CAPITAL_DELTAS"].keys()
    ),
)
@pytest.mark.parametrize("rebound", [False, True], ids=["prior-bytes", "different-rebound-bytes"])
def test_double_play_requires_exact_complete_policy_bundle(monkeypatch, path, rebound):
    source = ROOT / path
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    original = Path.read_bytes
    if rebound:
        raw = original(source) + b"\n# different implementation\n"
    elif path in PROJECTION["ROTATION_SLOT_CAPITAL_DELTAS"]:
        raw = subprocess.check_output(["git", "show", "522473864:" + path], cwd=ROOT)
        assert (
            hashlib.sha256(raw).hexdigest() == PROJECTION["ROTATION_SLOT_CAPITAL_DELTAS"][path][0]
        )
    elif path in PROJECTION["DIRECT_REVERSAL_POLICY_DELTAS"]:
        raw = subprocess.check_output(["git", "show", "71e4ce6912:" + path], cwd=ROOT)
        assert (
            hashlib.sha256(raw).hexdigest() == PROJECTION["DIRECT_REVERSAL_POLICY_DELTAS"][path][0]
        )
    else:
        raw = subprocess.check_output(["git", "show", "fd5e14ed6:" + path], cwd=ROOT)
        assert hashlib.sha256(raw).hexdigest() == PROJECTION["DOUBLE_PLAY_POLICY_DELTAS"][path][0]
    binding = json.loads(original(binding_path))
    row = next(row for row in binding["files"] if row["path"] == path)
    row["sha256"] = hashlib.sha256(raw).hexdigest()

    def read(file):
        if file == source:
            return raw
        if file == binding_path:
            return json.dumps(binding).encode()
        return original(file)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(
        ValueError,
        match="(DOUBLE_PLAY_POLICY_REVIEWED_BUNDLE_REQUIRED|POLICY_SOURCE_DRIFT):" + path,
    ):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


@pytest.mark.parametrize("field", ["before_sha256", "sha256"])
def test_numeric_admission_policy_requires_exact_development_hash(monkeypatch, field):
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    binding = json.loads(binding_path.read_bytes())
    row = next(row for row in binding["files"] if row["path"] == PROJECTION["TECHNICAL_ADMISSION"])
    row[field] = "0" * 64
    original = Path.read_bytes

    def read(path):
        return json.dumps(binding).encode() if path == binding_path else original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


@pytest.mark.parametrize(
    "fault",
    [
        "extra_path",
        "missing_path",
        "old_path",
        "runtime",
        "core",
        "check_waiver",
        "scope",
        "old_note",
        "new_note",
    ],
)
def test_numeric_admission_rejects_other_policy_changes_even_when_hash_rebound(monkeypatch, fault):
    source = ROOT / PROJECTION["TECHNICAL_ADMISSION"]
    data = json.loads(source.read_bytes())
    if fault == "extra_path":
        data["allowed_paths"].append("src/trading/master_v2/unapproved_seventh_file.py")
    elif fault == "missing_path":
        data["allowed_paths"].pop()
    elif fault == "old_path":
        data["allowed_paths"][0] = "src/trading/master_v2/unapproved_replacement.py"
    elif fault == "runtime":
        data["forbidden_effects"]["RUNTIME_EFFECT"] = "ENABLED"
    elif fault == "core":
        data["required_semantic_invariants"]["CORE_SEMANTICS_CHANGED"] = True
    elif fault == "check_waiver":
        data["required_check_waiver"] = True
    elif fault == "scope":
        data["authorized_path_prefixes"] = ["src/trading/master_v2/"]
    elif fault == "old_note":
        data["authorized_surface_notes"][0] = "Replaced prior attestation"
    else:
        data["authorized_surface_notes"][-1] = "Different purpose"
    raw = json.dumps(data).encode()
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    binding = json.loads(binding_path.read_bytes())
    row = next(row for row in binding["files"] if row["path"] == PROJECTION["TECHNICAL_ADMISSION"])
    row["sha256"] = hashlib.sha256(raw).hexdigest()
    original = Path.read_bytes

    def read(path):
        if path == source:
            return raw
        return json.dumps(binding).encode() if path == binding_path else original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_TECHNICAL_ADMISSION_DELTA_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_numeric_admission_rejects_unbound_working_bytes(monkeypatch):
    source = ROOT / PROJECTION["TECHNICAL_ADMISSION"]
    original = Path.read_bytes

    def read(path):
        raw = original(path)
        return raw + b" " if path == source else raw

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_DEVELOPMENT_BINDING_INVALID"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_binding_cannot_admit_another_changed_policy_source(monkeypatch):
    rel = "src/ops/single_selected_future_policy_v1/constants_v1.py"
    source = ROOT / rel
    original = Path.read_bytes
    raw = original(source)
    binding_path = ROOT / "docs/system_atlas/source/development-binding-v1.json"
    binding = json.loads(original(binding_path))
    binding["files"].append(
        {
            "path": rel,
            "before_sha256": hashlib.sha256(raw).hexdigest(),
            "sha256": hashlib.sha256(raw + b" ").hexdigest(),
        }
    )

    def read(path):
        if path == binding_path:
            return json.dumps(binding).encode()
        return raw + b" " if path == source else original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="POLICY_SOURCE_DRIFT"):
        PROJECTION["validate_policy_inventory"](ROOT, LAW)


def test_cap23_policy_change_identifies_selection_consumer():
    result = PROJECTION["policy_impact_for_paths"](
        LAW, ["src/ops/single_selected_future_policy_v1/constants_v1.py"], ROOT
    )
    assert "src/ops/single_selected_future_policy_v1/selection_v1.py" in result["source_references"]
    assert result["runtime_effect_inferred"] is False


def test_corrupt_policy_inventory_digest_is_rejected():
    doc = deepcopy(LAW)
    doc["policy_inventory"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="POLICY_INVENTORY_DIGEST_MISMATCH"):
        PROJECTION["load_policies"](ROOT, doc)


def test_inventory_path_is_restricted_before_reading_files():
    doc = deepcopy(LAW)
    doc["policy_inventory"]["path"] = "/unexpected/external/file.json"
    with pytest.raises(ValueError, match="POLICY_INVENTORY_CONTRACT_INVALID"):
        PROJECTION["load_policies"](ROOT, doc)


def test_missing_policy_in_the_declared_scope_is_rejected(monkeypatch):
    rows = PROJECTION["load_policies"](ROOT, LAW)
    validate = PROJECTION["validate_policy_inventory"]
    monkeypatch.setitem(validate.__globals__, "load_policies", lambda root, doc: rows[:-1])
    with pytest.raises(ValueError, match="POLICY_SCOPE_COVERAGE_MISMATCH"):
        validate(ROOT, LAW)


def test_missing_law_source_anchor_is_rejected():
    module = run_path(str(ROOT / "scripts/ops/current_law_impact_map_v1.py"))
    doc = deepcopy(LAW)
    doc["law_references"][0]["canonical_anchor"] = "NONEXISTENT_ANCHOR_FOR_TEST"
    assert any("STALE canonical_anchor" in e for e in module["validate_law_references"](doc, ROOT))


def test_retired_system_map_cannot_recreate_views():
    module = run_path(str(ROOT / "scripts/ops/current_system_interaction_authority_map_v1.py"))
    with pytest.raises(RuntimeError, match="RETIRED_MAP"):
        module["write_views"]({})
    assert not (
        ROOT / "docs/governance/current_system_interaction_authority_map_v1/generated"
    ).exists()


def test_retired_census_cli_does_not_claim_current_currency(monkeypatch):
    module = run_path(str(ROOT / "scripts/ops/validate_current_system_census_graph_v1.py"))
    monkeypatch.setattr(sys, "argv", ["validate_current_system_census_graph_v1.py"])
    assert module["main"]() == 2


def test_retired_files_are_absent_and_consumed_input_is_retained():
    assert len(SCOPE["removed"]) == 51
    assert all(not (ROOT / p["path"]).exists() for p in SCOPE["removed"])
    assert (
        ROOT / "config/governance/current_system_interaction_authority_map_v1/source_v1.json"
    ).is_file()
    for item in SCOPE["retained_consumed_documents"]:
        assert (ROOT / item["path"]).is_file()


def test_documentation_scope_cannot_authorize_trading_source_changes():
    assert not ATLAS["allowed"]("src/trading/master_v2/double_play_entry_exit_policy_v0.py", SCOPE)
    assert not ATLAS["allowed"]("config/live_policies.toml", SCOPE)
    assert not ATLAS["allowed"]("runtime/current_productive/new_state.json", SCOPE)


def test_law_views_are_deterministic_and_bound_to_frozen_source():
    first = PROJECTION["render_law_views"](LAW, ROOT)
    assert first == PROJECTION["render_law_views"](LAW, ROOT)
    assert len(first) == 5
    assert all(LAW["baseline_sha"] in view and "AUTHORITY=NONE" in view for view in first.values())


def test_externalized_archives_do_not_include_runtime_or_current_source_inputs():
    rows = SCOPE["externalized_archives"]
    assert len(rows) == 82
    assert all(ATLAS["historical_archive_scope"](row["path"]) for row in rows)
    assert all(not (ROOT / row["path"]).exists() for row in rows)
    assert all(row["role"] == "HISTORICAL_ARCHIVE_NOT_CURRENT_PRODUCT_INPUT" for row in rows)


@pytest.mark.parametrize(
    "path",
    [
        "src/trading/master_v2/double_play_entry_exit_policy_v0.py",
        "runtime/current_productive/state.json",
        "config/live_policies.toml",
        "DISASTER_RECOVERY_other/../../src/current.py",
        ".worktrees/current/src/module.py",
    ],
)
def test_historical_archive_scope_cannot_silently_retire_product_inputs(path):
    assert not ATLAS["historical_archive_scope"](path)
