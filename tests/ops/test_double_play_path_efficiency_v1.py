"""Chronological controls for ranking, efficiency and the held-out mark path."""

from hashlib import sha256
import json
from types import SimpleNamespace
import pytest

from scripts.ops import prepare_double_play_path_efficiency_v1 as reader
from src.experiments import double_play_path_efficiency_v1 as study

M = study.MINUTE


def population():
    ids = {str(i): f"X{i:02}" for i in range(20)}
    data = {k: {i * M: str(100 + i) for i in range(1, 77)} for k in ids}
    return ids, data


@pytest.mark.parametrize("side", [1, -1])
def test_one_bar_lag_and_48_changes(side):
    values = [str(100 + i * side) for i in range(50)]
    r = study.efficiency(values)
    assert r["efficiency"] == 1 and r["direction"] == side
    assert r["last"] == values[-2]
    values[-1] = "1"
    assert study.efficiency(["1234"] + values) == r
    with pytest.raises(ValueError, match="WARMUP"):
        study.efficiency(values[1:])


def test_tie_with_residual_and_zero_path():
    prices = ["100", "103"] + ["100"] * 48
    v = study.efficiency(prices)
    assert v["raw_net"] != 0 and v["path"] > 0
    assert v["status"] == "TIE" and v["direction"] == 0 and v["efficiency"] is None
    assert study.efficiency(["100"] * 50)["status"] == "ZERO_PATH"


@pytest.mark.parametrize("p", ["0", "-1", "NaN", "Infinity"])
def test_invalid_mark(p):
    with pytest.raises(ValueError):
        study.efficiency(["1"] * 48 + [p, "1"])


def test_finality_grid_and_late_knowledge():
    def mark(t, flag="1"):
        return SimpleNamespace(ts_ms=str(t), mark_px="1", confirm=flag)

    assert study.series([mark(M), mark(2 * M, "0")], 2 * M) == {M: "1"}
    for rows in ([mark(M), mark(M)], [mark(M + 1)], [mark(M, "2")], [mark(2 * M)], [mark(M, "0")]):
        with pytest.raises(ValueError):
            study.series(rows, 2 * M)


def test_native_tie_break_and_midrank():
    ids, data = population()
    ranking = study.rank(ids, data, dict.fromkeys(ids, 76 * M))
    assert [r["venue_native_id"] for r in ranking] == sorted(ids.values())
    assert all(
        r["volatility_midrank"] == 10.5 and r["balanced_movement_score"] == 0.5 for r in ranking
    )
    data["1"].pop(74 * M)
    with pytest.raises(ValueError, match="GAP"):
        study.rank(ids, data, dict.fromkeys(ids, 76 * M))


def test_frozen_prefix_ignores_outcomes_and_unshared_tail():
    ids, data = population()

    def run():
        return study.synchronize(
            ids, data, study.rank(ids, data, {k: max(v) for k, v in data.items()})
        )

    first = run()
    assert first["comparison"]["groups"]["straighter"]["continued"] == 10
    for v in data.values():
        v[76 * M] = "90"
    data["0"][77 * M] = "9999"
    second = run()
    assert second["earlier"] == first["earlier"] and second["end"] == 76 * M
    assert second["comparison"]["groups"]["straighter"]["continued"] == 0
    with pytest.raises(ValueError, match="CUTOFF"):
        study.freeze(ids, data, 61 * M)
    frozen = second["earlier"]
    with pytest.raises(ValueError, match="FOLLOWUP"):
        study.measure(frozen, frozen["sha256"], data)
    frozen["body"]["members"][0]["direction"] = -1
    with pytest.raises(ValueError, match="SEAL"):
        study.measure(frozen, frozen["sha256"], data)


def test_no_backfill_or_substitution_on_directionless_member():
    ids, data = population()
    data["1"][75 * M] = data["1"][27 * M]
    with pytest.raises(ValueError, match="GROUP_UNAVAILABLE"):
        study.freeze(ids, data, 76 * M)


def test_short_and_flat_forward_return():
    ids, data = population()
    for v in data.values():
        for i in range(1, 77):
            v[i * M] = str(100 - i)
    result = study.synchronize(ids, data, study.rank(ids, data, dict.fromkeys(ids, 76 * M)))
    assert all(r["gross_bp"] > 0 for r in result["comparison"]["rows"])
    f = result["earlier"]
    future = {k: {i * M: "39" for i in range(62, 77)} for k in ids}
    assert all(
        r["flat"] and not r["continued"] for r in study.measure(f, f["sha256"], future)["rows"]
    )


@pytest.mark.parametrize(
    "symbol,allowed",
    [
        ("linear_perpetual:x:usdt", True),
        ("linear_perpetual:btc:usdt", False),
        ("linear_dated_future:x:usd", False),
    ],
)
def test_scope_only_labels(symbol, allowed):
    result = study.rank({symbol: "x"}, {symbol: population()[1]["0"]}, {symbol: 76 * M})
    assert result[0]["historical_filter"] is allowed


def test_receipt_identity_digest_and_event_time():
    body = json.dumps(dict(code="0", data=[dict(instId="x", ts="1000", bidPx="1", askPx="2")]))
    r = dict(
        body=body,
        sha256=sha256(body.encode()).hexdigest(),
        native_id="x",
        route="/api/v5/market/ticker",
        method="GET",
        status=200,
        started="1970-01-01T00:00:00Z",
        received="1970-01-01T00:00:01Z",
    )
    assert reader.decode(r, 0, 1)[1].bid_px == "1"
    for changes in (
        dict(native_id="y"),
        dict(body=body + " "),
        dict(status=400),
        dict(received="1970-01-01T00:00:00Z"),
    ):
        with pytest.raises(ValueError):
            reader.decode(dict(r, **changes), 0, 1)
