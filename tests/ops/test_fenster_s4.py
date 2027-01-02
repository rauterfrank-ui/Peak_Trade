import json
from datetime import datetime
from decimal import Decimal
import pytest
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
    BtcDemoRuntimeV1,
    run_btc_demo_bounded_host_v1,
)


@pytest.mark.parametrize(
    "kind,mode",
    [
        (k, m)
        for k in [
            "open",
            "closed",
            "short",
            "gap",
            "duplicate",
            "future",
            "stale",
            "second_open",
            "detached",
            "reversed",
        ]
        for m in ["plain", "occupied", "entry"]
        if m != "entry" or k in ("open", "closed")
    ],
)
def test_window(runtime_case, monkeypatch, kind, mode):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    src = venue.response
    expected = venue.candles()
    seen = []

    def response(path, query):
        if not path.endswith("/candles") or query.get("bar") != ["1m"]:
            return src(path, query)
        size = int(query["limit"][0])
        seen.append(size)
        rows = [r[:] for r in expected]
        before = rows[-1][:]
        before[0] = str(int(before[0]) - 60000)
        raw = [*rows, before]
        if kind in ("open", "short"):
            current = rows[0][:]
            current[0] = str(int(current[0]) + 60000)
            current[8] = "0"
            raw = [current, *rows]
            if kind == "short":
                raw.pop()
        if kind == "stale":
            for row in raw:
                row[0] = str(int(row[0]) - 60000)
        if kind == "second_open":
            raw[1][8] = "0"
        if kind == "detached":
            raw[0][8] = "0"
            raw[0][0] = str(int(raw[0][0]) + 120000)
        if kind == "reversed":
            raw.reverse()
        if kind == "gap":
            del raw[40]
        if kind == "duplicate":
            raw[4] = raw[3]
        if kind == "future":
            for row in raw:
                row[0] = str(int(row[0]) + 60000)
        return raw[:size]

    monkeypatch.setattr(venue, "response", response)

    def market():
        return runtime._market_v1(
            retain_occupied_sources=mode == "occupied", retain_card_sources=mode == "entry"
        )

    if kind not in ("open", "closed"):
        with pytest.raises(ValueError, match="SLOT3_CANDLE_WINDOW_INCOMPLETE"):
            market()
        return
    observation, sources = market()
    rows = sources if mode == "plain" else sources[0]
    assert len(rows["candles"].payload["data"]) == 101
    assert seen == [105 if mode == "entry" else 101]
    if mode != "entry":
        assert observation.candles_payload["data"] == expected
