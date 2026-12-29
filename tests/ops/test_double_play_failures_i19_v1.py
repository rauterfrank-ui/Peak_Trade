"""I19. Isolate contextual evidence, duplicate advice and actual search policy."""

import pytest

from scripts.ops import verify_double_play_failures_i19_v1 as audit
from src.experiments import double_play_memory_report_v1 as memory
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    offline_test_intake_v1,
)
from tests.experiments import test_canonical_advanced_search_v1 as search
from tests.ops.test_double_play_memory_report_v1 import (
    data as data,
)
from tests.ops.test_double_play_memory_report_v1 import (
    failure,
)
from tests.ops.test_double_play_memory_report_v1 import (
    registration as registration,
)


def history(arm, *records):
    record = arm["record"]
    eid = record["experiment_id"]
    trial = {k: record[k] for k in ("hypothesis_id", "hypothesis_fingerprint", "strategy_family")}
    trial.update(record=record, region=arm["region"], search_space=arm["search_space"])
    return dict(
        trials={eid: trial},
        failed={r["failure_record_id"]: r for r in records},
        known_at="1970-01-01T00:03:00Z",
        family=trial["strategy_family"],
        fingerprint=trial["hypothesis_fingerprint"],
        region=arm["region"],
        search_space=trial["search_space"],
    )


def test_one_nanosecond_before_parent_is_not_a_valid_failure(registration):
    arm = next(iter(registration[2].values()))
    assert arm["record"]["created_at"] == "1970-01-01T00:01:41.000000001Z"
    with pytest.raises(ValueError, match="FAILURE_PARENT"):
        memory.join_failure(arm["record"], failure(arm, created_at="1970-01-01T00:01:41Z"))


def test_context_does_not_create_new_duplicates_or_trials(registration):
    arm = next(iter(registration[2].values()))
    records = [failure(arm), failure(arm, created_at="1970-01-01T00:02:01Z")]
    args = history(arm, *records)
    exact = memory.prior_review(**args)
    assert exact["exact_failure"]["assessment"]["matching_record_count"] == 2
    assert exact["family_gate_trials"] == {"POLICY_GATE": [arm["record"]["experiment_id"]]}
    assert not exact["exact_failure"]["assessment"]["same_parameter_region_repeatedly_unstable"]
    broad = memory.prior_review(**dict(args, fingerprint="e" * 64))
    assert broad["same_space_failures"] == broad["same_region_failures"] == sorted(args["failed"])
    assert broad["failure_modes"] == {"REJECTED_POLICY": sorted(args["failed"])}
    assert broad["exact_trials"] == [] and broad["exact_failure"]["status"] == "NO_PRIOR_REJECTION"
    assert broad["authority"] == "NONE"
    for cutoff in ("1970-01-01T00:01:41Z", "1970-01-01T00:02:00.999999999Z"):
        with pytest.raises(ValueError, match="lookahead"):
            memory.prior_review(**dict(args, known_at=cutoff))


@pytest.mark.parametrize(
    "change", [{"reason": "unknown"}, {"question": "n/a"}, {"budget_ref": "e" * 64}]
)
def test_review_requires_distinct_evidence_and_meaningful_question(registration, change):
    arm = next(iter(registration[2].values()))
    row = failure(arm)
    proposal = dict(
        new_evidence="e" * 64, budget_ref="d" * 64, reason="New spread", question="Repeat?"
    )
    proposal.update(change)
    with pytest.raises(ValueError, match="RETEST_BASIS"):
        memory.lookup(
            [row], region=arm["region"], fingerprint=row["hypothesis_fingerprint"], retest=proposal
        )


@offline_test_intake_v1("SHADOW")
def test_four_paired_searches_keep_original_artifact_excluded():
    build = search.build_canonical_advanced_search_v1
    base = build(search._request())
    c = next(row for row in base["candidates"] if row["status"] == "PROPOSED")
    eid = c["experiment_id"]
    issue = search._failure(
        c["experiment_identity"],
        hypothesis_id=c["hypothesis_id"],
        parameter_region=c["parameter_region"],
        failure_class="REJECTED_REALITY_GAP",
    )
    request = search._request(
        failure_records=(issue,), reality_gap_records=(search._gap(c["experiment_identity"]),)
    )
    archive = {eid: "a" * 64}
    actual = build(request, archived_experiment_artifacts=archive)
    original = audit.replay.canonical_record_payload_v1(actual)
    result = audit.compare(request, archive, original)
    assert {k: v["statuses"][eid] for k, v in result.items()} == dict(
        actual="REJECTED_DUPLICATE_WITHOUT_RETEST",
        without_gap="REJECTED_DUPLICATE_WITHOUT_RETEST",
        without_failure="DEPRIORITIZED_KNOWN_FAILURE",
        archive_only="ALREADY_MEASURED",
    )
    assert all(eid not in arm["selected"] for arm in result.values())
    original["seed"] += 1
    with pytest.raises(ValueError, match="I19_REPLAY"):
        audit.compare(request, archive, original)
