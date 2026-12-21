"""Prospective replay must bind both profiles before collecting any scored data."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from scripts.ops import run_research_candidate_shadow_v1 as replay
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from tests.ops.test_capture_offline_learning_mark_window_v1 import xperp_binding  # noqa: F401


def test_paired_window_registration_finality_and_immutable_readback(
    tmp_path, monkeypatch, xperp_binding
):
    workspace = EvaluationReceiptArchiveV1(tmp_path.resolve() / "out")
    instrument = xperp_binding["native_instrument_id"]
    start = datetime(2026, 11, 15, tzinfo=timezone.utc)
    parent_time = start - timedelta(minutes=15)
    revision = "f" * 40
    pair = {
        "parent_revision": "a" * 40,
        "parent_campaign": str(tmp_path.resolve() / "campaign"),
        "parent_completion_digest": "e" * 64,
        "learning_digest": "b" * 64,
        "strategy_id": "ma_crossover",
        "strategy_version": "v1",
        "candidate_known_at_utc": parent_time.isoformat(),
        "parent_data_known_at_utc": (parent_time - timedelta(days=1)).isoformat(),
        "instrument_id": instrument,
        "profiles": {
            "reference": {"parameters": {"fast_window": 10, "slow_window": 30}},
            "candidate": {"parameters": {"fast_window": 10, "slow_window": 40}},
        },
    }
    monkeypatch.setattr(replay, "_pair", lambda *args, **kwargs: pair)
    monkeypatch.setattr(replay, "_require_original_replay_code", lambda *_: None)
    args = dict(
        campaign=tmp_path / "campaign",
        evidence_digest="b" * 64,
        config={},
        binding=xperp_binding,
        start=start.isoformat(),
        hours=2,
        revision=revision,
    )
    with pytest.raises(ValueError, match="FUTURE_GRID_ALIGNED"):
        replay.prepare_v1(workspace, **args, now=start)
    assert not (workspace.root / "plan.json").exists()
    with pytest.raises(ValueError, match="FUTURE_GRID_ALIGNED"):
        replay.prepare_v1(workspace, **args, now=parent_time - timedelta(microseconds=1))
    assert not (workspace.root / "plan.json").exists()
    plan = replay.prepare_v1(workspace, **args, now=parent_time)
    assert replay.prepare_v1(workspace, **args, now=start) == plan
    assert "reality_gap_policy_digest" not in plan

    expected_start = start - timedelta(days=1)
    policy = {
        "schema_version": "i17_reality_gap_policy.v1",
        "registered_at_utc": parent_time.isoformat(),
        "expected_plan_digest": "c" * 64,
        "expected_receipt_digest": "d" * 64,
        "expected_window_start_utc": expected_start.isoformat(),
        "expected_window_end_utc": (expected_start + 2 * replay.HOUR).isoformat(),
        "observed_window_start_utc": start.isoformat(),
        "observed_window_end_utc": (start + 2 * replay.HOUR).isoformat(),
        "minimum_cycles": 2,
        "minimum_fills_per_profile": 0,
        "max_boundary_skew_seconds": "5",
        "max_abs_net_return_gap": "0.005",
    }
    gap_workspace = EvaluationReceiptArchiveV1(tmp_path.resolve() / "gap-plan")
    with pytest.raises(ValueError, match="PREDECLARED_POLICY_REQUIRED"):
        replay.prepare_v1(
            gap_workspace,
            **args,
            now=parent_time,
            reality_gap_policy={**policy, "registered_at_utc": start.isoformat()},
        )
    assert not (gap_workspace.root / "plan.json").exists()
    gap_plan = replay.prepare_v1(gap_workspace, **args, now=parent_time, reality_gap_policy=policy)
    assert gap_plan["reality_gap_policy_digest"] == replay.digest_v1(policy)
    with pytest.raises(ValueError, match="RESEARCH_IMMUTABLE_CONFLICT"):
        replay.prepare_v1(
            gap_workspace,
            **args,
            now=parent_time,
            reality_gap_policy={**policy, "max_abs_net_return_gap": "0.006"},
        )

    end = start + 2 * replay.HOUR
    grid_start = replay._utc(plan["warmup_start_utc"])
    bar_times = [grid_start + n * replay.HOUR for n in range(replay.LOOKBACK_BARS + 3)]
    original_calls = []
    mark_closes = [100.0 + 0.1 * index * index for index, _ in enumerate(bar_times)]
    drop_mark = True

    def fetch(path, query):
        original_calls.append((path, query))
        if path == replay.ROLE_PATHS["funding"]:
            data = [
                {
                    "instId": instrument,
                    "instType": "FUTURES",
                    "fundingTime": replay._milliseconds(grid_start),
                    "realizedRate": "0.0001",
                }
            ]
        else:
            data = []
            for ts, price in zip(bar_times, mark_closes, strict=True):
                row = [str(replay._milliseconds(ts)), *([str(price)] * 4)]
                if path == replay.ROLE_PATHS["last"]:
                    row += ["12", "1.2", "12"]
                data.append([*row, "1"])
            if drop_mark and path == replay.ROLE_PATHS["mark"]:
                data.pop()
        return json.dumps({"code": "0", "data": data}).encode()

    with pytest.raises(ValueError, match="FORWARD_WINDOW_NOT_CLOSED"):
        replay.observe_v1(workspace, revision=revision, fetch=fetch, clock=lambda: start)
    assert not original_calls
    with pytest.raises(ValueError, match="FORWARD_INCOMPLETE_CANDLE_COVERAGE:mark"):
        replay.observe_v1(workspace, revision=revision, fetch=fetch, clock=lambda: end)
    assert not (workspace.root / "public-input.json").exists()
    drop_mark = False

    measured = []

    def measure(plan, bars, profile):
        assert list(bars.index[-3:].to_pydatetime()) == [start, start + replay.HOUR, end]
        measured.append((profile["parameters"]["slow_window"], tuple(bars["mark_price"])))
        return {"engine_pre_funding_return": 0.0}

    monkeypatch.setattr(replay, "_run_profile", measure)
    result = replay.observe_v1(workspace, revision=revision, fetch=fetch, clock=lambda: end)
    assert {case[0] for case in measured} == {30, 40}
    assert len({case[1] for case in measured}) == 1
    assert result["public_mark_log_return"]["from_close_utc"] == start.isoformat()
    assert result["public_mark_log_return"]["to_close_utc"] == end.isoformat()
    assert result["economic_qualification_status"] == "BLOCKED"
    assert result["reality_gap_status"] == "INCOMPLETE"
    calls = len(original_calls)
    assert replay.observe_v1(workspace, revision=revision, verify=True, fetch=fetch) == result
    assert len(original_calls) == calls

    pair["parent_completion_digest"] = "0" * 64
    with pytest.raises(ValueError, match="RESEARCH_FORWARD_PARENT_MISMATCH"):
        replay.observe_v1(workspace, revision=revision, verify=True, fetch=fetch)
    assert len(original_calls) == calls


def test_require_cold_parent_before_reading_any_pair(tmp_path, monkeypatch):
    from src.experiments import learning_research_chain_readback_v1 as chain
    from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
        require_learning_surface_v1,
    )

    key = "a" * 64
    root = tmp_path.resolve()
    replay.publish_v1(root / "completed" / (key + ".json"), {"source": {"surface": "SHADOW"}})

    def missing(path, digest):
        assert (path, digest) == (root, key)
        require_learning_surface_v1("SHADOW")
        raise ValueError("MISSING_ORIGINAL")

    monkeypatch.setattr(chain, "read_learning_research_chain_v1", missing)
    with pytest.raises(ValueError, match="MISSING_ORIGINAL"):
        replay._pair(root, key, {})
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        require_learning_surface_v1("SHADOW")


@pytest.mark.parametrize("hours", [2, 39])
def test_pre_window_ma_history_is_shared_and_paginated(tmp_path, hours):
    from src.strategies.ma_crossover import MACrossoverStrategy

    start = datetime(2026, 12, 10, tzinfo=timezone.utc)
    end = start + hours * replay.HOUR
    plan = dict(
        profiles={
            role: dict(parameters=dict(fast_window=10, slow_window=slow))
            for role, slow in (("reference", 100), ("candidate", 75))
        },
        strategy_id="ma_crossover",
        strategy_version="v1",
        instrument_id="ETH-USD_UM_XPERP-310404",
        public_source={"index_id": "ETH-USD"},
        start_utc=start.isoformat(),
        end_utc=end.isoformat(),
    )
    warmup = replay._warmup_hours(plan)
    assert warmup == 101
    first = start - warmup * replay.HOUR
    plan["warmup_start_utc"] = first.isoformat()

    def fetch(path, query):
        if path == replay.ROLE_PATHS["funding"]:
            data = [
                dict(
                    instId=plan["instrument_id"],
                    instType="FUTURES",
                    fundingTime=str(replay._milliseconds(first)),
                    realizedRate="0.0001",
                )
            ]
        else:
            data = []
            for n in range(1, 101):
                time = int(query["after"]) - n * 3600000
                price = str(100 + 0.1 * abs((replay._milliseconds(end) - time) // 3600000 - 40))
                row = [str(time), *([price] * 4)]
                if path == replay.ROLE_PATHS["last"]:
                    row += ["12", "1.2", "12"]
                data.append(row + ["1"])
        return json.dumps({"code": "0", "data": data}).encode()

    archive = replay._capture(
        EvaluationReceiptArchiveV1(tmp_path.resolve()), plan, fetch, lambda: end
    )
    frame = replay._bars(plan, archive)
    assert len(frame.loc[:start]) == 101 and len(frame) == 101 + hours
    for role in ("last", "mark", "index"):
        assert archive["records"][role + "/100"]["query"]["after"] == str(
            replay._milliseconds(end - 100 * replay.HOUR)
        )
    if hours == 39:
        for profile in plan["profiles"].values():
            signals = MACrossoverStrategy(**profile["parameters"]).generate_signals(frame)
            assert signals.loc[start:].any()
    del archive["records"]["mark/100"]
    with pytest.raises(ValueError, match="FORWARD_ARCHIVE_PLAN_MISMATCH"):
        replay._bars(plan, archive)


def test_legacy_forward_binding_cannot_hide_lookahead_or_short_history():
    pair = {
        "strategy_id": "ma_crossover",
        "strategy_version": "v1",
        "profiles": {
            role: {"parameters": {"fast_window": 10, "slow_window": slow}}
            for role, slow in (("reference", 100), ("candidate", 75))
        },
        "candidate_known_at_utc": "2026-12-10T09:00:00Z",
        "parent_data_known_at_utc": "2026-12-10T08:00:00Z",
        "parent_campaign": "/archive",
        "parent_completion_digest": "a" * 64,
    }
    start = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
    plan = dict(
        pair,
        registered_at_utc=pair["candidate_known_at_utc"],
        start_utc=start.isoformat(),
        end_utc=(start + 2 * replay.HOUR).isoformat(),
        warmup_start_utc=(start - 101 * replay.HOUR).isoformat(),
    )
    replay._check_pair_plan(plan, pair)
    del plan["parent_campaign"]
    with pytest.raises(ValueError, match="PARENT_MISMATCH"):
        replay._check_pair_plan(plan, pair, allow_legacy=True)
    del plan["parent_completion_digest"]
    with pytest.raises(ValueError, match="PARENT_MISMATCH"):
        replay._check_pair_plan(plan, pair)
    replay._check_pair_plan(plan, pair, allow_legacy=True)
    for change, reason in (
        ({"warmup_start_utc": (start - 100 * replay.HOUR).isoformat()}, "HISTORY_MISMATCH"),
        ({"registered_at_utc": "2026-12-10T08:59:59.999999Z"}, "FUTURE_GRID_ALIGNED"),
        ({"candidate_known_at_utc": "2026-12-10T08:00:00Z"}, "PARENT_MISMATCH"),
    ):
        with pytest.raises(ValueError, match=reason):
            replay._check_pair_plan({**plan, **change}, pair, allow_legacy=True)
