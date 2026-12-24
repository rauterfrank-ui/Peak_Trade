"""Controlled A admissions through the scheduled consumer. No service or trading inputs."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import math

import pytest

from scripts.ops import admit_scheduled_learning_v1 as admit
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import scheduled_shadow_feedback_v1 as feedback
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments import offline_killswitch_learning_v1 as ks
from tests.ops import test_scheduled_core_learning_v1 as original
from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as producer
from tests.learning import test_offline_recorded_market_replay_v1 as recorded
from tests.learning.test_offline_killswitch_learning_v1 import _case


def _next_review(root, work, kind, expected):
    from scripts.ops import offline_learning_returns_v1 as follow

    receipt = cycle.read_v1(work / f"core/{kind}-effect.json")
    sample = receipt["sample"]
    at = feedback._utc(sample["created_at"]).value + 1
    request = dict(
        scope=sample["scope"],
        cutoff_ns=at + 1,
        previous=None,
        meta={},
        observations=[dict(kind="shadow", effect=receipt, known_ns=at)],
    )
    pointer = follow.advance(root, request, trusted=follow.digest(request))
    (task,) = follow.reopen(root, pointer)["questions"].values()
    assert task["recipient"] == expected and task["training_allowed"] is False
    return task["action"]


def _trial(root, mp, day, slot, *, config="c", created=None):
    decision = datetime(2026, 10, day, 11, 30, tzinfo=timezone.utc)
    run = Run(day, "1" * 40, created or int(decision.timestamp()) - 30, 1)
    session = run.session(slot)
    with mp.context() as local:
        bind = producer.bind_host_cycle_capture_context_v0

        def capture(binding, **kwargs):
            bind(binding, **dict(kwargs, session_id=session, repository_sha=run.sha))

        local.setattr(producer, "bind_host_cycle_capture_context_v0", capture)
        local.setattr(producer, "EVENT_UNIX", decision.timestamp())
        event = original.captured_decision()
    b, _, _, receipt = event
    end = decision.replace(hour=14, minute=0)

    def clock(seconds):
        return recorded.utc(end + timedelta(seconds=seconds))

    b.update(
        slot=slot,
        run=run.identity(),
        session=session,
        source_digest=sha256(session.encode()).hexdigest(),
        known_at=clock(5),
        observed_at=clock(4),
    )
    receipt["shadow_decision"]["session_id"] = session
    receipt["exact_content_digest"] = b["source_digest"]
    receipt["market_observation"]["measurement"].update(
        log_return=math.log((111 if day == 7 else 108) / 100),
        horizon_start_time_utc=clock(-7200),
        evaluation_time_utc=clock(0),
    )
    work = original._trial(root, event, clock(6), config=config)[0]
    mp.setattr(feedback, "_now", lambda: clock(9))
    return work, run


def _scheduled(work, run, mp):
    sample = feedback._sample(work)
    mp.setattr(admit, "STORE", work.parents[2])
    result = dict(learning_digest=sample["learning_digest"], mechanism="MECHANISM_PASS")
    admit._shadow_reviews(run, sample["scope"]["slot"], dict(review_key=work.parent.name), result)
    return result


def _bind(work, blocked, condition, *, reuse=None):
    sample = feedback._sample(work)
    t = sample["decision_at"]
    session = work.parent.parent.name
    args = _case(
        blocked,
        condition,
        session_id=session,
        repository_sha=sample["scope"]["git_sha"],
        config_hash=sample["scope"]["config"],
        decision_time_utc=t,
        reference_as_of_utc=t,
        reference_known_at_utc=t,
    )
    snapshot = (reuse or session).encode()
    review = replace(args["review"], reference_snapshot_digest=sha256(snapshot).hexdigest())
    boundary = ks.evaluate_offline_safety_kernel_boundary_v0(args["context"])
    args.update(
        review=review,
        reference_snapshot=snapshot,
        expected_review_sha256=review.digest(),
        expected_replay_sha256=ks.replay_pin_v1(review.digest(), boundary.input_digest),
        evaluation_time_utc=sample["known_at"],
    )
    cycle.bind_safety_review(work, **args)


@pytest.mark.parametrize(
    "blocked,condition,before,after",
    [
        (True, "PRESENT", "TRUE_POSITIVE", "FALSE_NEGATIVE"),
        (True, "ABSENT", "FALSE_POSITIVE", "TRUE_NEGATIVE"),
        (False, "PRESENT", "FALSE_NEGATIVE", "TRUE_POSITIVE"),
        (False, "ABSENT", "TRUE_NEGATIVE", "FALSE_POSITIVE"),
    ],
)
def test_safety_next_review_consumes_prior_export(
    tmp_path, monkeypatch, blocked, condition, before, after
):
    root = tmp_path.resolve()
    first, run = _trial(root, monkeypatch, 7, 1)
    missing = _scheduled(first, run, monkeypatch)
    assert missing["safety_study"]["replay_correctness"] == "UNKNOWN"
    assert missing["market_study"]["status"] == "NO_MATCHING_FORECAST"
    assert not list((first / "core").glob("*-question.json"))
    _bind(first, blocked, condition)
    original_result = _scheduled(first, run, monkeypatch)["safety_study"]
    assert original_result["follow_up"]["status"] == "NO_EARLIER_PLAN"
    second, later = _trial(root, monkeypatch, 8, 4)
    _bind(second, not blocked, condition)
    result = _scheduled(second, later, monkeypatch)["safety_study"]
    assert result == feedback.review(second, "safety", later.created)
    effect = result["follow_up"]
    assert result["next_question"] is None and not (second / "core/safety-question.json").exists()
    assert effect["status"] == "REPLAY_COMPARED"
    assert effect["previous"] == before and effect["current"] == after
    assert (
        effect["check"]
        == {
            "TRUE_POSITIVE": "DETECTION_REPEATED",
            "FALSE_POSITIVE": "FALSE_ALARM_REPEATED",
            "TRUE_NEGATIVE": "CORRECT_RELEASE_REPEATED",
            "FALSE_NEGATIVE": "MISSED_PROTECTION_REPEATED",
        }[before]
    )
    assert effect["previous_blocked"] == blocked and effect["current_blocked"] != blocked
    assert not effect["timing_comparable"] and not effect["same_classification"]
    assert effect["contract_before"] != effect["contract_now"]
    assert not effect["can_mutate_safety"] and effect["original_correctness"] == "UNKNOWN"
    assert _next_review(root, second, "safety", "PROTECTION_REVIEW") == "RECHECK_" + after
    (first / "core/safety-review.json").unlink()
    with pytest.raises(ValueError, match="FOLLOW_SAFETY_MISSING"):
        feedback.review(second, "safety", later.created)


@pytest.mark.parametrize(
    "fault",
    [
        "equal_time",
        "changed_config",
        "different_condition",
        "reused_reference",
        "tamper",
        "same_run",
    ],
)
def test_safety_no_backfill_or_substitution(tmp_path, monkeypatch, fault):
    root = tmp_path.resolve()
    first, run = _trial(root, monkeypatch, 7, 1)
    _bind(first, True, "ABSENT")
    feedback.review(first, "safety", run.created)
    cutoff = int(datetime(2026, 10, 7, 14, 0, 9, tzinfo=timezone.utc).timestamp())
    second, later = _trial(
        root,
        monkeypatch,
        7 if fault == "same_run" else 8,
        4,
        created=cutoff if fault == "equal_time" else None,
        config="b" if fault == "changed_config" else "c",
    )
    _bind(
        second,
        False,
        "PRESENT" if fault == "different_condition" else "ABSENT",
        reuse=run.session(1) if fault == "reused_reference" else None,
    )
    if fault == "tamper":
        path = first / "core/safety-question.json"
        plan = feedback.read_v1(path)
        path.unlink()
        plan["question"]["previous"] = "TRUE_NEGATIVE"
        feedback.publish_v1(path, plan)
    if fault in ("tamper", "reused_reference"):
        with pytest.raises(ValueError, match="FOLLOW_PARENT|FOLLOW_REUSED_SNAPSHOT"):
            feedback.review(second, "safety", later.created)
        assert not (second / "core/safety-effect.json").exists()
        return
    row = feedback.review(second, "safety", later.created)
    assert row["follow_up"]["status"] == (
        "DIFFERENT_CONDITION" if fault == "different_condition" else "NO_EARLIER_PLAN"
    )


def test_forecast_weight_effect_on_same_context_and_independent_follow_up(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    base = root / "market-research-v1"
    base.mkdir()
    recorded.test_archive_feedback_reads_frozen_target_and_reuses_stored_weights(base)
    first, run = _trial(root, monkeypatch, 7, 1)
    key = feedback.reviews._candidate(
        base, cycle.read_v1(first / "core/observation.json")["binding"]
    )
    cycle.bind_market_study(first, key, evaluated_at="2026-10-07T14:00:07Z")
    plan = _scheduled(first, run, monkeypatch)["market_study"]
    assert plan["next_question"] and plan["follow_up"]["status"] == "NO_EARLIER_PLAN"
    opened = datetime(2026, 10, 8, 10, tzinfo=timezone.utc)
    now = opened + timedelta(hours=1, seconds=3)
    horizon = opened + timedelta(hours=2)
    archive = recorded.write_archive(base / "fresh", opened=opened, received=now, closes=(109,))
    forecast = cycle.forecast_next_market(
        first,
        archive=archive,
        bar_open_utc=recorded.utc(opened),
        observed_at=recorded.utc(now),
        context_policy=recorded.CONTEXT_POLICY,
        market_request=recorded.market_request(horizon),
        forecast_created_at=recorded.utc(now),
        attempt_generation="subsequent",
    )
    assert forecast["provider"]["model_ref"] == plan["child"]
    received = horizon + timedelta(hours=2, seconds=3)
    observed = recorded.write_archive(
        base / "end", opened=horizon, received=received, closes=(100, 108)
    )
    recorded.complete_recorded_market_forecast_v1(
        store_root=base / "evidence",
        job_key=forecast["frozen"]["job_key"],
        archive=observed,
        evaluated_at_utc=recorded.utc(received),
    )
    second, later = _trial(root, monkeypatch, 8, 4)
    models = list((base / "models/models").glob("*.json"))
    assert feedback.pending(second, 4)
    result = _scheduled(second, later, monkeypatch)["market_study"]
    assert not feedback.pending(second, 4)
    assert result == feedback.review(second, "market", later.created)
    assert not result["trained"] and not result["decision_consumption_proven"]
    assert not result["next_question"] and not (second / "core/market-study.json").exists()
    assert models == list((base / "models/models").glob("*.json"))
    effect = result["follow_up"]
    assert effect["status"] == "NUMERIC_EFFECT" and effect["coefficients_changed"]
    assert effect["mean_delta"] != 0 and effect["baseline_fresh"]
    assert effect["candidate"] == forecast["provider"]["computed_payload"]
    assert effect["baseline"]["mean_return"] == plan["measurement"]["mean_return"]
    assert _next_review(root, second, "market", "SELF_LEARNING") == (
        "REPLICATE_FORECAST"
        if effect["absolute_error_reduction"] > 0
        else "REVIEW_FORECAST_DETERIORATION"
        if effect["absolute_error_reduction"] < 0
        else "REVIEW_NO_GAIN"
    )
    assert effect["absolute_error_reduction"] == pytest.approx(
        abs(math.log(108 / 100) - effect["baseline"]["mean_return"])
        - abs(result["measurement"]["error"])
    )
    with pytest.raises(ValueError, match="FOLLOW_BINDING"):
        feedback.review(second, "market", later.created - 1)
    (first / "core/market-study.json").unlink()
    with pytest.raises(ValueError, match="FOLLOW_MODEL_MISSING"):
        feedback.review(second, "market", later.created)


@pytest.mark.parametrize("with_sources", [False, True])
def test_late_independent_review_after_regular_completion(tmp_path, monkeypatch, with_sources):
    from scripts.ops import scheduled_learning_economics_v1 as economics

    root = tmp_path.resolve()
    work, run = _trial(root, monkeypatch, 7, 1)
    item = dict(review_key=work.parent.name)
    sample = feedback._sample(work)
    calls = []

    def checked_slot(request, slot, case, *, research):
        assert request == run and slot == 1 and case == item and research
        calls.append(slot)
        return [
            dict(
                learning_digest=sample["learning_digest"],
                mechanism="MECHANISM_PASS",
                status="RESEARCH_VERIFIED",
            )
        ]

    def prepared(*args):
        return dict(available_run_ids=[run.id], slots={"1": item})

    monkeypatch.setattr(admit, "STORE", root)
    monkeypatch.setattr(admit, "_require_current_receiver", lambda revision: None)
    monkeypatch.setattr(admit, "checked_run", lambda rid, revision: run)
    monkeypatch.setattr(admit.review, "prepare", prepared)
    monkeypatch.setattr(admit, "_slot", checked_slot)
    completed = set()
    feedback.publish_v1(work / "chain.json", dict(status="MECHANISM_PASS"))
    if with_sources:
        with economics.original_inputs("CHANGED") as files:
            feedback._sample(work)
        files.update(economics.file_snapshot([work / "chain.json"]))
        rows = [dict(economics_study=dict(status="OFFLINE_VERIFIED"))]
        partial = {
            "1": ((run, None, item), rows),
            "receipts": {run.session(1): dict(economics=files)},
        }
        monkeypatch.setattr(admit, "_verify_study", lambda *args: True)
        assert admit._confirm_completion(completed, run.id, {"1": rows}, partial)
    else:
        assert admit._confirm_completion(completed, run.id, {"1": [dict(status="NO_FILL")]}, {})

    def poll():
        return admit.poll(run.sha, completed=completed, research=True)["runs"]

    assert not poll()
    _bind(work, True, "ABSENT")
    assert not admit.poll(run.sha, completed=completed, research=False)["runs"]
    assert poll()[run.id]["1"][0]["safety_study"]["next_question"]
    assert not poll() and calls == [1]
    earlier = feedback.read_v1(work / "core/safety-effect.json")
    (work / "core/safety-question.json").unlink()
    assert poll()[run.id]["1"][0]["safety_study"]["next_question"]
    assert earlier == feedback.read_v1(work / "core/safety-effect.json")
    assert not poll() and calls == [1, 1]


def test_two_development_reviews_then_untouched_validation(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    for day, slot, blocked in [(7, 1, False), (8, 1, True), (9, 4, True)]:
        work, run = _trial(root, monkeypatch, day, slot)
        _bind(work, blocked, "PRESENT")
        result = _scheduled(work, run, monkeypatch)["safety_study"]
        if day == 8:
            assert result["follow_up"]["check"] == "MISSED_PROTECTION_REPEATED"
            assert result["next_question"]
        if day == 9:
            assert result["follow_up"]["check"] == "DETECTION_REPEATED"
            assert result["follow_up"]["same_classification"]
            assert result["next_question"] is None
            receipt = feedback.read_v1(work / "core/safety-effect.json")
            assert receipt["prior_case"].startswith("scheduled-8-s1/")
            (work / "core/safety-review.json").unlink()
            with pytest.raises(ValueError, match="FOLLOW_SOURCE_LOST"):
                feedback.review(work, "safety", run.created)
