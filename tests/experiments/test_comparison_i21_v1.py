"""I21. Test each comparison dimension through rejection, ranking and evidence replay."""

from dataclasses import replace
from itertools import permutations

import pytest

from scripts.ops import verify_double_play_comparison_i21_v1 as archive
from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_champion_challenger_v1 as cc
from src.experiments import canonical_comparison_ssot_v1 as s
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments import canonical_native_research_session_v1 as session
from tests.experiments import test_canonical_comparison_ssot_v1 as f
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as research
from tests.experiments.test_canonical_native_research_session_v1 import measured_session  # noqa: F401

plain = s.canonical_record_payload
validate = s.validate_canonical_comparison_result_v1
error = s.ComparisonValidationError


def seal(row):
    row.pop("integrity")
    row["integrity"] = {"content_sha256": s.compute_content_sha256(row)}


def changed(name):
    if name in s.IDENTITY_DIMENSION_FIELDS:
        return f._candidate(
            f._identity(seed=11, **{s.IDENTITY_DIMENSION_FIELDS[name]: f._digest("other")})
        )
    return f._candidate(
        f._identity(seed=11),
        **{
            name: dict(start="2019-01-01T00:00:00Z", end=f._TIME_HORIZON["end"])
            if name == "time_horizon"
            else ["UP-USDT-SWAP"]
            if name == "market_universe"
            else "v2"
        },
    )


def scores(candidates):
    return {
        s.derive_experiment_id_v1(c.experiment_identity["identity_digest"]): float(i)
        for i, c in enumerate(candidates)
    }


def rank(candidates, contract=None):
    result = s.rank_comparable_candidates_v1(
        s.CanonicalComparisonRankingRequestV1(
            candidates, scores(candidates), f._CREATED_AT, contract
        )
    )
    s.validate_canonical_comparison_ranking_v1(result)
    return plain(result)


def resign_pair(pair):
    pair["comparison_identity"] = s.derive_comparison_identity_v1(
        **{
            k: pair[k]
            for k in (
                "left_experiment_id",
                "right_experiment_id",
                "compatibility_contract_version",
                "compatibility_contract",
                "dimension_results",
                "overall_comparability",
            )
        }
    )
    seal(pair)


@pytest.mark.parametrize("name", s.COMPARISON_DIMENSIONS)
def test_one_difference_rejects_pair_and_ranking_but_exact_rule_works_in_both_directions(name):
    a, b = f._candidate(), changed(name)
    result = f._compare(a, b)
    validate(result)
    assert result["rejection_reasons"] == [name + ":MISMATCH"]
    assert rank([a, b])["ranked_experiment_ids"] == []
    row = next(item for item in result["dimension_results"] if item["dimension"] == name)
    rule = s.CompatibilityRuleV1(name, row["left_value"], row["right_value"])
    contract = s.ComparisonCompatibilityContractV1("contract.v1", [rule])
    for candidates in ([a, b], [b, a]):
        pair = f._compare(*candidates, compatibility_contract=contract)
        validate(pair)
        assert f._status_by_dimension(pair)[name] == "COMPATIBLE"
        assert rank(candidates, contract)["ranking_status"] == "RANKED"
    other = replace(rule, right_value=f._digest("unrelated"))
    assert (
        f._compare(a, b, compatibility_contract=replace(contract, rules=[other]))[
            "overall_comparability"
        ]
        == "COMPARISON_REJECTED"
    )


@pytest.mark.parametrize("name", s.COMPARISON_DIMENSIONS)
@pytest.mark.parametrize("erase_difference", [False, True])
def test_rehashed_false_success_fails_even_with_consistent_labels(name, erase_difference):
    pair = plain(f._compare(right=changed(name)))
    row = next(item for item in pair["dimension_results"] if item["dimension"] == name)
    if erase_difference:
        row.update(right_value=row["left_value"], status="IDENTICAL", reason=None)
    pair.update(overall_comparability="COMPARABLE", rejection_reasons=[])
    resign_pair(pair)
    with pytest.raises(error):
        validate(pair)


@pytest.mark.parametrize("name", s.EXPLICIT_DIMENSIONS)
def test_missing_values_never_match_each_other(name):
    a, b = [f._candidate(f._identity(seed=i), **{name: "unknown"}) for i in (4, 5)]
    assert f._compare(a, b)["rejection_reasons"] == [name + ":MISSING"]
    assert rank([a, b])["ranking_status"] == "RANKING_REJECTED"


@pytest.mark.parametrize(
    "field",
    [
        "left_experiment_id",
        "right_identity_digest",
        "comparison_inputs",
        "compatibility_contract_version",
        "created_at",
        "evidence_refs",
        "integrity",
        "unexpected",
    ],
)
def test_identity_references_and_replay_are_mandatory(field):
    p = plain(f._compare())
    if field == "comparison_inputs":
        p.pop(field)
    elif field == "evidence_refs":
        p[field].pop()
    else:
        p[field] = "2026-02-29T00:00:00Z" if field == "created_at" else f._digest("other")
    resign_pair(p)
    if field == "integrity":
        p["integrity"]["extra"] = True
    with pytest.raises(error):
        validate(p)


def test_contract_content_is_bound_even_if_a_rule_is_not_exercised():
    rule = s.CompatibilityRuleV1("metric_definitions", "a", "b")
    first = s.ComparisonCompatibilityContractV1("same", [rule])
    other = replace(first, rules=[replace(rule, right_value="c")])
    a, b = [f._compare(compatibility_contract=x) for x in (first, other)]
    assert a["comparison_identity"] != b["comparison_identity"]
    forged = plain(a)
    forged["compatibility_contract"] = plain(b["compatibility_contract"])
    resign_pair(forged)
    with pytest.raises(error):
        validate(forged)
    with pytest.raises(error, match="duplicate"):
        f._compare(
            compatibility_contract=replace(
                first, rules=[rule, s.CompatibilityRuleV1("metric_definitions", "b", "a")]
            )
        )


@pytest.mark.parametrize(
    "start,end",
    [
        ("2026-02-31T00:00:00Z", "2026-03-02T00:00:00Z"),
        ("2026-12-01T24:00:00Z", "2026-12-02T01:00:00Z"),
        ("2026-12-01T00:00:00.1Z", "2026-12-01T00:00:00Z"),
        ("2026-12-01T00:00:00.000Z", "2026-12-01T00:00:00Z"),
    ],
)
def test_invalid_or_empty_period_rejected(start, end):
    with pytest.raises(error):
        f._compare(right=f._candidate(time_horizon=dict(start=start, end=end)))


def test_utc_subsecond_precision_and_unordered_universe():
    t = "2024-02-29T12:00:00"
    a = f._candidate(time_horizon=dict(start=t + "Z", end=t + ".000000001Z"))
    b = f._candidate(
        f._identity(seed=23),
        time_horizon=dict(start=t + ".000000000Z", end=t + ".000000001Z"),
        market_universe=f._MARKET_UNIVERSE[::-1],
    )
    assert f._compare(a, b)["overall_comparability"] == "COMPARABLE"
    c = replace(b, time_horizon=dict(start=t + "Z", end=t + ".000000002Z"))
    assert f._compare(a, c)["rejection_reasons"] == ["time_horizon:MISMATCH"]


def test_short_contract_with_other_base_cannot_bypass_instrument_check():
    with pytest.raises(error, match="malformed"):
        f._compare(
            right=f._candidate(
                market_universe=["okx_eea:linear_perpetual:ETH:USDT:USDT:btc-usdt-swap"]
            )
        )


@pytest.mark.parametrize("order", permutations(range(3)))
def test_compatibility_is_not_transitive_and_cannot_create_a_winner(order):
    candidates = [
        f._candidate(f._identity(seed=i), metric_definitions="m" + str(i)) for i in range(3)
    ]
    rules = [s.CompatibilityRuleV1("metric_definitions", "m0", name) for name in ("m1", "m2")]
    contract = s.ComparisonCompatibilityContractV1("v1", rules)
    record = rank([candidates[i] for i in order], contract)
    assert len(record["pair_results"]) == 3 and record["ranked_experiment_ids"] == []
    assert [row["overall_comparability"] for row in record["pair_results"]].count(
        "COMPARISON_REJECTED"
    ) == 1
    result = cc.evaluate_canonical_champion_challenger_v1(
        cc.CanonicalChampionChallengerRequestV1(
            candidates[0],
            candidates[1:],
            scores(candidates),
            f._CREATED_AT,
            compatibility_contract=contract,
        )
    )
    cc.validate_canonical_champion_challenger_result_v1(result)
    assert result["ranking"]["ranking_status"] == "RANKING_REJECTED"
    assert result["overall_status"] == cc.EVALUATION_REJECTED
    assert result["research_recommendation"] == cc.DISPOSITION_REJECTED_COMPARABILITY
    assert all(
        row["disposition"] == cc.DISPOSITION_REJECTED_COMPARABILITY
        for row in result["challenger_results"]
    )


@pytest.mark.parametrize(
    "field",
    [
        "ranking_identity",
        "pair_results",
        "ranked_experiment_ids",
        "comparison_inputs",
        "scores",
        "ranking_status",
        "score_metric",
    ],
)
def test_rank_readback_recomputes_order_and_every_pair(field):
    row = rank([f._candidate(f._identity(seed=i)) for i in range(3)])
    if field == "scores":
        row[field][row["ranked_experiment_ids"][0]] = -10
    elif field == "pair_results":
        row[field].pop()
    elif field == "ranked_experiment_ids":
        row[field].reverse()
    else:
        row[field] = "other"
    seal(row)
    with pytest.raises(error):
        s.validate_canonical_comparison_ranking_v1(row)


@pytest.mark.parametrize(
    "field",
    [
        "scores",
        "pair_results",
        "research_recommendation",
        "ranking",
        "comparison_inputs",
        "evaluation_identity",
        "overall_status",
    ],
)
def test_challenger_replay_binds_score_to_decision(field):
    row = plain(loop.run_canonical_automated_offline_research_loop_v1(research._request()))[
        "challenger_report"
    ]
    if field == "scores":
        row[field][row["champion_experiment_id"]] = 99
    elif field == "ranking":
        row[field]["ranked_experiment_ids"].reverse()
    elif field == "pair_results":
        row[field][0]["overall_comparability"] = "COMPARISON_REJECTED"
    else:
        row[field] = "other"
    seal(row)
    with pytest.raises(cc.ChampionChallengerValidationError):
        cc.validate_canonical_champion_challenger_result_v1(row)


@pytest.mark.parametrize(
    "field", ["champion_experiment_id", "challenger_report", "COMPARABILITY_CHECK", "failed_steps"]
)
def test_loop_does_not_accept_a_spliced_report_or_step(field):
    row = plain(loop.run_canonical_automated_offline_research_loop_v1(research._request()))
    if field == "COMPARABILITY_CHECK":
        next(item for item in row["step_results"] if item["step_id"] == field)["detail"] = (
            "COMPARISON_REJECTED"
        )
    elif field == "failed_steps":
        row["research_metadata"][field] = ["COMPARABILITY_CHECK"]
    elif field == "challenger_report":
        other = research._request(champion=research._candidate(research._identity(seed=64)))
        row[field] = plain(loop.run_canonical_automated_offline_research_loop_v1(other))[field]
    else:
        row[field] = f._digest("other")
    row["loop_identity"] = loop.derive_loop_identity_v1(row)
    seal(row)
    with pytest.raises(loop.AutomatedOfflineResearchLoopValidationError, match="comparison"):
        loop.validate_canonical_automated_offline_research_loop_v1(row)


def test_invalid_candidate_does_not_publish_an_experiment(tmp_path):
    store = loop.CanonicalExperimentMemoryStoreV1(tmp_path / "memory")
    champion = research._candidate(
        time_horizon=dict(start="2026-02-31T12:00:00Z", end="2026-04-01T00:00:00Z")
    )
    with pytest.raises(error):
        loop.run_canonical_automated_offline_research_loop_v1(
            research._request(champion=champion, experiment_memory_store=store)
        )
    assert not list(tmp_path.rglob("*.json"))


def test_rejection_is_persisted_and_does_not_create_a_winner(tmp_path):
    store = loop.CanonicalFailureMemoryStoreV1(tmp_path / "memory")
    champion = research._candidate(
        research._identity(seed=17, fee_model_digest=f._digest("different"))
    )
    row = loop.run_canonical_automated_offline_research_loop_v1(
        research._request(champion=champion, failure_memory_store=store)
    )
    assert row["comparison_result"]["rejection_reasons"] == ["fee_model:MISMATCH"]
    assert row["challenger_report"]["ranked_experiment_ids"] == []
    records = loop.CanonicalFailureMemoryStoreV1(tmp_path / "memory").list_records()
    assert [
        r["experiment_id"] for r in records if r["failure_class"] == "REJECTED_COMPARABILITY"
    ] == [row["selected_experiment_id"]]


@pytest.mark.parametrize("field", ["clock", "value", "basis", "split", "model", "score"])
def test_native_rehashed_measurement_is_checked_against_execution(measured_session, field):
    _, _, _, result, _, seen, _ = measured_session
    receipt = plain(seen[0].receipt)
    full = receipt["runs"][0]
    if field == "value":
        full["equity"][2]["value"] *= 1.1
    elif field == "clock":
        full["equity"][2]["timestamp"] = full["equity"][1]["timestamp"]
    elif field == "basis":
        receipt["sharpe_convention"] = "ANNUALIZED"
    elif field == "split":
        receipt["runs"].append(full)
    elif field == "model":
        receipt["verified_identity_source_fields"]["funding_model_digest"] = f._digest("other")
    else:
        full["statistics"]["sharpe"]["value"] = 100.0
    receipt.pop("content_digest")
    receipt["content_digest"] = s.compute_content_sha256(receipt)
    with pytest.raises(session.NativeResearchSessionError, match="COMPARISON_"):
        session._validate_measurement(receipt, result.execution)


def test_native_rehashed_champion_with_matching_forged_metric_rejected_before_measurement(
    measured_session, monkeypatch
):
    provider, _, _, result, champion, _, _ = measured_session
    observed = champion.measurements.observations
    receipt = plain(champion.measurements.receipt)
    receipt["runs"][0]["statistics"]["sharpe"]["value"] = 999.0
    receipt.pop("content_digest")
    receipt["content_digest"] = s.compute_content_sha256(receipt)
    forged = replace(
        champion.measurements,
        receipt=receipt,
        observations=replace(
            observed, metrics=dict(observed.metrics, engine_pre_funding_sharpe=999.0)
        ),
    )
    provider = replace(provider, context=replace(provider.context, champion_measurements=forged))
    candidate = next(c for c in result.search_record["candidates"] if c["status"] == "PROPOSED")
    monkeypatch.setattr(
        native,
        "measure_native_research_candidate_v1",
        lambda **kwargs: pytest.fail("comparison too late"),
    )
    with pytest.raises(native.NativeResearchMeasurementError, match="COMPARISON_EQUITY_SCORE"):
        provider(candidate)


def test_archive_reviewer_refuses_ranking_and_session_splice(monkeypatch):
    a, b = f._candidate(), f._candidate(f._identity(seed=88))
    monkeypatch.setattr(archive.paper, "candidate", lambda arm, *_: arm)
    context = dict(session="one")
    account = dict(binding=dict(session="one", native="TEST"))
    pair = plain(f._compare(a, b))
    proof = dict(
        session="one",
        arms=dict(baseline=a, candidate=b),
        comparison=dict(
            sl05=pair, decision="COMPARISON_REJECTED", ranking=None, reasons=["NO_UNSEEN_PERIOD"]
        ),
    )
    audit = dict(
        session="one",
        decision=dict(
            comparability="COMPARABLE",
            status="INSUFFICIENT_EVIDENCE",
            ranking=None,
            swapped=False,
            reasons=["NO_UNSEEN_PERIOD"],
        ),
    )
    for field in ("comparison_inputs", "comparison_revision"):
        del pair[field]
    seal(pair)
    assert archive.review(context, account, proof, audit)["ranking"] is None
    audit["decision"]["ranking"] = ["candidate"]
    with pytest.raises(ValueError, match="I21_DECISION"):
        archive.review(context, account, proof, audit)
    with pytest.raises(ValueError, match="I21_SESSION"):
        archive.review(dict(session="two"), account, proof, audit)
