"""Slot 3 public market input only. No account, slot start, decision or execution."""

from dataclasses import asdict, replace
from hashlib import sha256
import json

import pytest

from src.ops import ranked_shadow_ws_v1 as shadow
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    bind_zkp_paper_market_v1,
)
from src.ops.slot3_public_mark_v1 import (
    Slot3MarkFrameV1,
    Slot3MarkStreamV1,
    Slot3SubscriptionV1,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import _observations


def _case(swap=False, older=None):
    native = "ZKP-USDT-SWAP" if swap else "ZKP-USD_UM_XPERP-310905"
    kind, quote = ("linear_perpetual", "USDT") if swap else ("linear_dated_future", "USD")
    slot = RankedPaperSlotV1(
        "LANE_3",
        native,
        f"okx_eea:{kind}:ZKP:{quote}:{quote}:{native.lower()}",
        "ZKP",
        quote,
        "SWAP" if swap else "FUTURES",
    )
    obs, policy, now = _observations(slot=slot)
    if older:
        row = obs[older].payload["data"][0]
        row["ts"] = str(int(row["ts"]) - 1500)
        digest = sha256(json.dumps(obs[older].payload).encode()).hexdigest()
        obs[older] = replace(obs[older], body_sha256=digest)
    bodies = {k: json.dumps(v.payload).encode() for k, v in obs.items()}
    market = bind_zkp_paper_market_v1(
        obs, policy=policy, observed_unix=now, slot=slot, original_bodies=bodies
    )
    arg = dict(channel="mark-price", instId=native)
    ack = dict(id="a" * 32, event="subscribe", arg=arg, connId="one")
    ns = int(now * 1e9) + 100_000_000
    sub = Slot3SubscriptionV1(
        slot,
        "b" * 64,
        "transition",
        "slot3-public-offline",
        shadow.EEA_PUBLIC_WS_BASE,
        ack["id"],
        "one",
        json.dumps(ack),
        ns - 1,
        10,
        json.dumps(dict(id=ack["id"], op="subscribe", args=[arg])),
    )
    payload = dict(arg=arg, data=[dict(obs["mark"].payload["data"][0], markPx="0.03361")])
    raw = json.dumps(payload)
    frame = Slot3MarkFrameV1(
        sub.digest,
        slot.lane_id,
        sub.connection,
        sub.generation,
        raw,
        sha256(raw.encode()).hexdigest(),
        ns,
        11,
    )
    return sub, frame, market, ns / 1e9


def test_fresh_ws_can_replace_expired_rest_mark_but_not_expired_index():
    sub, frame, market, now = _case(older="mark")
    frame = _change(frame, ts=market.index_payload["data"][0]["ts"])
    assert not market.index_is_current_v1(now + 3.4)  # Original REST pair expired.
    result = Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now + 3.4)
    assert result.shadow_mark.mark_px == 0.03361
    sub, frame, market, now = _case(older="index")
    with pytest.raises(ValueError, match="STALE"):
        Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now + 3.4)


def test_ordinary_input_cannot_assume_slot3_authority():
    from src.ops.bounded_peaktrade_system_composition_v1.paper_public_mark_input_v1 import (
        PaperPublicMarkInputV1,
    )

    sub, frame, market, now = _case()
    paper = PaperPublicMarkInputV1(slot=sub.slot, session=sub.session, binding_digest=sub.digest)
    ((fact, envelope),) = paper.receive(json.loads(frame.raw), received_ns=frame.received_ns)
    with pytest.raises(ValueError, match="original mark payload invalid"):
        paper.check_context(fact, envelope, context=market, now=now)
    for token in [object(), Slot3MarkStreamV1(sub)]:
        with pytest.raises(ValueError, match="SLOT3_WS"):
            paper.check_context(fact, envelope, context=market, now=now, slot3_ws=token)


def _change(frame, **changes):
    payload = json.loads(frame.raw)
    payload["data"][0].update(changes)
    raw = json.dumps(payload)
    return replace(frame, raw=raw, sha256=sha256(raw.encode()).hexdigest())


@pytest.mark.parametrize("swap", [False, True])
def test_one_original_mark_is_consumed_by_both_inputs(swap):
    sub, frame, market, now = _case(swap)
    original = market.mark_payload.copy()
    result = Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now)
    paper = result.paper_input
    assert result.subscription == sub and result.frame == frame
    assert paper["authority"] == "NONE" and paper["mode"] == "PAPER" and paper["lane"] == "LANE_3"
    assert result.shadow_mark.mark_px == float(paper["mark_row"]["markPx"]) == 0.03361
    assert result.shadow_mark.mark_px != float(market.mark)
    assert result.shadow_mark.endpoint == "mark-price"
    assert result.shadow_mark.provider_ts_ms == int(paper["mark_row"]["ts"])
    assert result.shadow_mark.venue_instrument_id == sub.slot.native_id
    assert result.book_sha256 == paper["context_sources"]["book"]["sha256"]
    assert result.shadow_book.bids == result.paper_book.bids[:5]
    assert result.shadow_book.asks == result.paper_book.asks[:5]
    assert paper["slot3_ws"]["subscription"] == asdict(sub)
    assert paper["slot3_ws"]["frame"] == asdict(frame)
    assert "code" not in json.loads(paper["slot3_ws"]["frame"]["raw"])
    assert market.mark_payload == original
    assert market.index_is_current_v1(now)
    with pytest.raises(ValueError):
        shadow.session_slot(dict(lane_id="LANE_3", slot3_ws_generation=sub.generation))


@pytest.mark.parametrize(
    "key,value",
    [
        ("generation", "f" * 32),
        ("session", ""),
        ("session", "scheduled-1-s3"),
        ("session", "slot3-demo-xyz"),
        ("session", "slot2-public-offline"),
        ("request", "{}"),
        ("connection", "wrong"),
        ("transition_id", ""),
        ("ack", "{}"),
        ("selection_digest", "bad"),
        ("endpoint", "wss://wseeapap.okx.com/ws/v5/public"),
        ("ack_received_ns", False),
        ("ack_mono_ns", 0),
    ],
)
def test_subscription_must_match_public_ack(key, value):
    sub, *_ = _case()
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(replace(sub, **{key: value}))


@pytest.mark.parametrize(
    "key,value",
    [
        ("lane_id", "LANE_1"),
        ("lane_id", "LANE_2"),
        ("lane_id", "LANE_4"),
        ("lane_id", "LANE_5"),
        ("instrument_type", "SWAP"),
        ("instrument_id", "wrong"),
        ("base_currency", "ABC"),
        ("native_id", "BTC-USD_UM_XPERP-310328"),
    ],
)
def test_slot_and_contract_scope(key, value):
    sub, *_ = _case()
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(replace(sub, slot=replace(sub.slot, **{key: value})))


@pytest.mark.parametrize(
    "change",
    [
        dict(markPx=True),
        dict(markPx="NaN"),
        dict(markPx="0"),
        dict(markPx="-1"),
        dict(instId="other"),
        dict(instType="SWAP"),
        dict(idxPx="1"),
        dict(ts=True),
        dict(ts="9999999999999"),
    ],
)
def test_reject_foreign_value_or_future(change):
    sub, frame, market, now = _case()
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(_change(frame, **change), context=market, now=now)


@pytest.mark.parametrize(
    "change",
    [
        dict(sha256="0" * 64),
        dict(subscription_digest="0" * 64),
        dict(connection="two"),
        dict(generation="b" * 32),
        dict(mono_ns=10),
        dict(received_ns=1),
    ],
)
def test_reject_wrong_wire_or_clock(change):
    sub, frame, market, now = _case()
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(replace(frame, **change), context=market, now=now)


def test_closed_or_rebound_stream_cannot_lend_a_message():
    sub, frame, market, now = _case()
    stream = Slot3MarkStreamV1(sub)
    stream.close()
    with pytest.raises(ValueError):
        stream.handoff(frame, context=market, now=now)
    for other in (
        replace(sub, session="slot3-public-later"),
        replace(sub, selection_digest="d" * 64),
        replace(sub, transition_id="later"),
    ):
        with pytest.raises(ValueError):
            Slot3MarkStreamV1(other).handoff(frame, context=market, now=now)


@pytest.mark.parametrize("change", [{}, dict(markPx="0.0337"), dict(ts="1700000101999")])
def test_no_backfill_or_second_delivery(change):
    sub, frame, market, now = _case()
    stream = Slot3MarkStreamV1(sub)
    with pytest.raises(ValueError, match="CONTEXT"):
        stream.handoff(frame, context=None, now=now)
    with pytest.raises(ValueError, match="SEQUENCE"):
        stream.handoff(replace(_change(frame, **change), mono_ns=12), context=market, now=now)


def test_five_seconds_is_inclusive_and_never_renewed_by_receipt():
    sub, frame, market, now = _case()
    stamp = int(json.loads(frame.raw)["data"][0]["ts"]) / 1000
    Slot3MarkStreamV1(sub).handoff(frame, context=market, now=stamp + 5)
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(frame, context=market, now=stamp + 5.001)
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now - 0.01)


@pytest.mark.parametrize("name", ["book", "index", "ticker", "funding", "open-interest"])
def test_changed_source_rejected(name):
    sub, frame, market, now = _case()
    market.original_bodies[name] += b" "
    with pytest.raises(ValueError, match="SOURCE"):
        Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now)


def test_no_future_book_and_no_changed_book():
    sub, frame, market, now = _case()
    with pytest.raises(ValueError, match="FUTURE_SOURCE"):
        Slot3MarkStreamV1(sub).handoff(
            _change(frame, ts=str(int(market.book_event_unix * 1000) - 1)), context=market, now=now
        )
    other = replace(market, book=replace(market.book, asks=market.book.asks[:1]))
    with pytest.raises(ValueError, match="SNAPSHOT"):
        Slot3MarkStreamV1(sub).handoff(frame, context=other, now=now)


@pytest.mark.parametrize("lane", ["LANE_1", "LANE_2", "LANE_4", "LANE_5"])
def test_same_instrument_foreign_lane_rejected_before_advancing_cursor(lane):
    sub, frame, market, now = _case()
    stream = Slot3MarkStreamV1(sub)
    with pytest.raises(ValueError, match="RECEIPT"):
        stream.handoff(replace(frame, lane_id=lane), context=market, now=now)
    result = stream.handoff(frame, context=market, now=now)
    assert result.frame.lane_id == "LANE_3"
    other = replace(market, slot=replace(sub.slot, lane_id=lane))
    with pytest.raises(ValueError, match="CONTEXT"):
        Slot3MarkStreamV1(sub).handoff(frame, context=other, now=now)


@pytest.mark.parametrize(
    "extra",
    [
        dict(channel="mark-price", instId="ZKP-USD_UM_XPERP-310905"),
        dict(channel="books5", instId="BTC-USDT-SWAP"),
        dict(channel="index-tickers", instId="BTC-USDT"),
        dict(channel="orders", instId="ZKP-USD_UM_XPERP-310905"),
    ],
)
def test_mixed_or_duplicate_subscription(extra):
    sub, *_ = _case()
    request = json.loads(sub.request)
    request["args"].append(extra)
    with pytest.raises(ValueError, match="REQUEST"):
        Slot3MarkStreamV1(replace(sub, request=json.dumps(request)))


@pytest.mark.parametrize("change", ["channel", "code", "duplicate_key"])
def test_reject_other_channel_and_disguised_rest(change):
    sub, frame, market, now = _case()
    raw = {
        "channel": frame.raw.replace("mark-price", "funding-rate"),
        "code": '{"code":"0",' + frame.raw[1:],
        "duplicate_key": '{"arg":{},' + frame.raw[1:],
    }[change]
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(
            replace(frame, raw=raw, sha256=sha256(raw.encode()).hexdigest()),
            context=market,
            now=now,
        )


def test_reconnect_and_offline_readback():
    sub, frame, market, now = _case()
    result = Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now)
    evidence = json.loads(json.dumps(result.paper_input["slot3_ws"]))
    data = evidence["subscription"]
    data["slot"] = RankedPaperSlotV1(**data["slot"])
    restored = Slot3MarkStreamV1(Slot3SubscriptionV1(**data))
    assert (
        restored.handoff(Slot3MarkFrameV1(**evidence["frame"]), context=market, now=now) == result
    )
    generation = "d" * 32
    new = replace(
        sub,
        generation=generation,
        request=sub.request.replace(sub.generation, generation),
        ack=sub.ack.replace(sub.generation, generation),
    )
    with pytest.raises(ValueError, match="RECEIPT"):
        Slot3MarkStreamV1(new).handoff(frame, context=market, now=now)


@pytest.mark.parametrize("change", [dict(instId="ABC-USD"), dict(idxPx=True), dict(ts="1")])
def test_foreign_invalid_or_expired_index_with_consistent_body_hash(change):
    sub, frame, market, now = _case()
    receipt = market.source_observations["index"]
    payload = json.loads(json.dumps(receipt.payload))
    payload["data"][0].update(change)
    body = json.dumps(payload).encode()
    market.original_bodies["index"] = body
    market.source_observations["index"] = replace(
        receipt, payload=payload, body_sha256=sha256(body).hexdigest()
    )
    with pytest.raises(ValueError):
        Slot3MarkStreamV1(sub).handoff(frame, context=market, now=now)
