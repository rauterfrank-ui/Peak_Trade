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
