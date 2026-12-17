"""I19. Historical failures must survive readback with their actual evidence and clock."""

from dataclasses import replace

import pytest

from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_failure_memory_v1 as owner
from src.experiments import scheduled_research_evaluation_v1 as panel
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_failure_memory_store_v1 import (
    CanonicalFailureMemoryStoreV1,
    RECORD_FILENAME,
)
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as fixtures
from tests.experiments.test_canonical_failure_memory_v1 import _request

build = owner.build_canonical_failure_memory_record_v1
run = loop.run_canonical_automated_offline_research_loop_v1


def test_replay_does_not_create_instability(tmp_path):
    store = CanonicalFailureMemoryStoreV1(tmp_path)
    r = store.append(build(_request()))
    args = dict(
        hypothesis_fingerprint=r["hypothesis_fingerprint"], parameter_region=r["parameter_region"]
    )
    single = owner.assess_duplicate_hypothesis_v1([r, r], **args)
    assert single == store.assess_duplicate(**args)
    assert single["matching_record_count"] == 1
    assert "DEPRIORITIZE" not in single["actions"]
    other = store.append(build(_request(created_at="2026-08-17T18:00:00.000000001Z")))
    reopened = CanonicalFailureMemoryStoreV1(tmp_path)
    repeated = reopened.assess_duplicate(**args)
    assert repeated == owner.assess_duplicate_hypothesis_v1([other, r, r], **args)
    assert "DEPRIORITIZE" in repeated["actions"]
    assert not repeated["automatic_research_ban"]
    with pytest.raises(ValueError, match="lookahead"):
        reopened.assess_duplicate(known_at=r["created_at"], **args)
    with pytest.raises(ValueError, match="region"):
        reopened.assess_duplicate(**dict(args, parameter_region={"fast": 11}))


@pytest.mark.parametrize("kind", owner.CANONICAL_FAILURE_CLASSES)
def test_one_gate_per_class(kind):
    gate = owner.FAILURE_CLASS_TO_FAILED_GATE[kind]
    req = _request(failure_class=kind, failed_gate=gate, rejection_reason=kind)
    row = build(req)
    assert row["failed_gate"] == gate and row["rejection_reason"] == kind
    other = next(k for k in owner.CANONICAL_FAILURE_CLASSES if k != kind)
    for change in (
        dict(failed_gate=owner.FAILURE_CLASS_TO_FAILED_GATE[other]),
        dict(rejection_reason=other),
    ):
        with pytest.raises(owner.FailureMemoryValidationError):
            build(replace(req, **change))


def reseal(row):
    body = {k: v for k, v in row.items() if k not in {"failure_record_id", "integrity"}}
    body["failure_record_id"] = owner.derive_failure_record_id_v1(body)
    body["integrity"] = {"content_sha256": owner.compute_content_sha256(body)}
    return body


@pytest.mark.parametrize("change", ["date", "extra_parent", "alias", "reason", "missing"])
def test_rehash_does_not_fix_malformed_observation(change):
    row = owner.canonical_record_payload(build(_request()))
    if change == "date":
        row["created_at"] = "2026-02-31T12:00:00Z"
    elif change == "extra_parent":
        row["evidence_refs"].append(dict(row["evidence_refs"][0], ref="e" * 64))
    elif change == "alias":
        row["evidence_refs"].append(dict(kind="STORE_RELATIVE", ref="plan.json ", digest="a" * 64))
    elif change == "reason":
        row["retest_reason"] = " reason "
    else:
        del row["retest_reason"]
    with pytest.raises(owner.FailureMemoryValidationError):
        owner.validate_canonical_failure_memory_record_v1(reseal(row))


@pytest.mark.parametrize("alias", ["folder", "file", "hardlink", "dangling"])
def test_redirected_memory(tmp_path, alias):
    store = CanonicalFailureMemoryStoreV1(tmp_path / "failures")
    fid = store.append(build(_request()))["failure_record_id"]
    path = store.store_root / fid / RECORD_FILENAME
    target = tmp_path / "other"
    if alias == "hardlink":
        target.hardlink_to(path)
    else:
        if alias in ("folder", "dangling"):
            path = path.parent
        path.rename(target)
        path.symlink_to(tmp_path / "absent" if alias == "dangling" else target)
    for read in (store.list_records, lambda: store.get(fid), lambda: store.exists(fid)):
        with pytest.raises(owner.FailureMemoryValidationError, match="linked"):
            read()


def failing(**changes):
    return fixtures._request(
        gap_dimensions=(fixtures._dimension(observed=0.05, threshold=0.001),), **changes
    )


@pytest.mark.parametrize("reason", [None, " ", "unknown", "N/A", "null", "default"])
def test_no_placeholder_or_future_evidence_before_write(reason, tmp_path):
    previous = run(failing())["failure_records"]
    store = CanonicalFailureMemoryStoreV1(tmp_path / "failures")
    with pytest.raises(loop.AutomatedOfflineResearchLoopValidationError, match="retest_reason"):
        run(
            failing(
                existing_failure_records=previous, retest_reason=reason, failure_memory_store=store
            )
        )
    assert not store.store_root.exists()


def test_future_even_with_reason_and_explicit_retest_recorded(tmp_path):
    old = run(failing())["failure_records"]
    req = fixtures._request(existing_failure_records=old, retest_reason="new-cost-evidence")
    with pytest.raises(ValueError, match="lookahead"):
        run(
            replace(
                req,
                created_at="2026-08-18T12:39:59.999999999Z",
                experiment_memory_store=CanonicalExperimentMemoryStoreV1(tmp_path / "absent"),
            )
        )
    assert not (tmp_path / "absent").exists()
    assert run(req)["research_metadata"]["retest_reason"] == req.retest_reason


def multi_failure():
    champion = fixtures._candidate(
        fixtures._identity(seed=7, dataset_digest=fixtures._digest("dataset-b"))
    )
    obs = fixtures._observations(
        robustness_observations=fixtures._complete_observations(
            bad_tick_stress={"bad_tick_count": 999, "max_abs_return": 100.0}
        )
    )
    return failing(champion=champion, experiment_observations=obs)


def test_all_failure_sources_resolve_on_cold_read(tmp_path):
    experiments = CanonicalExperimentMemoryStoreV1(tmp_path / "experiments")
    failures = CanonicalFailureMemoryStoreV1(tmp_path / "failures")
    out = run(
        replace(multi_failure(), experiment_memory_store=experiments, failure_memory_store=failures)
    )
    assert out["robustness_evidence"]["failed_gates"]
    rows = CanonicalFailureMemoryStoreV1(failures.store_root).list_records()
    assert len(rows) == len(out["robustness_evidence"]["failed_gates"]) + 2
    for row in rows:
        record = CanonicalExperimentMemoryStoreV1(experiments.store_root).get(row["experiment_id"])
        owner.validate_failure_parent_v1(record, row)
        invalid = owner.canonical_record_payload(row)
        invalid["evidence_refs"][0]["digest"] = record["experiment_identity"]["identity_digest"]
        with pytest.raises(ValueError, match="FAILURE_PARENT"):
            owner.validate_failure_parent_v1(record, reseal(invalid))
    assert out["reality_gap_record"]["evidence_refs"] == next(
        r["evidence_refs"] for r in rows if r["failure_class"] == "REJECTED_REALITY_GAP"
    )


@pytest.mark.parametrize("fault", ["remove", "add", "persist", "parent"])
def test_resealed_loop_reconstructs_gate_observations(fault):
    record = loop.canonical_record_payload_v1(run(failing()))
    rows = record["failure_records"]
    if fault == "remove":
        rows.clear()
    elif fault == "add":
        rows.append(rows[0])
    elif fault == "parent":
        rows[0]["evidence_refs"][0]["digest"] = "c" * 64
        rows[0] = reseal(rows[0])
    else:
        record["persist"]["failure_record_ids"] = ["d" * 64]
    record.pop("integrity")
    record["integrity"] = {"content_sha256": loop.compute_content_sha256(record)}
    with pytest.raises(ValueError, match="failure evidence"):
        loop.validate_canonical_automated_offline_research_loop_v1(record)


def test_supplemental_gate_uses_existing_experiment(tmp_path):
    key = "a" * 64
    identity = fixtures._identity_request(parent_lineage_ref="ddo-learning-evidence:sha256:" + key)
    store = CanonicalExperimentMemoryStoreV1(
        tmp_path / "offline-ddo-research" / key / "experiments"
    )
    out = run(
        replace(
            multi_failure(),
            hypotheses=(fixtures._hypothesis(identity_request=identity),),
            experiment_memory_store=store,
        )
    )
    eid = out["selected_experiment_id"]
    trial = dict(
        experiment_id=eid,
        supplemental=out["robustness_evidence"],
        original_failed_gates=[],
        shadow_question=dict(
            experiment_id=eid, memory=out["experiment_record"]["integrity"]["content_sha256"]
        ),
    )
    data = dict(trials=[trial])
    with pytest.raises(ValueError, match="PANEL_EXPORT"):
        panel.panel_failures(tmp_path, dict(trials=[trial, trial]), verify=False)
    assert not (tmp_path / "panel-failures").exists()
    saved = panel.panel_failures(tmp_path, data, verify=False)
    assert saved[eid] and saved == panel.panel_failures(tmp_path, data, verify=True)
    for failure in saved[eid]:
        owner.validate_failure_parent_v1(out["experiment_record"], failure)
    trial["original_failed_gates"] = trial["supplemental"]["failed_gates"]
    assert not panel.panel_failures(tmp_path, data, verify=True)[eid]
