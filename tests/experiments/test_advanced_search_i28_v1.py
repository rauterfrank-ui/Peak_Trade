"""I28. Reproducible bounded search, handoff and equal-budget counterfactuals."""

import json
from dataclasses import replace

import pytest

from scripts.ops import verify_advanced_search_i28_v1 as audit
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments import canonical_research_result_to_meta_input_v1 as feedback
from src.experiments.double_play_meta_loops_v1 import archived_search_view_v1
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    offline_test_intake_v1,
)
from tests.experiments import test_canonical_advanced_search_v1 as examples
from tests.experiments import test_canonical_research_result_to_meta_input_v1 as source
from tests.experiments import test_canonical_search_candidate_research_execution_v1 as execution

build = search.build_canonical_advanced_search_v1
validate = search.validate_canonical_advanced_search_v1
Error = search.AdvancedSearchValidationError
plain = search.canonical_record_payload_v1


def reseal(record):
    record.pop("integrity")
    record["search_identity"] = search.derive_search_identity_v1(record)
    record["integrity"] = {"content_sha256": search.compute_content_sha256(record)}
    return record


@pytest.mark.parametrize(
    "field",
    [
        "budget",
        "drop",
        "space",
        "score",
        "ref",
        "request",
        "method",
        "constraint",
        "count",
        "order",
        "extra",
        "inputs",
        "limit",
        "policy",
        "revision",
        "boolean",
        "time",
    ],
)
def test_changed_and_resealed_proposal_stops_before_provider(field):
    record = plain(build(execution._provider_search_request()))
    winner = execution._proposed(record)
    if field == "budget":
        record["budget"] = 0
    elif field == "drop":
        record["candidates"].remove(next(r for r in record["candidates"] if r is not winner))
    elif field == "space":
        record["search_space"]["axes"][0]["values"] = [123, 124]
    elif field == "score":
        winner["search_priority_score"] = 100000
    elif field == "ref":
        winner["candidate_ref"] = "f" * 64
    elif field == "request":
        winner["offline_experiment_request"]["experiment_id"] = "f" * 64
    elif field == "method":
        record["search_method_version"] = "anything"
    elif field == "constraint":
        record["constraint"]["cannot_increase_risk"] = False
    elif field == "count":
        record["search_evidence"]["candidate_count"] = 0
    elif field == "order":
        record["candidates"].reverse()
    elif field == "extra":
        record["approval"] = True
    elif field == "inputs":
        record.pop("search_inputs")
    elif field == "limit":
        record["search_inputs"]["search_space_cardinality_limit"] = 1
    elif field == "policy":
        record["search_inputs"]["robustness_policy_digest"] = "f" * 64
    elif field == "revision":
        record["search_inputs"]["revision"] = "later"
    elif field == "boolean":
        winner["search_priority_score"] = False
    else:
        record["created_at"] = "2026-02-29T15:00:00Z"
    with pytest.raises(Error):
        execution._run(reseal(record), lambda _: pytest.fail("provider reached"))


@pytest.mark.parametrize(
    "name",
    [
        "riskLimit",
        "maxRisk",
        "maxRISKLimit",
        "leverageFactor",
        "orderSize",
        "stopLoss",
        "core_logic",
        "doublePlay",
        "stateSwitch",
    ],
)
def test_protected_dimensions_are_not_search_axes(name):
    with pytest.raises(Error, match="forbidden"):
        build(
            examples._request(search_space=examples._space(axes=(search.SearchAxisV1(name, (1,)),)))
        )


@pytest.mark.parametrize("method", search.UNSUPPORTED_SEARCH_METHODS)
def test_future_methods_stay_closed(method):
    with pytest.raises(Error, match="unsupported"):
        build(examples._request(search_method=method))


@pytest.mark.parametrize("readback", [False, True])
def test_no_product_allocation_before_bound(monkeypatch, readback):
    req = examples._request()
    record = plain(build(req))

    def fail(*args):
        pytest.fail("oversized product materialized")

    monkeypatch.setattr(search.itertools, "product", fail)
    if readback:
        record["search_inputs"]["search_space_cardinality_limit"] = 2**100
        record["search_space"]["axes"] = [dict(name=f"x{i}", values=[1, 2]) for i in range(80)]
        with pytest.raises(Error, match="cardinality"):
            validate(reseal(record))
    else:
        with pytest.raises(Error, match="cardinality"):
            build(replace(req, search_space_cardinality_limit=3))


@offline_test_intake_v1("SHADOW")
def test_json_round_trip_with_all_evidence_and_exclusions():
    failure = examples._failure(examples._identity(strategy_params={"fast": 15, "slow": 50}))
    gap = examples._gap(examples._identity(strategy_params={"fast": 10, "slow": 100}))
    req = examples._request(
        budget=1,
        search_space_cardinality_limit=4,
        failure_records=(failure,),
        reality_gap_records=(gap,),
        meta_learning_signals=(examples._signal(),),
        meta_learning_identity="a" * 64,
    )
    winner = execution._proposed(build(req))
    record = json.loads(
        json.dumps(
            plain(build(req, archived_experiment_artifacts={winner["experiment_id"]: "b" * 64}))
        )
    )
    validate(record)
    assert record["search_evidence"]["deprioritized_known_failure_count"] == 2
    assert record["search_evidence"]["already_measured_count"] == 1
    assert execution._proposed(record)["search_priority_score"] == 20
    for name in ("failure_records", "reality_gap_records", "meta_learning_signals"):
        copy = plain(record)
        copy["search_inputs"][name] = []
        with pytest.raises(Error):
            validate(reseal(copy))


def test_signal_cannot_claim_a_different_meta_record():
    with pytest.raises(Error, match="identity"):
        build(
            examples._request(
                meta_learning_signals=(examples._signal(meta_learning_identity="b" * 64),),
                meta_learning_identity="a" * 64,
            )
        )


def test_retest_and_limit_bound_but_axis_order_is_canonical():
    req = execution._provider_search_request()
    first = build(req)
    permuted = replace(
        req, search_space=replace(req.search_space, axes=tuple(reversed(req.search_space.axes)))
    )
    assert build(permuted) == first
    repeated = build(replace(req, retest_reason="check_A"))
    assert (
        len(
            {
                r["search_identity"]
                for r in (
                    first,
                    repeated,
                    build(replace(req, retest_reason="check_B")),
                    build(replace(req, search_space_cardinality_limit=4)),
                )
            }
        )
        == 4
    )
    provider = execution._offline_provider(req.identity_template)
    with pytest.raises(execution.SearchResearchExecutionError, match="retest_reason"):
        execution._run(repeated, provider)
    result = execution._run(repeated, lambda row: replace(provider(row), retest_reason="check_A"))
    assert (
        result.next_meta_input.research_loop_record["research_metadata"]["retest_reason"]
        == "check_A"
    )


def test_archive_projection_has_no_execution_rights():
    current = scheduled()
    original = archived_search_view_v1(current, {})
    validate(original)
    assert "search_inputs" in current and "search_inputs" not in original
    assert archived_search_view_v1(current, current) == plain(current)
    with pytest.raises(Error, match="search_inputs"):
        execution._run(original, lambda _: pytest.fail("archived request reached provider"))


def scheduled(budget=1):
    req = examples._request(
        identity_template=examples._identity_request(
            strategy_params={"fast_window": 5, "slow_window": 50}
        ),
        budget=budget,
        parent_hypothesis_id="scheduled.ma_crossover.fast_window",
        search_space=search.SearchSpaceV1(
            "scheduled.ma_crossover.v1",
            (
                search.SearchAxisV1("fast_window", (30, 5, 20)),
                search.SearchAxisV1("slow_window", (50,)),
            ),
        ),
    )
    anchor = next(r for r in build(req)["candidates"] if r["parameter_region"]["fast_window"] == 5)
    return build(req, archived_experiment_artifacts={anchor["experiment_id"]: "a" * 64})


def test_equal_budget_alternative_sees_no_later_measurement():
    record = scheduled()
    ids = audit.choices(record)
    windows = {
        r["experiment_id"]: r["parameter_region"]["fast_window"] for r in record["candidates"]
    }
    assert {k: windows[v] for k, v in ids.items()} == dict(anchor=5, sl12=20, grid=20, wide=30)
    assert execution._proposed(record)["experiment_id"] == ids["sl12"]
    with pytest.raises(ValueError, match="DESIGN"):
        audit.choices(scheduled(2))


def test_holdout_direction_and_independent_signal_and_equity_effects():
    left = dict(
        panel=dict(
            start="a", end="b", observations=360, total_return=0.25, max_drawdown=-0.125, sharpe=0.5
        ),
        window="same",
        costs="same",
        strategy_counts=[2, 1],
        signals="s",
        equity="e",
    )
    right = dict(left, strategy_counts=[3, 2])
    comparison = audit.compare(left, right)
    assert comparison["strategy_counts_changed"] and not comparison["signals_changed"]
    assert not comparison["equity_changed"] and not any(comparison["delta"].values())
    right.update(
        panel=dict(left["panel"], total_return=0.125, max_drawdown=-0.0625), signals="t", equity="f"
    )
    effect = audit.compare(left, right)
    assert effect["signals_changed"] and effect["equity_changed"]
    assert effect["delta"] == dict(total_return=-0.125, max_drawdown=0.0625, sharpe=0)
    for changed in (
        dict(window="other"),
        dict(costs="other"),
        dict(panel=dict(right["panel"], end="later")),
    ):
        with pytest.raises(ValueError, match="PAIR"):
            audit.compare(left, dict(right, **changed))


@pytest.mark.parametrize(
    "field", ["priority", "method", "constraint", "choice", "identity", "budget", "space", "hint"]
)
def test_historical_reader_rejects_resealed_non_neutral_reports(field):
    old = archived_search_view_v1(scheduled(), {})
    row = execution._proposed(old)
    if field == "priority":
        row["search_priority_score"] = 20
    elif field == "method":
        old["search_method_version"] = "foreign"
    elif field == "constraint":
        old["constraint"]["cannot_increase_leverage"] = False
    elif field == "choice":
        old["hypotheses"] = []
    elif field == "identity":
        row["experiment_id"] = "a" * 64
    elif field == "budget":
        old["budget"] = True
    elif field == "space":
        old["search_space"]["axes"][0]["values"] = [5, 20, 40]
    else:
        old["input_lineage"]["meta_learning_identity"] = "e" * 64
    with pytest.raises(Error):
        validate(reseal(old))


def test_measurement_archive_cannot_stand_in_for_two_experiments():
    with pytest.raises(Error, match="multiple experiments"):
        build(
            examples._request(),
            archived_experiment_artifacts={"b" * 64: "a" * 64, "c" * 64: "a" * 64},
        )


def test_valid_replay_cannot_change_reason_after_trial():
    trial, request = source._source()
    changed = build(replace(request, retest_reason="another_reason"))
    validate(changed)
    with pytest.raises(feedback.ResearchResultMetaBindingError, match="retest_reason"):
        source._analyze([replace(trial, search_record=changed)])


def test_same_meta_priority_does_not_authorize_another_signal():
    signal = examples._signal()
    req = examples._request(meta_learning_signals=(signal,), meta_learning_identity="a" * 64)
    record = build(req)
    original = dict(meta_learning_identity="a" * 64, research_proposals=[signal])
    feedback.validate_meta_search_effect_v1(original, record)
    changed = dict(original, research_proposals=[dict(signal, reason="other_reason")])
    with pytest.raises(feedback.ResearchResultMetaBindingError, match="meta.signals"):
        feedback.validate_meta_search_effect_v1(changed, record)


def test_mv2_digest_binds_actual_signal_values_and_effective_parameters():
    values = [0, 1, 0]
    times = ["2026-12-01T10:00:00Z", "2026-12-01T10:01:00Z", "2026-12-01T10:02:00Z"]
    series = audit.pd.Series(values, index=audit.pd.to_datetime(times, utc=True), dtype=int)
    wiring = audit.wiring
    digest = wiring.compute_strategy_signal_digest_v1(
        series,
        strategy_id="ma_crossover",
        strategy_params_digest=wiring._stable_digest(
            {"source": wiring.MV2_REPLAY_SIGNAL_SOURCE, "owner": wiring.MV2_RESEARCH_WIRING_OWNER}
        ),
    )
    params = dict(slow_window=50, fast_window=20)
    receipt = dict(parameters=params, strategy_id="ma_crossover")
    run = dict(
        mapped_signal_values=values,
        equity=[dict(timestamp=t, value=100.0) for t in (times[0], *times)],
        strategy_provenance=dict(effective_strategy_params=params),
        cost_binding={},
        engine_signal_digest=digest,
        mv2_signal_digest=digest,
    )
    view = audit.signal_path(run, receipt)
    assert view["mapped_nonzero"] == 1 and view["signals"] == digest
    for changes in (
        dict(mapped_signal_values=[0, 0, 1]),
        dict(engine_signal_digest="b" * 64),
        dict(strategy_provenance=dict(effective_strategy_params=dict(params, fast_window=30))),
    ):
        with pytest.raises(ValueError, match="ENGINE"):
            audit.signal_path(dict(run, **changes), receipt)


def test_continuous_path_is_not_the_reset_holdout():
    base = {s: dict(signals="a", equity="b") for s in ("full", "train", "validation", "holdout")}
    other = dict(base, full=dict(signals="c", equity="b"), train=dict(signals="d", equity="e"))
    case = dict(
        selected=dict(sl12="A", wide="B"), evidence=dict(A=dict(paths=base), B=dict(paths=other))
    )
    assert audit.split_changes([case], "wide") == dict(
        full=dict(signals=1, equity=0),
        train=dict(signals=1, equity=1),
        validation=dict(signals=0, equity=0),
        holdout=dict(signals=0, equity=0),
    )
