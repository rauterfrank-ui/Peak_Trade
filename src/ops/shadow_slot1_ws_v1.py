"""One public mark/books5 connection per explicitly selected Shadow 1 session."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
from threading import Condition, Thread
from time import time, monotonic
from uuid import uuid4

from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import EEA_PUBLIC_WS_BASE
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _decimal,
    _timestamp,
)
from src.ops.shadow_slot1_capture_deadline_v1 import CaptureExpired
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_scope_v1,
)

MARK = "mark-price"
BOOK = "books5"
_ACTIVE = ContextVar("independent_shadow1_ws", default=None)


def _require(ok):
    if not ok:
        raise ValueError("SLOT1_WS_BINDING_INVALID")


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
        _decimal(row["markPx"], positive=True)
    return row


@dataclass(frozen=True)
class Push:
    body: bytes
    payload: dict
    path: str
    received: float
    event_ms: int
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

    _require(EEA_PUBLIC_WS_BASE == "wss://wseea.okx.com:8443/ws/v5/public")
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


class Slot1Stream:
    def __init__(self, bound, *, connect=_connect, clock=time):
        slot = bound.assignment
        _require(
            slot.global_assignment
            and slot.lane_id == "LANE_1"
            and bound.session
            and slot.independent_shadow_session == bound.session
            and slot.prepared_slot4_session is None
            and slot.instrument.venue_native_inst_id == bound.instrument.native_id
            and slot.instrument.canonical_instrument_id == bound.instrument.canonical_id
        )
        self.bound = bound
        self.native = bound.instrument.native_id
        self.generation = uuid4().hex
        self.connect, self.clock = connect, clock
        self.cv = Condition()
        self.thread = self.sock = self.error = self.connection = None
        self.closed = False
        self.acks = {}
        self.latest = {}
        self.pair = None
        self.last = 0

    def start(self, slot, session):
        _require(
            not self.closed
            and self.bound is ranked_shadow_scope_v1()
            and session == self.bound.session
            and slot.reference() == self.bound.assignment.reference()
            and slot.independent_shadow_session == session
            and slot.lane_id == "LANE_1"
            and slot.global_assignment
            and slot.prepared_slot4_session is None
        )
        _require(
            slot.instrument.venue_native_inst_id == self.native
            and slot.instrument.canonical_instrument_id == self.bound.instrument.canonical_id
            and slot.instrument.instrument_type == self.bound.instrument.instrument_type
        )
        if self.thread is None:
            self.bound.check_generation()
            self.instrument = slot.instrument
            self.thread = Thread(target=self._receive, name="shadow1-public", daemon=True)
            self.thread.start()
        _require(self.instrument == slot.instrument)
        self.check()

    def attestation(self):
        return dict(
            endpoint=EEA_PUBLIC_WS_BASE,
            generation=self.generation,
            component=self.bound.component,
            native=self.native,
            connection=self.connection,
            acknowledged=sorted(self.acks),
            failure=type(self.error).__name__ if self.error is not None else None,
        )

    def check(self):
        if self.closed or self.error is not None:
            raise ValueError("SLOT1_WS_DISCONNECTED") from self.error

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
                json.dumps(dict(op="subscribe", args=[_arg(c, self.native) for c in (MARK, BOOK)]))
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
        data = _decode(raw)
        arg = data.get("arg")
        _require(isinstance(arg, dict) and arg.get("channel") in (MARK, BOOK))
        channel = arg["channel"]
        if "event" in data:
            connection = _ack(data, channel, self.native)
            _require(channel not in self.acks and self.connection in (None, connection))
            self.connection = connection
            self.acks[channel] = (raw, received)
            return
        _require(channel in self.acks and self.acks[channel][1] <= received)
        row = _row(data, channel, self.native)
        inst = self.instrument
        _require(
            row.get("instType", inst.instrument_type if channel == BOOK else None)
            == inst.instrument_type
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
        push = Push(raw.encode(), data, channel, received, event)
        self.latest[channel] = push
        if channel == MARK and BOOK in self.latest:
            book = self.latest[BOOK]
            if book.event_ms <= event and book.received <= received:
                self.pair = {"book": book, "mark": push}

    def take(self, window):
        with self.cv:
            while True:
                self.check()
                remaining = window.remaining()
                if self.pair and self.pair["mark"].event_ms > self.last:
                    pair = self.pair
                    self.last = pair["mark"].event_ms
                    for name, push in pair.items():
                        window.observe_event(name, push.event_ms / 1000, push.received, monotonic())
                    return pair
                if not self.cv.wait(remaining):
                    raise CaptureExpired()

    def receipt(self, push):
        ack, at = self.acks[push.path]
        return dict(
            path=push.path,
            query=_arg(push.path, self.native),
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
            lane="LANE_1",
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


@contextmanager
def slot1_ws_scope(bound, enabled):
    if not enabled:
        yield
        return
    _require(_ACTIVE.get() is None and bound is ranked_shadow_scope_v1())
    stream = Slot1Stream(bound)
    token = _ACTIVE.set(stream)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
        stream.close()


def current_stream():
    return _ACTIVE.get()


def verify_push(receipt, raw, channel, native, session):
    data = _decode(raw.decode())
    row = _row(data, channel, native)
    _require(
        receipt["lane"] == "LANE_1"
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


def verify_tick(root, tick, session):
    from pathlib import Path
    from src.ops.ranked_shadow_first_purchase_v1 import _read_ranked_source

    sid = session["session_id"]
    native = session["venue_instrument_id"]
    facts = tick["swap_public_facts"]
    relative = Path(facts["relative_receipt"])
    _require(
        session["lane_id"] == "LANE_1"
        and sid
        and Path(sid).name == sid
        and session["n5_assignment"]["independent_shadow_session"] == sid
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
    for name in expected.keys() - {"mark", "book"}:
        r = receipts[name]
        _require(
            (r["path"], r["query"]) == expected[name]
            and r["sha256"]
            == facts["source_sha256"][name]
            == sha256(read(name + ".json")).hexdigest()
        )
    rows = {}
    for label, channel in (("mark", MARK), ("book", BOOK)):
        r = receipts[label]
        _require(
            r["generation"] == session["slot1_ws_generation"]
            and r["assignment"] == session["n5_assignment"]
            and r["component"] == session["ranked_shadow_component"]
            and r["sha256"] == facts["source_sha256"][label]
        )
        rows[label] = verify_push(r, read(label + ".json"), channel, native, sid)
    _require(rows["mark"]["instType"] == kind)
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

    sid = session["session_id"]
    ref = session["n5_assignment"]
    _require(
        {"market_data_sequence.jsonl", "repo_sha.txt"} <= manifest.keys()
        and session["lane_id"] == ref["lane_id"] == "LANE_1"
        and ref["independent_shadow_session"] == sid
        and ref["venue_native_id"] == session["venue_instrument_id"]
        and ref["canonical_instrument_id"] == session["canonical_instrument_id"]
        and session["ranked_shadow_component"]
        == ranked_shadow_component_v1(sid, (root / "repo_sha.txt").read_text().strip(), ref)
    )
    _require("network_boundary_attestation.json" in manifest)
    att = json.loads((root / "network_boundary_attestation.json").read_bytes())["shadow1_ws"]
    _require(
        att["endpoint"] == EEA_PUBLIC_WS_BASE
        and att["component"] == session["ranked_shadow_component"]
        and att["generation"] == session["slot1_ws_generation"]
        and att["native"] == session["venue_instrument_id"]
    )
    previous = 0
    connection = att["connection"]
    with (root / "market_data_sequence.jsonl").open() as stream:
        for line in stream:
            tick = json.loads(line)
            current = verify_tick(root, tick, session)
            _require(
                connection == current
                and att["acknowledged"] == [BOOK, MARK]
                and tick["event_ts_unix"] > previous
            )
            previous = tick["event_ts_unix"]
            connection = current
