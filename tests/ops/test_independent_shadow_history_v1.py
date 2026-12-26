from datetime import datetime, timezone
from hashlib import sha256
import json
from types import SimpleNamespace as NS
import pytest
from scripts.ops import independent_shadow_selection_v1 as select
from scripts.ops import independent_shadow_history_v1 as history
from scripts.ops.independent_paper_model_v1 import Windows
from src.ops.independent_shadow_clock_v1 import record_skip_v1, ShadowClock
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
    WallclockEvidenceError,
)

T = 1798286400
SESSION = "pt-s1-abcdef012-123456789abc"
STAMP = datetime.fromtimestamp(T, timezone.utc).isoformat()


def quote(i):
    name = f"S{i}-USDT-SWAP"
    return dict(
        failure_codes=[],
        marks=[
            dict(
                venue_native_id=name,
                confirm="1",
                mark_px=str(100 + j),
                ts_ms=(T - (61 - j) * 60) * 1000,
                receive_or_capture_timestamp=STAMP,
            )
            for j in range(61)
        ],
        ticker=dict(
            venue_native_id=name,
            bid_px="159.99",
            ask_px="160.01",
            capture_or_receive_timestamp=STAMP,
            ticker_event_timestamp=T * 1000,
        ),
    )


@pytest.mark.parametrize("lane", [1, 4])
def test_first_eligible_keeps_rank_and_excludes_busy(lane):
    ranking = dict(
        integrity_digest="pin",
        snapshot_state="VALID",
        ranked_candidates=[
            dict(
                rank=i,
                canonical_instrument_id=str(i),
                venue_native_id=f"S{i}-USDT-SWAP",
                eligibility_status="ELIGIBLE",
            )
            for i in range(1, 9)
        ],
    )
    data = {f"S{i}-USDT-SWAP": quote(i) for i in range(1, 9)}
    data[f"S{lane}-USDT-SWAP"]["ticker"].update(ask_px="180")
    s = SESSION.replace("s1", f"s{lane}")
    ordered, result = select.nominate(ranking, lane, {5: "S6-USDT-SWAP"}, data, T, s)
    assert (
        ordered[lane - 1] == "5"
        and len(set(ordered)) == 5
        and result["original"] == f"S{lane}-USDT-SWAP"
    )
    assert result["selected"] == "S5-USDT-SWAP"
    assert result["checked"][lane - 1]["net"] < 0
    data["S5-USDT-SWAP"]["ticker"]["venue_native_id"] = "FOREIGN"
    assert select.nominate(ranking, lane, {5: "S6-USDT-SWAP"}, data, T, s)[0][lane - 1] == "7"
    with pytest.raises(ValueError, match="NO_FREE"):
        select.nominate(ranking, lane, {}, data, T + 301, s)
    with pytest.raises(ValueError, match="SCOPE"):
        select.nominate(ranking, lane, {lane: "S3-USDT-SWAP"}, data, T, s)
    with pytest.raises(ValueError, match="SCOPE"):
        select.nominate(ranking, 3, {}, data, T, s)


@pytest.mark.parametrize("case", ["missing", "future", "wrong", "nan", "partial", "clock"])
def test_bad_public_input(case):
    x = quote(1)
    if case == "missing":
        x["marks"].pop(8)
    if case == "future":
        x["ticker"]["ticker_event_timestamp"] += 1
    if case == "wrong":
        x["marks"][15]["venue_native_id"] = "FOREIGN"
    if case == "nan":
        x["ticker"]["bid_px"] = "NaN"
    if case == "partial":
        x["marks"][-1]["confirm"] = "0"
    if case == "clock":
        x["marks"][-1]["ts_ms"] -= 60000
    with pytest.raises(ValueError):
        select._screen("S1-USDT-SWAP", x, T)


def test_separated_model_and_path(tmp_path, monkeypatch):
    prices = list(range(100, 161))
    monkeypatch.setattr(history, "history", lambda *a: (prices, T - 60, "marks"))
    w = Windows(tmp_path, dict(instrument="x", native="x", lane="LANE_1"), T)
    c = NS(market=NS(mark=161, book_event_unix=T, market_event_unix=T))

    def run(now):
        r = dict(card_version="card", observed_unix=now, shadow_measurement={})
        return history.prepare(w, c, r), r["shadow_measurement"]

    assert run(T)[0] is None
    c.market.market_event_unix = T + 1
    assert run(T + 1)[0] is None
    c.market.book_event_unix = T + 1
    models, r = run(T + 1)
    assert r["direction"]["path"] == (*range(155, 161), 161)
    assert models["BUY"]["marks"] == list(range(139, 155))
    assert models["BUY"]["versions"][0]["gross"] == -models["SELL"]["versions"][0]["gross"] > 0
    prices[-1] = 200
    assert run(T + 2)[0] == models
    w.plan["binding"]["lane"] = "LANE_4"
    with pytest.raises(ValueError):
        run(T + 3)


def test_skip_without_cycle(tmp_path):
    writer = WallclockEvidenceWriterV1(evidence_root=tmp_path)
    clock = ShadowClock(SESSION, "LANE_1", T, 0)
    tick = NS(sequence=1, event_ts_unix=T, receive_ts_unix=T + 0.1)
    record_skip_v1(writer, clock, tick, "DEFERRED_CARD", dict(reasons=["LATE"], card_version="v"))
    p = tmp_path / "shadow-skip-1.json"
    assert writer.digests[p.name] == sha256(p.read_bytes()).hexdigest()
    assert json.loads(p.read_bytes())["reasons"] == ["LATE"]
    with pytest.raises(WallclockEvidenceError):
        record_skip_v1(writer, clock, tick, "REPEATED_MARK")
    assert clock.booking is None
