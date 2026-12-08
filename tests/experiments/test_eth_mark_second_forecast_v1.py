import json

import pytest

from src.experiments.eth_mark_second_forecast_v1 import ForecastWindow, RULE
from src.experiments.canonical_regime_aware_evaluation_v1 import evaluate_direction_forecast_v1


def test_two_fresh_steps_and_no_target_reuse():
    window = ForecastWindow({"forecast_rule": RULE, "experiment_id": "one"}, "attempt")
    emitted = []
    for i, price in enumerate((5, 6, 7, 8, 8, 9, 8, 7, 6)):
        data = dict(instId="ETH-USDT-SWAP", instType="SWAP", markPx=str(price), ts=str(i * 400))
        msg = dict(arg=dict(instId=data["instId"], channel="mark-price"), data=[data])
        item = window.observe(i, dict(utc=str(i), raw=json.dumps(msg)))
        if item:
            emitted.append(item)
    first, second = emitted
    assert (first[1]["signal_ordinal"], first[1]["predicted"]) == (2, "bull")
    assert window.targets[first[0]]["ordinal"] == 5
    assert (second[1]["signal_ordinal"], second[1]["predicted"]) == (8, "bear")
    assert window.targets[second[0]] is None


@pytest.mark.parametrize("realized,quality", [("bear", "INCORRECT"), ("bull", "CORRECT")])
def test_one_forecast_verdict(realized, quality):
    t = "2026-12-08T10:00:00Z"
    assert (
        evaluate_direction_forecast_v1("bull", realized, t, t, "2026-12-08T10:00:01Z")["quality"]
        == quality
    )
