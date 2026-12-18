"""I27. Replay the ten SL11 questions and isolate selection at the actual SL12 reader."""

from dataclasses import replace
import json

import pytest

from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments import canonical_research_result_to_meta_input_v1 as feedback
from src.experiments import scheduled_learning_feedback_v1 as routes
from src.experiments.canonical_search_candidate_research_execution_v1 import validate_feedback_v1
from tests.experiments import test_canonical_meta_learning_v1 as sample
from tests.experiments import test_canonical_research_result_to_meta_input_v1 as source


def analyze(request):
    record = meta.canonical_record_payload_v1(meta.build_canonical_meta_learning_v1(request))
    meta.validate_canonical_meta_learning_v1(json.loads(json.dumps(record)))
    return record


def reseal(record, field="meta_learning_identity", derive=meta.derive_meta_learning_identity_v1):
    record.pop("integrity")
    record[field] = derive(record)
    record["integrity"] = dict(content_sha256=meta.compute_content_sha256(record))
    return record


@pytest.mark.parametrize("question", meta.CANONICAL_QUESTIONS)
def test_resealed_question_is_recomputed(question):
    record = analyze(sample._request())
    sample._question(record, question)["sample_size"] += 1
    with pytest.raises(meta.MetaAnalysisMismatch):
        meta.validate_canonical_meta_learning_v1(reseal(record))


@pytest.mark.parametrize("field", ["cohort", "occurrences", "target", "revision", "downgrade"])
def test_resealed_derived_claims_cannot_rewrite_or_discard_inputs(field):
    record = analyze(sample._request())
    if field == "cohort":
        record["comparable_cohorts"].clear()
    elif field == "occurrences":
        record["questions"][1]["findings"][0]["occurrence_count"] += 1
    elif field == "target":
        record["research_proposals"][0]["target"] = "foreign"
    elif field == "revision":
        record["analysis_inputs"]["revision"] = "later"
    else:
        del record["analysis_inputs"]
    with pytest.raises(meta.MetaLearningValidationError):
        meta.validate_canonical_meta_learning_v1(reseal(record))


def test_equal_sign_does_not_erase_distinct_input_values():
    request = sample._request()
    a, b = request.units
    first = analyze(request)
    other = analyze(replace(request, units=(replace(a, backtest_metrics={"sharpe": 2.5}), b)))
    assert first["questions"] == other["questions"]
    assert first["meta_learning_identity"] != other["meta_learning_identity"]
    assert first == analyze(
        replace(
            request,
            units=(b, a),
            failure_records=request.failure_records[::-1],
            reality_gap_records=request.reality_gap_records[::-1],
        )
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("hypothesis_id", "unrelated"),
        ("regime", "low_vol"),
        ("parameter_region", {"fast": 11, "slow": 50}),
    ],
)
def test_failure_requires_the_same_context(field, value):
    req = sample._request()
    a, b = req.units
    with pytest.raises(meta.MetaLearningValidationError, match="failure parent"):
        meta.build_canonical_meta_learning_v1(replace(req, units=(replace(a, **{field: value}), b)))


def test_parent_and_evidence_cutoffs_include_nanoseconds():
    req = sample._request()
    a, b = req.units
    early = sample._failure(a.experiment_identity, created_at="2026-08-18T11:59:59.999999999Z")
    with pytest.raises(meta.MetaLearningValidationError, match="failure parent"):
        meta.build_canonical_meta_learning_v1(replace(req, failure_records=(early,)))
    late = replace(a, time_horizon=dict(a.time_horizon, end="2026-08-18T12:00:00.000000001Z"))
    with pytest.raises(meta.MetaLearningValidationError, match="time_horizon"):
        meta.build_canonical_meta_learning_v1(
            sample._request(units=(late,), failure_records=(), reality_gap_records=())
        )


def test_repeated_observations_do_not_create_independent_experiments():
    req = sample._request()
    identity = req.units[0].experiment_identity
    extra = sample._gap(identity, observed=0.03)
    req = replace(
        req,
        failure_records=(
            req.failure_records[0],
            sample._failure(identity, created_at=sample._LATER_AT),
        ),
        reality_gap_records=(req.reality_gap_records[0], extra),
    )
    questions = analyze(req)["questions"]
    for i in (1, 3, 5, 6):
        assert questions[i]["sample_size"] == 1
        assert questions[i]["missing_evidence_count"] == 1
        assert not questions[i]["findings"] and not questions[i]["research_proposals"]
    assert not questions[8]["research_proposals"]
    two = analyze(
        replace(
            req,
            reality_gap_records=(
                *req.reality_gap_records,
                sample._gap(req.units[1].experiment_identity),
            ),
        )
    )["questions"]
    (finding,) = two[5]["findings"]
    assert finding["sample_size"] == 2 and finding["observation_count"] == 3
    assert all(f["n_paired"] == 2 for f in two[3]["findings"])


@pytest.mark.parametrize(
    "field,i",
    [
        ("strategy_family", 0),
        ("search_space_id", 2),
        ("strategy_family", 7),
        ("hypothesis_kind", 8),
        ("research_path_id", 9),
    ],
)
def test_target_cannot_borrow_other_targets_sample(field, i):
    req = sample._request()
    a, b = (
        replace(
            u,
            parameter_stability=0.1,
            robustness_test_statuses=dict(u.robustness_test_statuses, WALK_FORWARD="FAIL"),
        )
        for u in req.units
    )
    assert analyze(replace(req, units=(a, b)))["questions"][i]["findings"]
    q = analyze(replace(req, units=(a, replace(b, **{field: "another"}))))["questions"][i]
    assert q["evidence_status"] == "INSUFFICIENT_SAMPLE"
    assert not q["findings"] and not q["research_proposals"]


def test_missing_or_zero_never_supply_direction_or_complete_oos():
    req = sample._request(failure_records=(), reality_gap_records=())
    a, b = req.units
    b = replace(
        b,
        robustness_test_statuses={"ROLLING_OOS": "PASS"},
        later_outcome=replace(b.later_outcome, value=0.0),
    )
    questions = analyze(replace(req, units=(a, b)))["questions"]
    for i in (0, 2, 4, 8):
        assert questions[i]["sample_size"] == 1 and not questions[i]["research_proposals"]
    assert not questions[9]["research_proposals"]
    negative = replace(b, later_outcome=replace(b.later_outcome, value=-0.3))
    (finding,) = analyze(replace(req, units=(a, negative)))["questions"][4]["findings"]
    assert finding["n_same_sign"] == finding["n_opposite_sign"] == 1


def test_tied_paths_do_not_produce_an_arbitrary_winner():
    req = sample._request(tuple(sample._identity(seed=i) for i in range(4)))
    units = tuple(replace(u, research_path_id=f"path.{i % 2}") for i, u in enumerate(req.units))
    q = analyze(replace(req, units=units))["questions"][9]
    assert len(q["findings"]) == 2 and not q["research_proposals"]


@pytest.mark.parametrize(
    "interval,known",
    [([1, -1], sample._LATER_AT), ([True, 1], sample._LATER_AT), ([-1, 1], "2026-08-18T11:59:59Z")],
)
def test_replication_requires_ordered_interval_and_both_prior_trials(interval, known):
    req = sample._request()
    reference, candidate = analyze(req)["input_lineage"]["experiment_ids"]
    body = dict(
        schema_version="gvef_offline_pair_assessment.v1",
        claim="RETROSPECTIVE_MODELED_NET_PNL_ON_ONE_HELD_OUT_WINDOW",
        authority="NONE",
        known_at=known,
        reference=reference,
        candidate=candidate,
        within_day_interval_usdt=interval,
    )
    receipt = {"id": binding_digest_v1("offline_pair", body), "body": body}
    with pytest.raises(meta.MetaLearningValidationError):
        meta.build_canonical_meta_learning_v1(replace(req, offline_pair_receipt=receipt))


@pytest.fixture(scope="module")
def result():
    inputs = [source._source(i)[0] for i in (12, 13, 14)]
    request = replace(source._source()[1], created_at="2026-08-18T16:01:00Z")
    record = feedback.run_research_result_meta_search_feedback_v1(
        inputs,
        created_at="2026-08-18T16:00:00Z",
        policy=meta.canonical_meta_learning_policy_v1(),
        next_search_request=request,
    )
    return request, meta.canonical_record_payload_v1(record)


def chosen(record):
    (row,) = [r for r in record["candidates"] if r["status"] == "PROPOSED"]
    return row["parameter_region"]


@pytest.mark.parametrize(
    "omit,slow",
    [(None, 100), ("all", 50), ("parameter_region", 50), ("hypothesis_kind", 100), ("regime", 100)],
)
def test_only_the_region_penalty_changes_this_choice(result, omit, slow):
    request, record = result
    report = record["meta_input_binding"]["meta_learning_record"]
    actual = record["next_search_record"]
    validate_feedback_v1(record, actual)
    assert chosen(actual) == dict(fast=10, slow=100)
    assert {p["target_kind"] for p in report["research_proposals"]} == {
        "parameter_region",
        "hypothesis_kind",
        "regime",
    }
    signals = tuple(
        p for p in report["research_proposals"] if p["target_kind"] != omit and omit != "all"
    )
    control = search.build_canonical_advanced_search_v1(
        replace(
            request,
            meta_learning_identity=report["meta_learning_identity"] if signals else None,
            meta_learning_signals=signals,
        )
    )
    assert chosen(control) == dict(fast=10, slow=slow)
    assert request.budget == actual["budget"] == control["budget"] == 1
    for row in actual["candidates"]:
        assert row["search_priority_score"] == (
            -40 if row["parameter_region"] == dict(fast=10, slow=50) else -20
        )
    if omit is None:
        assert actual == control


@pytest.mark.parametrize(
    "field", ["score", "matches", "budget", "hypotheses", "requests", "regions", "count"]
)
def test_feedback_replays_search_even_when_all_hashes_are_recomputed(result, field, monkeypatch):
    record = meta.canonical_record_payload_v1(result[1])
    actual = record["next_search_record"]
    row = next(r for r in actual["candidates"] if r["status"] == "PROPOSED")
    if field == "score":
        row["search_priority_score"] += 1
    elif field == "matches":
        row["matched_meta_learning_proposal_ids"] = []
    elif field == "budget":
        actual["budget"] = 2
    elif field == "hypotheses":
        actual["hypotheses"] = []
    elif field == "requests":
        actual["offline_experiment_requests"] = []
    elif field == "regions":
        actual["parameter_region_proposals"] = []
    else:
        actual["search_evidence"]["proposed_count"] += 1
    reseal(actual, "search_identity", search.derive_search_identity_v1)
    with pytest.raises(search.AdvancedSearchValidationError):
        search.validate_canonical_advanced_search_v1(actual)
    # Isolate the independent SL11 checks after proving SL12 rejects this record.
    monkeypatch.setattr(
        feedback, "validate_canonical_advanced_search_v1", search._validate_envelope
    )
    record.pop("content_digest")
    record["content_digest"] = meta.compute_content_sha256(record)
    with pytest.raises(feedback.ResearchResultMetaBindingError):
        validate_feedback_v1(record, actual)


@pytest.mark.parametrize("field", ["candidate_ref", "hypothesis_fingerprint"])
def test_rehashed_search_must_still_identify_the_trial(field, monkeypatch):
    trial, _ = source._source()
    before = meta.canonical_record_payload_v1(trial.search_record)
    row = next(r for r in before["candidates"] if r["status"] == "PROPOSED")
    row[field] = "f" * 64
    reseal(before, "search_identity", search.derive_search_identity_v1)
    with pytest.raises(search.AdvancedSearchValidationError):
        search.validate_canonical_advanced_search_v1(before)
    monkeypatch.setattr(
        feedback, "validate_canonical_advanced_search_v1", search._validate_envelope
    )
    with pytest.raises(feedback.ResearchResultMetaBindingError, match="candidate"):
        source._analyze([replace(trial, search_record=before)])


def test_supported_native_proposals_reach_only_the_optimization_reader(result):
    request, record = result
    route = routes.research_choice(record["meta_input_binding"], request)
    routing = route["cycle"]["routing_result"]
    assert routing["semantic_routing_class"] == "RESEARCH_CHOICE"
    assert routing["optimization_consumer_invoked"] is True
    assert routing["learning_consumer_invoked"] is False
    assert route["decision"]["search_executed"] is False
    methods = [
        d
        for d in route["decision"]["feedback_items"]
        if d["disposition"] == "SELECT_AUTHORIZED_RESEARCH_SEARCH_METHOD"
    ]
    assert len(methods) == 1 and methods[0]["outcome"] == "FAIL_CLOSED"
    actual = record["next_search_record"]
    control = search.build_canonical_advanced_search_v1(request)
    for row, without in zip(actual["candidates"], control["candidates"], strict=True):
        assert row["experiment_id"] == without["experiment_id"]
        assert set(row["matched_meta_learning_proposal_ids"]) <= set(route["proposal_ids"])
        assert row["search_priority_score"] != without["search_priority_score"]


def test_archive_view_is_read_only_and_cannot_supply_a_new_proposal(result):
    from scripts.ops.verify_reality_gap_i23_v1 import archived_binding

    packet = source._analyze([source._source()[0]])
    original = meta.canonical_record_payload_v1(packet)
    view = archived_binding(packet)
    assert packet == original
    historical = view["meta_learning_record"]
    assert "analysis_inputs" not in historical
    assert historical["research_proposals"] == []
    meta.validate_canonical_meta_learning_v1(historical)
    positive = result[1]["meta_input_binding"]
    with pytest.raises(ValueError, match="LEGACY_META_SCOPE"):
        archived_binding(positive)
    historical["research_proposals"] = positive["meta_learning_record"]["research_proposals"]
    with pytest.raises(meta.MetaLearningValidationError, match="historical meta"):
        meta.validate_canonical_meta_learning_v1(reseal(historical))


@pytest.mark.parametrize(
    "point", ["2026-08-18T12:00:00.000000001+00:00", "2026-08-18T11:00:00+02:00"]
)
def test_opening_exception_is_still_bound_to_utc_and_evidence_time(point):
    unit = sample._unit(
        hypothesis_kind="opening_regime",
        time_horizon=dict(start=point, end=point),
        opening_reference_digest="a" * 64,
    )
    with pytest.raises(meta.MetaLearningValidationError):
        meta.build_canonical_meta_learning_v1(
            sample._request(units=(unit,), failure_records=(), reality_gap_records=())
        )


def test_repeated_failure_still_needs_the_target_sample():
    req = sample._request(policy=meta.canonical_meta_learning_policy_v1())
    report = analyze(req)
    for i in (1, 6, 8):
        q = report["questions"][i]
        assert q["sample_size"] == 2
        assert q["evidence_status"] == "INSUFFICIENT_SAMPLE"
        assert not q["findings"] and not q["research_proposals"]
