"""I29. Old pins bind whole documents. New execution and parent checks stay strict."""

from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.ops import prepare_double_play_acceptance_v1 as acceptance
from scripts.ops import prepare_double_play_feedback_v1 as feedback
from scripts.ops import prepare_double_play_robustness_review_v1 as review
from scripts.ops import prepare_double_play_test_recovery_v1 as recovery
from scripts.ops import verify_historical_learning_i29_v1 as audit
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments import canonical_research_result_to_meta_input_v1 as meta
from src.experiments.double_play_comparison_lock_v1 import digest, sealed


def test_only_verified_source_map_can_change_at_i10(monkeypatch):
    old = sealed(dict(source_changes={"old": {}}, sessions=[1]))
    current = {"reader": dict(historical="a", current="b")}
    args = SimpleNamespace(verify="input", trusted_robustness="fixed")
    monkeypatch.setattr(review, "I10_PACKET", old["sha256"])
    monkeypatch.setattr(review.audit, "read_learning", lambda *args: None)
    monkeypatch.setattr(review.robust, "pinned", lambda *args: {})
    monkeypatch.setattr(review, "protocol", lambda *args: current)
    replay = dict(old["body"], source_changes=current)
    review.verify_saved(old, sealed(replay), args)
    for wrong in (dict(replay, sessions=[True]), dict(replay, source_changes={})):
        with pytest.raises(ValueError, match="ARCHIVE"):
            review.verify_saved(old, sealed(wrong), args)


def test_portfolio_reference_is_exact_and_cannot_be_extended(monkeypatch):
    key = recovery.PORTFOLIO
    saved = sealed(dict(versions={key: recovery.I13_PORTFOLIO}, training_allowed=False))
    monkeypatch.setattr(recovery, "I14_PACKET", saved["sha256"])
    fresh = dict(saved["body"], versions={key: recovery.I25_PORTFOLIO})
    assert recovery.verify_reference(saved, sealed(fresh))["verified"] == saved["sha256"]
    for wrong in (
        dict(fresh, versions={key: "other"}),
        dict(fresh, training_allowed=0),
        dict(fresh, grant=False),
    ):
        with pytest.raises(ValueError, match="REFERENCE"):
            recovery.verify_reference(saved, sealed(wrong))
    with pytest.raises(ValueError, match="REFERENCE"):
        recovery.verify_reference(sealed(dict(saved["body"], training_allowed=True)), sealed(fresh))


def test_checkout_paper_reader_matches_the_i87_replay_pin():
    # Keep source drift visible in CI even without the external archive.
    reader = recovery.forecast_loop
    assert reader.paper_source(recovery.ROOT) == reader.I87_PAPER
    assert reader.I87_PAPER != reader.I55_PAPER
    assert reader.I55_PAPER != reader.ORIGINAL_PAPER
    assert recovery._plan_sources() == (reader.I62_ACCOUNTING, recovery.RESUMABLE_ECONOMICS)
    assert recovery.RESUMABLE_ECONOMICS != recovery.I93_ECONOMICS
    assert recovery.I93_ECONOMICS != recovery.I91_ECONOMICS
    assert recovery.I91_ECONOMICS != recovery.I89_ECONOMICS
    assert recovery.I89_ECONOMICS != recovery.I87_ECONOMICS
    assert recovery.I87_ECONOMICS != recovery.I85_ECONOMICS
    assert recovery.I85_ECONOMICS != recovery.I78_ECONOMICS
    assert recovery.I78_ECONOMICS != recovery.I70_ECONOMICS


@pytest.mark.parametrize(
    "version",
    [
        "I70_ECONOMICS",
        "I78_ECONOMICS",
        "I85_ECONOMICS",
        "I87_ECONOMICS",
        "I89_ECONOMICS",
        "I91_ECONOMICS",
        "I93_ECONOMICS",
        "RESUMABLE_ECONOMICS",
    ],
)
def test_i14_requires_exact_economics_and_development_pair(monkeypatch, tmp_path, version):
    reader = recovery.forecast_loop
    # Exercise all generations even in a shallow checkout without older blobs.
    inputs = dict(recovery.I70_DEV)
    current_paper = version in (
        "I87_ECONOMICS",
        "I89_ECONOMICS",
        "I91_ECONOMICS",
        "I93_ECONOMICS",
        "RESUMABLE_ECONOMICS",
    )
    if current_paper:
        inputs.update(recovery.I87_FUNDING)
    for name in (reader.ACCOUNTING, reader.PAPER_SOURCE, recovery.ECONOMICS, *inputs):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((recovery.ROOT / name).read_bytes())
    economics = tmp_path / recovery.ECONOMICS
    source = tmp_path / reader.PAPER_SOURCE
    current = source.read_bytes()
    monkeypatch.setattr(reader, "I55_PAPER", sha256(b"I55").hexdigest())
    if not current_paper:
        source.write_bytes(b"I55")
    if version != "RESUMABLE_ECONOMICS":
        economics.write_bytes(version.encode())
        monkeypatch.setattr(recovery, version, sha256(economics.read_bytes()).hexdigest())
    monkeypatch.setattr(recovery, "ROOT", tmp_path)
    old = sealed(dict(plan=dict(changed={}), versions={recovery.PORTFOLIO: recovery.I13_PORTFOLIO}))
    monkeypatch.setattr(recovery, "I14_PACKET", old["sha256"])
    changes = {
        recovery.ECONOMICS: dict(
            historical=recovery.PLAN_ECONOMICS, current=getattr(recovery, version)
        ),
        reader.ACCOUNTING: dict(historical=reader.PLAN_ACCOUNTING, current=reader.I62_ACCOUNTING),
        reader.PAPER_SOURCE: dict(
            historical=reader.ORIGINAL_PAPER, current=reader.paper_source(tmp_path)
        ),
        **inputs,
    }

    def replay(entries):
        return sealed(
            dict(plan=dict(changed=entries), versions={recovery.PORTFOLIO: recovery.I25_PORTFOLIO})
        )

    recovery.verify_reference(old, replay(changes))
    valid = source.read_bytes()
    source.write_bytes(b"I55" if current_paper else current)
    with pytest.raises(ValueError, match="I14_PAPER_SOURCE"):
        recovery.verify_reference(old, replay(changes))
    source.write_bytes(valid)
    other = recovery.I78_ECONOMICS if version == "I70_ECONOMICS" else recovery.I70_ECONOMICS
    wrong = dict(changes)
    wrong[recovery.ECONOMICS] = dict(changes[recovery.ECONOMICS], current=other)
    with pytest.raises(ValueError, match="I14_REFERENCE"):
        recovery.verify_reference(old, replay(wrong))
    for name in inputs:
        wrong = dict(changes)
        wrong.pop(name)
        with pytest.raises(ValueError, match="I14_REFERENCE"):
            recovery.verify_reference(old, replay(wrong))
        wrong[name] = dict(changes[name], current="other")
        with pytest.raises(ValueError, match="I14_REFERENCE"):
            recovery.verify_reference(old, replay(wrong))
        path = tmp_path / name
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        reason = "I14_FUNDING_SOURCE" if name in recovery.I87_FUNDING else "I14_DEV_SOURCE"
        with pytest.raises(ValueError, match=reason):
            recovery.verify_reference(old, replay(changes))
        path.write_bytes(original)

    economics.write_bytes(economics.read_bytes() + b" ")
    with pytest.raises(ValueError, match="I14_PLAN_SOURCE"):
        recovery.verify_reference(old, replay(changes))


@pytest.mark.parametrize("i55,i62", [(False, False), (True, False), (True, True)])
def test_i14_preserves_paper_drift_and_binds_exact_sources(monkeypatch, tmp_path, i55, i62):
    for name in ("PLAN_ACCOUNTING", "I45_ECONOMICS", "I62_ACCOUNTING", "I62_ECONOMICS"):
        monkeypatch.setattr(
            recovery.forecast_loop if name.endswith("ACCOUNTING") else recovery,
            name,
            sha256(name.encode()).hexdigest(),
        )
    accounting = tmp_path / recovery.forecast_loop.ACCOUNTING
    economics = tmp_path / recovery.ECONOMICS
    for path in (accounting, economics):
        path.parent.mkdir(parents=True, exist_ok=True)
    accounting.write_bytes(b"I62_ACCOUNTING" if i62 else b"PLAN_ACCOUNTING")
    economics.write_bytes(b"I62_ECONOMICS" if i62 else b"I45_ECONOMICS")
    reader = recovery.forecast_loop
    monkeypatch.setattr(recovery, "ROOT", tmp_path)
    monkeypatch.setattr(reader, "ORIGINAL_PAPER", sha256(b"old").hexdigest())
    monkeypatch.setattr(reader, "I55_PAPER", sha256(b"new").hexdigest())
    source = tmp_path / reader.PAPER_SOURCE
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"new" if i55 else b"old")
    key = recovery.ECONOMICS
    prior = {"entry": dict(historical="a", current="b")}
    plan = dict(files=46, changed=prior)
    saved = sealed(dict(plan=plan, versions={recovery.PORTFOLIO: recovery.I13_PORTFOLIO}))
    monkeypatch.setattr(recovery, "I14_PACKET", saved["sha256"])
    pair = dict(historical=recovery.PLAN_ECONOMICS, current=recovery.I45_ECONOMICS)
    old = {**prior, key: pair}
    paper = dict(historical=reader.ORIGINAL_PAPER, current=reader.I55_PAPER)
    new = {**old, reader.PAPER_SOURCE: paper}
    changes = new if i55 else old
    if i62:
        changes = {
            **new,
            key: dict(pair, current=recovery.I62_ECONOMICS),
            recovery.forecast_loop.ACCOUNTING: dict(
                historical=recovery.forecast_loop.PLAN_ACCOUNTING,
                current=recovery.forecast_loop.I62_ACCOUNTING,
            ),
        }
    fresh = dict(
        plan=dict(plan, changed=changes), versions={recovery.PORTFOLIO: recovery.I25_PORTFOLIO}
    )
    replay = sealed(fresh)
    assert recovery.verify_reference(saved, replay)["replay_sha256"] == replay["sha256"]
    for wrong in (
        prior,
        old if i55 else new,
        {**new, reader.PAPER_SOURCE: dict(paper, historical="other")},
        {**new, reader.PAPER_SOURCE: dict(paper, current="other")},
        {key: pair},
        {**changes, "extra": pair},
        {**changes, key: dict(pair, historical="other")},
        {**changes, key: dict(pair, current="other")},
    ):
        with pytest.raises(ValueError, match="I14_REFERENCE"):
            recovery.verify_reference(saved, sealed(dict(fresh, plan=dict(plan, changed=wrong))))
    assert saved["body"]["plan"]["changed"] == prior
    if i62:
        with pytest.raises(ValueError, match="I14_REFERENCE"):
            recovery.verify_reference(saved, sealed(dict(fresh, plan=dict(plan, changed=new))))
        for mixed in (b"PLAN_ACCOUNTING", b"unknown"):
            accounting.write_bytes(mixed)
            with pytest.raises(ValueError, match="PLAN_SOURCE"):
                recovery.verify_reference(saved, replay)
        accounting.write_bytes(b"I62_ACCOUNTING")
    source.write_bytes(b"unknown")
    with pytest.raises(ValueError, match="PAPER_SOURCE"):
        recovery.verify_reference(saved, replay)


def test_step13_requires_both_pinned_projections_and_preserves_input(tmp_path, monkeypatch):
    reader = recovery.forecast_loop
    monkeypatch.setattr(reader.original, "ROOT", tmp_path)
    monkeypatch.setattr(reader, "ORIGINAL_PAPER", sha256(b"old").hexdigest())
    monkeypatch.setattr(reader, "I55_PAPER", sha256(b"new").hexdigest())
    path = tmp_path / reader.PAPER_SOURCE
    path.parent.mkdir(parents=True)
    before = dict(sources={reader.PAPER_SOURCE: reader.ORIGINAL_PAPER, "other": "fixed"}, value=1)
    after = dict(before, sources={**before["sources"], reader.PAPER_SOURCE: reader.I55_PAPER})
    original = deepcopy(before)
    monkeypatch.setattr(reader, "STEP13_I29", digest(before))
    monkeypatch.setattr(reader, "STEP13_I55", digest(after))
    path.write_bytes(b"old")
    assert reader.paper_replay(before) == (before, digest(before))
    path.write_bytes(b"new")
    assert reader.paper_replay(before) == (after, digest(after))
    account = tmp_path / reader.ACCOUNTING
    account.parent.mkdir(parents=True)
    account.write_bytes(b"current")
    monkeypatch.setattr(reader, "I62_ACCOUNTING", sha256(account.read_bytes()).hexdigest())
    current = dict(after, sources={**after["sources"], reader.ACCOUNTING: reader.I62_ACCOUNTING})
    historical = dict(
        original, sources={**original["sources"], reader.ACCOUNTING: reader.PLAN_ACCOUNTING}
    )
    assert reader.historical_paths_spec(current) == historical
    with pytest.raises(ValueError, match="ACCOUNTING_SOURCE"):
        reader.historical_paths_spec(
            historical
            | {"sources": {**historical["sources"], reader.PAPER_SOURCE: reader.I55_PAPER}}
        )
    assert reader.historical_paths_spec(dict(current, value=2)) != historical
    with pytest.raises(ValueError, match="PATHS_SOURCE"):
        reader.historical_paths_spec(before)
    for wrong in (after, dict(before, value=True), dict(before, authority="NONE")):
        with pytest.raises(ValueError, match="REPLAY_SOURCE"):
            reader.paper_replay(wrong)
    monkeypatch.setattr(reader, "STEP13_I55", digest(before))
    with pytest.raises(ValueError, match="I55_REPLAY_SOURCE"):
        reader.paper_replay(before)
    path.write_bytes(b"I87")
    monkeypatch.setattr(reader, "I87_PAPER", sha256(b"I87").hexdigest())
    latest = dict(before, sources={**before["sources"], reader.PAPER_SOURCE: reader.I87_PAPER})
    with pytest.raises(ValueError, match="I87_REPLAY_SOURCE"):
        reader.paper_replay(before)
    monkeypatch.setattr(reader, "STEP13_I87", digest(latest))
    assert reader.paper_replay(before) == (latest, digest(latest))
    path.write_bytes(b"unknown")
    with pytest.raises(ValueError, match="PAPER_SOURCE"):
        reader.paper_replay(before)
    assert before == original


def test_i15_value_99_projects_only_the_exact_accounting_revision(monkeypatch):
    path = recovery.forecast_loop.ACCOUNTING
    current = acceptance.checked(acceptance.ROOT / path)
    original = acceptance.blob(acceptance.study.BASE, path)
    lines = acceptance._value_source(path)
    assert lines == original.decode().splitlines()
    assert lines[204] == current.decode().splitlines()[227]
    for wrong in (
        current + b" ",
        current.replace(b'mark_price=Decimal("0")', b'mark_price=Decimal("1")'),
    ):
        monkeypatch.setattr(acceptance, "checked", lambda p: wrong)
        with pytest.raises(ValueError, match="I15_VALUE_DRIFT"):
            acceptance._value_source(path)


def test_i15_keeps_old_tests_and_reports_both_sources(monkeypatch):
    permissions = acceptance.FILES["I02"]
    reader = str(Path(acceptance.__file__).relative_to(acceptance.ROOT))
    historical = {p: acceptance.sha(p.encode()) for p in (permissions, reader)}
    old = sealed(dict(code=historical, tests=["real"], second_review=None, authority="NONE"))
    monkeypatch.setattr(acceptance, "I15_PACKET", old["sha256"])
    monkeypatch.setattr(acceptance, "blob", lambda revision, path: path.encode())
    code = {p: digest(p) for p in historical}
    monkeypatch.setattr(acceptance, "code", lambda: code)
    fresh = dict(old["body"], code=code)
    result = acceptance.verify_saved(old, sealed(fresh), trusted=old["sha256"])
    assert result["verified"] == old["sha256"] != result["replay_sha256"]
    assert set(result["source_changes"]) == set(historical)
    for wrong in (
        dict(fresh, tests=[]),
        dict(fresh, authority="YES"),
        dict(fresh, second_review="assigned"),
        dict(fresh, code=historical),
    ):
        with pytest.raises(ValueError, match="READBACK|DRIFT"):
            acceptance.verify_saved(old, sealed(wrong), trusted=old["sha256"])
    with pytest.raises(ValueError, match="REPLAY_SEAL"):
        acceptance.verify_saved(old, dict(old, body=fresh), trusted=old["sha256"])


def test_feedback_checks_every_unchanged_module_and_every_result(monkeypatch):
    modules = (feedback.native, feedback.memory)
    source = dict(reader="old", modules={m.__name__: "old" for m in modules} | {"other": "fixed"})
    old = dict(source=source, sessions=[1], training_allowed=False)
    pin = digest(old)
    monkeypatch.setattr(feedback, "STEP21", pin)
    fresh = dict(
        old,
        source=dict(
            reader=sha256(Path(feedback.__file__).read_bytes()).hexdigest(),
            modules={**source["modules"], **feedback._modules(modules)},
        ),
    )
    feedback.verify_replay(old, fresh, pin)
    for wrong in (
        dict(fresh, sessions=[True]),
        dict(fresh, training_allowed=True),
        dict(fresh, source=dict(fresh["source"], modules=feedback._modules(modules))),
    ):
        with pytest.raises(ValueError, match="READBACK"):
            feedback.verify_replay(old, wrong, pin)
    with pytest.raises(ValueError, match="REPORT"):
        feedback.verify_replay(dict(old, sessions=[]), fresh, pin)


def synthetic():
    root = Path(__file__).resolve().parents[2]
    path = (
        root
        / "docs/ops/evidence/durable_research_and_measured_mi_return_restoration_v1_2026_11_04/artifacts/research/archive"
    )
    artifact = "7735bcf778627c8628ecfad83416fcc986c0a5ba944b75346a6966ab77b3523a"
    raw = (path / (artifact + ".json")).read_bytes()
    assert sha256(raw).hexdigest() == artifact
    evidence = json.loads(json.loads(raw)["execution_utf8"])
    return meta.ResearchResultMetaInputV1(
        **{
            k: evidence[k]
            for k in ("search_record", "research_loop_record", "time_horizon", "market_universe")
        }
    )


def test_reference_does_not_change_any_canonical_admission():
    unit = synthetic()
    meta._bind_unit(unit)
    with pytest.raises(ValueError, match="search_inputs"):
        search.validate_canonical_advanced_search_v1(unit.search_record, require_replay=True)
    loop = unit.research_loop_record
    with pytest.raises(ValueError, match="parent mismatch"):
        audit.prior.loop.validate_canonical_automated_offline_research_loop_v1(loop)
    with pytest.raises(ValueError, match="FAILURE_PARENT"):
        audit.prior.loop.validate_failure_parent_v1(
            loop["experiment_record"], loop["failure_records"][0]
        )
    with pytest.raises(ValueError, match="REFERENCE_EXTENSION"):
        meta._bind_unit(replace(unit, late_gaps=(loop["reality_gap_record"],)))


@pytest.mark.parametrize("target", ["failure", "gap", "candidate", "permission"])
def test_synthetic_reference_rejects_resealed_substitutions(target):
    unit = synthetic()
    loop = unit.research_loop_record
    if target == "candidate":
        unit.search_record["candidates"][1]["search_priority_score"] = 1
    elif target == "permission":
        loop["autonomous_promotion"] = 0
    else:
        row = loop["failure_records"][0] if target == "failure" else loop["reality_gap_record"]
        row["evidence_refs"][0]["digest"] = loop["experiment_record"]["integrity"]["content_sha256"]
    for record in (unit.search_record, loop):
        record["integrity"] = dict(
            content_sha256=meta.compute_content_sha256(
                {k: v for k, v in record.items() if k != "integrity"}
            )
        )
    assert not meta._measured_reference(unit.search_record, loop, unit)
    with pytest.raises(ValueError):
        meta._bind_unit(unit)


@dataclass(frozen=True)
class Request:
    existing_failure_records: tuple


def test_parent_substitution_is_ordered_local_and_non_mutating():
    old = dict(failure_record_id="first", evidence_refs=[dict(digest="identity")])
    current = dict(failure_record_id="today", evidence_refs=[dict(digest="record")])
    proven = {"first": (deepcopy(old), current)}
    request = Request((old,))
    assert audit.parents(request, proven).existing_failure_records == (current,)
    assert request.existing_failure_records == (old,)
    for wrong in [(), (old, old), (current,), (old, current)]:
        with pytest.raises(ValueError, match="I29_HISTORY"):
            audit.parents(Request(wrong), proven)
    old["evidence_refs"][0]["digest"] = "alien"
    with pytest.raises(ValueError, match="I29_PARENT"):
        audit.parents(request, proven)


@pytest.mark.parametrize("change", ["revision", "authority", "digest"])
def test_current_inputs_cannot_opt_into_archived_search(change):
    bound = dict(
        identity=dict(fields=dict(git_sha="e876eb0ac77b9371223e46152a2f76734e7daa9f")),
        authority="NONE",
    )
    if change == "revision":
        bound["identity"]["fields"]["git_sha"] = "a" * 40
    result = dict(request_digest=digest(bound), authority="NONE")
    result.update(
        {"authority": "YES"}
        if change == "authority"
        else {"request_digest": "0" * 64}
        if change == "digest"
        else {}
    )
    with pytest.raises(ValueError, match="OPT_ARCHIVE"):
        audit.continuation.archived_optimization_review_v1(None, bound, result, [], None)


def test_resealed_shadow_job_cannot_choose_its_own_pin(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    session, (case, key, _) = next(iter(audit.SHADOW.items()))
    work = tmp_path / ".local/state/peak_trade/scheduled-learning-v1" / session / case / "research"
    run = work / "offline-ddo-research" / key
    rows = [dict(experiment_id=digest(i)) for i in range(3)]

    def write(p, b):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sealed(b)))

    write(work / "chain.json", dict(measurements=rows))
    write(work / "completed" / (key + ".json"), {})
    for path in ["request.json", "result.json"]:
        write(run / path, {})
    for row in rows:
        write(run / "experiments/.research_steps_v1" / row["experiment_id"] / "prepared.json", {})
    with pytest.raises(ValueError, match="I29_PIN"):
        audit.sources(session)


@pytest.mark.parametrize(
    "train,validation,holdout,then,now",
    [
        (1.0, -0.5, -0.1, "FAIL", "FAIL"),
        (1.0, -0.5, 1.0, "PASS", "FAIL"),
        (-0.3, -0.5, 1.0, "PASS", "BLOCKED"),
    ],
)
def test_legacy_split_is_isolated_from_current_validation(train, validation, holdout, then, now):
    metrics = {
        k: dict(sharpe=v, sample_size=360.0)
        for k, v in zip(
            ("train", "validation", "holdout"), (train, validation, holdout), strict=True
        )
    }
    policy = audit.suite.canonical_robustness_policy_v1()
    old = audit.historical_split(metrics, policy)
    current = audit.suite._oos_gate("TRAIN_VALIDATION_HOLDOUT", metrics, policy)
    assert old["status"] == then
    assert current["status"] == now
    if then == "FAIL":
        assert "holdout" in old["reason"] and "validation" in current["reason"]
    metrics["validation"]["sample_size"] = 0
    with pytest.raises(ValueError, match="I29_SPLIT"):
        audit.historical_split(metrics, policy)
