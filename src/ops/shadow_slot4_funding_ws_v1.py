"""Public Shadow 4 funding for a bound session.

The passive probe records a comparison. The independent starter explicitly
requests continuous funding for observations. Neither mode grants authority.
"""

from contextlib import contextmanager, suppress
from contextvars import ContextVar
from hashlib import sha256
import json
import re
from threading import Event, Thread
from time import time
from uuid import uuid4

from src.ops import ranked_shadow_ws_v1 as public
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    digest_v1,
    immutable_json_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_scope_v1,
    swap_queries_v1,
)
from src.ops.shadow_slot4_funding_v1 import terms
from src.ops.shadow_slot4_market_binding_v1 import profile_digest

_ACTIVE = ContextVar("shadow4_funding_probe", default=None)


def _require(ok):
    if not ok:
        raise ValueError("SHADOW_SLOT4_FUNDING_PROOF_INVALID")


def _identity(bound):
    slot = bound.assignment
    i = slot.instrument
    session = bound.session
    digest = profile_digest(bound)
    _require(
        "funding"
        in swap_queries_v1(
            i.venue_native_inst_id,
            f"{i.base_currency}-{i.quote_currency}",
            instrument_type=i.instrument_type,
        )
    )
    return dict(
        surface="SHADOW",
        lane="LANE_4",
        session=session,
        repository_sha=bound.revision,
        component=bound.component,
        profile_sha256=digest,
        assignment=slot.reference(),
        native=i.venue_native_inst_id,
        canonical=i.canonical_instrument_id,
        kind=i.instrument_type,
        endpoint=public.EEA_PUBLIC_WS_BASE,
        channel="funding-rate",
        authority="NONE",
    )


def _ack(identity, generation, raw):
    data = public._decode(raw)
    _require(re.fullmatch("[a-f0-9]{32}", generation) and data.get("id") == generation)
    return public._ack(data, identity["channel"], identity["native"])


def _push(identity, sample, now):
    connection = _ack(identity, sample["generation"], sample["ack"])
    data = public._decode(sample["push"])
    _require(
        data.get("arg") == dict(channel=identity["channel"], instId=identity["native"])
        and data.get("connId", connection) == connection
        and "event" not in data
        and "code" not in data
        and data.get("action", "snapshot") == "snapshot"
        and isinstance(data.get("data"), list)
        and len(data["data"]) == 1
        and isinstance(data["data"][0], dict)
        and type(sample["ack_at"]) in (int, float)
        and 0 < sample["ack_at"] <= sample["push_at"]
    )
    return terms(
        data["data"][0], identity["native"], identity["kind"], sample["push_at"], now, push=True
    )


def _comparison(identity, sample, evidence, capture):
    _require(evidence.parent.name == identity["session"] and evidence.name == "evidence")
    _require(re.fullmatch("[a-f0-9]{32}", capture))
    folder = evidence.parent / "swap-public-facts" / identity["session"] / capture
    receipt = folder / "receipts.json"
    funding = folder / "funding.json"
    _require(
        all(p.resolve() == p and p.is_file() and p.stat().st_nlink == 1 for p in (receipt, funding))
    )
    raw = funding.read_bytes()
    receipts = receipt.read_bytes()
    ref = json.loads(receipts, object_pairs_hook=public._unique)["funding"]
    native = identity["native"]
    _require(
        ref["path"] == "/api/v5/public/funding-rate"
        and ref["query"] == {"instId": native}
        and ref["sha256"] == sha256(raw).hexdigest()
    )
    payload = json.loads(raw, object_pairs_hook=public._unique)
    _require(
        payload["code"] == "0" and isinstance(payload["data"], list) and len(payload["data"]) == 1
    )
    received = ref["received_at_unix"]
    ws = _push(identity, sample, received)
    rest = terms(payload["data"][0], native, identity["kind"], received, received)
    if ws[1] != rest[1]:
        status = "DIFFERENT_PERIOD"
    elif ws[0] != rest[0]:
        status = "WS_NEWER" if ws[0] > rest[0] else "GET_NEWER"
    else:
        status = "MATCH" if ws == rest else "CONFLICT"
    return dict(
        identity=identity,
        sample=sample,
        sample_sha256=digest_v1(sample),
        capture=capture,
        receipts_sha256=sha256(receipts).hexdigest(),
        funding_sha256=ref["sha256"],
        get_at=received,
        ws_ts_ms=ws[0],
        get_ts_ms=rest[0],
        status=status,
    )


def verify_comparison(bound, evidence, path):
    _require(
        path == evidence.parent / "shadow4-funding-ws.json"
        and path.resolve() == path
        and path.is_file()
        and path.stat().st_nlink == 1
    )
    bound.check_generation()
    proof = json.loads(path.read_bytes(), object_pairs_hook=public._unique)
    expected = _comparison(_identity(bound), proof["sample"], evidence, proof["capture"])
    _require(proof == expected)
    return expected["status"]


class FundingProbe:
    def __init__(self, bound, evidence):
        self.bound = bound
        self.identity = _identity(bound)
        _require(evidence.parent.name == bound.session and evidence.name == "evidence")
        self.evidence = evidence
        self.path = evidence.parent / "shadow4-funding-ws.json"
        self.closed = Event()
        self.thread = self.socket = self.sample = None
        self.status = "NO_CAPTURE"
        self.pair = None
        self.primed = False

    def _receive(self):
        try:
            self.bound.check_generation()
            _require(_identity(self.bound) == self.identity)
            if self.closed.is_set():
                return
            self.socket = sock = public._connect()
            if self.closed.is_set():
                return
            _require(sock.getstatus() == 101)
            generation = uuid4().hex
            arg = dict(channel=self.identity["channel"], instId=self.identity["native"])
            sock.send(json.dumps(dict(id=generation, op="subscribe", args=[arg])))
            sock.settimeout(20)
            ack = sock.recv()
            ack_at = time()
            _ack(self.identity, generation, ack)
            raw = sock.recv()
            now = time()
            sample = dict(generation=generation, ack=ack, ack_at=ack_at, push=raw, push_at=now)
            _push(self.identity, sample, now)
            if not self.closed.is_set():
                self.status = "NO_SUBSEQUENT_GET"
                self.sample = sample
        except Exception:
            self.status = "NO_VALID_PUSH"
        finally:
            if self.socket is not None:
                with suppress(Exception):
                    self.socket.close(timeout=1)

    def capture(self, slot, market, transport, receipt):
        if (
            self.closed.is_set()
            or self.pair is not None
            or (self.thread is not None and self.sample is None)
        ):
            return
        path = market.receipt_path
        _require(
            transport.opened
            and ranked_shadow_scope_v1() is self.bound
            and slot.lane_id == self.identity["lane"]
            and slot.prepared_slot4_session == self.bound.session
            and slot.independent_shadow_session is None
            and slot.reference() == self.identity["assignment"]
            and slot.instrument == self.bound.assignment.instrument
            and market.native_id == self.identity["native"]
            and market.canonical_id == self.identity["canonical"]
            and path.parent.parent
            == self.evidence.parent / "swap-public-facts" / self.bound.session
            and path.name == "receipts.json"
        )
        if receipt.get("source") == "WEBSOCKET" or (self.primed and self.sample is None):
            return
        if self.thread is None and not self.primed:
            self.thread = Thread(target=self._receive, daemon=True, name="shadow4-funding-sample")
            self.thread.start()
            return
        # Pin the receipt already seen by the collector, never backdate a later push.
        if (
            market.funding_rate is not None
            and self.sample["push_at"] <= receipt["received_at_unix"]
        ):
            _require(receipt["sha256"] == market.source_hashes["funding"])
            self.pair = (path.parent.name, receipt.copy())

    def close(self):
        self.closed.set()
        if self.socket is not None:
            with suppress(Exception):
                self.socket.abort()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=4)
        # Re-read and persist only after the session. No proof I/O on the decision path.
        if self.pair is not None:
            try:
                self.bound.check_generation()
                capture, receipt = self.pair
                proof = _comparison(self.identity, self.sample, self.evidence, capture)
                _require(
                    proof["funding_sha256"] == receipt["sha256"]
                    and proof["get_at"] == receipt["received_at_unix"]
                )
                # Check the on-disk position marker BEFORE the one immutable write.
                # A changed profile can keep exactly the same N5 reference.
                _require(_identity(self.bound) == self.identity)
            except Exception:
                self.status = "UNVERIFIED"
            else:
                immutable_json_v1(self.path, proof)
                self.status = "UNVERIFIED"
                self.status = verify_comparison(self.bound, self.evidence, self.path)
                return
        immutable_json_v1(self.path, dict(identity=self.identity, status=self.status))


def first_funding(bound, output, transport):
    """Only on the first authorized, ready worker. No contact while booting or replaying."""
    probe = _ACTIVE.get()
    if probe is None:
        from src.ops.independent_funding_ws_v1 import shadow_pair

        return shadow_pair(bound.assignment, output, transport, worker_ready=True)
    if probe.primed or not bound.session.startswith("scheduled-"):
        return None
    from src.ops import opening_funding_ws_v1 as stream

    _require(
        probe.bound is bound
        and ranked_shadow_scope_v1() is bound
        and transport.opened
        and output.parent == probe.evidence.parent / "swap-public-facts" / bound.session
    )
    probe.primed = True

    def guard():
        bound.check_generation()
        bound.assignment.require_current_v1(time())
        _require(transport.opened and _identity(bound) == probe.identity)

    guard()
    config = json.loads(bound.path.read_bytes())
    pair = stream.before_open(
        config, probe.identity["kind"], bound.session + ":" + output.name, output, time, guard
    )
    if pair:
        push, body = pair
        probe.sample = dict(
            ack=push.ack,
            ack_at=push.ack_at,
            generation=push.generation,
            push=body.decode(),
            push_at=push.received,
        )
        probe.status = "NO_SUBSEQUENT_GET"
    else:
        probe.status = "NO_VALID_PUSH"
    return pair


def observe_capture(slot, market, transport, receipt):
    probe = _ACTIVE.get()
    if probe is not None:
        try:
            probe.capture(slot, market, transport, receipt)
        except Exception:
            probe.status = "UNVERIFIED"
            probe.closed.set()


@contextmanager
def funding_scope(bound, evidence, enabled, *, continuous=False):
    i = bound.assignment.instrument
    if not enabled or "funding" not in swap_queries_v1(
        i.venue_native_inst_id,
        f"{i.base_currency}-{i.quote_currency}",
        instrument_type=i.instrument_type,
    ):
        yield None
        return
    _require(_ACTIVE.get() is None and ranked_shadow_scope_v1() is bound)
    if continuous and not bound.session.lower().startswith("scheduled-"):
        from src.ops.independent_funding_ws_v1 import shadow

        with shadow(bound) as feed:
            yield feed
        return
    probe = FundingProbe(bound, evidence)
    token = _ACTIVE.set(probe)
    try:
        yield probe
    finally:
        _ACTIVE.reset(token)
        with suppress(Exception):
            probe.close()
