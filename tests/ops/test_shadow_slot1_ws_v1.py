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
@pytest.mark.parametrize("lane", [1, 4])
@pytest.mark.usefixtures("n1_path_reservation")
def test_ws_session_to_typed_readback(tmp_path, monkeypatch, kind, quote, settle, lane):
    _check_ws_session(tmp_path, monkeypatch, kind, quote, settle, lane, funding_ws=False)


@pytest.mark.parametrize("kind,quote,settle", [("XPERP", "USD", "USDC"), ("SWAP", "USDT", "USDT")])
@pytest.mark.parametrize("lane", [1, 4])
@pytest.mark.usefixtures("n1_path_reservation")
def test_ws_session_with_funding(tmp_path, monkeypatch, kind, quote, settle, lane):
    _check_ws_session(tmp_path, monkeypatch, kind, quote, settle, lane, funding_ws=True)


def _check_ws_session(tmp_path, monkeypatch, kind, quote, settle, lane, *, funding_ws):
    from src.ops import shadow_slot4_ws_v1 as four

    owner = ws if lane == 1 else four
    stream_class = ws.Slot1Stream if lane == 1 else four.Slot4Stream
    scope_for = ws.slot1_ws_scope if lane == 1 else four.slot4_ws_scope
    peer = four if lane == 1 else ws
    feed = Feed()
    run = auth.run_productive_wallclock_session_v1
    take = stream_class.take
    roots = []

    def host(**kw):
        roots.append((kw["evidence_root"], kw["instrument_card_selection_root"]))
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
            assert not any(paths[k][0] + "?" in url for k in ("book", "mark", "ticker"))
            assert not url.endswith(paths["index"][0] + "?" + urlencode(paths["index"][1]))
            return original(url, *args, **kwargs)

        transport.fetcher = fetch
        if funding_ws:
            from src.ops import independent_funding_ws_v1 as active
            from src.ops import opening_funding_ws_v1 as funding
            from tests.ops.test_scheduled_funding_source_v1 import install

            def pair(assignment, output, transport, *, worker_ready=False):
                if worker_ready or transport is not kw["transport"]:
                    return None
                config = json.loads(bound.path.read_bytes())
                identity = funding.scope(config, slot.instrument_type)
                clock = kw["clock_wall"]
                now = int(clock() * 1000)
                install(
                    monkeypatch,
                    dict(
                        instId=identity["native"],
                        instType=identity["kind"],
                        ts=str(now),
                        fundingTime=str(now + 3600000),
                        prevFundingTime=str(now - 3600000),
                        nextFundingTime=str(now + 7200000),
                        fundingRate="0.001",
                        minFundingRate="-0.01",
                        maxFundingRate="0.01",
                        method="current_period",
                    ),
                )
                result, reason = funding.snapshot(
                    identity, bound.session + ":" + output.name, clock
                )
                assert reason is None
                return result

            monkeypatch.setattr(active, "shadow_pair", pair)

        def deliver(self, window):
            # Reuse the deterministic exchange fixture's prices, never its transport.
            for k, ch in (
                ("index", ws.INDEX),
                ("book", ws.BOOK),
                ("ticker", ws.TICKER),
                ("mark", ws.MARK),
            ):
                path, query = paths[k]
                _, body, _ = original(
                    "https://eea.okx.com" + path + "?" + urlencode(query), "GET", {}, 1
                )
                row = json.loads(body)["data"][0]
                if k == "index":
                    row = {key: row[key] for key in ("instId", "idxPx", "ts")}
                if k == "ticker":
                    row = {key: row[key] for key in ("instId", "instType", "ts", "vol24h")}
                    row.update(last="888", volCcy24h="999")
                if k == "book":
                    row.pop("instId", None)
                    row.pop("instType", None)
                feed.queue.put(
                    json.dumps(dict(arg={"instId": query["instId"], "channel": ch}, data=[row]))
                )
            return take(self, window)

        monkeypatch.setattr(stream_class, "take", deliver)
        with scope_for(bound, True):
            client = owner.current_stream()
            assert peer.current_stream() is None
            client.connect = lambda: feed
            client.clock = kw["clock_wall"]
            return run(**kw)

    monkeypatch.setattr(auth, "run_productive_wallclock_session_v1", host)
    _check_rotated_global_slot(
        tmp_path,
        monkeypatch,
        lane,
        kind,
        quote,
        settle,
        solo=lane == 1,
        prepared_ws_scenario=lane == 4,
    )
    assert owner.current_stream() is peer.current_stream() is None and feed.closed
    root, profile = roots[0]
    manifest = json.loads((root / "session_manifest.json").read_bytes())
    ticks = [
        json.loads(line) for line in (root / "market_data_sequence.jsonl").read_bytes().splitlines()
    ]
    assert len(feed.subscribe) == 1 and len(ticks) > 2
    assert feed.subscribe[0] == [
        dict(channel=c, instId=manifest["venue_instrument_id"]) for c in ("mark-price", "books5")
    ] + [
        dict(channel="index-tickers", instId=manifest[f"slot{lane}_ws_index"]),
        dict(channel="tickers", instId=manifest["venue_instrument_id"]),
    ]
    assert all(owner.verify_tick(root, t, manifest) == "one" for t in ticks)
    _check_b_shadow_actions(root, manifest, lane, kind)
    from tests.ops.slot1_capital_checks import check_shadow_history

    check_shadow_history(root, manifest, kind, lane, tmp_path, monkeypatch)
    assert all(
        t["swap_public_facts"]["volume_contracts_24h"] == 150000 and t["mark_px"] != 888
        for t in ticks
    )
    if lane == 4:
        from scripts.ops.shadow_slot4_mark_price_v1 import market_price

        last = ticks[-1]
        shown = market_price(profile, root, clock=lambda: last["mark_receive_ts_unix"])
        assert shown["status"] == "AKTUELL" and shown["markPx"] == last["mark_px"]
        assert manifest["slot4_position_session"] == manifest["session_id"]
        with pytest.raises(ValueError):
            owner.verify_tick(root, last, dict(manifest, slot4_position_session="foreign"))
    tick = ticks[0]
    with pytest.raises(ValueError):
        owner.verify_tick(root, tick, dict(manifest, lane_id=f"LANE_{5 - lane}"))
    with pytest.raises(ValueError):
        peer.verify_tick(root, tick, manifest)
    with pytest.raises(ValueError):
        owner.verify_tick(root, tick, {**manifest, f"slot{5 - lane}_ws_generation": "foreign"})
    path = root.parent / tick["swap_public_facts"]["relative_receipt"]
    if funding_ws:
        from hashlib import sha256

        original = path.read_bytes()
        assert json.loads(original)["funding"]["source"] == "WEBSOCKET"
        for key in (
            "session",
            "lane",
            "revision",
            "transition",
            "selection",
            "native",
            "canonical",
        ):
            receipts = json.loads(original)
            receipts["funding"]["proof"]["scope"][key] = "foreign"
            raw = json.dumps(receipts).encode()
            path.write_bytes(raw)
            tampered = dict(
                tick,
                swap_public_facts=dict(
                    tick["swap_public_facts"], ws_receipts_sha256=sha256(raw).hexdigest()
                ),
            )
            with pytest.raises(ValueError):
                owner.verify_tick(root, tampered, manifest)
        path.write_bytes(original)
    with pytest.raises(ValueError):
        owner.verify_tick(
            root,
            dict(tick, swap_public_facts=dict(tick["swap_public_facts"], index_price=-1)),
            manifest,
        )
    with pytest.raises(ValueError):
        owner.verify_tick(root, tick, {**manifest, f"slot{lane}_ws_index": "wrong"})
    for field in ("volume_contracts_24h", "ticker_event_ts_unix", "ticker_receive_ts_unix"):
        with pytest.raises(ValueError):
            owner.verify_tick(
                root,
                dict(tick, swap_public_facts={**tick["swap_public_facts"], field: -1}),
                manifest,
            )
    for name in ("index", "book", "ticker"):
        file = path.with_name(name + ".json")
        original = file.read_bytes()
        file.write_bytes(b"{}")
        with pytest.raises(ValueError):
            owner.verify_tick(root, tick, manifest)
        file.write_bytes(original)
    path.with_name("ticker.json").write_bytes(b"{}")
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    result = verify_wallclock_evidence_bundle_v1(evidence_root=root)
    assert not result.verified and f"SLOT{lane}_WS_READBACK_FAILED" in result.blockers


def _check_b_shadow_actions(root, manifest, lane, kind):
    from decimal import Decimal
    from scripts.ops import admit_slot_economics_v1 as b

    reader = b.ShadowActions(lane, manifest["session_id"], manifest["canonical_instrument_id"])
    costs = b.ShadowCosts()
    returns = (
        b.ShadowReturns(
            lane, json.loads((root / "planned_actual_timestamps.json").read_bytes())["started_wall"]
        )
        if lane == 1
        else None
    )
    pairs = []
    with (root / b.BRIDGE_CYCLE_LEDGER_FILENAME).open() as stream:
        for line in stream:
            cycle = json.loads(line)
            if cycle["canonical_market_context_typed_estimate_present"]:
                action = reader.observe(cycle)
                execution = b.shadow_execution(lane, cycle, action)
                if returns is not None:
                    returns.observe(cycle, action)
                diagnostic = costs.observe(cycle, action, execution)
                if cycle["fill"]:
                    assert diagnostic["basis"]["action"] == action["kind"]
                    assert diagnostic["basis_digest"] == b.digest(diagnostic["basis"])
                    for name in ("opened_contracts", "closed_contracts"):
                        assert diagnostic["basis"][name] == action[name]
                    assert diagnostic["basis"]["clock"] == (
                        "BOOKING" if lane == 4 else "DECISION_CYCLE_ONLY"
                    )
                    assert diagnostic["turnover_quote"] == cycle["fill"]["notional"]
                    assert Decimal(diagnostic["funding_signed_quote"]) == 0
                    assert Decimal(diagnostic["fee_bps_on_turnover"]) == 2
                    assert execution["price_source"] == (
                        "MARK_WITH_SLIPPAGE" if lane == 1 else "BOOK_EXACT_VWAP"
                    )
                    assert execution["initial_margin_required_quote"] is None
                    assert Decimal(execution["turnover_quote"]) == Decimal(
                        execution["opened_notional_quote"]
                    ) + Decimal(execution["closed_notional_quote"])
                    if action["kind"] == "ENTRY":
                        assert Decimal(execution["entry_limit_usdc"]) == 25
                        assert 0 < Decimal(execution["opened_notional_usdc"]) < 25
                    elif action["kind"] == "NET_REVERSAL":
                        assert Decimal(execution["turnover_quote"]) > 50
                        assert Decimal(execution["opened_notional_usdc"]) < 25
                    elif action["kind"] == "CLOSE":
                        assert diagnostic["basis"]["exit_class"] == "time_exit"
                        assert diagnostic["basis"]["exit_reason"] == "time_limit"
                        assert Decimal(execution["opened_notional_usdc"]) == 0
                        assert execution["usdc_per_quote"] is None
                    pairs.append((cycle, action))
                else:
                    assert execution is None and diagnostic is None
    assert costs.count == len(pairs)
    if lane == 1:
        assert returns.result["lane"] == lane
        assert returns.result["marked"]["status"] == "OBSERVED"
        assert returns.result["executable"]["status"] == "UNAVAILABLE"
        assert returns.result["closed_prefix"]["status"] == (
            "OBSERVED" if kind == "SWAP" else "UNAVAILABLE"
        )
    first, second = pairs[:2]
    assert first[1]["kind"] == "ENTRY"
    c, action = second
    assert action["previous_fill_id"] == first[0]["fill_id"]
    if kind == "XPERP":
        assert c["decision_outcome"] == "hold" and action["kind"] == "NET_REVERSAL"
        assert action["reversal_decision_id"] == c["fill"]["reversal_decision_id"]
        assert Decimal(action["closed_contracts"]) == Decimal("62.7")
        assert Decimal(action["opened_contracts"]) == Decimal("62.7" if lane == 1 else "62.4")
        assert action["exit_cause"] is None and len(pairs) == 2
    else:
        assert action["kind"] == "CLOSE" and action["exit_cause"]["reason_code"] == "time_limit"
        assert action["time_exit_clock"]["max_hold_seconds"] == 3600
        assert (
            action["time_exit_clock"]["evaluated_at_unix"]
            == c["ranked_shadow_time_exit_clock"]["evaluated_at_unix"]
        )
        assert len(pairs) == 3 and pairs[2][1]["kind"] == "REENTRY"
        assert pairs[2][1]["previous_fill_id"] == c["fill_id"]


def scope(lane="LANE_1", session="solo"):
    from types import SimpleNamespace

    i = SimpleNamespace(
        venue_native_inst_id="TEST-USDT-SWAP",
        canonical_instrument_id="test",
        base_currency="TEST",
        quote_currency="USDT",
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
            "instId": client.target(channel),
            "instType": "SWAP",
            "markPx": "1",
            "bids": [["0.99", "1"]],
            "asks": [["1.01", "2"]],
        }
        if channel == ws.INDEX:
            row = dict(instId=client.index_id, idxPx="1.25", ts=str(ts))
        row.update(changes)
        client._ingest(
            json.dumps(
                dict(arg={"instId": client.target(channel), "channel": channel}, data=[row])
            ),
            2.0,
        )

    def ack(ch, conn="one"):
        client._ingest(
            json.dumps(
                dict(
                    arg={"instId": client.target(ch), "channel": ch}, event="subscribe", connId=conn
                )
            ),
            1.0,
        )

    with pytest.raises(ValueError):
        push(ws.MARK)
    ack(ws.MARK)
    with pytest.raises(ValueError):
        ack(ws.BOOK, "foreign")
    ack(ws.BOOK)
    ack(ws.INDEX)
    with pytest.raises(ValueError):
        push(ws.INDEX, instId=client.native)
    with pytest.raises(ValueError):
        push(ws.INDEX, idxPx="0")
    push(ws.INDEX)
    with pytest.raises(ValueError):
        push(ws.BOOK, asks=[["0.98", "1"]])
    with pytest.raises(ValueError):
        push(ws.MARK, instId="wrong")
    with pytest.raises(ValueError):
        push("tickers")
    ack(ws.TICKER)
    push(ws.TICKER, vol24h="123")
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
        client.bind_inventory(
            dict(code="0", data=[dict(instId=client.native, instType="SWAP", uly=client.index_id)])
        )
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
        assert url == "wss://wseea.okx.com/ws/v5/public"
        return local, ("wseea.okx.com", 443, "/ws/v5/public")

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


def test_wrong_inventory_fails_before_subscribe():
    client = ws.Slot1Stream(scope())
    with pytest.raises(ValueError):
        client.bind_inventory(
            dict(code="0", data=[dict(instId=client.native, instType="SWAP", uly="FOREIGN-USDT")])
        )
    assert client.thread is None and client.inventory_index is None


def history_probe():
    stream = ws.Slot1Stream(scope())
    stream.instrument = stream.bound.assignment.instrument
    for ch in ws.CHANNELS.values():
        stream._ingest(
            json.dumps(
                dict(
                    event="subscribe",
                    connId="one",
                    arg={"channel": ch, "instId": stream.target(ch)},
                )
            ),
            0.5,
        )

    def push(channel, ms, at, **changes):
        native = stream.target(channel)
        row = dict(ts=str(ms), instId=native)
        if channel == ws.INDEX:
            row.update(idxPx="1.02")
        elif channel == ws.TICKER:
            row.update(instType="SWAP", vol24h="123")
        elif channel == ws.BOOK:
            row.update(bids=[["0.99", "1"]], asks=[["1.01", "2"]])
        else:
            row.update(instType="SWAP", markPx="1")
        row.update(changes)
        stream._ingest(json.dumps(dict(arg={"instId": native, "channel": channel}, data=[row])), at)

    return stream, push


def test_separate_histories_never_backfill_an_earlier_mark():
    stream, push = history_probe()
    push(ws.MARK, 1000, 1.1)
    push(ws.TICKER, 890, 1.15)
    push(ws.INDEX, 900, 1.2)
    push(ws.BOOK, 950, 1.3)
    assert stream.pair is None
    push(ws.INDEX, 1300, 1.4, idxPx="1.50")
    push(ws.BOOK, 1380, 1.42)
    push(ws.MARK, 1200, 1.45)
    chosen = stream.pair
    assert {k: p.event_ms for k, p in chosen.items()} == {
        "index": 900,
        "book": 950,
        "mark": 1200,
        "ticker": 890,
    }
    push(ws.INDEX, 1420, 1.47, idxPx="1.60")
    push(ws.MARK, 1400, 1.5)
    assert stream.pair["book"].event_ms == 1380
    assert stream.pair["index"].event_ms == 1300
    assert chosen["index"].event_ms == 900 and chosen["book"].event_ms == 950


def test_time_limit_and_no_refresh_by_duplicate():
    stream, push = history_probe()
    push(ws.INDEX, 1000, 1.01)
    push(ws.INDEX, 1000, 5.9)
    push(ws.TICKER, 5800, 5.9)
    push(ws.BOOK, 5900, 5.91)
    push(ws.MARK, 6000, 6)
    assert stream.pair["index"].received == 1.01
    push(ws.MARK, 6001, 6.001)
    assert stream.pair is None and not stream.history[ws.INDEX]
    push(ws.INDEX, 6000, 6.01)
    assert stream.pair is None
    push(ws.MARK, 6020, 6.03)
    assert stream.pair["index"].event_ms == 6000


def test_history_count_bound_and_foreign_ack():
    stream, push = history_probe()
    for n in range(300):
        push(ws.INDEX, 1000 + n, 1.4)
    assert len(stream.history[ws.INDEX]) == ws.HISTORY_LIMIT
    assert not stream.history[ws.BOOK]
    fresh = ws.Slot1Stream(scope())
    with pytest.raises(ValueError):
        fresh._ingest(
            json.dumps(
                dict(
                    event="subscribe",
                    connId="other",
                    arg=dict(channel=ws.INDEX, instId=fresh.native),
                )
            ),
            1,
        )
    assert not fresh.acks


@pytest.mark.parametrize(
    "event,receipt", [(99, 100.2), (100.05, 100.08), (95, 95.05), (99.5, 99.4)]
)
@pytest.mark.parametrize("channel", ["index", "ticker"])
def test_ddo_rejects_late_future_expired_or_reversed_source(event, receipt, channel):
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        _typed_cycle_market_time,
    )

    cycle = dict(
        shadow_decision_timing=dict(
            mark_event_ts_unix=100,
            mark_receive_ts_unix=100.1,
            decision_input_available_ts_unix=100.15,
            decision_cycle_ts_unix=100.17,
        )
    )
    mark = dict(
        swap_public_facts=dict(
            index_event_ts_unix=100, index_receive_ts_unix=100.1, ws_receipts_sha256="check"
        )
    )
    session = dict(slot1_ws_generation="one", lane_id="LANE_1", mark_price_endpoint="mark-price")
    mark["swap_public_facts"][channel + "_event_ts_unix"] = event
    mark["swap_public_facts"][channel + "_receive_ts_unix"] = receipt
    with pytest.raises(ValueError, match=f"DDO_WS_{channel.upper()}_CLOCK_INVALID"):
        _typed_cycle_market_time(cycle, mark, session)


def test_ticker_as_of_mark_and_expiry():
    stream, push = history_probe()
    push(ws.INDEX, 1000, 1.01)
    push(ws.BOOK, 1000, 1.02)
    push(ws.MARK, 1050, 1.06)
    push(ws.TICKER, 1030, 1.07, vol24h="300")
    assert stream.pair is None
    push(ws.TICKER, 1200, 1.21, vol24h="200")
    push(ws.MARK, 1100, 1.22)
    chosen = stream.pair["ticker"]
    assert chosen.payload["data"][0]["vol24h"] == "300"
    push(ws.MARK, 1200, 1.23)
    assert stream.pair["ticker"].payload["data"][0]["vol24h"] == "200"
    push(ws.TICKER, 1200, 6, vol24h="200")
    push(ws.BOOK, 6100, 6.11)
    push(ws.INDEX, 6100, 6.12)
    push(ws.MARK, 6200, 6.2)
    assert stream.pair["ticker"].received == 1.21
    push(ws.MARK, 6201, 6.201)
    assert stream.pair is None


@pytest.mark.parametrize(
    "changes",
    [
        dict(instId="OTHER"),
        dict(instType="FUTURES"),
        dict(vol24h=None, volCcy24h="234"),
        dict(vol24h="NaN"),
        dict(vol24h="0"),
        dict(vol24h="-1"),
        dict(vol24h="1e500"),
    ],
)
def test_bad_ticker_blocked(changes):
    stream, push = history_probe()
    with pytest.raises(ValueError):
        push(ws.TICKER, 1000, 1.01, **changes)
    assert not stream.history[ws.TICKER]
