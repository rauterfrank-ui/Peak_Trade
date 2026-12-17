"""I17. Perturb one source at a time through the I07 registration and both readers."""

from copy import deepcopy
from hashlib import sha256
import subprocess

import pytest

from scripts.ops import prepare_double_play_preregistration_v1 as cli
from scripts.ops import verify_double_play_identity_i17_v1 as audit
from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import double_play_preregistration_v1 as plan
from tests.ops.test_double_play_preregistration_v1 import Trial

GROUPS = {k: paths + cli.EXTRA.get(k, []) for k, paths in cli.registration.FILES.items()}
FILES = sorted(set().union(*GROUPS.values()))


def issue(trial, components):
    trial.source["components"] = components
    trial.r["draft"] = plan.draft(trial.q, trial.source)["sha256"]
    return trial.register()


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("question", plan.QUESTIONS)
def test_one_source_change_reaches_both_arms_and_consumers(name, question, monkeypatch):
    assert len(FILES) == 65 and len(GROUPS) == 13
    clock = [0]
    monkeypatch.setattr(plan, "time_ns", lambda: clock[0])
    before = Trial(clock, question)
    inputs = {group: {p: plan.digest(p) for p in paths} for group, paths in GROUPS.items()}
    old = issue(before, inputs)
    changed = deepcopy(inputs)
    affected = {group for group, paths in GROUPS.items() if name in paths}
    for group in affected:
        changed[group][name] = plan.digest(["changed", name])
    after = Trial(clock, question)
    new = issue(after, changed)
    for reader in ("OPT", "GVEF"):
        with pytest.raises(ValueError, match="SOURCE"):
            plan.review(lambda: after.source, old, trusted_order=before.anchor, reader=reader)
        result = plan.review(lambda: after.source, new, trusted_order=after.anchor, reader=reader)
        assert result["body"]["authority"] == "NONE"
        assert result["body"]["plan"]["arms"] == new["body"]["arms"]
    for role, arm in old["body"]["arms"].items():
        other = new["body"]["arms"][role]
        assert arm["experiment"] != other["experiment"]
        a, b = arm["identity"], other["identity"]
        different = {g for g in GROUPS if a[g + "_digest"] != b[g + "_digest"]}
        assert different == affected
        assert (a["cost_model_digest"] != b["cost_model_digest"]) == bool(
            affected & {"fee_model", "slippage_model", "funding_model"}
        )
        assert (a["trading_decision_core_digest"] != b["trading_decision_core_digest"]) == bool(
            affected.intersection(sl01._TRADING_DECISION_CORE_COMPONENTS)
        )
        assert a["dataset_digest"] == b["dataset_digest"]
        assert a["split_policy_digest"] == b["split_policy_digest"]


def test_source_rechecks_git_even_if_status_looks_clean(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(cli, "ROOT", root)
    monkeypatch.setattr(cli.registration, "FILES", {"sample": ["example"]})
    path = root / "example"
    path.write_bytes(b"actual")
    blob = subprocess.check_output(
        ["git", "hash-object", "--stdin"], input=path.read_bytes()
    ).strip()
    entry = b"100644 blob " + blob + b"\texample\0"
    monkeypatch.setattr(cli.subprocess, "check_output", lambda *a, **k: entry)
    assert cli._components("a" * 40) == {"sample": {"example": sha256(b"actual").hexdigest()}}
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="GIT_CONTENT"):
        cli._components("a" * 40)
    path.rename(root / "other")
    path.symlink_to(root / "other")
    with pytest.raises(ValueError, match="SOURCE_PATH"):
        cli._components("a" * 40)
    entry = b""
    with pytest.raises(ValueError, match="GIT_PATHS"):
        cli._components("a" * 40)


def test_wrong_archive_never_reaches_history(tmp_path):
    (tmp_path / "I07-fake.json").write_text("{}")
    with pytest.raises(ValueError, match="I07_BYTES"):
        audit._drafts(tmp_path, {})
    (tmp_path / "Schritt-11-fake.json").write_text("{}")
    with pytest.raises(ValueError, match="PLAN11_BYTES"):
        audit._records(tmp_path)


def test_drift_is_separate_from_historical_evidence(tmp_path, monkeypatch):
    snapshot = dict(revision="a" * 40, environment={})
    old = dict(readers={"GVEF": "original"}, current_source_drift=[])
    observed = dict(old, current_source_drift=["now"])
    monkeypatch.setattr(cli, "source", lambda: snapshot)
    monkeypatch.setattr(audit, "_drafts", lambda *args: (old, {}))
    monkeypatch.setattr(cli, "historical", lambda _: observed)
    monkeypatch.setattr(audit, "_records", lambda _: {})
    result = audit.verify(tmp_path)["body"]
    assert result["history"] == observed and result["authority"] == "NONE"
    for key in ("second_environment_verified", "independent_test_allowed", "training_allowed"):
        assert result[key] is False
    observed["readers"] = {"GVEF": "other"}
    with pytest.raises(ValueError, match="HISTORY"):
        audit.verify(tmp_path)
    observed["readers"] = old["readers"]
    states = iter([snapshot, dict(snapshot, revision="b" * 40)])
    monkeypatch.setattr(cli, "source", lambda: next(states))
    with pytest.raises(ValueError, match="CHANGED"):
        audit.verify(tmp_path)
