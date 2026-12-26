"""Controlled minute fixtures only. Scores and dispositions come from the owners."""

import json
import math
import subprocess
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from scripts.ops import offline_trial_cycle_v1 as trial
from scripts.ops import offline_trial_meta_b_v1 as meta_b
from scripts.ops import scheduled_research_market_data_v1 as public
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments import canonical_native_research_session_v1 as session
from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.offline_ddo_research_cycle_v1 import _ADMISSION
from tests.backtest.test_mv2_research_wiring_v1 import _bars
from tests.experiments.test_canonical_advanced_search_v1 import (
    SearchAxisV1,
    SearchSpaceV1,
    _identity_request,
    _request,
)
from tests.learning.test_offline_ddo_research_cycle_v1 import (
    follow_up,
)
from tests.learning.test_offline_ddo_research_cycle_v1 import (
    offline_cycle as offline_cycle,
)

AT = "2026-09-02T18:00:00Z"


def inputs(learning, inst):
    bars = _bars(960).drop(columns=["best_bid", "best_ask", "spread"])
    bars.index = pd.date_range("2026-06-01", periods=len(bars), freq="min", tz="UTC")
    bars["decision_time"] = bars.index
    prices = [
        100
        + 0.01 * min(i, 310)
        + 9 * math.sin(min(i, 310) / 23)
        + 0.105 * max(0, i - 310)
        + 2.4 * math.sin(max(0, i - 310) / 13)
        + 0.8 * math.sin(i / 6)
        for i in range(len(bars))
    ]
    for key in ("open", "close", "mark_price", "index_price"):
        bars[key] = prices
    bars["high"] = bars.close + 0.5
    bars["low"] = bars.close - 0.5
    cfg = json.loads(
        Path("config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )["engine"]
    template = _identity_request(
        parent_lineage_ref="ddo-learning-evidence:sha256:" + learning["content_hash"],
        strategy_params=dict(cfg["economic_evaluation_v1"]["strategy_params"]),
        dataset_digest=native.native_research_input_hashes_v1(bars, cfg)["dataset_sha256"],
        **native.native_research_identity_sources_v1(
            cfg, instrument_id=inst, bars=bars, instrument_admission_mode=_ADMISSION
        ),
    )
    policy = suite.canonical_robustness_policy_v1()

    def grid(fast):
        return _request(
            created_at="2026-09-02T15:00:00Z",
            identity_template=template,
            budget=len(fast),
            robustness_policy_digest=suite.derive_robustness_policy_digest_v1(policy),
            search_space=SearchSpaceV1(
                "native.measured.v1",
                (SearchAxisV1("fast_window", fast), SearchAxisV1("slow_window", (50,))),
            ),
        )

    context = dict(
        instrument_admission_mode=_ADMISSION,
        time_horizon=dict(
            start=bars.index[0].isoformat().replace("+00:00", "Z"),
            end=bars.index[-1].isoformat().replace("+00:00", "Z"),
        ),
        market_universe=("TEST_ONLY_NATIVE_MEASURED",),
        created_at=AT,
        robustness_policy=policy,
    )
    engine = dict(bars=bars, strategy_id="ma_crossover", strategy_version="v1", instrument_id=inst)
    baseline = session.measure_native_research_champion_v1(
        candidate=build_canonical_advanced_search_v1(grid((10,)))["candidates"][0],
        cfg=cfg,
        **engine,
        **context,
    )
    provider = native.NativeResearchExperimentProviderV1(
        **engine,
        base_cfg=cfg,
        context=native.NativeResearchExecutionContextV1(
            **context,
            identity_template=template,
            champion=baseline.candidate,
            champion_measurements=baseline.measurements,
            gap_dimensions=(),
            observed_surface="SHADOW",
            threshold_policy_digest="1" * 64,
            allow_unmeasured_reality_gap=True,
        ),
    )
    return grid((3, 4, 5)), provider


POLICY = dict(
    block_minutes=10,
    alpha=0.05,
    risk_multiplier=1.5,
    depth_fraction=0.25,
    max_move=0.1,
    funding_minutes=60,
    funding_shock=0.00005,
    impact_bps=5,
)


def minute(plan, i, trend):
    t = trial._utc(plan["first_close"]) + i * trial.shadow.MINUTE
    opening = str((t - trial.shadow.MINUTE).value // 1000000)
    anchor = str((trial._utc(plan["first_close"]) - trial.shadow.MINUTE).value // 1000000)
    replies = {}
    for role, (endpoint, _) in public.SERIES.items():
        inst = plan["underlying"] if role == "index" else plan["native"]
        if role == "funding":
            data = [dict(instId=inst, fundingTime=anchor, fundingRate="-0.00015")]
        else:
            p = str(
                100
                + 0.07 * i
                + 1.6 * math.sin(i / 13)
                + 0.52 * math.sin(i / 6)
                + (0.06 * max(0, i - 120) if trend == "strong" else 0)
                if trend != "flat"
                else 100 + math.sin(i / 4)
            )
            data = [[opening, p, p, p, p, *(["2", "3", "4"] if role == "ohlcv" else []), "1"]]
        replies[role] = dict(
            instId=inst, endpoint=endpoint, bar="1m", body=json.dumps(dict(code="0", data=data))
        )
    return dict(
        plan=trial.digest(plan),
        close=trial._z(t),
        requested=trial._z(t),
        received=trial._z(t),
        recorded=trial._z(t),
        responses=replies,
    )


def next_search(search):
    return replace(
        search,
        budget=1,
        created_at="2026-09-03T02:00:00Z",
        search_space=SearchSpaceV1(
            "native.measured.v1",
            (SearchAxisV1("fast_window", (3, 4, 5, 6, 7, 8)), SearchAxisV1("slow_window", (50,))),
        ),
    )


def check_pair(pair, request, trend, answer):
    assert pair["task"] == answer["task"]
    assert pair["authority"] == "NONE" and pair["additional_benefit"] is None
    assert (
        pair["training_allowed"]
        is pair["registration_allowed"]
        is pair["productive_apply_authorized"]
        is False
    )
    neutral = pair["control"]
    assert not neutral["search_inputs"]["meta_learning_signals"]
    counts = []
    priorities = []
    for arm in ("without_reply", "with_reply"):
        feedback = pair[arm]["feedback"]
        assert (
            feedback["experiment_execution_performed"]
            is feedback["productive_apply_authorized"]
            is False
        )
        binding = feedback["meta_input_binding"]
        record = binding["meta_learning_record"]
        assert record["meta_learning_authority"] == "RESEARCH_ONLY"
        lineage = record["input_lineage"]
        assert lineage["reality_gap_record_ids"] == (
            [answer["ready"]["gap"]] if arm == "with_reply" else []
        )
        (question,) = [
            q
            for q in record["questions"]
            if q["question_id"] == meta_b.meta.QUESTION_HYPOTHESIS_KIND_POOR_RESULTS
        ]
        assert pair[arm]["hypothesis_evidence"] == "COMPUTED"
        assert pair[arm]["findings"] == question["findings"]
        counts.append(question["findings"][0]["failed_count"])
        guided = feedback["next_search_record"]
        assert guided["budget"] == neutral["budget"] == request.budget == 1
        assert guided["input_lineage"]["meta_learning_identity"] == record["meta_learning_identity"]
        assert (
            guided["search_inputs"]["identity_template"]
            == neutral["search_inputs"]["identity_template"]
        )
        assert [c["experiment_id"] for c in guided["candidates"]] == [
            c["experiment_id"] for c in neutral["candidates"]
        ]
        assert [c["status"] for c in guided["candidates"]] == ["ALREADY_MEASURED"] * 3 + [
            "BUDGET_EXCLUDED",
            "PROPOSED",
            "BUDGET_EXCLUDED",
        ]
        chosen = guided["candidates"][4]
        assert chosen["experiment_id"] == pair["selected"]
        assert chosen["matched_meta_learning_proposal_ids"]
        priorities.append(chosen["search_priority_score"])
    assert pair["changed_by_meta"] is pair["changed_by_reply"] is False
    assert counts == [1, 1 if trend == "strong" else 2]
    assert priorities == [20, 20 if trend == "strong" else 0]
    assert pair["priorities_changed_by_reply"] is (trend != "strong")
    assert len(pair["tied_at_top"]) == 3 and pair["selected"] in pair["tied_at_top"]
    assert chosen["hypothesis_id"] == min(
        c["hypothesis_id"]
        for c in guided["candidates"]
        if c["experiment_id"] in pair["tied_at_top"]
    )


@pytest.mark.parametrize("trend", ["flat", "moderate", "strong"])
def test_native_to_return(offline_cycle, trend):
    root, _, _, key, _, _, profile = offline_cycle
    learning = follow_up.export_completed_offline_learning_evidence_v1(
        root, "first", plan_digest=key
    )
    search, provider = inputs(learning, profile.instrument_id)
    args = (
        search,
        provider,
        learning,
        POLICY,
        profile.protected_digest_baseline,
        "2026-09-02T18:01:00Z",
    )
    pin = trial.digest(trial.binding(*args))
    result = trial.qualify(root, *args, trusted=pin)
    assert result["decision"]["status"] == trial.AWAITING
    work = trial._root(root)
    chain = trial.read_v1(work / "qualification.json")["chain"]
    assert chain["status"] == "MECHANISM_PASS" and chain["evaluation"]["domain_receipt_id"]
    assert not chain["economic_acceptance_inferred"]
    trials = chain["research_panel"]["trials"]
    primary = trials[chain["primary"]]
    assert primary["native_robustness"] == primary["supplemental"]["aggregate_status"] == "PASS"
    assert (
        len(primary["supplemental"]["evidence_dimensions"]) == 14 and not primary["missing_metrics"]
    )
    assert not primary["unresolved"] and len(suite.REQUIRED_ROBUSTNESS_TESTS) == 21
    assert any("MULTIPLE_TESTING_CONTROLS" in t["original_failed_gates"] for t in trials)
    window = dict(
        underlying="ETH-USDT",
        registered="2026-09-02T18:02:00Z",
        first_close="2026-09-02T18:04:00Z",
        tolerance=0.01,
    )
    order = trial.instruction(root, window, trusted_qualification=result["pin"])
    trusted = trial.digest(order)
    with pytest.raises(ValueError, match="OFFLINE_ORDER"):
        trial.dispatch(root, dict(order, tolerance=1.0), trusted=trusted)
    plan = trial.dispatch(root, order, trusted=trusted)
    request = next_search(search)

    def freeze(req=request, at="2026-09-03T01:00:00Z"):
        return meta_b.freeze(root, search, req, trusted_order=trusted, meta_at=at)

    for bad in (
        replace(request, budget=2),
        replace(
            request, identity_template=replace(request.identity_template, fee_model_digest="b" * 64)
        ),
        replace(request, seed=request.seed + 1),
    ):
        with pytest.raises(ValueError, match="META_B_PLAN"):
            freeze(bad)
    with pytest.raises(ValueError, match="META_B_PLAN"):
        freeze(at="2026-09-02T22:03:00Z")
    with pytest.raises(ValueError, match="META_B_FAMILY"):
        freeze(replace(request, search_space=search.search_space))
    frozen = freeze() if trend != "moderate" else None
    rows = [minute(plan, i, trend) for i in range(plan["count"])]
    pins = [trial.digest(x) for x in rows]

    def send(batch, n, at=None):
        return trial.supply(
            root,
            batch,
            trusted_order=trusted,
            trusted_rows=pins[:n],
            as_of=at or rows[n - 1]["close"],
        )

    def recording(plan_id, start, count, as_of):
        assert plan_id == trial.digest(plan) and start == rows[0]["close"] and count == 240
        assert as_of == rows[1]["close"]
        return rows[:2], pins[:2]

    first = trial.advance(
        root,
        window,
        trusted_qualification=result["pin"],
        trusted_order=trusted,
        recording=recording,
        as_of=rows[1]["close"],
    )
    assert first["status"] == "WAIT" and send(rows[:2], 2) == first
    with pytest.raises(ValueError, match="PREFIX"):
        send([dict(rows[2], recorded="2026-09-02T18:06:01Z")], 3, rows[3]["close"])
    with pytest.raises(ValueError, match="SHADOW_MINUTE"):
        send([dict(rows[2], received=rows[3]["close"])], 3, rows[3]["close"])
    if frozen is None:
        with pytest.raises(ValueError, match="META_B_ALREADY_STARTED"):
            freeze()
    else:
        with pytest.raises(ValueError, match="META_B_INPUT"):
            meta_b.compare(
                root,
                request,
                first,
                trusted_plan=frozen,
                trusted_answer=trial.digest(first),
                trusted_rows=pins[:2],
            )
    answer = send(rows[2:], len(rows))
    assert answer["status"] == "VERIFIED" and send([], len(rows)) == answer
    assert not answer["task"]["training_allowed"]
    if trend == "strong":
        assert answer["task"]["action"] == "REPLICATE_INDEPENDENTLY"
        assert answer["ready"]["failure"] is None
    else:
        assert answer["task"]["action"] == "INVESTIGATE_MODEL_DIVERGENCE"
        assert answer["ready"]["failure"]
    if frozen:
        receipt = trial.digest(answer)

        def compare(req=request, reply=answer, plan_pin=frozen, tape=pins):
            return meta_b.compare(
                root, req, reply, trusted_plan=plan_pin, trusted_answer=receipt, trusted_rows=tape
            )

        with pytest.raises(ValueError, match="META_B_INPUT"):
            compare(plan_pin=trusted)
        with pytest.raises(ValueError, match="META_B_INPUT"):
            compare(reply=dict(answer, task=dict(answer["task"], route="C")))
        with pytest.raises(ValueError, match="META_B_INPUT"):
            compare(req=replace(request, created_at="2026-09-03T02:01:00Z"))
        with pytest.raises(ValueError, match="META_B_PARENT"):
            compare(tape=pins[:-1])
        with pytest.raises(ValueError, match="PREFIX"):
            compare(tape=[pins[1], *pins[1:]])
        late = dict(
            answer, task=dict(answer["task"], issued_ns=trial._utc("2026-09-03T01:00:00Z").value)
        )
        with pytest.raises(ValueError, match="META_B_INPUT"):
            meta_b.compare(
                root,
                request,
                late,
                trusted_plan=frozen,
                trusted_answer=trial.digest(late),
                trusted_rows=pins,
            )
        wrong = dict(answer, task=dict(answer["task"], route="C"))
        with pytest.raises(ValueError, match="META_B_PARENT"):
            meta_b.compare(
                root,
                request,
                wrong,
                trusted_plan=frozen,
                trusted_answer=trial.digest(wrong),
                trusted_rows=pins,
            )
        with (
            meta_b.offline_test_intake_v1("TESTNET"),
            pytest.raises(ValueError, match="MIXED_TEST_ARCHIVES"),
        ):
            compare()
        assert not (work / "meta-b/result.json").exists()
        assert frozen == freeze()
        pair = compare()
        check_pair(pair, request, trend, answer)
        assert trial.read_v1(work / "meta-b/result.json") == pair
    program = """
import sys,json
from pathlib import Path
from scripts.ops.offline_trial_cycle_v1 import supply
root,order,pins,end,frozen=json.load(sys.stdin)
answer=supply(Path(root),[],trusted_order=order,trusted_rows=pins,as_of=end)
if frozen:
    from tests.ops.test_offline_trial_cycle_v1 import inputs, next_search, trial, meta_b
    job=trial.read_v1(trial._root(Path(root))/"job.json")
    original,_=inputs({"content_hash":job["learning"]},job["instrument"])
    pair=meta_b.compare(Path(root),next_search(original),answer,trusted_plan=frozen,trusted_answer=trial.digest(answer),trusted_rows=pins)
    print(trial.digest(pair))
print(json.dumps(answer))
"""
    cold = subprocess.run(
        ["./scripts/pt", "-B", "-c", program],
        input=json.dumps([str(root), trusted, pins, rows[-1]["close"], frozen]),
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )
    assert json.loads(cold.stdout.splitlines()[-1]) == answer
    if frozen:
        assert cold.stdout.splitlines()[-2] == trial.digest(pair)
        stored = work / "meta-b/result.json"
        saved = stored.read_bytes()
        stored.write_text(json.dumps(dict(body=answer, sha256=receipt)))
        with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
            compare()
        stored.write_bytes(saved)
    pins[0] = trial.digest("revised")
    with pytest.raises(ValueError, match="PREFIX"):
        send([], len(rows))
    (work / "gvef" / "unexpected.json").write_text("{}")
    with pytest.raises(ValueError, match="OFFLINE_ORDER"):
        trial.dispatch(root, order, trusted=trusted)


def test_expiry_and_injection(tmp_path):
    base = tmp_path.resolve()
    plan = dict(first_close="2026-09-02T18:04:00Z", count=2, registered="2026-09-02T18:02:00Z")

    def check(at):
        return trial._deliver(base, base, plan, [], [], trial._utc(at))

    assert check(plan["first_close"])["status"] == "WAIT"
    assert check("2026-09-02T18:05:00Z")["status"] == "EXPIRED"
    assert check(plan["first_close"])["status"] == "EXPIRED"
    from scripts.ops.offline_trial_evidence_v1 import _challenge

    fields = _bars(50)
    assert _challenge(fields, 0.1)[1]["bad_tick_count"] == 0
    fields.iloc[4, fields.columns.get_loc("index_price")] = 2000
    assert _challenge(fields, 0.1)[1]["bad_tick_count"] == 2
