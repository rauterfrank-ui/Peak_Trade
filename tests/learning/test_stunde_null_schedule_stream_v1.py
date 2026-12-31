"""Offline-only checks for the optional X-Perp public stream."""

from copy import deepcopy
import json

import pytest

from scripts.ops import offline_schedule_stream_v1 as stream
from tests.learning import test_stunde_null_schedule_xperp_v1 as x
from tests.learning import test_stunde_null_schedule_freshness_v1 as fixture
from tests.learning.test_stunde_null_schedule_observer_v1 import (
    n1_path_reservation as n1_path_reservation,
)

p = x.prep
N = x.ctx.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def record(at, role, **payload):
    arg = dict(channel=stream.CHANNEL[role], instId=x.NATIVE if role == "book" else x.INDEX)
    return dict(received=at, body=json.dumps(dict(arg=arg, **payload)))


def ack(at):
    return [record(at, role, event="subscribe", connId="a") for role in stream.CHANNEL]


def book(at, seq=1, prev=-1, **change):
    row = dict(
        ts=str(at // p.MS),
        seqId=seq,
        prevSeqId=prev,
        asks=[["0.1101", "5", "0", "1"], ["0.1102", "1", "0", "1"]],
        bids=[["0.1099", "5", "0", "2"], ["0.1098", "2", "0", "1"]],
    )
    row.update(change)
    return record(at, "book", action="snapshot" if prev == -1 else "update", data=[row])


def request(role):
    return stream.route(next(r for r in p._requests(x.NATIVE, x.START, 5) if r[0] == role))


def test_opt_in_and_swap_compatibility(monkeypatch):
    case, policy, raw = x.prefix.sample(monkeypatch)
    assert not stream.enabled(x.NATIVE, policy)
    policy["freshness"] = dict(fixture.limits(), xperp_source=p.fresh.STREAM)
    assert stream.enabled(x.NATIVE, policy)
    assert not stream.enabled("ADA-USDT-SWAP", policy)
    raw.update(previous=None, rejected=[])
    p._inputs(case, policy, raw, p.clock())
    policy["freshness"]["xperp_source"] = "other"
    with pytest.raises(ValueError, match="POLICY"):
        p.fresh.validate(policy)


@pytest.fixture
def example(monkeypatch):
    case, policy, raw = x.prefix.sample(monkeypatch)
    day = case["day"]
    day.update(instrument=x.ID)
    day["window"].update(native=x.NATIVE, xperp=x.venue())
    day["selection"].update(native=x.NATIVE, instrument=x.ID, xperp=x.venue())
    x.as_xperp(case, policy, raw)
    policy["freshness"] = dict(fixture.split_limits(), xperp_source=p.fresh.STREAM)
    tape = ack(raw["pages"][7]["sent"])
    for j in range(5):
        a, b = raw["pages"][7 + 3 * j : 9 + 3 * j]
        t = a["received"]
        tape.append(book(t, j + 1, j or -1))
        tape.append(
            record(t, "index", data=[dict(ts=str(t // p.MS), instId=x.INDEX, idxPx="0.11")])
        )
    raw.update(stream=tape, previous=None, rejected=[])
    replay = stream.Replay(x.NATIVE, tape)
    for i, page in enumerate(raw["pages"]):
        if page["role"] in stream.CHANNEL:
            raw["pages"][i] = replay.projection.page(
                request(page["role"]), page["sent"], day["opening_ns"], replay.take
            )
    assert not replay.tape
    return case, policy, raw


def test_cold_read_and_derive(example, monkeypatch):
    case, policy, raw = example
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: pytest.fail("network"))
    data, frames, _, _ = p._inputs(case, policy, raw, p.clock())
    assert len(frames) == 5 and frames[-1]["book"]["seq"] == 5
    assert data["venue"]["instId"] == x.NATIVE
    proof, rows = p.derive(case, policy, raw, lambda: None)
    assert p.derive(case, policy, raw, lambda: None, saved=proof, cutoff=p.clock()) == (proof, rows)


@pytest.mark.parametrize(
    "fault",
    [
        "body",
        "sequence",
        "connection",
        "missing",
        "extra",
        "host",
        "identity",
        "time",
        "order",
        "remove_policy",
    ],
)
def test_tampering(example, fault):
    case, policy, raw = deepcopy(example)
    wire = raw["stream"]
    if fault == "body":
        raw["pages"][7]["body"] += " "
    if fault == "sequence":
        wire[4]["body"] = wire[4]["body"].replace('"prevSeqId": 1', '"prevSeqId": 0')
    if fault == "connection":
        wire[1]["body"] = wire[1]["body"].replace('"a"', '"b"')
    if fault == "missing":
        wire.pop(2)
    if fault == "extra":
        wire.append(wire[-1])
    if fault == "host":
        raw["pages"][7]["path"] = "/api/v5/market/books"
    if fault == "identity":
        wire[3]["body"] = wire[3]["body"].replace(x.INDEX, "BTC-USD")
    if fault == "time":
        wire[2]["received"] -= N
    if fault == "order":
        wire[3], wire[4] = wire[4], wire[3]
    if fault == "remove_policy":
        del policy["freshness"]["xperp_source"]
    with pytest.raises(ValueError):
        p._inputs(case, policy, raw, p.clock())


def test_no_lookahead_and_deletion():
    t = x.START
    tape = ack(t) + [
        book(t),
        book(t + N, 2, 1, asks=[["0.1101", "0", "0", "0"]], bids=[]),
        book(t + 2 * N, 3, 2),
    ]
    r = stream.Replay(x.NATIVE, tape)
    a = r.projection.page(request("book"), t, t + 3 * N, r.take)
    b = r.projection.page(request("book"), t + N, t + 3 * N, r.take)
    assert p.fresh.rows(a["body"])[0]["seqId"] == 1
    assert p.fresh.rows(b["body"])[0]["asks"][0][0] == "0.1102"
    assert len(r.tape) == 1


def test_first_after_gate_and_no_late_page():
    t = x.START
    tape = ack(t) + [book(t + N), book(t + N + 1, 2, 1)]
    r = stream.Replay(x.NATIVE, tape)
    a = r.projection.page(request("book"), t, t + 2 * N, r.take)
    assert a["received"] == t + N and len(r.tape) == 1
    r = stream.Replay(x.NATIVE, tape)
    with pytest.raises(ValueError):
        r.projection.page(request("book"), t, t + N, r.take)


def test_snapshot_then_updates_at_gate():
    t = x.START
    depth = stream.Projection(x.NATIVE)
    for r in ack(t) + [book(t), book(t + N, 2, 1, asks=[], bids=[])]:
        depth.ingest(r)
    assert depth.seq == 2
    with pytest.raises(ValueError):
        depth.ingest(book(t + 2 * N, 3, 1))


@pytest.mark.parametrize(
    "kind", ["wrong", "crossed", "duplicate", "future", "zero", "reset", "keepalive"]
)
def test_invalid_delta(kind):
    t = x.START
    depth = stream.Projection(x.NATIVE)
    for r in ack(t) + [book(t)]:
        depth.ingest(r)
    values = {
        "wrong": dict(instId="ALTERNATE"),
        "crossed": dict(asks=[["0.1099", "1", "0", "1"]]),
        "duplicate": dict(asks=[["0.11", "2", "0", "1"], ["0.110", "1", "0", "1"]]),
        "future": dict(ts=str((t + 2 * N) // p.MS)),
        "zero": dict(bids=[["0.1099", "5", "0", "0"]]),
    }
    seq = {"reset": 0, "keepalive": 1}.get(kind, 2)
    with pytest.raises(ValueError):
        depth.ingest(book(t + N, seq, 1, **values.get(kind, {})))


def test_halt_during_public_read_closes_connection(monkeypatch):
    from threading import Event

    closed = Event()

    class Socket:
        def send(self, message):
            assert json.loads(message) == {
                "op": "subscribe",
                "args": [
                    {"channel": "books", "instId": x.NATIVE},
                    {"channel": "index-tickers", "instId": x.INDEX},
                ],
            }

        def recv(self):
            closed.wait(2)
            return ""

        def shutdown(self):
            closed.set()

        def abort(self):
            closed.set()

    def connect(host, **kwargs):
        assert host == "wss://wseea.okx.com/ws/v5/public" and kwargs["redirect_limit"] == 0
        return Socket()

    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: connect)

    def guard():
        if reader.worker:
            raise ValueError("PAUSE")

    reader = stream.Reader(x.NATIVE, [], lambda: x.START, guard)
    with pytest.raises(ValueError, match="PAUSE"):
        try:
            reader.page(request("book"), x.START, x.START + N)
        finally:
            reader.close()
    assert closed.is_set() and not reader.worker.is_alive()
