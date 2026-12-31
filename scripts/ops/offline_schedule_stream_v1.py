"""Opt-in 08c X-Perp book and index. One bounded public connection per capture."""

from collections import deque
from decimal import Decimal
import json
import re
from threading import Condition, Thread

from scripts.ops import offline_schedule_freshness_v1 as fresh
from src.experiments import scheduled_contract_v1 as products
from src.ops import ranked_shadow_ws_v1 as public

PATH = public.EEA_PUBLIC_WS_BASE
CHANNEL = {"book": "books", "index": "index-tickers"}
NS = 1_000_000_000


def require(ok):
    fresh.require(ok, "STREAM")


def enabled(native, policy):
    return (
        policy.get("freshness", {}).get("xperp_source") in (fresh.STREAM, fresh.INDEPENDENT_STREAM)
        and products.slot(native).instrument_type == "FUTURES"
    )


def route(request):
    role, _, query = request
    if role not in CHANNEL:
        return request
    return role, PATH, dict(channel=CHANNEL[role], instId=query["instId"])


def number(value):
    require(type(value) is str and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value))
    return Decimal(value)


class Projection:
    """Consume every wire record exactly once, including updates between gates."""

    def __init__(self, native):
        self.args = {
            "book": dict(channel=CHANNEL["book"], instId=native),
            "index": dict(channel=CHANNEL["index"], instId=products.slot(native).index_id),
        }
        self.connection = None
        self.ack = set()
        self.levels = {"asks": {}, "bids": {}}
        self.seq = None
        self.events = {}
        self.pending = {}
        # A book delta must not overwrite an index sample or move its time boundary.
        self.indices = deque()
        self.last = 0

    def _book(self, action, row):
        require({"seqId", "prevSeqId", "asks", "bids"} <= row.keys())
        seq = row["seqId"]
        require(type(seq) is int and seq >= 0 and type(row["prevSeqId"]) is int)
        if self.seq is None:
            require(action == "snapshot" and row["prevSeqId"] == -1)
        else:
            require(action == "update" and row["prevSeqId"] == self.seq and seq >= self.seq)
            if seq == self.seq:
                require(row["asks"] == row["bids"] == [])
                return None
        out = dict(seqId=seq, ts=row["ts"])
        for side, levels in self.levels.items():
            items = row[side]
            require(type(items) is list and len(items) <= 400)
            seen = set()
            for item in items:
                require(type(item) is list and len(item) == 4)
                price, qty = number(item[0]), number(item[1])
                require(price > 0 and price not in seen and item[2] == "0")
                seen.add(price)
                if qty:
                    require(type(item[3]) is str and re.fullmatch("[1-9][0-9]*", item[3]))
                    levels[price] = item
                else:
                    require(action == "update")
                    levels.pop(price, None)
            prices = sorted(levels, reverse=side == "bids")
            require(prices)
            for price in prices[400:]:
                del levels[price]
            out[side] = [levels[price] for price in prices[:50]]
        require(number(out["asks"][0][0]) > number(out["bids"][0][0]))
        self.seq = seq
        return out

    def ingest(self, record, *, independent=False):
        require(type(record) is dict and set(record) == {"received", "body"})
        at, text = record["received"], record["body"]
        require(
            fresh.stamp(at) and at >= self.last and type(text) is str and 0 < len(text) <= 2_000_000
        )
        self.last = at
        msg = fresh.strict_json_v1(text.encode())
        require(
            type(msg) is dict
            and msg.get("arg") in self.args.values()
            and msg.get("code", "0") == "0"
        )
        role = "book" if msg["arg"] == self.args["book"] else "index"
        if "event" in msg:
            conn = msg.get("connId")
            require(msg["event"] == "subscribe" and role not in self.ack and "data" not in msg)
            require(type(conn) is str and conn and self.connection in (None, conn))
            self.connection = conn
            self.ack.add(role)
            return
        require(role in self.ack and type(msg.get("data")) is list and len(msg["data"]) == 1)
        row = msg["data"][0]
        require(type(row) is dict)
        event = fresh._stamp(row.get("ts"))
        require(self.events.get(role, 0) <= event <= at)
        if role == "index":
            require(event > self.events.get(role, 0))
        self.events[role] = event
        if role == "book":
            require(row.get("instId", self.args[role]["instId"]) == self.args[role]["instId"])
            row = self._book(msg.get("action"), row)
            if row is None:
                return
        else:
            require(msg.get("action", "snapshot") == "snapshot")
            require(row.get("instId") == self.args[role]["instId"] and number(row.get("idxPx")) > 0)
            if independent:
                require(len(self.indices) < 2048)
                self.indices.append((event, at, row))
                return
        self.pending[role] = (at, row)

    def _index(self, state):
        """Close the next independent event window, retaining later events for the next one."""
        prior = state.events.get("index")
        limit = None if prior is None else prior + state.gaps["index"]
        # The candidate is the latest already received in this window. If the
        # first event itself crosses the limit, surface it to the normal Gap
        # check. Never search by price, skip a gap or reuse a rejected sample.
        sample = self.indices.popleft()
        while self.indices and (limit is None or self.indices[0][0] <= limit):
            sample = self.indices.popleft()
        return sample[1:]

    def page(self, request, sent, until, take, state=None):
        role, path, query = request
        require(path == PATH and query == self.args[role] and fresh.stamp(sent) and sent < until)
        independent = state is not None and state.independent_stream
        indexed = independent and role == "index"
        # Drain only the received prefix. If the channel is empty, stop at
        # its first notification, even if another one is already queued.
        while True:
            ready = bool(self.indices) if indexed else role in self.pending
            record = take(sent if ready else until - 1, not ready)
            if record is None:
                break
            self.ingest(record, independent=independent)
        require(ready)
        at, row = self._index(state) if indexed else self.pending.pop(role)
        return dict(
            **({"wire_ns": at} if indexed else {}),
            role=role,
            path=path,
            query=query,
            sent=sent,
            received=max(sent, at),
            body=json.dumps(dict(code="0", data=[row]), sort_keys=True, separators=(",", ":")),
        )


class Replay:
    def __init__(self, native, tape):
        require(type(tape) is list and tape)
        require(all(type(r) is dict and fresh.stamp(r.get("received")) for r in tape))
        self.tape = deque(tape)
        self.projection = Projection(native)

    def take(self, bound, needed):
        if self.tape and self.tape[0]["received"] <= bound:
            return self.tape.popleft()
        require(not needed)

    def verify(self, page, request, until, state=None):
        if request[0] in CHANNEL:
            require(type(page) is dict and fresh.stamp(page.get("sent")))
            if not self.projection.last:
                require(self.tape and self.tape[0]["received"] >= page["sent"])
            expected = self.projection.page(request, page["sent"], until, self.take, state)
            require(expected == page)


class Reader:
    def __init__(self, native, tape, clock, guard, state=None):
        self.state = state
        self.projection = Projection(native)
        self.tape, self.clock, self.guard = tape, clock, guard
        self.lock = Condition()
        self.queue = deque()
        self.stopped = False
        self.error = None
        self.ws = self.worker = None

    def _read(self):
        try:
            while not self.stopped:
                body = self.ws.recv()
                with self.lock:
                    require(body and len(self.queue) < 2048)
                    self.queue.append(dict(received=self.clock(), body=body))
                    self.lock.notify()
        except Exception as exc:
            with self.lock:
                self.error = exc
                self.lock.notify()

    def take(self, bound, needed):
        while True:
            self.guard()
            with self.lock:
                if self.error:
                    raise ValueError("S4_SCHEDULE_FRESH_STREAM") from self.error
                if self.queue and self.queue[0]["received"] <= bound:
                    record = self.queue.popleft()
                    self.tape.append(record)
                    return record
                if not needed:
                    return None
                remaining = bound - self.clock()
                fresh.require(remaining > 0, "DEADLINE")
                self.lock.wait(min(remaining / NS, 0.1))

    def page(self, request, sent, until):
        fresh.require(sent < until, "DEADLINE")
        if self.ws is None:
            self.guard()
            self.ws = public.require_ws_environment()(
                PATH,
                timeout=min(3, (until - sent) / NS),
                redirect_limit=0,
                http_no_proxy=["wseea.okx.com"],
                suppress_origin=True,
            )
            self.guard()
            fresh.require(self.clock() < until, "DEADLINE")
            self.ws.send(json.dumps(dict(op="subscribe", args=list(self.projection.args.values()))))
            self.worker = Thread(target=self._read)
            self.worker.start()
        page = self.projection.page(request, sent, until, self.take, self.state)
        fresh.require(self.clock() < until, "DEADLINE")
        return page

    def close(self):
        self.stopped = True
        if self.ws is not None:
            try:
                self.ws.abort()
            except OSError:
                pass
            self.ws.shutdown()
        if self.worker is not None:
            self.worker.join(timeout=4)
            require(not self.worker.is_alive())
