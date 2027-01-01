"""Regression cases for evidence passed between, never across, decision scopes."""

from datetime import datetime, timezone, timedelta
import math
import pytest

from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments import scheduled_parallel_reviews_v1 as reviews
from src.experiments import scheduled_learning_continuation_v1 as continuation
from tests.ops import test_scheduled_core_learning_v1 as original
from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as producer
from tests.learning import test_offline_recorded_market_replay_v1 as recorded


def test_independent_mark_to_child_and_next_forecast(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    base = folder / "market-research-v1"
    base.mkdir()
    recorded.test_archive_feedback_reads_frozen_target_and_reuses_stored_weights(base)
    keys = [
        recorded.json.loads(p.read_bytes())["job_key"]
        for p in (base / "evidence").glob(".intelligence-integration-v1/*/model_inference.json")
    ]
    (key,) = keys
    decision = datetime(2026, 10, 7, 11, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(producer, "EVENT_UNIX", decision.timestamp())
    data = original.captured_decision()
    b, _, _, receipt = data
    b.update(known_at="2026-10-07T14:00:05Z", observed_at="2026-10-07T14:00:04Z")
    receipt["market_observation"]["measurement"].update(
        log_return=math.log(111 / 100),
        horizon_start_time_utc="2026-10-07T12:00:00Z",
        evaluation_time_utc="2026-10-07T14:00:00Z",
    )
    work, _, _ = original._trial(folder, data, "2026-10-07T14:00:06Z")
    stamp = "2026-10-07T14:00:07Z"
    assert cycle.prior_market(work, cycle._utc(stamp), None) is None
    assert reviews._candidate(base, b) == key
    assert reviews._candidate(base, dict(b, native="OTHER")) is None
    result = cycle.bind_market_study(work, key, evaluated_at=stamp)
    auto = reviews.market(work, 0)
    assert auto["status"] == "CHILD_VERIFIED" and auto["child"] == result["child"]
    assert auto["decision_consumption_proven"] is False
    assert result["parent"] != result["child"] and result["direction"]["quality"] == "CORRECT"
    assert result["measurement"]["realized_log_return"] == math.log(111 / 100)
    assert result["representation"] == "UNRESOLVED_REPRESENTATION_QUESTION"
    assert result["coverage"]["B0"]["missing"] == ["FLOW_STATE"]
    assert cycle.prior_market(work, cycle._utc(stamp), None) is None
    with pytest.raises(ValueError, match="MARKET_STUDY_LATE"):
        cycle.prior_market(work, cycle._utc(stamp), result)
    assert cycle.prior_market(work, cycle._utc(stamp) + timedelta(days=1), result) == result
    opening = datetime(2026, 10, 8, 10, tzinfo=timezone.utc)
    now = opening + timedelta(hours=1, seconds=3)
    archive = recorded.write_archive(base / "day8", opened=opening, received=now, closes=(109,))
    forecast = cycle.forecast_next_market(
        work,
        archive=archive,
        bar_open_utc=recorded.utc(opening),
        observed_at=recorded.utc(now),
        context_policy=recorded.CONTEXT_POLICY,
        market_request=recorded.market_request(opening + timedelta(hours=2)),
        forecast_created_at=recorded.utc(now),
        attempt_generation="new-day",
    )
    assert forecast["provider"]["model_ref"] == result["child"]
    assert (
        forecast["provider"]["computed_payload"]["mean_return"]
        != result["measurement"]["mean_return"]
    )
    original_data = cycle.read_v1(work / "core/observation.json")
    for changed in (
        dict(native="OTHER"),
        dict(measurement=dict(decision_at="2026-10-07T11:00:01Z")),
    ):
        with pytest.raises(ValueError, match="MARKET_BINDING"):
            cycle._market_plan(base, dict(original_data, binding=dict(b, **changed)), key, stamp)
    with pytest.raises(ValueError, match="O4_CONFLICT"):
        cycle._market_plan(
            base,
            dict(original_data, outcome=dict(original_data["outcome"], log_return=-0.1)),
            key,
            stamp,
        )


def test_native_optimization_returns_to_representation_and_later_measurement():
    history = []
    for i in range(1, 6):
        day = f"2026-09-{i:02d}"
        key = f"{i:064x}"
        sample = dict(
            scope={"slot": 1}, case=str(i), context={"gate": "eligible"}, learning_digest=key
        )
        ids = [f"{10 * i + n:064x}" for n in (1, 2)]
        panel = dict(
            trials=[
                dict(
                    experiment_id=eid,
                    holdout=dict(
                        parameters=dict(fast_window=index + 1),
                        start=day + "T01:00:00Z",
                        end=day + "T02:00:00Z",
                        observations=60,
                        max_drawdown=-0.1,
                        total_return=0.1,
                        sharpe=(i % 2 if index else 0.5),
                    ),
                )
                for index, eid in enumerate(ids)
            ],
            holdout_pairs=[dict(left=ids[0], right=ids[1], status="COMPARABLE")],
        )
        job = dict(market_start=day + "T00:00:00Z", history=list(history))
        review = dict(learning_digest=key, gvef=dict(action="SEARCH_ONCE", system_receipt=key))
        value = cycle.optimization_return(sample, job, panel, review, day + "T03:00:00Z")
        history.append(dict(optimization_return=value))
        (result,) = value["forecasts"].values()
        if i <= 2:
            assert result["measurement"] is None
        if i == 3:
            windows = value["walk_forward"]["windows"]
            assert len(windows) == 2 and windows[0]["parameters"] != windows[1]["parameters"]
            assert windows[0]["train_sharpe"] == 1 and windows[0]["test_sharpe"] == 0
            plan = result["representation"]["plan"]
            assert plan and result["measurement"]["brier"] == 1
            assert not result["representation"]["cycle"]["routing_result"][
                "optimization_consumer_invoked"
            ]
        if i == 4:
            (answer,) = result["representation"]["evaluation"]
            assert answer["plan_identity"] == plan["plan_identity"]
            assert answer["source_plan"] == cycle.digest_v1(previous)
            assert result["measurement"]["population_n"] == 2
        previous = result
    job["history"][0]["optimization_return"]["row"]["completed"] = day + "T04:00:00Z"
    with pytest.raises(ValueError, match="OPTIMIZATION_RETURN_TIME"):
        cycle.optimization_return(sample, job, panel, review, day + "T03:00:00Z")


@pytest.mark.parametrize(
    "blocked,condition,expected",
    [
        (True, "PRESENT", "TRUE_POSITIVE"),
        (True, "ABSENT", "FALSE_POSITIVE"),
        (False, "PRESENT", "FALSE_NEGATIVE"),
        (False, "ABSENT", "TRUE_NEGATIVE"),
    ],
)
def test_safety_review_bound_to_original_cycle_and_isolated(tmp_path, blocked, condition, expected):
    from tests.learning.test_offline_killswitch_learning_v1 import _case

    data = original.captured_decision()
    b, records, _, receipt = data
    b["session"] = receipt["shadow_decision"]["session_id"] = "dp-input-evidence"
    work, _, report = original._trial(tmp_path.resolve(), data, "2025-09-08T18:00:04Z")
    assert report["policy_review"]["kill_switch_correctness"] == "UNKNOWN"
    before = continuation._sample(work)
    stamp = b["measurement"]["decision_at"]

    def safety(index):
        return _case(
            blocked,
            condition,
            session_id=b["session"],
            cycle_index=index,
            repository_sha="1" * 40,
            config_hash="c" * 64,
            decision_time_utc=stamp,
            reference_as_of_utc=stamp,
            reference_known_at_utc=stamp,
        )

    with pytest.raises(ValueError, match="SAFETY_SOURCE"):
        cycle.bind_safety_review(work, **safety(2))
    with pytest.raises(ValueError, match="SAFETY_SOURCE"):
        cycle.bind_safety_review(
            work, **dict(safety(1), evaluation_time_utc="2099-01-01T00:00:00Z")
        )
    assert not (work / "core/safety").exists()
    assert reviews.safety(work)["replay_correctness"] == "UNKNOWN"
    assert reviews.market(work, 0)["status"] == "NO_MATCHING_FORECAST"
    checked = cycle.bind_safety_review(work, **safety(1))
    assert checked["classification"] == expected and not checked["can_mutate_safety"]
    assert cycle.bind_safety_review(work, **safety(1)) == checked
    assert continuation._sample(work) == before
    summary = reviews.safety(work)
    assert (
        summary["replay_correctness"] == expected and summary["original_correctness"] == "UNKNOWN"
    )
    assert not summary["can_mutate_safety"]
    (ledger,) = (work / "core/safety").glob("*/observations.jsonl")
    ledger.write_bytes(b"")
    with pytest.raises(ValueError, match="SAFETY_LEDGER"):
        reviews.safety(work)


def test_shadow_archive_on_rotated_contract_rejects_spliced_and_late_minutes(tmp_path, monkeypatch):
    from src.experiments import scheduled_candidate_shadow_v1 as candidate
    from scripts.ops import scheduled_research_market_data_v1 as source
    from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
    import json
    import pandas as pd

    root = tmp_path.resolve()
    first = cycle._utc("2026-09-10T00:01:00Z")
    plan = dict(
        first_close=first.isoformat(),
        count=90,
        native="UP-USD_UM_XPERP-310919",
        underlying="UP-USD",
    )
    base = root / "candidate-shadow"
    publish_v1(base / "plan.json", plan)

    def frame(i):
        t = first + i * candidate.MINUTE
        opening = str((t - candidate.MINUTE).value // 1000000)
        anchor = str((first - candidate.MINUTE).value // 1000000)
        replies = {}
        for role, (endpoint, _) in source.SERIES.items():
            inst = plan["underlying"] if role == "index" else plan["native"]
            if role == "funding":
                data = [
                    dict(
                        instId=inst, instType="FUTURES", fundingTime=anchor, fundingRate="-0.00015"
                    )
                ]
            else:
                price = str(100 + math.sin(i / 4))
                data = [
                    [
                        opening,
                        price,
                        price,
                        price,
                        price,
                        *(["2", "3", "4"] if role == "ohlcv" else []),
                        "1",
                    ]
                ]
            replies[role] = dict(
                instId=inst, endpoint=endpoint, bar="1m", body=json.dumps(dict(code="0", data=data))
            )
        return dict(
            close=t.isoformat(), requested=t.isoformat(), received=t.isoformat(), responses=replies
        )

    x = frame(0)
    monkeypatch.setattr(candidate, "_clock", lambda: x["close"])
    for kind in (None, "SWAP"):
        x = frame(0)
        funding = x["responses"]["funding"]
        data = json.loads(funding["body"])
        item = data["data"][0]
        if kind is None:
            del item["instType"]
        else:
            item["instType"] = kind
        funding["body"] = json.dumps(data)
        with pytest.raises(ValueError, match="SHADOW_FUNDING"):
            candidate.record_minute(root, **x)
    x = frame(0)
    x["responses"]["mark"]["instId"] = "WRONG-USD"
    with pytest.raises(ValueError, match="SHADOW_REQUEST"):
        candidate.record_minute(root, **x)
    monkeypatch.setattr(candidate, "_clock", lambda: frame(1)["close"])
    with pytest.raises(ValueError, match="SHADOW_MINUTE"):
        candidate.record_minute(root, **frame(0))
    with pytest.raises(FileNotFoundError):
        candidate._frame(base, plan)
    for i in range(plan["count"]):
        x = frame(i)
        monkeypatch.setattr(candidate, "_clock", lambda: x["close"])
        candidate.record_minute(root, **x)
    bars, digest, stamp = candidate._frame(base, plan)
    assert bars.index.equals(pd.date_range(first, periods=90, freq="min"))
    assert bars["funding_rate"].eq(-0.00015).all()
    assert candidate._frame(base, plan)[1:] == (digest, stamp)


def test_market_automatic_attachment_and_validation_without_training(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    base = folder / "market-research-v1"
    base.mkdir()
    recorded.test_archive_feedback_reads_frozen_target_and_reuses_stored_weights(base)
    decision = datetime(2026, 10, 7, 11, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(producer, "EVENT_UNIX", decision.timestamp())

    def work_for(slot):
        data = original.captured_decision()
        b, _, _, receipt = data
        b.update(known_at="2026-10-07T14:00:05Z", observed_at="2026-10-07T14:00:04Z", slot=slot)
        b["session"] = receipt["shadow_decision"]["session_id"] = f"scheduled-44-s{slot}"
        receipt["market_observation"]["measurement"].update(
            log_return=math.log(111 / 100),
            horizon_start_time_utc="2026-10-07T12:00:00Z",
            evaluation_time_utc="2026-10-07T14:00:00Z",
        )
        return original._trial(folder, data, "2026-10-07T14:00:06Z")[0]

    test = work_for(4)
    with pytest.raises(ValueError, match="MARKET_VALIDATION_CLOCK"):
        reviews.market(test, 0)
    with pytest.raises(ValueError, match="MARKET_DEVELOPMENT_ONLY"):
        cycle.bind_market_study(test, {}, evaluated_at="2026-10-07T14:00:07Z")
    report = reviews.market(test, int(decision.timestamp()) - 1)
    assert report["status"] == "PARALLEL_MEASUREMENT" and not report["trained"]
    assert not (test / "core/market-study.json").exists()
    dev = work_for(1)
    # The validated target may not be recycled as training data.
    with pytest.raises(ValueError, match="MARKET_ROLE_CONFLICT"):
        reviews.market(dev, 0)
    assert not (dev / "core/market-study.json").exists()
    folder = folder / "separate"
    base = folder / "market-research-v1"
    base.mkdir(parents=True)
    recorded.test_archive_feedback_reads_frozen_target_and_reuses_stored_weights(base)
    dev = work_for(1)
    first = reviews.market(dev, 0)
    assert first["status"] == "CHILD_VERIFIED" and first == reviews.market(dev, 0)
    assert first["child"] != first["parent"] and (dev / "core/market-study.json").is_file()
