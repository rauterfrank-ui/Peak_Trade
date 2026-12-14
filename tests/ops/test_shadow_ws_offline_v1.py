"""Segment-local offline probes. No starter or socket is invoked."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json

import pytest

from scripts.ops import shadow_ws_offline_v1 as ws
from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1
from tests.ops.test_ranked_shadow_slot4_successor_v1 import _fixed_shadow_sources

T = 1797266700000


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    *_, config = _fixed_shadow_sources(tmp_path_factory.mktemp("ws") / "ranking")
    return read_ranked_run_slot_v1(config("LANE_1"))


def replay(base, cls, session="same", conn="test", ready=True):
    # Deliberately keep the exact same instrument and ranking across lanes.
    rank = replace(
        base,
        lane_id=cls.lane,
        global_assignment=True,
        independent_shadow_session=session if cls is ws.Shadow1 else None,
        prepared_slot4_session=session if cls is ws.Shadow4 else None,
    )
    client = cls(rank, session, conn)
    if ready:
        for channel in ("books5", "mark-price"):
            client.acknowledge(ack(client, channel))
    return client


def ack(client, channel):
    body = json.dumps(
        dict(
            event="subscribe",
            arg=dict(channel=channel, instId=client.instrument.venue_native_inst_id),
        )
    ).encode()
    return ws.Receipt(
        client.scope, ws.EEA_PUBLIC_WS_BASE, T * 1000 - 1, body, sha256(body).hexdigest()
    )


@pytest.fixture(params=[ws.Shadow1, ws.Shadow4])
def client(base, request):
    return replay(base, request.param)


def packet(c, t=T):
    i = c.instrument
    facts = dict(
        mark=dict(markPx="2.01"),
        book=dict(
            bids=[[str(k), "2"] for k in range(10, 5, -1)],
            asks=[[str(k), "2"] for k in range(11, 16)],
        ),
        ticker=dict(vol24h="15", last="89"),
        oi=dict(oi="33"),
        index=dict(idxPx="2.02"),
        funding=dict(fundingTime=str(t + 60000), fundingRate="-0.0001"),
    )
    result = {}
    for k, (path, q) in c.queries.items():
        row = dict(ts=str(t), instId=q["instId"], instType=i.instrument_type, **facts[k])
        if k in ("book", "mark"):
            channel = "books5" if k == "book" else "mark-price"
            body = dict(arg=dict(channel=channel, instId=q["instId"]), data=[row])
            endpoint = ws.EEA_PUBLIC_WS_BASE
        else:
            body = dict(code="0", data=[row])
            endpoint = "https://eea.okx.com" + path
        raw = json.dumps(body).encode()
        result[k] = ws.Receipt(
            c.scope, endpoint, t * 1000 + (11 if k == "book" else 50), raw, sha256(raw).hexdigest()
        )
    return result


def edit(bundle, k, **changes):
    old = bundle[k]
    data = json.loads(old.body)
    data["data"][0].update(changes)
    body = json.dumps(data).encode()
    bundle[k] = replace(old, body=body, digest=sha256(body).hexdigest())


def check(c, bundle, t=T):
    return c.compare(bundle, available_us=t * 1000 + 100)


def test_values_and_clock(client):
    b = packet(client)
    first = check(client, b)
    assert first.status == "FIRST_MARK"
    assert (
        first.mark,
        first.index,
        first.volume_contracts,
        first.oi_contracts,
        first.funding_rate,
    ) == (Decimal("2.01"), Decimal("2.02"), 15, 33, Decimal("-0.0001"))
    assert first.book.executable_price_v1("BUY", Decimal("10"), Decimal("1")) == 13
    assert first.book.executable_price_v1("BUY", Decimal("11"), Decimal("1")) is None
    assert ("book", T, T * 1000 + 11, b["book"].digest) in first.sources
    with pytest.raises(ValueError):
        client.compare(b, available_us=T * 1000 + 101)
    assert check(client, packet(client, T + 10000), T + 10000).status == "CONTIGUOUS"


def test_identical_market_different_lane_or_session(base, client):
    other = ws.Shadow1 if isinstance(client, ws.Shadow4) else ws.Shadow4
    for peer in (
        replay(base, other),
        replay(base, type(client), "other"),
        replay(base, type(client), conn="new"),
        replay(replace(base, transition_id="new"), type(client)),
    ):
        for k, r in packet(peer).items():
            with pytest.raises(ValueError, match="FOREIGN_SOURCE"):
                check(client, {**packet(client), k: r})
        assert peer.previous is None
    assert client.previous is None


@pytest.mark.parametrize("lane", ["LANE_2", "LANE_3", "LANE_5"])
def test_foreign_lane(base, client, lane):
    with pytest.raises(ValueError, match="SHADOW_BINDING"):
        type(client)(
            replace(base, lane_id=lane, global_assignment=True, independent_shadow_session="same"),
            "same",
            "test",
        )


@pytest.mark.parametrize(
    "key,delta",
    [
        ("mark", dict(markPx="NaN")),
        ("mark", dict(instId="wrong")),
        ("book", dict(bids=[["11", "1"]])),
        ("book", dict(ts=str(T - 5000))),
        ("funding", dict(ts=str(T - 180000))),
        ("funding", dict(fundingTime=str(T))),
        ("ticker", dict(instType="FUTURES")),
        ("index", dict(instId="wrong")),
        ("oi", dict(ts=str(T + 1))),
    ],
)
def test_bad_row(client, key, delta):
    b = packet(client)
    edit(b, key, **delta)
    with pytest.raises(ValueError):
        check(client, b)
    assert client.previous is None


def test_incomplete_or_tampered(client):
    b = packet(client)
    for k in b:
        with pytest.raises(ValueError):
            check(client, {n: r for n, r in b.items() if n != k})
        for bad in [
            replace(b[k], endpoint="wss://wseeapap.okx.com:8443/ws/v5/public"),
            replace(b[k], body=b[k].body + b" "),
            replace(b[k], received_us=T * 1000 + 101),
        ]:
            with pytest.raises(ValueError):
                check(client, {**b, k: bad})
    with pytest.raises(ValueError):
        check(client, {**b, "mark": b["book"]})


@pytest.mark.parametrize(
    "gap,reason",
    [
        (10001, "RECOVERY_PROOF_REQUIRED"),
        (120000, "RECOVERY_PROOF_REQUIRED"),
        (120001, "DATA_GAP"),
        (136829, "DATA_GAP"),
    ],
)
def test_gap_is_local_and_terminal(base, client, gap, reason):
    other = replay(base, ws.Shadow4 if isinstance(client, ws.Shadow1) else ws.Shadow1)
    for c in (client, other):
        check(c, packet(c))
    with pytest.raises(ValueError, match=reason):
        check(client, packet(client, T + gap), T + gap)
    with pytest.raises(ValueError, match="SEGMENT_CLOSED"):
        check(client, packet(client, T + gap + 1), T + gap + 1)
    assert check(other, packet(other, T + 1), T + 1).status == "CONTIGUOUS"


def test_subscription_generation(base, client):
    new = replay(base, type(client), ready=False)
    with pytest.raises(ValueError, match="FOREIGN_SOURCE"):
        new.acknowledge(ack(client, "books5"))
    new.acknowledge(ack(new, "books5"))
    with pytest.raises(ValueError, match="UNACKNOWLEDGED"):
        check(new, packet(new))
    with pytest.raises(ValueError, match="SUBSCRIPTION"):
        new.acknowledge(ack(new, "tickers"))
    new.acknowledge(replace(ack(new, "mark-price"), received_us=T * 1000 + 51))
    with pytest.raises(ValueError, match="UNACKNOWLEDGED"):
        check(new, packet(new))
    with pytest.raises(ValueError, match="FOREIGN_SOURCE"):
        check(new, packet(client))


def test_rest_owner_parity(tmp_path, base, client):
    from types import SimpleNamespace
    from src.ops.ranked_swap_shadow_observation_v1 import _collect_public_facts

    b = packet(client)
    result = check(client, b)
    # Independent REST fixture with the same original values and receipt times.
    calls = iter(client.queries)

    def get(path, query):
        key = next(calls)
        assert (path, query) == client.queries[key]
        payload = dict(code="0", data=json.loads(b[key].body)["data"])
        return SimpleNamespace(
            status=200, path=path, payload=payload, body=json.dumps(payload).encode()
        )

    times = iter([b[k].received_us / 1e6 for k in client.queries] + [result.available_us / 1e6])
    owner = _collect_public_facts(
        replace(base, lane_id=client.lane, global_assignment=True),
        tmp_path,
        lambda: next(times),
        SimpleNamespace(get_json=get),
        None,
    )
    assert owner.book == result.book
    for key in ("mark", "index", "volume_contracts", "oi_contracts", "funding_rate"):
        assert getattr(owner, key) == float(getattr(result, key))
    sources = {k: (ts / 1000, us / 1e6) for k, ts, us, _ in result.sources}
    assert sources["mark"] == (owner.market_event_unix, owner.mark_acquired_unix)
    assert sources["book"] == (owner.book_event_unix, owner.book_acquired_unix)
