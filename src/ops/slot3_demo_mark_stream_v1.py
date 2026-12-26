"""Public Demo mark and book intake for a bound, occupied LANE_3 session."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from importlib.util import find_spec
import sqlite3
from threading import Condition, Event, Thread
import time

from src.ops.aws_shadow_paper_testnet_okx_europe_compatibility_contract_v0 import (
    REQUIRED_DEMO_PUBLIC_WS_HOST,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)


@dataclass(frozen=True)
class DemoPushV1:
    body: str
    digest: str
    row: dict
    received: float
    monotonic_ns: int
    generation: int
    process_clock: str | None = None

    @property
    def event(self):
        return int(self.row["ts"]) / 1000


@dataclass(frozen=True)
class DemoQuoteV1:
    mark: DemoPushV1
    book: DemoPushV1

    def validate_v1(self, now):
        for push, classify in (
            (self.mark, classify_live_mark_price_freshness_v1),
            (self.book, classify_live_best_bid_ask_freshness_v1),
        ):
            for age in (push.received - push.event, now - push.received, now - push.event):
                verdict = classify(age_seconds=age)
                if not verdict.publishable:
                    raise ValueError("SLOT3_PUSH_" + verdict.reason)
        if (
            self.book.generation != self.mark.generation
            or self.book.received > self.mark.received
            or self.book.event > self.mark.event
        ):
            raise ValueError("SLOT3_PUSH_BOOK_GENERATION_MISMATCH")


def open_demo_public_socket_v1():
    from websocket import create_connection

    return create_connection(
        REQUIRED_DEMO_PUBLIC_WS_HOST,
        timeout=2,
        redirect_limit=0,
        http_no_proxy=["wseeapap.okx.com"],
    )


class Slot3DemoMarkStreamV1:
    """One reader. Ingress order pairs each mark with an already known book."""

    def __init__(
        self,
        *,
        bound,
        registration,
        root,
        clock=time.time,
        connect=open_demo_public_socket_v1,
        capacity=256,
    ):
        if (
            registration.execution_environment,
            registration.lane_id,
            registration.native_id,
            registration.instrument_id,
        ) != ("TESTNET", "LANE_3", bound.venue_native_id, bound.instrument_id):
            raise ValueError("SLOT3_PUSH_SCOPE_MISMATCH")
        self.native = bound.venue_native_id
        self.selection_digest = bound.selection_integrity_digest
        self.registration = registration
        self.root = root / "slot3-observations" / "stream"
        self.clock = clock
        self.process_clock = None
        self.connect = connect
        self.capacity = capacity
        self.closed = Event()
        self.ready = Condition()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.root / "inbox.sqlite3", check_same_thread=False, isolation_level=None
        )
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS binding (id INTEGER PRIMARY KEY CHECK(id=1), digest TEXT NOT NULL)"
        )
        self.db.execute("INSERT OR IGNORE INTO binding VALUES (1,?)", (registration.digest_v1(),))
        if self.db.execute("SELECT digest FROM binding").fetchone()[0] != registration.digest_v1():
            self.db.close()
            raise ValueError("SLOT3_PUSH_REGISTRATION_MISMATCH")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS marks (id INTEGER PRIMARY KEY, generation INTEGER NOT NULL, quote TEXT NOT NULL, status TEXT)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS contexts (digest TEXT PRIMARY KEY, observed REAL NOT NULL, packet TEXT NOT NULL)"
        )
        self.pending = self.db.execute(
            "SELECT COUNT(*) FROM marks WHERE status IS NULL"
        ).fetchone()[0]
        self.inflight = None
        last = self.db.execute(
            "SELECT generation,quote FROM marks ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.last_mark = None
        if last:
            mark = json.loads(last[1])["mark"]["row"]
            self.last_mark = (int(mark["ts"]), float(mark["markPx"]))
        self.prices_at_last_time = set()
        if self.last_mark:
            for (stored,) in self.db.execute("SELECT quote FROM marks ORDER BY id DESC"):
                prior = json.loads(stored)["mark"]["row"]
                if int(prior["ts"]) != self.last_mark[0]:
                    break
                self.prices_at_last_time.add(float(prior["markPx"]))
        self.overlap = None
        self.book = None
        self.generation = last[0] if last else 0
        self.fault = None
        self.thread = None
        self.socket = None
        self.ack = set()

    def save_context_v1(self, observation, rows, originals, producer):
        from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

        for key, row in rows.items():
            raw = originals[key]
            if (
                sha256(raw).hexdigest() != row.body_sha256
                or json.loads(raw) != row.payload
                or row.pretrade_decision_id != observation.cycle_id
            ):
                raise ValueError("SLOT3_PUSH_CONTEXT_SOURCE_MISMATCH")
        packet = dict(
            registration=self.registration.digest_v1(),
            observation=asdict(observation),
            rows={k: asdict(v) for k, v in rows.items()},
            originals={k: v.hex() for k, v in originals.items()},
            history=producer.history.to_persistence_dict_v1(),
        )
        key = canonical_digest_v1(packet)
        with self.ready:
            self.db.execute(
                "INSERT OR IGNORE INTO contexts VALUES(?,?,?)",
                (key, observation.observed_unix, json.dumps(packet, allow_nan=False)),
            )
        return key

    def restore_context_v1(self, received):
        from src.ops.btc_demo_offline_trading_host_v1 import BtcDemoMarketObservationV1
        from src.ops.btc_demo_runtime_v1 import _replay_verified_demo_g17_window_v1
        from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
        from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
            FreshPretradeGetTransportResultV1,
        )
        from trading.master_v2.canonical_volatility_runtime_mark_history_v1 import (
            CanonicalVolatilityRuntimeMarkHistoryHostV1,
        )

        with self.ready:
            found = self.db.execute(
                "SELECT digest,packet FROM contexts WHERE observed<=? ORDER BY observed DESC,rowid DESC LIMIT 1",
                (received,),
            ).fetchone()
        if found is None:
            raise ValueError("SLOT3_PUSH_CONTEXT_NOT_YET_KNOWN")
        key, raw = found
        packet = json.loads(raw)
        if (
            canonical_digest_v1(packet) != key
            or packet["registration"] != self.registration.digest_v1()
        ):
            raise ValueError("SLOT3_PUSH_RETAINED_CONTEXT_MISMATCH")
        obs = BtcDemoMarketObservationV1(**packet["observation"])
        rows = {}
        for k, v in packet["rows"].items():
            if k == "funding" and v.get("schema") == "slot3.demo.funding.ws.v1":
                from src.ops.independent_funding_ws_v1 import DemoPush, demo_identity, verify_demo

                rows[k] = DemoPush(**v)
                verify_demo(
                    rows[k],
                    bytes.fromhex(packet["originals"][k]),
                    demo_identity(self.registration),
                    obs.cycle_id,
                    obs.observed_unix,
                )
            else:
                rows[k] = FreshPretradeGetTransportResultV1(**v)
        history = CanonicalVolatilityRuntimeMarkHistoryHostV1.from_persistence_dict_v1(
            packet["history"]
        )
        if history.venue_instrument_id != self.native or obs.observed_unix > received:
            raise ValueError("SLOT3_PUSH_RETAINED_CONTEXT_IDENTITY")
        producer = _replay_verified_demo_g17_window_v1(history, rows["g17"])
        return obs, rows, producer

    def _notice(self, status, *, raw_frame=None, **fields):
        from uuid import uuid4
        from src.ops.btc_demo_bounded_host_v1 import atomic_write_json
        from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

        if raw_frame is not None:
            raw = raw_frame if isinstance(raw_frame, bytes) else raw_frame.encode()
            source = sha256(raw).hexdigest()
            immutable_json_v1(
                self.root / "rejections" / (source + ".json"),
                dict(endpoint=REQUIRED_DEMO_PUBLIC_WS_HOST, original_hex=raw.hex()),
            )
            fields["source_sha256"] = source
        row = dict(
            session=self.registration.session_id,
            registration_digest=self.registration.digest_v1(),
            lane="LANE_3",
            environment="TESTNET",
            instrument=self.native,
            selection_digest=self.selection_digest,
            generation=self.generation,
            observed_unix=self.clock(),
            status=status,
            **fields,
        )
        immutable_json_v1(self.root / "events" / (uuid4().hex + ".json"), row)
        atomic_write_json(
            path=self.root / "latest-notice.json",
            payload={"body": row, "sha256": canonical_digest_v1(row)},
        )

    def connect_generation_v1(self):
        with self.ready:
            self.generation += 1
            self.overlap = self.last_mark
            self.ack.clear()
            self.book = None
            self._notice("CONNECTED")

    def accept_frame_v1(self, raw):
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        received, mono = self.clock(), time.monotonic_ns()
        message = json.loads(raw)
        if (
            isinstance(message, dict)
            and message.get("event") == "notice"
            and message.get("code") == "64010"
            and "arg" not in message
            and "data" not in message
        ):
            self._notice("OKX_PORT_RETIREMENT_NOTICE", raw_frame=raw, code="64010")
            return
        if not isinstance(message, dict) or not isinstance(message.get("arg"), dict):
            raise ValueError("SLOT3_PUSH_FRAME_SHAPE")
        arg = message["arg"]
        channel = arg.get("channel")
        if channel not in {"mark-price", "books5"} or arg.get("instId") != self.native:
            raise ValueError("SLOT3_PUSH_CHANNEL_OR_INSTRUMENT_MISMATCH")
        with self.ready:
            if message.get("event") == "subscribe":
                self.ack.add(channel)
                return
            rows = message.get("data")
            if channel not in self.ack or not isinstance(rows, list) or not rows:
                raise ValueError("SLOT3_PUSH_UNCONFIRMED_FRAME")
            digest = sha256(raw.encode()).hexdigest()
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or not isinstance(row.get("ts"), str)
                    or not row["ts"].isdigit()
                    or int(row["ts"]) <= 0
                ):
                    raise ValueError("SLOT3_PUSH_INVALID_TIMESTAMP")
                push = DemoPushV1(
                    raw, digest, row, received, mono, self.generation, self.process_clock
                )
                if channel == "books5":
                    if row.get("instId", self.native) != self.native:
                        raise ValueError("SLOT3_PUSH_FOREIGN_BOOK")
                    bid, ask = float(row["bids"][0][0]), float(row["asks"][0][0])
                    bid_size, ask_size = float(row["bids"][0][1]), float(row["asks"][0][1])
                    if not (
                        all(math.isfinite(x) and x > 0 for x in (ask, bid, bid_size, ask_size))
                        and bid <= ask
                    ):
                        raise ValueError("SLOT3_PUSH_INVALID_BOOK")
                    if self.book is None or push.event >= self.book.event:
                        self.book = push
                    continue
                if (
                    row.get("instId") != self.native
                    or row.get("instType") != "FUTURES"
                    or not math.isfinite(float(row["markPx"]))
                    or float(row["markPx"]) <= 0
                ):
                    raise ValueError("SLOT3_PUSH_INVALID_MARK")
                identity = (int(row["ts"]), float(row["markPx"]))
                if self.overlap is not None:
                    if identity == self.overlap:
                        self.overlap = None
                        self._notice("RECONNECTED_AT_PRIOR_MARK", event=push.event)
                        continue
                    if identity[0] >= self.overlap[0]:
                        raise ValueError("SLOT3_PUSH_RECONNECT_GAP")
                    self._notice("RECONNECT_OLDER_MARK", event=push.event, raw_frame=raw)
                    continue
                duplicate = (
                    self.last_mark is not None
                    and identity[0] == self.last_mark[0]
                    and identity[1] in self.prices_at_last_time
                )
                if self.last_mark is not None and (duplicate or identity[0] < self.last_mark[0]):
                    self._notice(
                        "DUPLICATE" if duplicate else "OUT_OF_ORDER",
                        event=push.event,
                        mark_sha256=digest,
                        raw_frame=raw,
                    )
                    continue
                if self.book is None:
                    self._notice(
                        "MARK_WITHOUT_BOOK", event=push.event, mark_sha256=digest, raw_frame=raw
                    )
                    continue
                if self.pending >= self.capacity:
                    self.fault = "SLOT3_PUSH_BACKLOG_GAP"
                    self._notice(
                        self.fault,
                        pending=self.pending,
                        event=push.event,
                        mark_sha256=digest,
                        raw_frame=raw,
                    )
                    self.ready.notify_all()
                    raise ValueError(self.fault)
                quote = DemoQuoteV1(push, self.book)
                self.db.execute(
                    "INSERT INTO marks(generation,quote) VALUES(?,?)",
                    (self.generation, json.dumps(asdict(quote), allow_nan=False)),
                )
                if self.last_mark is None or self.last_mark[0] != identity[0]:
                    self.prices_at_last_time.clear()
                self.prices_at_last_time.add(identity[1])
                self.last_mark = identity
                self.pending += 1
                self.ready.notify_all()

    def start_v1(self):
        if self.thread is None:
            if find_spec("websocket") is None:
                raise ValueError("SLOT3_DEMO_WEBSOCKET_DEPENDENCY_REQUIRED")
            self.thread = Thread(target=self._receive, name="slot3-demo-public-marks", daemon=True)
            self.thread.start()

    def _receive(self):
        from websocket import WebSocketException, WebSocketTimeoutException

        for attempt in range(4):
            if self.closed.is_set():
                return
            sock = None
            raw = None
            retry = False
            try:
                sock = self.connect()
                self.socket = sock
                self.connect_generation_v1()
                sock.send(
                    json.dumps(
                        dict(
                            op="subscribe",
                            args=[
                                dict(channel=ch, instId=self.native)
                                for ch in ("books5", "mark-price")
                            ],
                        )
                    )
                )
                sock.settimeout(20)
                while not self.closed.is_set():
                    try:
                        raw = sock.recv()
                    except WebSocketTimeoutException:
                        sock.send("ping")
                        sock.settimeout(5)
                        raw = sock.recv()
                        sock.settimeout(20)
                    if raw == "pong":
                        continue
                    if not raw:
                        raise OSError("SLOT3_PUSH_CONNECTION_CLOSED")
                    self.accept_frame_v1(raw)
            except (OSError, WebSocketException):
                retry = attempt < 3 and not self.closed.is_set()
                if not self.closed.is_set():
                    self._notice("CONNECTION_LOST", pending=self.pending, attempt=attempt + 1)
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                OverflowError,
                sqlite3.Error,
            ) as exc:
                with self.ready:
                    self.fault = str(exc)
                    self._notice("STREAM_SUSPENDED", reason=self.fault, raw_frame=raw)
                    self.ready.notify_all()
                return
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except (OSError, WebSocketException):
                        pass
                self.socket = None
            if not retry:
                break
            self.closed.wait(2**attempt)
        if not self.closed.is_set():
            with self.ready:
                self.fault = "SLOT3_PUSH_DISCONNECTED"
                self.ready.notify_all()

    def next_v1(self, timeout):
        with self.ready:
            self.ready.wait_for(
                lambda: self.pending or self.fault or self.closed.is_set(), timeout=timeout
            )
            if self.fault:
                raise ValueError(self.fault)
            if not self.pending:
                return None
            self.inflight, body = self.db.execute(
                "SELECT id,quote FROM marks WHERE status IS NULL ORDER BY id LIMIT 1"
            ).fetchone()
            data = json.loads(body)
            pushes = []
            for key in ("mark", "book"):
                push = DemoPushV1(**data[key])
                if (
                    sha256(push.body.encode()).hexdigest() != push.digest
                    or push.row not in json.loads(push.body)["data"]
                ):
                    raise ValueError("SLOT3_PUSH_RETAINED_FRAME_MISMATCH")
                pushes.append(push)
            return DemoQuoteV1(*pushes)

    def complete_v1(self, status) -> bool:
        """Return whether another push is ready after committing this exact row."""
        with self.ready:
            if self.inflight is None:
                return False
            updated = self.db.execute(
                "UPDATE marks SET status=? WHERE id=? AND status IS NULL",
                (status, self.inflight),
            )
            if updated.rowcount != 1:
                raise ValueError("SLOT3_PUSH_COMPLETION_UNPROVEN")
            self.inflight = None
            self.pending -= 1
            return self.pending > 0 and not self.fault and not self.closed.is_set()

    def retain_v1(self, quote):
        for p in (quote.book, quote.mark):
            path = self.root / "sources" / (p.digest + ".json")
            immutable_json_v1(path, dict(endpoint=REQUIRED_DEMO_PUBLIC_WS_HOST, raw=p.body))
        return dict(
            mark_sha256=quote.mark.digest,
            book_sha256=quote.book.digest,
            event=quote.mark.event,
            received=quote.mark.received,
            received_mono_ns=quote.mark.monotonic_ns,
            generation=quote.mark.generation,
            pending_count=self.pending,
            **(
                {"received_process_clock": quote.mark.process_clock}
                if quote.mark.process_clock
                else {}
            ),
        )

    def close(self):
        self.closed.set()
        with self.ready:
            self.ready.notify_all()
        sock = self.socket
        if sock is not None:
            sock.close()
        if self.thread is not None:
            self.thread.join(timeout=4)
            if self.thread.is_alive():
                raise RuntimeError("SLOT3_PUSH_READER_STILL_ACTIVE")
        self.db.close()


def bind_quote_v1(quote, context, *, now):
    """Project the original Demo push for Core while keeping source hashes and clocks."""
    from dataclasses import replace
    from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
        acquisition_age_seconds_v1,
    )

    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

    observation, rows, producer = context
    quote.validate_v1(now)
    received = quote.mark.received
    if observation.observed_unix > received:
        raise ValueError("SLOT3_PUSH_CONTEXT_NOT_YET_KNOWN")
    for name in (
        "index",
        "candles",
        "g17",
        "ticker",
        "interest",
        "delivery_contract" if "delivery_contract" in rows else "funding",
    ):
        acquisition_age_seconds_v1(
            acquired_at_utc=rows[name].acquired_at_utc,
            now_utc=datetime.fromtimestamp(now, timezone.utc).isoformat(),
        )
    from src.ops.independent_funding_ws_v1 import DemoPush

    if isinstance(rows.get("funding"), DemoPush) and now > rows["funding"].deadline:
        raise ValueError("SLOT3_PUSH_FUNDING_EXPIRED")
    minute = int(quote.mark.event // 60) * 60000
    for name, flag in (("candles", 8), ("g17", 5)):
        closed = [int(row[0]) for row in rows[name].payload["data"] if row[flag] == "1"]
        if not closed or max(closed) != minute - 60000:
            raise ValueError("SLOT3_PUSH_CONTEXT_MINUTE_MISMATCH")
    index = rows["index"].payload["data"][0]
    if not classify_live_mark_price_freshness_v1(
        age_seconds=now - int(index["ts"]) / 1000
    ).publishable:
        raise ValueError("SLOT3_PUSH_INDEX_STALE")
    row = quote.mark.row
    # Retain frame identity in the canonical payload that the N1 scope owner hashes.
    payload = dict(
        code="0",
        data=[dict(row)],
        slot3_demo_ws=dict(endpoint=REQUIRED_DEMO_PUBLIC_WS_HOST, source_sha256=quote.mark.digest),
    )
    return replace(
        observation,
        cycle_id=observation.cycle_id + ":ws:" + quote.mark.digest + ":" + canonical_digest_v1(row),
        observed_unix=now,
        mark_price_payload=payload,
        mark_acquired_at_utc=datetime.fromtimestamp(received, timezone.utc).isoformat(),
        bid_px=float(quote.book.row["bids"][0][0]),
        ask_px=float(quote.book.row["asks"][0][0]),
    ), producer
