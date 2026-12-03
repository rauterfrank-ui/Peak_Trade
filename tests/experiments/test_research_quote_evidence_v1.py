import json

import pytest

from src.experiments import research_quote_evidence_v1 as quote


def proof(**ticker):
    row = dict(instId="ETH-USDT-SWAP", instType="SWAP", ts="1001", bidPx="99.99", askPx="100.01")
    return {
        "plan": {"metric": quote.METRIC, "source": quote.URL, "registered": "1970-01-01T00:00:01Z"},
        "received": "1970-01-01T00:00:02Z",
        "response_utf8": json.dumps({"code": "0", "data": [dict(row, **ticker)]}),
    }


def test_half_spread_relative_to_mid_in_basis_points():
    assert quote.observed_bps(proof()) == 1


@pytest.mark.parametrize(
    "ticker",
    [
        {"ts": "1000"},
        {"ts": "2001"},
        {"instId": "BTC-USDT-SWAP"},
        {"instType": "SPOT"},
        {"bidPx": "101"},
        {"bidPx": "NaN"},
        {"bidPx": "0"},
    ],
)
def test_rejects_unusable_public_quotes(ticker):
    with pytest.raises(ValueError):
        quote.observed_bps(proof(**ticker))


def test_late_receipt_expires_even_for_eligible_event():
    payload = proof()
    payload["received"] = "1970-01-01T00:01:02Z"
    with pytest.raises(ValueError, match="REGISTERED_MINUTE"):
        quote.observed_bps(payload)
