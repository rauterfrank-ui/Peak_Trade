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
    for status in ("candidate", "observe", "blocked", "invalid"):
        assessment["status"] = status
        assert _confirmed_decision_inputs(decisions) == {}
    assessment["status"] = "confirmed"
    evidence[field] = "foreign"
    with pytest.raises(ValueError, match="WRONG_DIRECTIONAL_ASSESSMENT"):
        _confirmed_decision_inputs(decisions)
