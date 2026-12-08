import pandas as pd
import pytest

from src.experiments.eth_swap_shadow_research_v1 import _session_row

CLOSE = pd.Timestamp("2026-12-04T12:31:00Z")
OPEN_MS = CLOSE.value // 1_000_000 - 60000


def test_prebound_minute_requires_one_final_original():
    row = [str(OPEN_MS), "10", "10", "10", "10", "1"]
    assert _session_row("mark", {"code": "0", "data": [row]}, CLOSE) == row
    for wrong in ([row, row], [row[:-1] + ["0"]], [[str(OPEN_MS + 60000), *row[1:]]]):
        with pytest.raises(ValueError, match="FINAL_MINUTE_REQUIRED"):
            _session_row("mark", {"code": "0", "data": wrong}, CLOSE)


def test_funding_cannot_use_another_instrument_or_later_event():
    row = {"instId": "ETH-USDT-SWAP", "fundingTime": str(OPEN_MS)}
    future = dict(row, fundingTime=str(OPEN_MS + 1))
    other = dict(row, instId="BTC-USDT-SWAP")
    assert _session_row("funding", {"code": "0", "data": [other, future, row]}, CLOSE) == row
    with pytest.raises(ValueError, match="FUNDING_NOT_KNOWN"):
        _session_row("funding", {"code": "0", "data": [other, future]}, CLOSE)


def test_meta_decision_binding_uses_verified_receipt_and_experiment(tmp_path):
    from dataclasses import replace
    from src.experiments import eth_swap_shadow_research_v1 as eth

    loc = eth.ShadowResearchArchiveV1(tmp_path / "original", tmp_path, "plan")
    candidate = {
        "experiment": "experiment",
        "memory_digest": "memory",
        "decisions": {
            "a": {
                "full_observation_available": False,
                "core": None,
                "evidence": {"decision_id": "a"},
            },
            "b": {
                "full_observation_available": True,
                "core": None,
                "evidence": {"decision_id": "b"},
            },
        },
    }
    receipt = {"plan": "plan", "profiles": {"candidate": candidate}}
    eth.publish_v1(tmp_path / "receipt.json", receipt)
    ref = {"kind": "STORE_RELATIVE", "ref": "receipt.json", "digest": eth.digest_v1(receipt)}
    gap = {"experiment_id": "experiment", "reality_gap_record_id": "gap", "evidence_refs": [ref]}
    bound = eth.verified_decision_binding(loc, gap)
    assert (bound["decision_count"], bound["full_observation_late_count"]) == (2, 1)
    assert bound["timing_quality"] is None
    for wrong_loc, wrong_gap in (
        (replace(loc, plan_digest="other"), gap),
        (loc, dict(gap, experiment_id="other")),
        (loc, dict(gap, evidence_refs=[dict(ref, digest="other")])),
    ):
        with pytest.raises(ValueError, match="WRONG_DECISION_RECEIPT"):
            eth.verified_decision_binding(wrong_loc, wrong_gap)


@pytest.mark.parametrize(("regime", "side"), [("bull", "long"), ("bear", "short")])
def test_confirmed_input_is_bound_to_the_actual_core_assessment(regime, side):
    from src.experiments.eth_swap_shadow_research_v1 import _confirmed_decision_inputs

    field = f"{regime}_assessment_ref"
    assessment = dict(
        status="confirmed",
        side=side,
        assessment_id="assessment",
        semantic_digest="assessment-digest",
        trading_epoch=1,
    )
    composition = dict(
        composition_id="composition", bull_assessment_ref=None, bear_assessment_ref=None
    )
    evidence = dict(
        decision_id="decision",
        trading_epoch=1,
        composition_result_ref="composition",
        bull_assessment_ref="",
        bear_assessment_ref="",
    )
    composition[field] = assessment
    evidence[field] = assessment["assessment_id"]
    row = dict(
        evidence=evidence,
        core=dict(composition=composition),
        decision_as_of="2026-12-03T20:36:00Z",
        observation_digest="observation",
        received="2026-12-03T20:36:01Z",
        full_observation_available=False,
    )
    decisions = {"decision": row}
    result = _confirmed_decision_inputs(decisions)["decision"]
    assert result["predicted_class"] == regime and not result["full_observation_available"]
    assert result["assessment_digest"] == assessment["semantic_digest"]
    row["signal_trace"] = {"replay_position_signal": 0}
    policy = dict(
        composition_result_ref="composition",
        trading_epoch=1,
        instrument_id="eth",
        policy_decision_id="policy",
        decision_outcome="no_action",
        previous_direction_state="short_armed",
        position_state="flat_reconciled",
        selected_side=side,
        reason_codes=["no_action"],
    )
    row["core"]["entry_exit"] = policy
    composition["composition_status"] = f"{side}_selected"
    evidence.update(instrument_id="eth", entry_exit_policy_ref="policy")
    assert (
        _confirmed_decision_inputs(decisions)["decision"]["signal_trace"]["policy_id"] == "policy"
    )
    policy["composition_result_ref"] = "foreign"
    with pytest.raises(ValueError, match="WRONG_SIGNAL_TRACE_POLICY"):
        _confirmed_decision_inputs(decisions)
    policy["composition_result_ref"] = "composition"
    for status in ("candidate", "observe", "blocked", "invalid"):
        assessment["status"] = status
        assert _confirmed_decision_inputs(decisions) == {}
    assessment["status"] = "confirmed"
    evidence[field] = "foreign"
    with pytest.raises(ValueError, match="WRONG_DIRECTIONAL_ASSESSMENT"):
        _confirmed_decision_inputs(decisions)


def test_range_prefix_excludes_late_current_bar_and_waits_for_warmup():
    from src.experiments import eth_swap_shadow_research_v1 as eth

    index = pd.date_range(CLOSE, periods=101, freq="min")
    frame = pd.DataFrame(dict(high=11.0, low=9.0, close=10.0), index=index)
    frame.loc[index[::10], "high"] = 20.0
    obs = {t: (t.isoformat(), (t + pd.Timedelta(seconds=1)).isoformat()) for t in index}
    rule = eth._range_probe_rule()
    result = eth._range_prefix_observations(frame, obs, rule)
    assert result[index[0]]["last_input_close"] is None
    assert result[index[-2]]["detector_label"] == "unknown"
    assert result[index[-1]]["input_count"] == 100
    assert result[index[-1]]["last_input_digest"] == obs[index[-2]][0]
    frame.loc[index[-1], "high"] = 1000
    assert eth._range_prefix_observations(frame, obs, rule) == result
    obs[index[-1]] = ("on_time", index[-1].isoformat())
    on_time = eth._range_prefix_observations(frame, obs, rule)[index[-1]]
    assert on_time["last_input_digest"] == "on_time"
    assert on_time["detector_label"] == "breakout"
    with pytest.raises(ValueError, match="RULE_MISMATCH"):
        eth._range_prefix_observations(frame, obs, dict(rule, detector_sha256="changed"))


def test_range_capture_uses_output_time_at_next_decision():
    from src.experiments import eth_swap_shadow_research_v1 as eth

    index = pd.date_range(CLOSE, periods=3, freq="min")
    frame = pd.DataFrame(dict(high=11.0, low=9.0, close=10.0), index=index)
    obs = {
        t: (
            str(i),
            (t + pd.Timedelta(seconds=1)).isoformat(),
            dict(label_as_of=(t + pd.Timedelta(seconds=2)).isoformat(), detector_label="unknown"),
        )
        for i, t in enumerate(index)
    }
    cutoff = index[-1]
    obs[index[1]][2]["label_as_of"] = (cutoff + pd.Timedelta(nanoseconds=1)).isoformat()
    result = eth._range_prefix_observations(frame, obs, eth._range_probe_rule())
    assert "captured_range" not in result[index[0]]
    assert result[cutoff]["last_input_digest"] == "1"
    assert result[cutoff]["captured_range"]["observation_digest"] == "0"
    obs[index[1]][2]["label_as_of"] = cutoff.isoformat()
    assert (
        eth._range_prefix_observations(frame, obs, eth._range_probe_rule())[cutoff][
            "captured_range"
        ]["observation_digest"]
        == "1"
    )


def test_equity_step_uses_ordered_engine_points_including_final_window_bar():
    from dataclasses import dataclass
    from types import SimpleNamespace
    from src.experiments import eth_swap_shadow_research_v1 as eth

    @dataclass
    class Evidence:
        decision_id: str
        instrument_id: str = eth.scheduled.INSTRUMENT

    index = pd.date_range(CLOSE, periods=2, freq="min")
    bars = [
        SimpleNamespace(
            trading_epoch=i,
            evidence=Evidence(str(i)),
            context=SimpleNamespace(
                decision_time=t,
                context_id=str(i),
                input_digest="context",
                mark_price=10,
                index_price=10,
            ),
        )
        for i, t in enumerate(index)
    ]
    curve = pd.Series([100.0, 97.0, 105.0], index=index.insert(0, index[0]))
    wiring = SimpleNamespace(
        bar_outcomes=bars,
        backtest_result=SimpleNamespace(equity_curve=curve),
        signals=pd.Series([-1, 0], index=index),
        backtest_engine_signal_source="engine",
        backtest_engine_signal_digest="signals",
    )
    obs = {t: ("sample", t.isoformat()) for t in index}
    frame = pd.DataFrame(index=index)
    rows = eth._bind_decision_window(frame, wiring, obs, {}, bar_accounting="engine_equity_step_v1")
    steps = [rows[str(i)]["modeled_bar_accounting"] for i in range(2)]
    assert [
        (s["equity_before"], s["equity_after"], s["engine_signal"], s["final_window_bar"])
        for s in steps
    ] == [(100.0, 97.0, -1, False), (97.0, 105.0, 0, True)]
    assert "modeled_bar_accounting" not in eth._bind_decision_window(frame, wiring, obs, {})["0"]
    wiring.signals = wiring.signals.iloc[::-1]
    with pytest.raises(ValueError, match="ACCOUNTING_INDEX"):
        eth._bind_decision_window(frame, wiring, obs, {}, bar_accounting="engine_equity_step_v1")


def test_following_marks_are_strictly_later_and_known_by_intake():
    from src.experiments import eth_swap_shadow_research_v1 as eth

    index = pd.date_range(CLOSE, periods=3, freq="min")
    decisions = {
        str(i): dict(
            decision_as_of=t.isoformat(),
            received=(t + pd.Timedelta(seconds=2)).isoformat(),
            observation_digest=str(i),
            mark_price=100 + i,
        )
        for i, t in reversed(list(enumerate(index)))
    }
    bound = dict(
        confirmed_decision_inputs={"0": {}, "2": {}},
        missing_evidence=["independent_regime_reference", "timing_horizon"],
    )
    eth._bind_following_window_marks(bound, decisions, decisions["2"]["received"])
    first, last = (row["reference_evidence"] for row in bound["confirmed_decision_inputs"].values())
    assert (
        first["following_mark_count"] == 2 and first["first_following_mark"]["decision_id"] == "1"
    )
    assert first["last_following_mark"]["observation_digest"] == "2"
    assert (
        last["following_mark_count"] == 0
        and last["first_following_mark"] is last["last_following_mark"] is None
    )
    with pytest.raises(ValueError, match="REFERENCE_MARK_WINDOW"):
        eth._bind_following_window_marks(bound, decisions, index[-1])
    del decisions["1"]
    with pytest.raises(ValueError, match="REFERENCE_MARK_WINDOW"):
        eth._bind_following_window_marks(bound, decisions, decisions["2"]["received"])
