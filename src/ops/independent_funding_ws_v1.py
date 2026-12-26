"""One session-local public subscription. Keep wire bytes and both venue and receipt clocks."""

from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import replace
from hashlib import sha256
import json
import logging
import re
from threading import Event, Lock, Thread
from time import monotonic, time
from uuid import uuid4

from src.ops import opening_funding_ws_v1 as stream
from src.ops.aws_shadow_paper_testnet_okx_europe_compatibility_contract_v0 import (
    REQUIRED_DEMO_PUBLIC_WS_HOST,
)


def require(ok):
    if not ok:
        raise ValueError("INDEPENDENT_FUNDING_SCOPE")


class DemoPush(stream.FundingPush):
    """Never represent a public Demo frame as a REST response."""

    wire_schema = "slot3.demo.funding.ws.v1"
    wire_endpoint = REQUIRED_DEMO_PUBLIC_WS_HOST
    historical_reuse = False
    request_suffix = ""

    def validate(self, expected, label, body, now):
        require(
            expected["surface"] == "TESTNET"
            and expected["lane"] == "LANE_3"
            and expected["authority"] == "NONE"
            and expected["kind"] == "FUTURES"
            and re.fullmatch("[0-9a-f]{64}", expected["registration"])
            and not expected["session"].lower().startswith("slot3-demo-scheduled-")
            and "_XPERP-" in expected["native"]
            and label.startswith(expected["session"] + ":market:")
        )
        super().validate(expected, label, body, now)


def demo_identity(registration):
    registration.validate_v1()
    require(
        registration.execution_environment == "TESTNET"
        and registration.lane_id == "LANE_3"
        and not registration.session_id.lower().startswith("slot3-demo-scheduled-")
        and "_XPERP-" in registration.native_id
    )
    return dict(
        lane="LANE_3",
        surface="TESTNET",
        authority="NONE",
        kind="FUTURES",
        session=registration.session_id,
        native=registration.native_id,
        canonical=registration.instrument_id,
        registration=registration.digest_v1(),
    )


def verify_demo(push, body, identity, acquisition, now):
    require(type(push) is DemoPush and push.schema == "slot3.demo.funding.ws.v1")
    push.validate(identity, acquisition, body, now)


class Subscription:
    """A disconnected socket cannot lend its cached frame to a later generation."""

    def __init__(self, identity, clock=time):
        self.identity = dict(identity)
        self.demo = identity["surface"] == "TESTNET"
        require(
            identity["authority"] == "NONE"
            and (
                (
                    self.demo
                    and identity["lane"] == "LANE_3"
                    and identity["kind"] == "FUTURES"
                    and not identity["session"].lower().startswith("slot3-demo-scheduled-")
                    and "_XPERP-" in identity["native"]
                    and re.fullmatch("[a-f0-9]{64}", identity["registration"])
                )
                or (
                    identity["surface"] == "SHADOW"
                    and identity["lane"] in ("LANE_1", "LANE_4")
                    and identity.get("independent") is True
                    and stream.independent_session(identity["session"])
                )
            )
        )
        self.clock = clock
        self.stop = Event()
        self.ready = Event()
        self.lock = Lock()
        self.current = None
        self.socket = None
        self.previous = None
        self.high = 0
        self.thread = None

    def start(self):
        require(self.thread is None and not self.stop.is_set())
        stream.public.require_ws_environment()
        self.thread = Thread(
            target=self._serve, daemon=True, name="funding-" + self.identity["lane"]
        )
        self.thread.start()

    def close(self):
        self.stop.set()
        with self.lock:
            self.current = None
            sock = self.socket
        if sock is not None:
            with suppress(Exception):
                sock.abort()
        if self.thread is not None:
            self.thread.join(timeout=4)

    def _serve(self):
        from websocket import WebSocketException
        from src.ops.slot3_demo_mark_stream_v1 import open_demo_public_socket_v1

        delay = 1
        while not self.stop.is_set():
            sock = None
            try:
                connect = open_demo_public_socket_v1 if self.demo else stream.public._connect
                while not self.stop.is_set():
                    sock = connect()
                    with self.lock:
                        self.previous, self.socket = self.socket, sock
                        if self.stop.is_set():
                            return
                    if not self._receive(sock):
                        return
                    delay = 1
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                OverflowError,
                WebSocketException,
            ) as exc:
                if not self.stop.is_set():
                    logging.getLogger(__name__).warning(
                        "Funding socket %s closed (%s)", self.identity["lane"], type(exc).__name__
                    )
            finally:
                with self.lock:
                    self.socket = self.current = None
                self.ready.set()
                for opened in (self.previous, sock):
                    if opened is not None:
                        with suppress(Exception):
                            opened.close(timeout=0.25)
                self.previous = None
            if self.stop.wait(delay):
                break
            delay = min(30, delay * 2)

    @staticmethod
    def _notice(raw):
        require(type(raw) is str and 0 < len(raw) <= 65536)
        data = json.loads(raw, object_pairs_hook=stream.public._unique)
        require(isinstance(data, dict))
        return (
            data.get("event") == "notice"
            and data.get("code") == "64010"
            and "arg" not in data
            and "data" not in data
        )

    def _receive(self, sock):
        from websocket import WebSocketTimeoutException

        require(sock.getstatus() == 101)
        native = self.identity["native"]
        generation = uuid4().hex
        arg = dict(channel=stream.CHANNEL, instId=native)
        sock.settimeout(3)
        sock.send(json.dumps(dict(id=generation, op="subscribe", args=[arg])))
        ack = sock.recv()
        if self.demo and self._notice(ack):
            ack = sock.recv()
        at = self.clock()
        data = stream.public._decode(ack)
        require(data.get("id") == generation and "code" not in data)
        stream.public._ack(data, stream.CHANNEL, native)
        last = last_event = monotonic()
        ping = False
        first = True
        while not self.stop.is_set():
            # A quiet channel can outlast the 15 s receipt limit. Renew in the
            # background before the next five-second market window loses cover.
            if not self.demo and not first and monotonic() - last_event >= 8:
                return True
            if monotonic() - last_event > (4 if first and not self.demo else 120):
                raise TimeoutError("FUNDING_STREAM_IDLE")
            try:
                raw = sock.recv()
            except WebSocketTimeoutException:
                if monotonic() - last > 26:
                    raise
                if monotonic() - last > 19 and not ping:
                    sock.send("ping")
                    ping = True
                continue
            received = self.clock()
            last = monotonic()
            ping = False
            if raw == "pong" or (self.demo and self._notice(raw)):
                continue
            payload = stream.public._decode(raw)
            body = raw.encode()
            label = self.identity["session"] + ":market:pending"
            cls = DemoPush if self.demo else stream.FundingPush
            push = cls(
                cls.wire_schema,
                cls.wire_endpoint,
                self.identity,
                label + cls.request_suffix,
                generation,
                ack,
                at,
                received,
                self.clock(),
                stream._utc(received),
                sha256(body).hexdigest(),
                payload,
            )
            push.validate(self.identity, label, body, self.clock())
            last_event = monotonic()
            stamp = int(payload["data"][0]["ts"])
            with self.lock:
                # Equal venue time is only a reconfirmation on a new, acknowledged
                # socket. Never re-date cached bytes or accept a conflicting quote.
                require(
                    stamp > self.high
                    or (
                        not self.demo
                        and first
                        and self.previous is not None
                        and self.current is not None
                        and stamp == self.high
                        and push.generation != self.current[0].generation
                        and push.ack_at >= self.current[0].received
                        and body == self.current[1]
                    )
                )
                if self.stop.is_set():
                    return
                self.high = stamp
                self.current = push, body
            self.ready.set()
            if first and not self.demo:
                sock.settimeout(1)
                if self.previous is not None:
                    with suppress(Exception):
                        self.previous.close(timeout=0.25)
                    self.previous = None
            first = False

    def take(self, identity, label):
        require(identity == self.identity)
        with self.lock:
            if not self.current or self.stop.is_set():
                return None
            push, body = self.current
            now = self.clock()
            if not push.covers_quote_window(now):
                return None
            push = replace(push, pretrade_decision_id=label + push.request_suffix)
            push.validate(identity, label, body, now)
            return push, body


_shadow = ContextVar("independent_shadow_funding", default=None)


@contextmanager
def shadow(bound):
    require(_shadow.get() is None)
    bound.check_generation()
    identity = stream.scope(
        json.loads(bound.path.read_bytes()), bound.assignment.instrument.instrument_type
    )
    require(
        identity["session"] == bound.session
        and identity["revision"] == bound.revision
        and identity["lane"] == bound.assignment.lane_id
        and identity["native"] == bound.instrument.native_id
        and identity["canonical"] == bound.instrument.canonical_id
        and (
            bound.assignment.independent_shadow_session
            if identity["lane"] == "LANE_1"
            else bound.assignment.prepared_slot4_session
        )
        == bound.session
    )
    feed = Subscription(identity)
    token = _shadow.set((bound, feed))
    try:
        # Slot 4 must not contact the venue until its worker is ready.
        if identity["lane"] == "LANE_1":
            feed.start()
            feed.ready.wait(3)
        yield feed
    finally:
        _shadow.reset(token)
        feed.close()


def shadow_pair(slot, output, transport, *, worker_ready=False):
    state = _shadow.get()
    if state is None:
        return None
    bound, feed = state
    require(
        transport.opened
        and slot.reference() == bound.assignment.reference()
        and slot.instrument == bound.assignment.instrument
        and output.parent.name == bound.session
    )
    if feed.thread is None:
        require(worker_ready and slot.lane_id == "LANE_4")
        bound.check_generation()
        feed.start()
        feed.ready.wait(3)
        bound.check_generation()
    # Worker readiness primes the subscription only. Select the current
    # generation at the funding query, after any preceding network requests.
    if worker_ready:
        return None
    return feed.take(feed.identity, bound.session + ":" + output.name)
