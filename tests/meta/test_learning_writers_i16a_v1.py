"""I16a: publication boundaries for the original 35 writers and the Top-N export."""

import ast
import csv
import importlib
from pathlib import Path

import pandas as pd
import pytest
import toml

from scripts.ops.learning_inventory_i16_v1 import REGISTER, ROOT, module
from src.experiments import topn_promotion as top
from src.governance.policy_critic import auto_apply_gate as policy
from src.meta.learning_loop import evidence_output_v1 as output
from src.ops.gates.risk_gate import KILL_SWITCH_STATE_PATH_ENV_VARS


def paths():
    with REGISTER.open(encoding="utf-8", newline="") as stream:
        return [
            r["path"]
            for r in csv.DictReader(stream, delimiter="\t")
            if "Eigene Zielprüfung vor staging.replace." in r["reason"]
        ]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(output.learning_output_v1, "_CHECKOUT", tmp_path)
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(tmp_path / "external" / "base.toml"))
    for name in KILL_SWITCH_STATE_PATH_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.mark.parametrize("path", paths())
def test_each_writer_reaches_protected_publication(path, checkout, monkeypatch):
    assert len(set(paths())) == 35
    writer = importlib.import_module(module(path))
    tree = ast.parse((ROOT / path).read_bytes())
    # Check the consumer as well as the shared function. A validator alone
    # cannot prevent replacement in the interval before the final rename.
    owners = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and any(
            isinstance(c, ast.Call) and ast.unparse(c.func) == "stage_research" for c in ast.walk(n)
        )
    ]
    assert len(owners) == 1
    calls = {ast.unparse(c.func): c.lineno for c in ast.walk(owners[0]) if isinstance(c, ast.Call)}
    assert calls["_validate_output_target"] < calls["stage_research"] < calls["publish"]
    assert not calls.keys() & {"staging.replace", "shutil.rmtree", "staging.rename"}
    assert writer.stage_research is output.stage_research
    # Pretend temp storage is an admissible archive. Keep every other gate.
    monkeypatch.setattr(writer, "is_under_tmp", lambda _: False)
    target = checkout / "result"
    stage = checkout / ".stage"
    writer._validate_output_target(target)
    with pytest.raises(ValueError, match="Reserved"):
        with writer.stage_research(stage, target, ValueError) as publish:
            (stage / "file").write_bytes(b"test")
            monkeypatch.setenv(KILL_SWITCH_STATE_PATH_ENV_VARS[0], str(target / "file"))
            publish()
    assert not stage.exists() and not target.exists()


@pytest.mark.parametrize("key", ["PEAK_TRADE_CONFIG_PATH", *KILL_SWITCH_STATE_PATH_ENV_VARS])
@pytest.mark.parametrize("relative", ["archive", "archive/child", "archive/child/item"])
def test_missing_reserved_path_and_descendants(checkout, monkeypatch, key, relative):
    monkeypatch.setenv(key, "archive/child")
    with pytest.raises(ValueError, match="Reserved"):
        output.publish_research_file(checkout / relative, b"test")
    assert not (checkout / "archive").exists()


@pytest.mark.parametrize(
    "name",
    [
        "external/bounded_live.toml",
        "data/kill_switch/state.json",
        "config/new",
        "src/test",
        "runtime/new",
        "scripts/output",
        ".git/info",
        "other/CONFIG/item",
        "other/../result",
    ],
)
def test_reserved_or_ambiguous_destinations(checkout, name):
    (checkout / "other").mkdir()
    (checkout / "other" / ".git").touch()
    with pytest.raises(ValueError):
        output.publish_research_file(checkout / name, b"test")
    assert not (checkout / name).exists()


@pytest.mark.parametrize("competing", [False, True])
def test_exclusive_racing_directory_and_nested_cleanup(checkout, competing):
    target = checkout / "final"
    staging = checkout / ".staging"
    with pytest.raises(ValueError, match="publication refused"):
        with output.stage_research(staging, target, ValueError) as publish:
            (staging / "sub").mkdir()
            (staging / "sub" / "item").write_bytes(b"mine")
            target.mkdir()
            if competing:
                (target / "other").write_bytes(b"theirs")
            publish()
    assert target.is_dir() and not staging.exists()
    if competing:
        assert (target / "other").read_bytes() == b"theirs"


def test_reused_stage_name_and_late_readback_do_not_delete_another_result(checkout):
    stage, final = checkout / ".stage", checkout / "final"
    with pytest.raises(RuntimeError, match="readback"):
        with output.stage_research(stage, final, ValueError) as publish:
            (stage / "mine").touch()
            publish()
            final.rename(checkout / "saved")
            final.mkdir()
            (final / "other").touch()
            raise RuntimeError("readback")
    assert (final / "other").is_file() and (checkout / "saved" / "mine").is_file()
    with pytest.raises(ValueError, match="changed"):
        with output.stage_research(stage, checkout / "next", ValueError) as publish:
            stage.rename(checkout / "moved")
            stage.mkdir()
            (stage / "other").touch()
            publish()
    assert (stage / "other").is_file()


def test_no_redirected_replay_or_write(checkout):
    archive = checkout / "archive"
    archive.mkdir()
    link = checkout / "link"
    link.symlink_to(archive, target_is_directory=True)
    with pytest.raises(ValueError):
        output.publish_research_file(link / "item", b"x")
    assert not list(archive.iterdir())
    original = archive / "original"
    original.write_bytes(b"unchanged")
    for alias in (archive / "symbolic", archive / "hard"):
        if alias.name == "hard":
            alias.hardlink_to(original)
        else:
            alias.symlink_to(original)
        with pytest.raises(ValueError):
            output.validate_manifest_file(alias, ValueError)
    assert original.read_bytes() == b"unchanged"


def frame():
    return pd.DataFrame([{"rank": 1, "metric_total_return": 0.1, "param_period": 2}])


@pytest.mark.parametrize("sweep", ["", "..", "../s", "/s", "s/a", "a\\b", "bad\nname"])
def test_invalid_sweep_name(checkout, sweep):
    with pytest.raises(ValueError):
        top.export_top_n(frame(), top.TopNPromotionConfig(sweep))
    assert not list(checkout.iterdir())


@pytest.mark.parametrize("review", ["deny", "error", "inconsistent", "allow"])
def test_top_n_review_precedes_first_write_and_binds_bytes(checkout, monkeypatch, review):
    seen = []

    def evaluate(**args):
        seen.append(args)
        assert not list(checkout.iterdir())
        if review == "error":
            raise RuntimeError("unavailable")
        return policy.AutoApplyDecision(
            review != "deny",
            policy.ApplyMode.AUTO if review == "allow" else policy.ApplyMode.BLOCKED,
            "test",
            "test",
        )

    monkeypatch.setattr(policy, "evaluate_policy_critic_before_apply", evaluate)
    cfg = top.TopNPromotionConfig("study")
    path, report = top.export_top_n_with_policy_check(frame(), cfg, auto_apply=True)
    assert len(seen) == 1 and seen[0]["fail_closed"] is True
    if review != "allow":
        assert report["auto_apply_decision"]["allowed"] is False
        assert path is None and report["export_path"] is None
        assert not list(checkout.iterdir())
        return
    assert path == Path(report["export_path"]) and seen[0]["changed_files"] == [str(path)]
    assert seen[0]["diff_text"] == "+++ b/" + str(path) + "\n" + path.read_bytes().decode()
    assert toml.loads(path.read_text())["candidates"][0]["params"] == {"period": 2}
    with pytest.raises(FileExistsError):
        top.export_top_n(frame(), cfg)
    assert list(path.parent.iterdir()) == [path]


def test_top_n_conflict_and_reserved_targets(checkout, monkeypatch):
    cfg = top.TopNPromotionConfig("study", output_path=checkout)
    path = checkout / "study_top_candidates.toml"
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(path))
    with pytest.raises(ValueError, match="Reserved"):
        top.export_top_n(frame(), cfg)
    assert not list(checkout.iterdir())
    monkeypatch.delenv("PEAK_TRADE_CONFIG_PATH")

    def race(*args, **kwargs):
        path.write_bytes(b"other")
        raise FileExistsError

    monkeypatch.setattr(output.os, "link", race)
    with pytest.raises(FileExistsError):
        top.export_top_n(frame(), cfg)
    assert list(checkout.iterdir()) == [path] and path.read_bytes() == b"other"


@pytest.mark.parametrize(
    "name",
    ["previous.json", "snapshot/child", "SNAPSHOT/member", "external/base.toml", "config/new"],
)
def test_drift_report_cannot_overwrite_or_join_snapshot(checkout, monkeypatch, name):
    from scripts import run_venue_capability_snapshot_v1 as cli

    previous = checkout / "previous.json"
    previous.write_text("{}")
    monkeypatch.setattr(cli, "parse_venue_capability_input", lambda raw: raw)
    monkeypatch.setattr(
        cli, "produce_venue_capability_snapshot_v1", lambda **kw: pytest.fail("too late")
    )
    assert (
        cli.main(
            [
                "--input-json",
                str(previous),
                "--output-dir",
                "snapshot",
                "--baseline-snapshot-json",
                str(previous),
                "--drift-output-json",
                name,
            ]
        )
        == cli.EXIT_CONTRACT_ERROR
    )
    assert list(checkout.iterdir()) == [previous] and previous.read_text() == "{}"


def test_recheck_reservations_before_top_n_commit(checkout, monkeypatch):
    path = checkout / "study_top_candidates.toml"

    def allow(**kwargs):
        monkeypatch.setenv(KILL_SWITCH_STATE_PATH_ENV_VARS[0], str(path))
        return policy.AutoApplyDecision(True, policy.ApplyMode.AUTO, "test", "test")

    monkeypatch.setattr(policy, "evaluate_policy_critic_before_apply", allow)
    with pytest.raises(ValueError, match="Reserved"):
        top.export_top_n_with_policy_check(
            frame(), top.TopNPromotionConfig("study", output_path=checkout), auto_apply=True
        )
    assert not list(checkout.iterdir())


def test_operator_cli_sweep_to_toml_and_existing_target(checkout, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "path", sys.path.copy())
    from scripts import promote_sweep_topn as cli

    args = ["--sweep-name", "study", "--experiments-dir", ".", "--top-n", "1"]
    sweep = checkout / "study.csv"
    sweep.write_text("metric_total_return,param_period\n0.1,2\n0.4,8\n")
    assert cli.main(args) == 0
    target = checkout / "reports" / "sweeps" / "study_top_candidates.toml"
    original = target.read_bytes()
    candidates = toml.loads(original.decode())["candidates"]
    assert len(candidates) == 1 and candidates[0]["params"]["period"] == 8
    sweep.write_text("metric_total_return,param_period\n0.6,4\n")
    assert cli.main(args) == 1
    assert target.read_bytes() == original
    assert cli.main([*args, "--output", "config"]) == 1
    assert not (checkout / "config").exists()


def test_real_policy_rejects_missing_surfaces_before_export(checkout):
    path, report = top.export_top_n_with_policy_check(
        frame(), top.TopNPromotionConfig("study"), auto_apply=True, layer_id="L1"
    )
    decision = report["auto_apply_decision"]
    assert decision["allowed"] is False
    assert "Learnable surfaces" in decision["reason"]
    assert path is None and not list(checkout.iterdir())
