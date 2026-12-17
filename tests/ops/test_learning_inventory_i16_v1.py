"""I16 inventory controls. Never run a slot, scheduler or production config writer."""

import ast
import csv
from pathlib import Path

import pytest

from scripts.ops import learning_inventory_i16_v1 as audit


def reviewed_files():
    with audit.REGISTER.open(encoding="utf-8", newline="") as stream:
        return {r["path"]: r["blob"] for r in csv.DictReader(stream, delimiter="\t")}


def test_complete_core_and_distinct_decisions():
    files = reviewed_files()
    decisions = audit.register(files)
    assert len(decisions) == 465
    assert sum(p.startswith(audit.LEGACY) for p in decisions) == 97
    assert decisions["scripts/run_learning_apply_cycle.py"]["decision"] == "DEPRECATE_REMOVE_LATER"
    assert decisions["src/experiments/topn_promotion.py"]["decision"] == "REUSE_AS_RESEARCH_ONLY"
    assert decisions["src/core/peak_config.py"]["decision"] == "KEEP_AND_HARDEN"
    assert decisions["src/experiments/live_session_registry.py"]["decision"] == "KEEP_AND_HARDEN"


@pytest.mark.parametrize("change", ["new", "replacement", "deletion", "target"])
def test_changed_scope_requires_review(change):
    files = reviewed_files()
    path = "src/meta/learning_loop/bridge.py"
    if change == "replacement":
        files[path] = "0" * 40
    elif change == "deletion":
        del files[path]
    elif change == "target":
        files["config/auto/learning.override.toml"] = "a" * 40
    else:
        files["src/governance/promotion_loop/new.py"] = "b" * 40
    with pytest.raises(ValueError):
        audit.register(files)


def test_resealed_classification_is_not_a_source_review(tmp_path, monkeypatch):
    file = tmp_path / "inventory.tsv"
    file.write_bytes(audit.REGISTER.read_bytes().replace(b"KEEP_AND_HARDEN", b"UNKNOWN"))
    monkeypatch.setattr(audit, "REGISTER", file)
    with pytest.raises(ValueError, match="Unreviewed register"):
        audit.register(reviewed_files())


def test_static_consumers_do_not_execute_or_count_docstrings_as_calls(monkeypatch):
    source = {
        "src/meta/__init__.py": b"from .work import read as load",
        "src/meta/work.py": b"def read(): pass\ndef action(): read()",
        "scripts/c.py": b"from src.meta import load as run\ndef invoke(): run()",
        "scripts/d.py": b"import src.meta.work as api\nindirect = api.read\nindirect()",
        "scripts/e.py": b"import src.meta.work\nsrc.meta.work.read()",
        "scripts/f.py": b"from src.meta.work import read\n'read()'\nraise RuntimeError()",
        "src/meta/unknown.py": b"import importlib\nimportlib.import_module(name)",
        "hint.md": b"learning_loop\napply_proposals_to_live_overrides()",
    }
    monkeypatch.setattr(audit, "sources", lambda _: source.items())
    report = audit.inspect_sources({p: "dummy" for p in source}, {"src/meta/work.py": {}})
    work = report["components"]["src/meta/work.py"]
    assert work["calls_within"] == [("action", 2, "read")]
    assert [(p, fn, s) for p, fn, _, s in work["called_by"]] == [
        ("scripts/c.py", "invoke", "read"),
        ("scripts/d.py", "<module>", "read"),
        ("scripts/e.py", "<module>", "read"),
    ]
    assert report["references"]["hint.md"]["apply_proposals_to_live_overrides"] == [2]
    assert report["components"]["src/meta/unknown.py"]["dynamic"]
    assert "hint.md" not in report["components"]


def test_reexport_cycle_terminates():
    aliases = {"a": {"run": {"b.run"}}, "b": {"run": {"a.run"}}}
    assert audit.resolve("a.run", {"a": "a.py", "b": "b.py"}, aliases)


def test_distinguish_write_sites_from_comments():
    idx = audit.Index("src/meta/e.py")
    idx.visit(ast.parse("def emit():\n 'staging.replace(other)'\n staging.replace(final)"))
    assert idx.moves == [("emit", 3, "final")]


@pytest.mark.parametrize(
    "target",
    ["portfolio.leverage", "strategy.trigger_delay", "macro.regime_weight", "risk.stop_loss"],
)
def test_transport_does_not_authorize_target(target):
    from src.meta.learning_loop.bridge import normalize_patches
    from src.meta.learning_loop.contract_safety_v1 import validate_patch_target

    patch = {"target": target, "new_value": 1}
    assert normalize_patches(patch) == [patch]
    assert not validate_patch_target(target).valid


def test_confidence_cannot_grant_eligibility():
    from src.meta.learning_loop.models import ConfigPatch, PatchStatus
    from src.governance.promotion_loop import engine

    patch = ConfigPatch(
        id="i16",
        target="research.feature",
        old_value=0,
        new_value=1,
        status=PatchStatus.APPLIED_OFFLINE,
        confidence_score=1.0,
    )
    candidates = engine.build_promotion_candidates_from_patches([patch])
    assert len(candidates) == 1 and candidates[0].eligible_for_live is False
    decisions = engine.filter_candidates_for_live(candidates)
    assert decisions[0].status is engine.DecisionStatus.REJECTED_BY_POLICY
    assert engine.build_promotion_proposals(decisions) == []


def test_topn_export_precedes_even_a_negative_review(tmp_path, monkeypatch):
    import pandas as pd
    from src.experiments import topn_promotion as top
    from src.governance.policy_critic import auto_apply_gate as gate

    monkeypatch.chdir(tmp_path)
    file = tmp_path / "sweep_top_candidates.toml"
    file.write_text("sentinel = true\n")
    seen = []

    def refuse(**kwargs):
        seen.append(file.read_bytes())
        return gate.AutoApplyDecision(False, gate.ApplyMode.BLOCKED, "i16", "test")

    monkeypatch.setattr(gate, "evaluate_policy_critic_before_apply", refuse)
    path, report = top.export_top_n_with_policy_check(
        pd.DataFrame([{"rank": 1, "param_period": 2}]),
        top.TopNPromotionConfig("sweep", output_path=tmp_path),
        auto_apply=True,
    )
    assert path == file and b"sentinel" not in path.read_bytes()
    assert seen == [path.read_bytes()]
    assert report["auto_apply_decision"]["allowed"] is False
    assert set(tmp_path.iterdir()) == {file}


def staging_modules():
    with audit.REGISTER.open(encoding="utf-8", newline="") as stream:
        return [
            r["path"]
            for r in csv.DictReader(stream, delimiter="\t")
            if "staging.replace" in r["reason"]
        ]


@pytest.mark.parametrize("path", staging_modules())
def test_evidence_directory_boundary(path, monkeypatch, tmp_path):
    """Probe only validation. Do not require future versions to reproduce a missing guard."""
    import importlib
    from src.meta.learning_loop import learning_output_v1 as output
    from src.ops.gates.risk_gate import KILL_SWITCH_STATE_PATH_ENV_VARS

    assert len(staging_modules()) == 41
    target = importlib.import_module(audit.module(path))
    monkeypatch.setattr(output, "_CHECKOUT", tmp_path)
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(tmp_path / "base.toml"))
    for name in KILL_SWITCH_STATE_PATH_ENV_VARS:
        monkeypatch.setenv(name, str(tmp_path / "switch" / "state"))
    # Remove just the unrelated ban on temporary roots for this isolated probe.
    monkeypatch.setattr(target, "is_under_tmp", lambda p: False)
    (tmp_path / "config").mkdir()
    target._validate_output_target(tmp_path / "ordinary")
    checked = []
    for directory in (tmp_path / "config" / "probe", tmp_path / "switch"):
        try:
            target._validate_output_target(directory)
        except ValueError as exc:
            assert "Reserved" in str(exc)
            checked.append(directory)
    with audit.REGISTER.open(encoding="utf-8", newline="") as stream:
        row = next(row for row in csv.DictReader(stream, delimiter="\t") if row["path"] == path)
    if "Zielschutz für reservierte Pfade" in row["reason"]:
        assert len(checked) == 2
    assert list(tmp_path.rglob("*")) == [tmp_path / "config"]


def test_writer_analysis_keeps_missing_check_and_wrong_order_visible():
    path = audit.LEGACY[0] + "writer.py"
    guard = audit.LEGACY[0] + "learning_output_v1.py"
    output = audit.writer_checks(
        {
            guard: {
                "called_by": [(path, "unrelated", 4, "reject_reserved_learning_target")],
                "staging_replace": [],
            },
            path: {
                "staging_replace": [("publish", 5, "final")],
                "calls_within": [
                    ("publish", 9, "_validate_output_target"),
                    ("other", 1, "_validate_output_target"),
                ],
            },
        }
    )
    assert output[path]["checks"] == []
    assert output[path]["reserved_call"] is None
