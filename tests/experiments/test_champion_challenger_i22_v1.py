"""I22. Bind measured roles and the actual recommendation through return and recovery."""

from dataclasses import replace
from itertools import permutations

import pytest

from src.experiments import canonical_champion_challenger_v1 as cc
from src.experiments import canonical_optimization_experiment_evidence_v1 as evidence
from src.experiments import canonical_optimization_universe_experiment_plane_v1 as plane
from src.experiments import canonical_research_prepared_execution_v1 as journal
from src.experiments import learning_research_chain_readback_v1 as chain
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments.scheduled_research_evaluation_v1 import _shadow_question
from tests.experiments import test_canonical_champion_challenger_v1 as f
from tests.experiments import test_canonical_optimization_universe_experiment_plane_v1 as opt
from tests.experiments.test_canonical_native_research_session_v1 import measured_session  # noqa: F401
from tests.learning.test_learning_research_chain_readback_v1 import measured_chain, _reseal  # noqa: F401
from tests.learning.test_offline_ddo_research_cycle_v1 import offline_cycle  # noqa: F401


plain = cc.canonical_record_payload_v1


@pytest.mark.parametrize(
    "a,b,decision,leader",
    [
        (-1, -2, cc.DISPOSITION_RESEARCH_PREFERRED, 0),
        (-2, -1, cc.DISPOSITION_RESEARCH_PREFERRED, 1),
        (-1, -1, cc.DISPOSITION_NO_CLEAR_WINNER, None),
        (-3, -3, cc.DISPOSITION_TIE, None),
        (-3, -4, cc.DISPOSITION_NO_CLEAR_WINNER, None),
        (-4, -5, cc.DISPOSITION_INFERIOR, None),
    ],
)
def test_recommendation_requires_unique_comparable_leader(a, b, decision, leader):
    identities = [
        f._identity(seed=11),
        f._identity(seed=12),
        f._identity(seed=13, dataset_digest=f._digest("other")),
    ]
    ids = [f._experiment_id(x) for x in identities]
    champion = f._experiment_id()
    scores = {champion: -3, ids[0]: a, ids[1]: b, ids[2]: 999}
    for order in permutations(map(f._candidate, identities)):
        report = f._evaluate(challengers=order, scores=scores)
        cc.validate_canonical_champion_challenger_result_v1(report)
        assert ids[2] not in report["ranked_experiment_ids"]
        assert report["research_recommendation"] == decision
        assert report["preferred_challenger_experiment_id"] == (
            None if leader is None else ids[leader]
        )
        assert report["champion_state"] == dict(
            champion_experiment_id=champion, swapped=False, mutated=False
        )
        assert report["promotion_authority"] == "NONE"
        assert {
            r["ref"]: r["digest"]
            for r in report["evidence_refs"]
            if r["kind"] == "EXPERIMENT_RECORD"
        } == {f._experiment_id(i): i["identity_digest"] for i in [f._identity(), *identities]}


@pytest.mark.parametrize("bad", [True, "1", float("inf"), float("nan"), 2**53 + 1, 10**350])
@pytest.mark.parametrize("role", ["champion_score", "challenger_score"])
def test_plane_never_coerces_invalid_scores(tmp_path, role, bad):
    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    with pytest.raises(cc.ChampionChallengerValidationError, match="score"):
        plane.run_optimization_universe_experiment_plane_v1(
            opt._plane_request(source, **{role: bad})
        )


@pytest.mark.parametrize(
    "field",
    [
        "evaluation_inputs_digest",
        "preferred_challenger_experiment_id",
        "evidence_refs",
        "scores",
        "created_at",
    ],
)
def test_rehash_does_not_replace_replay(field):
    report = plain(f._evaluate())
    if field == "scores":
        report[field][report["champion_experiment_id"]] += 0.01
    elif field == "evidence_refs":
        report[field].pop()
    elif field == "created_at":
        report[field] = "2026-09-10T12:00:00Z"
    else:
        report[field] = "b" * 64
    report.pop("integrity")
    report["integrity"] = dict(content_sha256=cc.compute_content_sha256(report))
    with pytest.raises(cc.ChampionChallengerValidationError, match="replay"):
        cc.validate_canonical_champion_challenger_result_v1(report)


def _plane(source, score):
    return plane.run_optimization_universe_experiment_plane_v1(
        opt._plane_request(source, champion_score=score)
    )


def test_changed_score_reaches_proposal_and_learning_record_even_with_same_rank(tmp_path):
    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    ids = []
    for score, decision in [
        (1.0, cc.DISPOSITION_RESEARCH_PREFERRED),
        (1.01, cc.DISPOSITION_RESEARCH_PREFERRED),
        (1.05, cc.DISPOSITION_TIE),
        (2.0, cc.DISPOSITION_INFERIOR),
    ]:
        result = _plane(source, score)
        proposal = result["chain"]["proposal"]
        report = result["chain"]["challenger_evaluation"]
        record = evidence.build_optimization_experiment_evidence_from_plane_v1(result)
        returned = record["evidence_slices"]["CHALLENGER_EVIDENCE"]
        assert (
            proposal["challenger_evaluation_disposition"]
            == returned["overall_disposition"]
            == decision
        )
        assert (
            proposal["preferred_challenger_experiment_id"]
            == returned["preferred_challenger_experiment_id"]
            == (record["candidate_experiment_id"] if score < 1.05 else None)
        )
        assert returned["evaluation"] == plain(report)
        assert record["optimization_productive_authority"] == "NONE"
        ids.append((report["evaluation_identity"], result["plane_identity"], record["record_id"]))
    assert all(len(set(column)) == 4 for column in zip(*ids, strict=True))


@pytest.mark.parametrize(
    "field",
    [
        "challenger_evaluation_disposition",
        "challenger_evaluation_identity",
        "preferred_challenger_experiment_id",
        "promotion_authority",
        "external_effect_authorized",
    ],
)
def test_wrong_proposal_does_not_reach_learning(tmp_path, field):
    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    result = plain(_plane(source, 1.0))
    result["chain"]["proposal"][field] = "other"
    with pytest.raises(
        evidence.CanonicalOptimizationExperimentEvidenceError, match="CHALLENGER_PROPOSAL"
    ):
        evidence.build_optimization_experiment_evidence_from_plane_v1(result)


@pytest.mark.parametrize(
    "field",
    [
        "preferred_challenger_experiment_id",
        "overall_disposition",
        "evaluation_digest",
        "evaluation",
        "swap",
    ],
)
def test_readback_rejects_resealed_or_transplanted_judgment(tmp_path, field):
    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    build = evidence.build_optimization_experiment_evidence_from_plane_v1
    record = plain(build(_plane(source, 1.0)))
    slices = record["evidence_slices"]
    if field == "swap":
        slices["CHALLENGER_EVIDENCE"] = plain(build(_plane(source, 2.0)))["evidence_slices"][
            "CHALLENGER_EVIDENCE"
        ]
    else:
        slices["CHALLENGER_EVIDENCE"][field] = None
    content = cc.compute_content_sha256
    record["reproducibility_digest"] = content(
        {
            **{
                k: record[k]
                for k in (
                    "plane_identity",
                    "learning_evidence_digest",
                    "candidate_ref",
                    "evidence_slices",
                    "version_bindings",
                )
            },
            "search_identity": slices["SEARCH_EVIDENCE"]["search_identity"],
        }
    )
    record.pop("content_hash")
    record["content_hash"] = content(record)
    with pytest.raises(
        evidence.CanonicalOptimizationExperimentEvidenceError,
        match="CHALLENGER|ROBUSTNESS_READBACK",
    ):
        evidence.validate_optimization_experiment_evidence_v1(record)


def test_same_experiment_id_different_champion_evidence_cannot_be_reused(measured_session):
    provider, _, archive, result, champion, seen, _ = measured_session
    ctx = provider.context
    other = replace(ctx, champion=replace(champion.candidate, evidence_refs=()))
    with pytest.raises(journal.ResearchRecoveryError, match="CHAMPION_REUSE"):
        journal.verify_owner_records_v1(result.execution, other)
    step = next(journal.journal_root_v1(ctx).glob("*/prepared.json")).parent
    with pytest.raises(journal.ResearchRecoveryError, match="PREPARED_CHAMPION"):
        journal.finish_prepared_v1(step, archive, other)
    assert len(seen) == 1


def test_resealed_prepared_score_cannot_override_start(measured_session, tmp_path):
    provider, _, archive, _, _, _, _ = measured_session
    ctx = provider.context
    step = next(journal.journal_root_v1(ctx).glob("*/prepared.json")).parent
    path = tmp_path / step.name
    path.mkdir()
    journal.publish_v1(path / "started.json", journal.read_v1(step / "started.json"))
    prepared = journal.read_v1(step / "prepared.json")
    prepared["request"]["fields"]["champion_score"] += 1
    journal.publish_v1(path / "prepared.json", prepared)
    with pytest.raises(journal.ResearchRecoveryError, match="PREPARED_CHAMPION"):
        journal.finish_prepared_v1(path, archive, ctx)


def test_bound_champion_and_both_scores_required_after_reopening(measured_chain):
    root, run, key = measured_chain
    read = journal.read_v1
    result = read(run / "result.json")
    bound = read(run / "request.json")
    baseline = cycle.read_research_baseline_v1(run, bound, result)
    archive = cycle.NativeResearchExecutionArchiveV1(run / "native-archive")
    unit = archive.get(result["first_artifact_id"]).next_meta_input
    loop = plain(unit.research_loop_record)
    report = loop["challenger_report"]
    report["scores"][report["champion_experiment_id"]] += 1
    with pytest.raises(ValueError, match="MEASURED_CHAMPION_COMPARISON"):
        chain.verify_champion_comparison_v1(baseline, replace(unit, research_loop_record=loop))
    with pytest.raises(ValueError, match="CHAMPION_BINDING"):
        cycle.read_research_baseline_v1(
            run, bound, dict(result, baseline_measurement_digest="0" * 64)
        )
    path = run / "baseline.json"
    original = read(path)
    for section, error in (
        ("candidate", "CHAMPION_BINDING"),
        ("observations", "COMPARISON_EQUITY_SCORE"),
        ("robustness_evidence", "aggregate PASS with non-PASS"),
        ("receipt", "CHAMPION_BINDING"),
    ):
        packet = plain(original)
        if section == "candidate":
            packet[section]["fields"]["evidence_refs"] = []
        elif section == "observations":
            packet[section]["fields"]["metrics"]["mapping"]["engine_pre_funding_sharpe"] += 1
        elif section == "robustness_evidence":
            packet[section]["aggregate_status"] = "PASS"
        else:
            packet[section]["productive_apply_authorized"] = True
            packet[section].pop("content_digest")
            packet[section]["content_digest"] = cc.compute_content_sha256(packet[section])
        _reseal(path, packet)
        with pytest.raises(ValueError, match=error):
            chain.read_learning_research_chain_v1(root, key)
    _reseal(path, original)
    assert len(chain.read_learning_research_chain_v1(root, key)["measurements"]) == 3


def test_feedback_carries_judgment_without_activating_a_challenger(tmp_path):
    from src.experiments import canonical_m4_m8_evidence_return_loop_v1 as bridge

    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    decisions = set()
    for score, expected in [
        (1.0, cc.DISPOSITION_RESEARCH_PREFERRED),
        (2.0, cc.DISPOSITION_INFERIOR),
    ]:
        loop = bridge.run_m4_m8_evidence_return_loop_v1(
            bridge.M4M8EvidenceReturnLoopRequestV1(
                learning_evidence=source,
                plane_request=opt._plane_request(source, champion_score=score),
                replay_seed=7,
            )
        )
        assert loop["status"] == bridge.LOOP_STATUS_COMPLETE
        assert loop["search_executed"] is loop["p5_producer_bridge_performed"] is False
        assert loop["trading_selection_effect"] == "NONE"
        cycle = loop["cycle"]
        meta = cycle["meta_learning_evidence"]
        assert (
            meta["repeated_success_or_failure_pattern"].split(";")[0]
            == f"OFFLINE_CHALLENGER_DISPOSITION={expected}"
        )
        assert (
            meta["source_optimization_experiment_evidence_digest"]
            == cycle["optimization_experiment_evidence"]["content_hash"]
        )
        feedback = cycle["bounded_research_feedback_decision"]
        assert feedback["overall_disposition"] == "PRIORITIZE_RESEARCH_EXPERIMENT"
        assert (
            feedback["optimization_productive_authority"]
            == feedback["learning_productive_authority"]
            == "NONE"
        )
        decisions.add(feedback["feedback_decision_identity"])
    assert len(decisions) == 2


@pytest.mark.parametrize(
    "field", ["time_horizon", "market_universe", "regime", "robustness_policy_digest", "created_at"]
)
def test_champion_scope_is_rechecked_against_measured_trial(measured_session, field):
    _, _, _, result, champion, _, _ = measured_session
    unit = result.execution.next_meta_input
    if field in ("time_horizon", "market_universe"):
        other = replace(
            champion,
            candidate=replace(
                champion.candidate, **{field: {} if field == "time_horizon" else ["elsewhere"]}
            ),
        )
    else:
        value = unit.research_loop_record["created_at"] if field == "created_at" else "0" * 64
        other = replace(
            champion, robustness_evidence={**champion.robustness_evidence, field: value}
        )
    with pytest.raises(ValueError, match="CHAMPION_SCOPE"):
        chain.verify_champion_comparison_v1(other, unit)


def test_shadow_question_requires_actual_leader_and_passes_separately():
    report = plain(f._evaluate())
    eid = report["preferred_challenger_experiment_id"]
    measured = dict(experiment_id=eid, instrument_id="test", parameters={})
    loop = dict(
        challenger_report=report,
        comparison_result=dict(overall_comparability="COMPARABLE", comparison_identity="a" * 64),
        robustness_evidence=dict(aggregate_status="PASS"),
        experiment_record=dict(integrity=dict(content_sha256="b" * 64)),
    )

    def question():
        return _shadow_question(loop, measured, {"aggregate_status": "PASS"})

    assert question()["status"] == "AWAITING_INDEPENDENT_CANDIDATE_SHADOW"
    assert question()["action"] == "HOLD"
    loop["robustness_evidence"]["aggregate_status"] = "BLOCKED"
    assert question()["unresolved_before_shadow"] == ["ORIGINAL_ROBUSTNESS_NOT_PASSED"]
    report["preferred_challenger_experiment_id"] = "f" * 64
    assert "NO_PREFERRED_CHALLENGER" in question()["unresolved_before_shadow"]
    assert question()["authority"] == "NONE"
