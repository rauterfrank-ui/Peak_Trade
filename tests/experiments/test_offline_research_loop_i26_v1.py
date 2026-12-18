"""I26. Re-sign inconsistent evidence, exercise actual consumers and crash boundaries."""

from dataclasses import replace
import json

import pytest

from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_native_research_session_v1 as native
from src.experiments import canonical_research_prepared_execution_v1 as journal
from src.experiments import canonical_search_candidate_research_execution_v1 as executor
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as fixture
from tests.experiments import (
    test_canonical_search_candidate_research_execution_v1 as search_fixture,
)
from tests.experiments.test_canonical_native_research_session_v1 import (
    _step,
    measured_session as measured_session,
)
from tests.experiments.test_research_preflight_recovery_v1 import _isolated
from tests.ops import test_double_play_offline_cycle_v1 as jobs
from tests.ops.test_double_play_offline_cycle_v1 import root as root

run = loop.run_canonical_automated_offline_research_loop_v1
validate = loop.validate_canonical_automated_offline_research_loop_v1
plain = loop.canonical_record_payload_v1


def reseal(record):
    record.pop("integrity")
    record["loop_identity"] = loop.derive_loop_identity_v1(record)
    record["integrity"] = dict(content_sha256=loop.compute_content_sha256(record))
    return record


def redigest(packet):
    packet.pop("content_digest")
    packet["content_digest"] = loop.compute_content_sha256(packet)
    return packet


@pytest.mark.parametrize("index", range(9), ids=loop.CANONICAL_LOOP_STEPS)
@pytest.mark.parametrize("field", ["detail", "status"])
def test_each_step_follows_its_owner_even_after_resealing(index, field):
    record = plain(run(fixture._request()))
    step = record["step_results"][index]
    assert step["status"] == "COMPLETE"
    step[field] = "invented" if field == "detail" else "FAILED"
    if field == "status":
        record["overall_status"] = "LOOP_FAILED"
        record["research_metadata"]["failed_steps"] = [step["step_id"]]
    with pytest.raises(ValueError):
        validate(reseal(record))


@pytest.mark.parametrize(
    "path,value",
    [
        (("hypothesis_selection", "candidate_hypothesis_ids"), []),
        (("hypothesis_selection", "selection_policy"), "ANY"),
        (("hypothesis_selection", "selected_hypothesis_id"), "other"),
        (("hypothesis_preparation", "identity_digest"), "b" * 64),
        (("persist", "experiment_record_id"), "e" * 64),
        (("persist", "reality_gap_record_id"), "e" * 64),
        (("persist", "failure_record_ids"), ["c" * 64]),
        (("research_metadata", "hypothesis_id"), "other"),
        (("duplicate_assessment", "matching_failure_record_ids"), ["c" * 64]),
        (("research_metadata", "duplicate_detected"), True),
        (("research_metadata", "step_ids"), []),
        (("research_metadata", "duplicate_detected"), 0),
        (("can_submit_order",), True),
        (("hypothesis_selection",), None),
    ],
)
def test_projections_are_not_independent_claims(path, value):
    record = plain(run(fixture._request()))
    target = record
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        validate(reseal(record))


def rejected(**kwargs):
    return fixture._request(
        gap_dimensions=(fixture._dimension(observed=0.05, threshold=0.001),), **kwargs
    )


@pytest.mark.parametrize("mode", ["missing", "duplicate", "no_reason"])
def test_retest_preserves_matching_failure_and_requires_reason(mode):
    prior = run(rejected())["failure_records"]
    trial = fixture._request(existing_failure_records=prior, retest_reason="check-revised-gap")
    record = plain(run(trial))
    assert record["duplicate_sources"] == [plain(r) for r in prior]
    validate(record)
    assert record["duplicate_assessment"]["automatic_research_ban"] is False
    if mode == "missing":
        del record["duplicate_sources"]
    elif mode == "duplicate":
        record["duplicate_sources"] *= 2
    else:
        del record["research_metadata"]["retest_reason"]
    with pytest.raises(ValueError):
        validate(reseal(record))


def test_measurement_horizon_checked_before_any_append(tmp_path):
    store = loop.CanonicalExperimentMemoryStoreV1(tmp_path / "trials")
    with pytest.raises(ValueError, match="horizon"):
        run(
            fixture._request(
                created_at="2024-12-30T23:59:59.999999999Z", experiment_memory_store=store
            )
        )
    assert not list(tmp_path.rglob("*.json"))
    assert (
        run(fixture._request(created_at=fixture._TIME_HORIZON["end"]))["overall_status"]
        == "LOOP_COMPLETE"
    )


@pytest.mark.parametrize(
    "owner", ["experiment_memory_store", "failure_memory_store", "reality_gap_store"]
)
def test_actual_cold_readback_is_required_before_success(tmp_path, monkeypatch, owner):
    stores = dict(
        experiment_memory_store=loop.CanonicalExperimentMemoryStoreV1(tmp_path / "trials"),
        failure_memory_store=loop.CanonicalFailureMemoryStoreV1(tmp_path / "failures"),
        reality_gap_store=loop.CanonicalRealityGapStoreV1(tmp_path / "gaps"),
    )
    read = stores[owner].get

    def changed(key):
        return dict(plain(read(key)), invented=True)

    monkeypatch.setattr(stores[owner], "get", changed)
    with pytest.raises(ValueError, match="readback"):
        run(rejected(**stores))


def test_one_nanosecond_after_due_is_not_rounded_into_the_slot(root):
    source = jobs.sample()
    after = replace(source.request, created_at=fixture._CREATED_AT[:-1] + ".000000001Z")
    with pytest.raises(ValueError, match="SL10_CREATED"):
        jobs.run(root, replace(source, request=after))
    assert jobs.run(root)["development"] == []


@pytest.mark.parametrize("mode", ["live_result", "journal", "extra_claim"])
def test_other_valid_loop_cannot_replace_the_job_even_with_new_ack(root, monkeypatch, mode):
    source = jobs.sample()
    other = run(replace(source.request, challenger_score=0.25))
    validate(other)
    if mode == "live_result":
        monkeypatch.setattr(
            loop, "run_canonical_automated_offline_research_loop_v1", lambda req: other
        )
    else:
        jobs.run(root, source)
        path = root / "journal"
        body = json.loads(path.read_bytes())["body"]
        if mode == "journal":
            body["records"][0]["loop"] = plain(other)
        else:
            body["productive_apply_authorized"] = True
        body["ack"] = jobs.cycle._ack(body["records"])
        path.write_bytes(jobs.cycle._encode(jobs.cycle.sealed(body)))
    with pytest.raises(ValueError, match="trial request mismatch|SL10_CORRUPT"):
        jobs.run(root, source, now=jobs.NOW + 1, start=jobs.NOW + 1)


def test_search_policy_must_match_provider_before_preparation():
    request = search_fixture.search_request(budget=1, robustness_policy_digest="a" * 64)
    search = search_fixture.build_canonical_advanced_search_v1(request)
    with pytest.raises(executor.SearchResearchExecutionError, match="hypothesis_fingerprint"):
        search_fixture._run(
            search,
            search_fixture._provider(request.identity_template),
            prepared_request_hook=lambda r: pytest.fail("unbound request reached journal"),
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("created_at", "2030-01-01T00:00:00Z"),
        ("loop_content_sha256", "a" * 64),
        ("search_content_sha256", "b" * 64),
        ("scheduler_installed", True),
        ("productive_apply_authorized", True),
        ("source_class_authenticated", True),
        ("provider_invocations", True),
        ("phase10_invocations", 2),
    ],
)
def test_gvef_rebuilds_execution_from_bound_trial(measured_session, field, value):
    executed = measured_session[3].execution
    evidence = plain(executed.evidence)
    evidence[field] = value
    with pytest.raises(executor.SearchResearchExecutionError):
        executor.build_research_execution_gvef_reference_v1(
            replace(executed, evidence=redigest(evidence)), artifact_ref="execution.json"
        )


@pytest.mark.parametrize(
    "fault",
    [
        "train",
        "validation",
        "overlap",
        "fifth",
        "productive_apply_authorized",
        "funding_unit_signal_is_actual_quantity",
        "schema_version",
        "engine_invocations",
    ],
)
def test_native_recomputes_each_split_before_acceptance(measured_session, fault):
    executed = measured_session[3].execution
    receipt = plain(measured_session[5][0].receipt)
    runs = {r["split"]: r for r in receipt["runs"]}
    if fault in ("train", "validation"):
        runs[fault]["statistics"]["sharpe"]["value"] += 1
    elif fault == "overlap":
        runs["validation"]["period_start"] = runs["train"]["period_end"]
    elif fault == "fifth":
        receipt["runs"].append(runs["train"])
    else:
        receipt[fault] = 4.0 if fault == "engine_invocations" else True
    with pytest.raises(ValueError):
        native._validate_measurement(redigest(receipt), executed)


def overwrite(path, body):
    path.write_bytes(journal._bytes(dict(body=body, sha256=journal.digest_v1(body))))


@pytest.mark.parametrize("fault", ["score", "time", "receipt", "provider", "owner"])
def test_resealed_prepared_and_ack_are_checked_against_original(measured_session, tmp_path, fault):
    provider, request, archive, seen = _isolated(measured_session, tmp_path)
    result = _step(provider, request, archive)
    path = journal.journal_root_v1(provider.context) / result.execution.evidence["experiment_id"]
    prepared = journal.read_v1(path / "prepared.json")
    fields = prepared["request"]["fields"]
    if fault == "score":
        fields["challenger_score"] += 1
    elif fault == "time":
        fields["created_at"] = "2026-08-19T18:00:00Z"
    elif fault == "receipt":
        prepared["receipt"]["strategy_version"] = "other"
        redigest(prepared["receipt"])
    elif fault == "provider":
        started = journal.read_v1(path / "started.json")
        started["provider_ref"] = "other"
        overwrite(path / "started.json", started)
        prepared["started_digest"] = journal.digest_v1(started)
    else:
        fields["failure_memory_store"] = None
    overwrite(path / "prepared.json", prepared)
    overwrite(
        path / "ack.json",
        dict(artifact_id=result.artifact_id, prepared_digest=journal.digest_v1(prepared)),
    )
    with pytest.raises(journal.ResearchRecoveryError, match="MISMATCH|CONFLICT"):
        _step(provider, request, archive)
    assert len(seen) == 1 and len(list(archive.root.glob("*.json"))) == 1


@pytest.mark.parametrize("fault", ["new_search", "changed_bars"])
def test_partial_history_cannot_seed_next_search_or_accept_changed_bars(
    measured_session, tmp_path, monkeypatch, fault
):
    provider, request, archive, seen = _isolated(measured_session, tmp_path)

    def stop(*args, **kwargs):
        raise RuntimeError("archive offline")

    with monkeypatch.context() as patches:
        patches.setattr(archive, "append", stop)
        with pytest.raises(RuntimeError, match="archive offline"):
            _step(provider, request, archive)
    if fault == "new_search":
        request = replace(request, seed=request.seed + 1)
        reason = "OTHER_RESEARCH_STEP_INCOMPLETE"
    else:
        bars = provider.bars.copy()
        bars.iloc[0, bars.columns.get_loc("close")] *= 1.00001
        provider = replace(provider, bars=bars)
        reason = "RESEARCH_REUSE_INPUT_CONFLICT"
    with pytest.raises(journal.ResearchRecoveryError, match=reason):
        _step(provider, request, archive)
    assert len(seen) == 1 and not list(archive.root.glob("*.json"))


def test_rolling_uses_separately_reset_holdout_and_rejects_reordering(measured_session):
    executed = measured_session[3].execution
    receipt = plain(measured_session[5][0].receipt)
    record = plain(executed.next_meta_input.research_loop_record)
    observations = record["robustness_evidence"]["observations"]
    holdout = next(r for r in receipt["runs"] if r["split"] == "holdout")
    from src.experiments.scheduled_research_evaluation_v1 import _returns

    actual = _returns(holdout).tolist()
    assert observations["rolling_holdout_returns"] == actual
    observations["rolling_holdout_returns"] = actual[::-1]
    assert observations["rolling_holdout_returns"] != actual
    changed = replace(executed.next_meta_input, research_loop_record=record)
    with pytest.raises(native.NativeResearchSessionError, match="HOLDOUT_RETURNS_MISMATCH"):
        native._validate_measurement(receipt, replace(executed, next_meta_input=changed))


def test_mock_shadow_gap_is_never_an_ordinary_learning_input():
    spec = search_fixture._provider_search_request()
    search = search_fixture.build_canonical_advanced_search_v1(spec)
    result = search_fixture._run(search, search_fixture._provider(spec.identity_template))
    assert (
        result.next_meta_input.research_loop_record["reality_gap_record"]["observed_surface"]
        == "SHADOW"
    )
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"):
        search_fixture.build_meta_learning_from_research_results_v1(
            [result.next_meta_input],
            created_at="2026-08-18T19:00:00Z",
            policy=search_fixture.canonical_meta_learning_policy_v1(),
        )


@pytest.mark.parametrize("fault", ["authority", "added", "parent", "next_search"])
def test_feedback_cannot_substitute_trial_or_search(fault):
    from tests.experiments.test_canonical_research_result_to_meta_input_v1 import _source

    unit, spec = _source()
    feedback = plain(
        executor.run_research_result_meta_search_feedback_v1(
            [unit],
            created_at="2026-08-18T16:00:00Z",
            policy=search_fixture.canonical_meta_learning_policy_v1(),
            next_search_request=replace(spec, created_at="2026-08-18T17:00:00Z"),
        )
    )
    original = plain(feedback["next_search_record"])
    executor.validate_feedback_v1(feedback, original)
    binding = feedback["meta_input_binding"]
    if fault == "authority":
        feedback["experiment_execution_performed"] = True
    elif fault == "parent":
        binding["source_bindings"][0]["experiment_id"] = "a" * 64
    elif fault == "added":
        binding["can_submit_order"] = True
    else:
        feedback["next_search_record"]["created_at"] = "2026-08-18T18:00:00Z"
    redigest(binding)
    with pytest.raises(executor.SearchResearchExecutionError, match="FEEDBACK_SEARCH_MISMATCH"):
        executor.validate_feedback_v1(redigest(feedback), original)
