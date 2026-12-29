"""Read-only decisions for the scheduled MA study, downstream of canonical readback.

No new search, market observation, study admission or activation is implied.
Keep the historical chain immutable so earlier receipts remain reproducible.
"""

from src.experiments import canonical_advanced_search_v1 as search
from src.experiments import canonical_champion_challenger_v1 as comparison
from src.experiments import canonical_comparison_ssot_v1 as comparability
from src.experiments import canonical_robustness_suite_v1 as robust
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _require, _safe

AWAITING = "AWAITING_INDEPENDENT_CANDIDATE_SHADOW"


def trial_decision(chain, trial, instrument):
    """Distinguish a measured failure from unavailable evidence and a relative rank."""
    panel = chain["research_panel"]
    review = chain["optimization_review"]
    verdict = review["gvef"] or {}
    evaluation = chain["evaluation"] or {}
    eid = trial["experiment_id"]
    measured = [m for m in chain["measurements"] if m["experiment_id"] == eid]
    question = trial["shadow_question"]
    test = trial["holdout"]
    extra = trial["supplemental"]
    _require(
        panel["scope"] == "SAME_INSTRUMENT_HISTORICAL_MA_ONLY"
        and panel["schema"] == "scheduled_native_panel.v1"
        and panel["authority"]
        == question["authority"]
        == chain["authority"]
        == review["authority"]
        == "NONE"
        and panel["action"] == question["action"] == "HOLD"
        and panel["economic_acceptance"] is chain["economic_acceptance_inferred"] is False
        and chain["productive_apply_authorized"] is review["productive_apply_authorized"] is False
        and review["learning_digest"] == chain["learning_digest"]
        and len(measured) == 1
        and eid == question["experiment_id"] == extra["experiment_id"]
        and question["candidate_shadow_evidence"] is None
        and instrument == question["instrument"]
        and measured[0]["parameters"]
        == test["parameters"]
        == question["parameters"]
        == extra["parameter_region"],
        "RESEARCH_DECISION_BINDING",
    )
    robust.validate_canonical_robustness_evidence_v1(extra)
    unresolved = [
        row
        for row in extra["test_results"]
        if row["test_id"] in robust.REQUIRED_ROBUSTNESS_TESTS
        and row["status"] != robust.STATUS_PASS
    ]
    _require([r["test_id"] for r in unresolved] == trial["unresolved"], "RESEARCH_DECISION_TESTS")
    supplemental_failures = [
        r["test_id"] for r in extra["test_results"] if r["status"] == robust.STATUS_FAIL
    ]
    _require(extra["failed_gates"] == supplemental_failures, "RESEARCH_DECISION_FAILURES")
    failed = sorted(set(trial["original_failed_gates"]) | set(supplemental_failures))
    missing = [row["test_id"] for row in unresolved if row["status"] != robust.STATUS_FAIL]
    reasons = question["unresolved_before_shadow"]
    if failed or robust.STATUS_FAIL in (trial["native_robustness"], extra["aggregate_status"]):
        next_question = "REVIEW_FAILED_TESTS"
    elif (
        missing
        or trial["missing_metrics"]
        or trial["native_robustness"] != robust.STATUS_PASS
        or extra["aggregate_status"] != robust.STATUS_PASS
    ):
        next_question = "REVIEW_MISSING_EVIDENCE"
    elif trial["champion_comparison"] != comparability.OVERALL_COMPARABLE:
        next_question = "REVIEW_COMPARABILITY"
    elif (
        trial["challenger"] != comparison.EVALUATION_COMPLETE
        or question["research_recommendation"] != comparison.DISPOSITION_RESEARCH_PREFERRED
    ):
        next_question = "NO_PREFERRED_CHALLENGER"
    elif (
        verdict.get("action") != "SEARCH_ONCE"
        or verdict.get("mechanism") != "PASS"
        or chain["status"] != "MECHANISM_PASS"
        or evaluation.get("mechanism_status") != "PASS"
        or verdict.get("system_receipt") != evaluation.get("receipt_id")
        or verdict.get("productive_apply_authorized") is not False
        or not verdict.get("system_receipt")
        or verdict.get("required_domains") != ["self_learning"]
        or reasons
        or question["status"] != AWAITING
    ):
        next_question = "HOLD_RESEARCH"
    else:
        next_question = AWAITING
    return dict(
        experiment_id=eid,
        window=digest_v1([instrument, extra["dataset_digest"], test["start"], test["end"]]),
        parameters=test["parameters"],
        native_robustness=trial["native_robustness"],
        supplemental_robustness=extra["aggregate_status"],
        comparability=trial["champion_comparison"],
        recommendation=question["research_recommendation"],
        status=AWAITING if next_question == AWAITING else "HOLD_RESEARCH",
        next_question=next_question,
        failed_tests=failed,
        open_tests=missing,
        missing_metrics=trial["missing_metrics"],
        reasons=reasons,
    )


def _retest_feedback(review, result):
    """Only earlier measurements can be predecessors of a refused repeat."""
    searches = {
        "FIRST": result["first_search"],
        "NEXT": result.get("next_search"),
        "FOLLOW_UP": (result.get("follow_up") or {}).get("search"),
    }
    prior = {}
    events = []
    for step in review["searches"]:
        stage = step["stage"]
        actual = step["actual"]
        record = searches[stage]
        for row in record["candidates"]:
            if row["status"] != search.STATUS_REJECTED_DUPLICATE_WITHOUT_RETEST:
                continue
            eid = row["experiment_id"]
            match = row["duplicate_assessment"]
            _require(
                match["detected"] is True
                and "REQUIRE_EXPLICIT_RETEST_REASON" in match["actions"]
                and match["automatic_research_ban"] is False
                and row["offline_experiment_request"] is None
                and (not actual or actual["experiment_id"] != eid),
                "RETEST_FEEDBACK",
            )
            events.append(
                dict(
                    event_id=digest_v1(
                        [review["learning_digest"], stage, record["search_identity"], eid]
                    ),
                    stage=stage,
                    experiment_id=eid,
                    status=row["status"],
                    reason=row["reason"],
                    next_question="REQUIRE_EXPLICIT_RETEST_REASON",
                    failure_ids=match["matching_failure_record_ids"],
                    prior_artifact=prior.get(eid),
                    measured_instead=actual["experiment_id"] if actual else None,
                    selection_changed_by_meta=step["selection_changed_by_meta"],
                    new_market_observations=0,
                )
            )
        if actual:
            prior[actual["experiment_id"]] = step["measured_artifact"]
    return events


def _question_sources(history):
    for item in history:
        yield item
        for source in item.get("overlap_questions", ()):
            # An old top-level question may predate receipts. A retained overlap cannot.
            _require(
                "overlap_questions" not in source
                and (source.get("candidate_return") is not None) == ("candidate_feedback" in source)
                and ("candidate_feedback" in source or source.get("panel_rejections")),
                "RESEARCH_OVERLAP_SOURCE",
            )
            yield source


def _prior_questions(history):
    """Keep distinct questions for independent Shadow and supplemental tests."""
    questions = []
    seen = set()
    # Each retained original keeps its own source and candidate receipt.
    for previous in _question_sources(history):
        for eid, failures in previous.get("panel_rejections", {}).items():
            questions.append(
                dict(
                    action="REVIEW_FAILED_TESTS",
                    experiment=eid,
                    failure_ids=failures,
                    source=previous["chain"],
                    authority="NONE",
                )
            )
        row = previous.get("candidate_return")
        delivery = previous.get("candidate_feedback")
        if delivery is None:
            continue
        receipt = delivery["receipt"]
        event = delivery["event"]
        _require(
            row is not None
            and receipt["recipient"] == "SELF_LEARNING_META"
            and receipt["status"] == "READ_OFFLINE"
            and receipt["digest"] == digest_v1(event)
            and receipt["key"] == digest_v1([row["plan"], "SEARCH_DECISION"])
            and event["binding"]["purpose"] == "SEARCH_DECISION"
            and event["binding"]["recipient"] == receipt["recipient"]
            and event["binding"]["role"] == "ARCHIVE_DIAGNOSTIC"
            and event["binding"]["source"] == row["plan"]
            and event["binding"]["context"] == row["experiment"]
            and event["reason"] == digest_v1(row)
            and event["trainable"] is False
            and event["authority"] == "NONE"
            and delivery["action"] == row["next_question"]
            and receipt["key"] not in seen,
            "RESEARCH_CANDIDATE_FEEDBACK",
        )
        seen.add(receipt["key"])
        questions.append(
            dict(
                source=row["plan"],
                experiment=row["experiment"],
                gap=row["gap"],
                failure_ids=[row["failure"]] if row["failure"] else [],
                action=delivery["action"],
                receipt=receipt,
                authority="NONE",
                observed_surface="SHADOW",
                training_allowed=False,
                registration_allowed=False,
                productive_apply_authorized=False,
            )
        )
    return questions


def research_decision(work, chain, completed):
    """Project the verified research return without rewriting the original inputs."""
    key = chain["learning_digest"]
    result = read_v1(_safe(work, f"offline-ddo-research/{key}/result.json"))
    review = chain["optimization_review"]
    verdict = review["gvef"] or {}
    trials = chain["research_panel"]["trials"]
    _require(
        key == completed["learning_digest"] == result["learning_evidence_digest"]
        and digest_v1(result) == completed["result_digest"]
        and chain["source"] == completed["source"]
        and chain["authority"] == completed["authority"] == result["authority"] == "NONE"
        and chain["productive_apply_authorized"] is False
        and len({t["experiment_id"] for t in trials}) == len(trials) == len(chain["measurements"]),
        "RESEARCH_DECISION_SOURCE",
    )
    questions = _prior_questions(chain.get("prior_campaign", ()))
    return dict(
        **({"prior_questions": questions} if questions else {}),
        schema="scheduled_research_decision.v1",
        learning_digest=key,
        slot=chain["source"]["slot"],
        chain_digest=digest_v1(chain),
        system_receipt=verdict.get("system_receipt"),
        mechanism_status=verdict.get("mechanism"),
        search_action=verdict.get("action"),
        economic_status=verdict.get("economics"),
        economic_acceptance=False,
        trials=[trial_decision(chain, t, completed["instrument_id"]) for t in trials],
        retest_feedback=_retest_feedback(review, result),
        action="HOLD",
        authority="NONE",
        productive_apply_authorized=False,
    )
