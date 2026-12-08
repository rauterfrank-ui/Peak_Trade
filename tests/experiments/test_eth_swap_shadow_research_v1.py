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
            "a": {"full_observation_available": False},
            "b": {"full_observation_available": True},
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
