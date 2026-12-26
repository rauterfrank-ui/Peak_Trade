"""One public mark/books5/index/tickers connection per explicitly selected ranked Shadow session."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager

from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
from threading import Condition, Thread
from time import time, monotonic
from uuid import uuid4

from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _decimal,
    _timestamp,
)
from src.ops.shadow_slot1_capture_deadline_v1 import CaptureExpired

# Explicit Shadow WebSocket sessions use public TLS port 443.
EEA_PUBLIC_WS_BASE = "wss://wseea.okx.com/ws/v5/public"
INDEX = "index-tickers"
MARK = "mark-price"
BOOK = "books5"
TICKER = "tickers"
COMPANIONS = {"book": BOOK, "index": INDEX, "ticker": TICKER}
CHANNELS = {"mark": MARK, **COMPANIONS}
MAX_AGE = {
    TICKER: PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
    BOOK: PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
    INDEX: PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
    MARK: PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
}
HISTORY_LIMIT = 256


def _require(ok):
    if not ok:
        raise ValueError("RANKED_SHADOW_WS_BINDING_INVALID")


def _unique(items):
    result = {}
    for key, value in items:
        _require(key not in result)
        result[key] = value
    return result


def _decode(raw):
    _require(type(raw) is str and 0 < len(raw) <= 65536)
    obj = json.loads(raw, object_pairs_hook=_unique)
    _require(isinstance(obj, dict) and obj.get("code", "0") == "0")
    return obj


def _arg(channel, native):
    return {"channel": channel, "instId": native}


def _ack(data, channel, native):
    _require(
        data.get("event") == "subscribe"
        and "data" not in data
        and data.get("arg") == _arg(channel, native)
        and isinstance(data.get("connId"), str)
        and data["connId"]
    )
    return data["connId"]


def _row(data, channel, native):
    _require(
        data.get("arg") == _arg(channel, native)
        and "event" not in data
        and data.get("action", "snapshot") == "snapshot"
        and isinstance(data.get("data"), list)
        and len(data["data"]) == 1
    )
    row = data["data"][0]
    _require(
        isinstance(row, dict) and row.get("instId", native if channel == BOOK else None) == native
    )
    if channel == BOOK:
        for side in ("bids", "asks"):
            _require(
                isinstance(row.get(side), list)
                and 1 <= len(row[side]) <= 5
                and all(isinstance(level, list) and len(level) >= 2 for level in row[side])
            )
    else:
        field = {INDEX: "idxPx", MARK: "markPx", TICKER: "vol24h"}[channel]
        _require(
            isinstance(row.get(field), str)
            and 0 < float(_decimal(row[field], positive=True)) < float("inf")
        )
    return row


@dataclass(frozen=True)
class Push:
    body: bytes
    payload: dict
    path: str
    received: float
    event_ms: int
    received_mono: float
    generation: str
    url: str = EEA_PUBLIC_WS_BASE


def require_ws_environment():
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_no_okx_credentials_in_env_v1,
        assert_proxy_policy_fail_closed_v1,
    )
    from src.ops.canonical_runtime_environment_contract_v1.preflight_v1 import (
        assert_http_client_proxy_env_clean_v1,
    )
    from websocket import create_connection

    _require(EEA_PUBLIC_WS_BASE == "wss://wseea.okx.com/ws/v5/public")
    _require(not assert_no_okx_credentials_in_env_v1() and not assert_proxy_policy_fail_closed_v1())
    assert_http_client_proxy_env_clean_v1()
    return create_connection


def _connect():
    return require_ws_environment()(
        EEA_PUBLIC_WS_BASE,
        timeout=3,
        redirect_limit=0,
        http_no_proxy=["wseea.okx.com"],
        suppress_origin=True,
    )


class ShadowStream:
    def matches(self, slot, session):
        return bool(
            session
            and slot.global_assignment
            and slot.lane_id == self.lane
            and self.session_matches(slot, session)
        )

    def manifest(self):
        return {
            f"slot{self.number}_ws_generation": self.generation,
            f"slot{self.number}_ws_index": self.index_id,
            **({"slot4_position_session": self.bound.session} if self.number == 4 else {}),
        }

    def __init__(self, bound, *, connect=_connect, clock=time):
        slot = bound.assignment
        _require(
            self.matches(slot, bound.session)
            and slot.instrument.venue_native_inst_id == bound.instrument.native_id
            and slot.instrument.canonical_instrument_id == bound.instrument.canonical_id
        )
        self.bound = bound
        self.native = bound.instrument.native_id
        self.index_id = f"{slot.instrument.base_currency}-{slot.instrument.quote_currency}"
        self.inventory_index = None
        self.history = {ch: deque(maxlen=HISTORY_LIMIT) for ch in COMPANIONS.values()}
        self.generation = uuid4().hex
        self.connect, self.clock = connect, clock
        self.cv = Condition()
        self.thread = self.sock = self.error = self.connection = None
        self.closed = False
        self.acks = {}
        self.latest = {}
        self.pair = None
        self.last = 0

    def bind_inventory(self, payload):
        (row,) = payload["data"]
        _require(
            payload.get("code") == "0"
            and row["instId"] == self.native
            and row["instType"] == self.bound.instrument.instrument_type
            and row["uly"] == self.index_id
            and self.thread is None
        )
        self.inventory_index = row["uly"]

    def target(self, channel):
        return self.index_id if channel == INDEX else self.native

    def start(self, slot, session):
        _require(
            not self.closed
            and self.inventory_index == self.index_id
            and self.index_id == f"{slot.instrument.base_currency}-{slot.instrument.quote_currency}"
            and self.bound is self.scope()
            and session == self.bound.session
            and slot.reference() == self.bound.assignment.reference()
            and self.matches(slot, session)
        )
        _require(
            slot.instrument.venue_native_inst_id == self.native
            and slot.instrument.canonical_instrument_id == self.bound.instrument.canonical_id
            and slot.instrument.instrument_type == self.bound.instrument.instrument_type
        )
        if self.thread is None:
            self.bound.check_generation()
            self.instrument = slot.instrument
            self.thread = Thread(
                target=self._receive, name=f"shadow{self.number}-public", daemon=True
            )
            self.thread.start()
        _require(self.instrument == slot.instrument)
        self.check()

    def attestation(self):
        return dict(
            endpoint=EEA_PUBLIC_WS_BASE,
            generation=self.generation,
            component=self.bound.component,
            native=self.native,
            index_id=self.index_id,
            connection=self.connection,
            acknowledged=sorted(self.acks),
            failure=type(self.error).__name__ if self.error is not None else None,
        )

    def check(self):
        if self.closed or self.error is not None:
            raise ValueError(f"SLOT{self.number}_WS_DISCONNECTED") from self.error

    def _receive(self):
        sock = None
        try:
            sock = self.connect()
            with self.cv:
                if self.closed:
                    return
                self.sock = sock
            _require(sock.getstatus() == 101)
            sock.send(
                json.dumps(
                    dict(op="subscribe", args=[_arg(c, self.target(c)) for c in CHANNELS.values()])
                )
            )
            sock.settimeout(8)
            while not self.closed:
                raw = sock.recv()
                received = self.clock()
                with self.cv:
                    self._ingest(raw, received)
                    self.cv.notify_all()
        except Exception as exc:
            with self.cv:
                if not self.closed:
                    self.error = exc
                self.pair = None
                self.cv.notify_all()
        finally:
            if sock is not None:
                sock.close()

    def _ingest(self, raw, received):
        received_mono = monotonic()
        data = _decode(raw)
        arg = data.get("arg")
        _require(isinstance(arg, dict) and arg.get("channel") in CHANNELS.values())
        channel = arg["channel"]
        if "event" in data:
            connection = _ack(data, channel, self.target(channel))
            _require(channel not in self.acks and self.connection in (None, connection))
            self.connection = connection
            self.acks[channel] = (raw, received)
            return
        _require(channel in self.acks and self.acks[channel][1] <= received)
        row = _row(data, channel, self.target(channel))
        inst = self.instrument
        _require(
            (channel == INDEX and "instType" not in row)
            or (
                channel != INDEX
                and row.get("instType", inst.instrument_type if channel == BOOK else None)
                == inst.instrument_type
            )
        )
        event = _timestamp(row)
        _require(event / 1000 <= received and isfinite(received))
        if channel == BOOK:
            PaperBookV1.from_okx_v1(
                row,
                tick=_decimal(inst.tick_size, positive=True),
                lot=_decimal(inst.lot_size, positive=True),
            )
        previous = self.latest.get(channel)
        if previous:
            _require(event >= previous.event_ms and received >= previous.received)
            if event == previous.event_ms:
                _require(data == previous.payload)
                return
        push = Push(raw.encode(), data, channel, received, event, received_mono, self.generation)
        self.latest[channel] = push
        # Snapshot on Mark arrival only. A later receipt can never repair this Mark.
        for ch, history in self.history.items():
            while history and received - history[0].event_ms / 1000 > MAX_AGE[ch]:
                history.popleft()
        if channel != MARK:
            if received - event / 1000 <= MAX_AGE[channel]:
                self.history[channel].append(push)
            return
        self.pair = None
        if received - event / 1000 > MAX_AGE[MARK]:
            return
        candidate = {"mark": push}
        for name, ch in COMPANIONS.items():
            match = next(
                (
                    x
                    for x in reversed(self.history[ch])
                    if x.event_ms <= event and x.received <= received
                ),
                None,
            )
            if match is None:
                return
            candidate[name] = match
        self.pair = candidate

    def take(self, window):
        _require(window.slot == self.number)
        with self.cv:
            while True:
                self.check()
                remaining = window.remaining()
                if self.pair and self.pair["mark"].event_ms > self.last:
                    pair = self.pair
                    self.last = pair["mark"].event_ms
                    now = self.clock()
                    if any(
                        not p.received <= now <= p.event_ms / 1000 + MAX_AGE[p.path]
                        for p in pair.values()
                    ):
                        continue
                    for name, push in pair.items():
                        window.observe_event(
                            name, push.event_ms / 1000, push.received, push.received_mono
                        )
                    return pair
                if not self.cv.wait(remaining):
                    raise CaptureExpired(self.number)

    @staticmethod
    def snapshot_evidence(market):
        index = market.source_observations["index"]
        ticker = market.source_observations["ticker"]
        return dict(
            volume_contracts_24h=market.volume_contracts,
            ticker_event_ts_unix=ticker.event_ms / 1000,
            ticker_receive_ts_unix=ticker.received,
            index_price=market.index,
            index_event_ts_unix=index.event_ms / 1000,
            index_receive_ts_unix=index.received,
            ws_receipts_sha256=sha256(market.receipt_path.read_bytes()).hexdigest(),
        )

    def receipt(self, push):
        _require(push.generation == self.generation)
        ack, at = self.acks[push.path]
        return dict(
            path=push.path,
            query=_arg(push.path, self.target(push.path)),
            endpoint=push.url,
            received_at_unix=push.received,
            sha256=sha256(push.body).hexdigest(),
            ack=ack,
            ack_received=at,
            connection=self.connection,
            generation=self.generation,
            assignment=self.bound.assignment.reference(),
            component=self.bound.component,
            session=self.bound.session,
            lane=self.lane,
        )

    def close(self):
        with self.cv:
            if self.closed:
                return
            self.closed = True
            sock = self.sock
            self.cv.notify_all()
        if sock is not None and self.thread.is_alive():
            try:
                sock.abort()
            except OSError:
                pass
        if self.thread:
            self.thread.join(timeout=7)
            _require(not self.thread.is_alive())


def current_stream():
    from src.ops import shadow_slot1_ws_v1, shadow_slot4_ws_v1

    one = shadow_slot1_ws_v1.current_stream()
    four = shadow_slot4_ws_v1.current_stream()
    _require(one is None or four is None)
    return one if one is not None else four


@contextmanager
def stream_scope(stream_type, active, bound, enabled):
    if not enabled:
        yield
        return
    _require(bound is not None and current_stream() is None and bound is stream_type.scope())
    stream = stream_type(bound)
    token = active.set(stream)
    try:
        yield
    finally:
        active.reset(token)
        stream.close()


def session_slot(session):
    slots = [n for n in (1, 4) if f"slot{n}_ws_generation" in session]
    _require(len(slots) == 1)
    n = slots[0]
    _require(
        session["lane_id"] == f"LANE_{n}"
        and session[f"slot{n}_ws_generation"]
        and all(f"slot{peer}_ws_index" not in session for peer in (1, 4) if peer != n)
    )
    return n


def verify_push(receipt, raw, channel, native, session, *, lane):
    data = _decode(raw.decode())
    row = _row(data, channel, native)
    _require(
        receipt["lane"] == lane
        and lane in ("LANE_1", "LANE_4")
        and receipt["session"] == session
        and session
        and receipt["endpoint"] == EEA_PUBLIC_WS_BASE
        and receipt["path"] == channel
        and receipt["query"] == _arg(channel, native)
        and receipt["sha256"] == sha256(raw).hexdigest()
        and receipt["connection"] == _ack(_decode(receipt["ack"]), channel, native)
        and 0 < receipt["ack_received"] <= receipt["received_at_unix"]
        and _timestamp(row) / 1000 <= receipt["received_at_unix"]
        and isfinite(receipt["received_at_unix"])
    )
    return row


def verify_funding_push(root, tick, session, receipt, raw, kind):
    """Reconstruct the original subscription scope from the recorded assignment."""
    from pathlib import Path
    from src.ops.opening_funding_ws_v1 import FundingPush, scope

    facts = tick["swap_public_facts"]
    relative = Path(facts["relative_receipt"])
    sid = session["session_id"]
    ref = session["n5_assignment"]
    native = session["venue_instrument_id"]
    canonical = session["canonical_instrument_id"]
    _require(
        set(receipt) == {"source", "path", "proof", "received_at_unix", "sha256"}
        and receipt["source"] == "WEBSOCKET"
        and receipt["path"] == "funding-rate"
        and receipt["sha256"] == facts["source_sha256"]["funding"] == sha256(raw).hexdigest()
        and relative.parent.parent == Path("swap-public-facts") / sid
        and relative.name == "receipts.json"
        and session["lane_id"] == ref["lane_id"]
        and native == ref["venue_native_id"] == tick["venue_instrument_id"]
        and canonical == ref["canonical_instrument_id"] == tick["canonical_instrument_id"]
        and (kind == "SWAP" or (kind == "FUTURES" and "_UM_XPERP-" in native))
    )
    expected = scope(
        dict(
            lane=ref["lane_id"],
            session_id=sid,
            surface="SHADOW",
            authority="NONE",
            native_instrument_id=native,
            canonical_instrument_id=canonical,
            n5_source=dict(
                repository_sha=(root / "repo_sha.txt").read_text().strip(),
                selection_digest=ref["selection_digest"],
                transition_id=ref["transition_id"],
            ),
        ),
        kind,
    )
    push = FundingPush(payload=_decode(raw.decode("utf-8")), **receipt["proof"])
    _require(push.received == receipt["received_at_unix"])
    # A rejected tick can still carry valid original evidence. Its rejection
    # stays recorded. Never use today's wall clock when checking an archive.
    observed = push.known
    if facts.get("decision_blocker") != "I17_SWAP_FUNDING_OUTSIDE_WINDOW":
        observed = max(observed, tick["receive_ts_unix"])
    push.validate(expected, sid + ":" + relative.parent.name, raw, observed)


def verify_tick(root, tick, session):
    from pathlib import Path
    from src.ops.ranked_shadow_first_purchase_v1 import _read_ranked_source

    number = session_slot(session)
    sid = session["session_id"]
    native = session["venue_instrument_id"]
    facts = tick["swap_public_facts"]
    relative = Path(facts["relative_receipt"])
    _require(
        session["lane_id"] == session["n5_assignment"]["lane_id"]
        and sid
        and Path(sid).name == sid
        and (
            session["n5_assignment"].get("independent_shadow_session") == sid
            and "slot4_position_session" not in session
            if number == 1
            else session.get("slot4_position_session") == sid
            and "independent_shadow_session" not in session["n5_assignment"]
        )
        and session["mark_price_endpoint"] == tick["mark_price_endpoint"] == MARK
        and tick["venue_instrument_id"] == native
        and relative.parent.parent == Path("swap-public-facts") / sid
        and relative.name == "receipts.json"
        and ".." not in relative.parts
    )

    def read(name):
        return _read_ranked_source(root, relative.with_name(name))

    raw = read("receipts.json")
    _require(sha256(raw).hexdigest() == facts["ws_receipts_sha256"])
    receipts = json.loads(raw, object_pairs_hook=_unique)
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        swap_queries_v1,
    )

    _, contract, base, quote, _, _ = session["canonical_instrument_id"].split(":")
    kind = {"linear_dated_future": "FUTURES", "linear_perpetual": "SWAP"}[contract]
    expected = swap_queries_v1(native, f"{base}-{quote}", instrument_type=kind)
    _require(expected.keys() == receipts.keys() == facts["source_sha256"].keys())
    index_id = f"{base}-{quote}"
    _require(
        session[f"slot{number}_ws_index"] == index_id
        and tick["canonical_instrument_id"] == session["canonical_instrument_id"]
    )
    for name in expected.keys() - CHANNELS.keys():
        r = receipts[name]
        if name == "funding" and ("source" in r or "proof" in r):
            verify_funding_push(root, tick, session, r, read("funding.json"), kind)
            continue
        _require(
            (r["path"], r["query"]) == expected[name]
            and r["sha256"]
            == facts["source_sha256"][name]
            == sha256(read(name + ".json")).hexdigest()
        )
    rows = {}
    for label, channel in CHANNELS.items():
        r = receipts[label]
        _require(
            r["generation"] == session[f"slot{number}_ws_generation"]
            and r["assignment"] == session["n5_assignment"]
            and r["component"] == session["ranked_shadow_component"]
            and r["sha256"] == facts["source_sha256"][label]
        )
        rows[label] = verify_push(
            r,
            read(label + ".json"),
            channel,
            index_id if channel == INDEX else native,
            sid,
            lane=session["lane_id"],
        )
        _require(
            r["connection"] == receipts["mark"]["connection"]
            and r["received_at_unix"] <= receipts["mark"]["received_at_unix"]
            and _timestamp(rows[label]) <= _timestamp(rows["mark"])
            and receipts["mark"]["received_at_unix"] - _timestamp(rows[label]) / 1000
            <= MAX_AGE[channel]
        )
    _require(
        "instType" not in rows["index"]
        and facts["index_price"] == float(rows["index"]["idxPx"])
        and facts["index_event_ts_unix"] == _timestamp(rows["index"]) / 1000
        and facts["index_receive_ts_unix"] == receipts["index"]["received_at_unix"]
    )
    _require(
        rows["mark"]["instType"] == rows["ticker"]["instType"] == kind
        and type(facts["volume_contracts_24h"]) in (int, float)
        and facts["volume_contracts_24h"] == float(rows["ticker"]["vol24h"])
        and facts["ticker_event_ts_unix"] == _timestamp(rows["ticker"]) / 1000
        and facts["ticker_receive_ts_unix"] == receipts["ticker"]["received_at_unix"]
    )
    quote = tick["price_basis_quote"]
    _require(
        receipts["book"]["connection"] == receipts["mark"]["connection"]
        and receipts["book"]["received_at_unix"]
        == quote["acquired_at_unix"]
        <= receipts["mark"]["received_at_unix"]
        == tick["mark_receive_ts_unix"]
        and _timestamp(rows["book"]) / 1000
        == quote["event_ts_unix"]
        <= _timestamp(rows["mark"]) / 1000
        == tick["event_ts_unix"]
        and float(rows["mark"]["markPx"]) == tick["mark_px"]
        and float(rows["book"]["bids"][0][0]) == quote["bid_px"]
        and float(rows["book"]["asks"][0][0]) == quote["ask_px"]
        and quote["endpoint"] == BOOK
        and quote["body_sha256"] == receipts["book"]["sha256"]
    )
    return receipts["mark"]["connection"]


def verify_series(root, session, manifest):
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_component_v1,
    )

    number = session_slot(session)
    sid = session["session_id"]
    ref = session["n5_assignment"]
    _require(
        {"market_data_sequence.jsonl", "repo_sha.txt"} <= manifest.keys()
        and session["lane_id"] == ref["lane_id"]
        and ref["venue_native_id"] == session["venue_instrument_id"]
        and ref["canonical_instrument_id"] == session["canonical_instrument_id"]
        and session["ranked_shadow_component"]
        == ranked_shadow_component_v1(sid, (root / "repo_sha.txt").read_text().strip(), ref)
    )
    _require("network_boundary_attestation.json" in manifest)
    network = json.loads((root / "network_boundary_attestation.json").read_bytes())
    _require(all(f"shadow{peer}_ws" not in network for peer in (1, 4) if peer != number))
    att = network[f"shadow{number}_ws"]
    _require(
        att["endpoint"] == EEA_PUBLIC_WS_BASE
        and att["component"] == session["ranked_shadow_component"]
        and att["generation"] == session[f"slot{number}_ws_generation"]
        and att["native"] == session["venue_instrument_id"]
        and att["index_id"] == session[f"slot{number}_ws_index"]
    )
    previous = 0
    connection = att["connection"]
    with (root / "market_data_sequence.jsonl").open() as stream:
        for line in stream:
            tick = json.loads(line)
            current = verify_tick(root, tick, session)
            _require(
                connection == current
                and att["acknowledged"] == sorted(CHANNELS.values())
                and tick["event_ts_unix"] > previous
            )
            previous = tick["event_ts_unix"]
            connection = current
