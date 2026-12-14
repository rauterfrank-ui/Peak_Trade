"""Offline WebSocket adapter through the real Shadow session and DDO readers."""

import json
from queue import Queue
from urllib.parse import urlencode

import pytest

from src.ops import shadow_slot1_ws_v1 as ws
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    swap_queries_v1,
)
from tests.ops import (
    test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
)
from tests.ops.test_ranked_shadow_first_purchase_v1 import _check_rotated_global_slot


class Feed:
    def __init__(self):
        self.queue = Queue()
        self.closed = False
        self.subscribe = []

    def send(self, raw):
        data = json.loads(raw)
        assert data["op"] == "subscribe"
        self.subscribe.append(data["args"])
        for arg in data["args"]:
            self.queue.put(json.dumps(dict(event="subscribe", arg=arg, connId="one")))

    def recv(self):
        return self.queue.get(timeout=6)

    def getstatus(self):
        return 101

    def settimeout(self, value):
        assert value > 0

    def abort(self):
        self.queue.put("")

    def close(self):
        self.closed = True


@pytest.mark.parametrize("kind,quote,settle", [("XPERP", "USD", "USDC"), ("SWAP", "USDT", "USDT")])
def test_ws_session_to_typed_readback(tmp_path, monkeypatch, kind, quote, settle):
    feed = Feed()
    run = auth.run_productive_wallclock_session_v1
    take = ws.Slot1Stream.take
    roots = []

    def host(**kw):
        roots.append(kw["evidence_root"])
        bound = ws.ranked_shadow_scope_v1()
        slot = bound.assignment.instrument
        paths = swap_queries_v1(
            slot.venue_native_inst_id,
            f"{slot.base_currency}-{slot.quote_currency}",
            instrument_type=slot.instrument_type,
        )
        transport = kw["transport"]
        original = transport.fetcher

        def fetch(url, *args, **kwargs):
            assert not any(paths[k][0] + "?" in url for k in ("book", "mark"))
            return original(url, *args, **kwargs)

        transport.fetcher = fetch

        def deliver(self, window):
            # Reuse the deterministic exchange fixture's prices, never its transport.
            for k, ch in (("book", ws.BOOK), ("mark", ws.MARK)):
                path, query = paths[k]
                _, body, _ = original(
                    "https://eea.okx.com" + path + "?" + urlencode(query), "GET", {}, 1
                )
                row = json.loads(body)["data"][0]
                if k == "book":
                    row.pop("instId", None)
                    row.pop("instType", None)
                feed.queue.put(
                    json.dumps(dict(arg={"instId": self.native, "channel": ch}, data=[row]))
                )
            return take(self, window)

        monkeypatch.setattr(ws.Slot1Stream, "take", deliver)
        with ws.slot1_ws_scope(bound, True):
            client = ws.current_stream()
            client.connect = lambda: feed
            client.clock = kw["clock_wall"]
            return run(**kw)

    monkeypatch.setattr(auth, "run_productive_wallclock_session_v1", host)
    _check_rotated_global_slot(tmp_path, monkeypatch, 1, kind, quote, settle, solo=True)
    assert ws.current_stream() is None and feed.closed
    root = roots[0]
    manifest = json.loads((root / "session_manifest.json").read_bytes())
    ticks = [
        json.loads(line) for line in (root / "market_data_sequence.jsonl").read_bytes().splitlines()
    ]
    assert len(feed.subscribe) == 1 and len(ticks) > 2
    assert feed.subscribe[0] == [
        dict(channel=c, instId=manifest["venue_instrument_id"]) for c in ("mark-price", "books5")
    ]
    assert all(ws.verify_tick(root, t, manifest) == "one" for t in ticks)
    tick = ticks[0]
    with pytest.raises(ValueError):
        ws.verify_tick(root, tick, dict(manifest, lane_id="LANE_4"))
    path = root.parent / tick["swap_public_facts"]["relative_receipt"]
    path.with_name("book.json").write_bytes(b"{}")
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    result = verify_wallclock_evidence_bundle_v1(evidence_root=root)
    assert not result.verified and "SLOT1_WS_READBACK_FAILED" in result.blockers


def scope(lane="LANE_1", session="solo"):
    from types import SimpleNamespace

    i = SimpleNamespace(
        venue_native_inst_id="TEST-USDT-SWAP",
        canonical_instrument_id="test",
        tick_size="0.01",
        lot_size="1",
        instrument_type="SWAP",
    )
    slot = SimpleNamespace(
        global_assignment=True,
        lane_id=lane,
        independent_shadow_session=session,
        instrument=i,
        prepared_slot4_session=None,
        reference=lambda: dict(lane_id=lane),
    )
    return SimpleNamespace(
        assignment=slot,
        session="solo",
        component="test",
        check_generation=lambda: None,
        instrument=SimpleNamespace(
            native_id=i.venue_native_inst_id, canonical_id="test", instrument_type="SWAP"
        ),
    )


@pytest.mark.parametrize("lane", ["LANE_2", "LANE_3", "LANE_4", "LANE_5"])
def test_foreign_before_connect(lane):
    with pytest.raises(ValueError):
        ws.Slot1Stream(scope(lane))
    with pytest.raises(ValueError):
        ws.Slot1Stream(scope(session="other"))


def test_ack_identity_and_order():
    client = ws.Slot1Stream(scope())
    client.instrument = client.bound.assignment.instrument

    def push(channel, ts=1000, **changes):
        row = {
            "ts": str(ts),
            "instId": client.native,
            "instType": "SWAP",
            "markPx": "1",
            "bids": [["0.99", "1"]],
            "asks": [["1.01", "2"]],
        }
        row.update(changes)
        client._ingest(
            json.dumps(dict(arg={"instId": client.native, "channel": channel}, data=[row])), 2.0
        )

    def ack(ch, conn="one"):
        client._ingest(
            json.dumps(
                dict(arg={"instId": client.native, "channel": ch}, event="subscribe", connId=conn)
            ),
            1.0,
        )

    with pytest.raises(ValueError):
        push(ws.MARK)
    ack(ws.MARK)
    with pytest.raises(ValueError):
        ack(ws.BOOK, "foreign")
    ack(ws.BOOK)
    with pytest.raises(ValueError):
        push(ws.BOOK, asks=[["0.98", "1"]])
    with pytest.raises(ValueError):
        push(ws.MARK, instId="wrong")
    with pytest.raises(ValueError):
        push("tickers")
    push(ws.MARK)
    push(ws.BOOK, 1001)
    assert client.pair is None
    push(ws.MARK, 1002)
    assert client.pair["book"].event_ms == 1001
    push(ws.MARK, 1002)
    for ts in (1001, 1002, 2001):
        with pytest.raises(ValueError):
            push(ws.MARK, ts, markPx="999")


def test_disconnect_never_reuses_mark(monkeypatch):
    bound = scope()
    monkeypatch.setattr(ws, "ranked_shadow_scope_v1", lambda: bound)
    feed = Feed()
    with ws.slot1_ws_scope(bound, True):
        client = ws.current_stream()
        client.connect = lambda: feed
        client.start(bound.assignment, bound.session)
        feed.queue.put("")
        client.thread.join(timeout=2)
        assert not client.thread.is_alive()
        with pytest.raises(ValueError, match="DISCONNECTED"):
            client.start(bound.assignment, bound.session)
        assert len(feed.subscribe) == 1 and client.pair is None
    assert feed.closed and ws.current_stream() is None


def test_websocket_client_local_handshake(monkeypatch):
    """Use the installed optional client, replacing only TCP/TLS by a local pipe."""
    import base64
    import hashlib
    import socket
    from concurrent.futures import ThreadPoolExecutor

    core = pytest.importorskip("websocket._core")
    local, peer = socket.socketpair()
    local.settimeout(3)
    peer.settimeout(3)

    def pipe(url, *args):
        assert url == "wss://wseea.okx.com:8443/ws/v5/public"
        return local, ("wseea.okx.com", 8443, "/ws/v5/public")

    monkeypatch.setattr(core, "connect", pipe)

    def reply():
        request = b""
        while b"\r\n\r\n" not in request:
            chunk = peer.recv(4096)
            assert chunk
            request += chunk
        assert request.startswith(b"GET /ws/v5/public HTTP/1.1")
        assert b"authorization:" not in request.lower() and b"ok-access-" not in request.lower()
        key = next(
            line.split(b": ", 1)[1]
            for line in request.splitlines()
            if line.startswith(b"Sec-WebSocket-Key:")
        )
        accept = base64.b64encode(
            hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()
        )
        peer.sendall(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "
            + accept
            + b"\r\n\r\n"
            + b"\x81\x02{}"
        )

    with local, peer, ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(reply)
        sock = ws._connect()
        future.result()
        assert sock.getstatus() == 101 and sock.recv() == "{}"
        sock.shutdown()
