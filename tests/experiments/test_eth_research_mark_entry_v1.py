import pytest

from src.experiments.eth_research_mark_entry_v1 import replay_eth_mark_entry_v1
from tests.ops.test_first_entry_mark_clock_v2 import CANDLE_OPEN, market_kwargs, mark_kwargs


@pytest.mark.parametrize(("direction", "side"), [(1, "long"), (-1, "short")])
def test_eth_entry_uses_two_distinct_mark_signals_inside_one_candle(tmp_path, direction, side):
    native = "ETH-USDT-SWAP"
    market = market_kwargs(
        tmp_path,
        direction,
        instrument="okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap",
        native=native,
    )
    history = [
        [str((CANDLE_OPEN - (60 - i) * 60) * 1000), *([str(100 + i)] * 4), "1"]
        for i in reversed(range(61))
    ]
    events = []
    for i, milliseconds in enumerate((0, 400, 800)):
        tick = mark_kwargs(2 + milliseconds / 1000, 0.11 + direction * i * 0.001, native=native)
        tick["mark_price_payload"]["data"][0]["ts"] = str((CANDLE_OPEN + 62) * 1000 + milliseconds)
        tick.update(
            {
                k: market[k]
                for k in (
                    "candles_payload",
                    "bid_px",
                    "ask_px",
                    "index_tickers_payload",
                    "volume",
                    "open_interest",
                    "funding_rate",
                )
            }
        )
        tick["mark_candles_payload"] = {"code": "0", "data": history}
        events.append(tick)
        if i == 1:
            events.append(tick.copy())
    packet = dict(
        bound=market["bound"].to_dict(),
        experiment_id="eth-fixture",
        events=events,
        repository_sha="f" * 40,
    )
    receipt = replay_eth_mark_entry_v1(packet, experiment_id="eth-fixture")
    assert receipt["confirmation_epochs"] == 2
    first, candidate, duplicate, confirmed = receipt["decisions"]
    assert first["outcome"] == "no_action"
    assert candidate["outcome"] == "observe"
    assert duplicate["status"] == "WAITING_FOR_NEW_MARK" and duplicate["decision_id"] is None
    assert confirmed["outcome"] == "enter_" + side
    assert confirmed["venue_mark_time"] - candidate["venue_mark_time"] == pytest.approx(0.4)
    assert confirmed["decision_id"] != candidate["decision_id"]
    with pytest.raises(ValueError, match="experiment mismatch"):
        replay_eth_mark_entry_v1(packet, experiment_id="another")
