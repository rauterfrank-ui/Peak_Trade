"""Public Paper 5 funding. Validated session pushes and independent REST fallback."""

from contextlib import closing, contextmanager, suppress
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from queue import Empty, Full, Queue
import re
import sqlite3
from threading import Event, Lock, Thread
from time import monotonic, time_ns
from uuid import uuid4

from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require
from scripts.ops.scheduled_test_slots_v1.slot5_window import slot5_run_id
from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
    FundingGet,
    Slot5FundingReader,
    Slot5FundingSelection,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    IndependentSlot5PaperV1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    canonical_bytes_v1,
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

ENDPOINT = "wss://wseea.okx.com/ws/v5/public"
CHANNEL = "funding-rate"
RECEIVER = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
NS = 1_000_000_000


def _connect():
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_no_okx_credentials_in_env_v1,
        assert_proxy_policy_fail_closed_v1,
    )
    from src.ops.canonical_runtime_environment_contract_v1.preflight_v1 import (
        assert_http_client_proxy_env_clean_v1,
    )
    from websocket import create_connection

    require(
        not assert_no_okx_credentials_in_env_v1() and not assert_proxy_policy_fail_closed_v1(),
        "SLOT5_WS_ENVIRONMENT",
    )
    assert_http_client_proxy_env_clean_v1()
    return create_connection(
        ENDPOINT, timeout=2, redirect_limit=0, http_no_proxy=["wseea.okx.com"], suppress_origin=True
    )


def _unique(items):
    result = dict(items)
    require(len(result) == len(items), "SLOT5_WS_DUPLICATE_FIELD")
    return result


def _decode(raw):
    require(type(raw) is str and 0 < len(raw) <= 16384, "SLOT5_WS_FRAME")
    value = json.loads(raw, object_pairs_hook=_unique)
    require(type(value) is dict, "SLOT5_WS_OBJECT")
    return value


def _scope(root, config, slot, phase):
    """No discovery, new selection, or implicit permission via a session name."""
    from src.ops.ranked_slot_run_source_v1 import _global_paper_slot

    from src.ops.opening_funding_ws_v1 import independent_paper, independent_profile

    if independent_paper(root, config):
        independent_profile(root, config, slot, phase)
        return dict(_identity(root, config, slot, phase, None), independent=True)
    run_id = slot5_run_id(root.name)
    source = config["n5_source"]
    require(
        run_id
        and root.resolve() == root
        and root.parent == RECEIVER
        and phase in ("prepare", "run", "resume")
        and config["authority"] == "NONE"
        and config["surface"] == "PAPER_EXCHANGE"
        and config["lane"] == slot.lane_id == "LANE_5"
        and not slot.delivery_future
        and slot.instrument_type in ("SWAP", "FUTURES")
        and config["session_id"] == root.name
        and config["native_instrument_id"] == slot.native_id
        and config["canonical_instrument_id"] == slot.instrument_id
        and re.fullmatch(r"[A-Z0-9][A-Z0-9_-]+", slot.native_id)
        and config.get("independent_slot5_session") == root.name
        and isinstance(slot, IndependentSlot5PaperV1)
        and _global_paper_slot(config, slot.instrument_id, slot.native_id) == slot
        and "slot2_prepared_funding_v1" not in config.get("paper_account_opening", {}),
        "SLOT5_WS_SCOPE",
    )
    from scripts.ops.scheduled_test_slots_v1.host import SCOPE

    db = root.parent / "jobs.sqlite"
    require(db.resolve(strict=True) == db and db.stat().st_nlink == 1, "SLOT5_WS_JOURNAL")
    state = "PREPARING" if phase == "prepare" else "STARTING"
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        conn.execute("BEGIN")
        require(conn.execute("SELECT COUNT(*) FROM host").fetchone()[0] == 1, "SLOT5_WS_JOURNAL")
        row = conn.execute(
            """SELECT jobs.binding, runs.source, runs.first_attempt FROM jobs
                   JOIN runs ON runs.id=jobs.run CROSS JOIN host
                   WHERE host.root=? AND run=? AND slot=5 AND state=? AND session=?
                   AND surface='PAPER_EXCHANGE' AND seconds=?""",
            (str(root.parent), run_id, state, root.name, DURATION),
        ).fetchone()
    require(row, "SLOT5_WS_JOB")
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    record, identity, attempt = row
    binding = json.loads(record)
    run = Run(run_id, source["repository_sha"], json.loads(identity)[-1], attempt)
    original = binding["config"]
    require(
        attempt >= 1
        and identity == run.identity()
        and binding["scope"] == SCOPE
        and all(config.get(k) == v for k, v in original.items())
        and original["n5_source"] == source
        and (
            original == config
            if phase == "prepare"
            else binding["profile_digest"] == canonical_digest_v1(config)
            and "slot5_prepared_funding_v1" in config["paper_account_opening"]
        ),
        "SLOT5_WS_PROFILE",
    )
    return _identity(root, config, slot, phase, run_id)


def _identity(root, config, slot, phase, run_id):
    source = config["n5_source"]
    return dict(
        schema="paper5.funding_hint.v1",
        authority="NONE",
        purpose="AUTHORIZED_RETRY_TIMING" if phase == "prepare" else "REGULAR_GET_COMPARISON",
        surface="PAPER_EXCHANGE",
        lane="LANE_5",
        session=root.name,
        run_id=run_id,
        phase=phase,
        revision=source["repository_sha"],
        duration_seconds=DURATION,
        transition=source["transition_id"],
        selection=source["selection_id"],
        selection_digest=source["selection_digest"],
        native=slot.native_id,
        canonical=slot.instrument_id,
        kind=slot.instrument_type,
        quote=slot.quote_currency,
        settlement=slot.settlement_currency,
        config_digest=canonical_digest_v1(config),
        endpoint=ENDPOINT,
        channel=CHANNEL,
    )


def _hint(raw, arg, kind, received):
    message = _decode(raw)
    require(
        message.get("arg") == arg
        and "event" not in message
        and message.get("action", "snapshot") == "snapshot"
        and "code" not in message
        and type(message.get("data")) is list
        and len(message["data"]) == 1,
        "SLOT5_WS_ENVELOPE",
    )
    row = message["data"][0]
    require(
        type(row) is dict
        and row.get("instId") == arg["instId"]
        and row.get("instType") == kind
        and row.get("method") == "current_period",
        "SLOT5_WS_INSTRUMENT",
    )

    def millis(key):
        value = row.get(key)
        require(isinstance(value, str) and re.fullmatch("[0-9]{13}", value), "SLOT5_WS_TIME")
        return int(value)

    def rate(key):
        value = row.get(key)
        require(
            isinstance(value, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value),
            "SLOT5_WS_RATE",
        )
        return Decimal(value)

    prev, stamp, due, nxt = map(millis, ("prevFundingTime", "ts", "fundingTime", "nextFundingTime"))
    floor, current, cap = map(rate, ("minFundingRate", "fundingRate", "maxFundingRate"))
    require(
        prev <= stamp < due < nxt
        and stamp * 1_000_000 <= received < due * 1_000_000
        and floor <= min(current, 0) <= max(current, 0) <= cap,
        "SLOT5_WS_TERMS",
    )
    return stamp, min((stamp + 180000) * 1_000_000, received + 15 * NS, due * 1_000_000 - 1)


def _save(path, value):
    require(path.resolve() == path and not path.is_symlink(), "SLOT5_WS_REDIRECT")
    immutable_json_v1(path, value)
    raw = canonical_bytes_v1(value)
    require(
        path.is_file() and path.stat().st_nlink == 1 and path.read_bytes() == raw,
        "SLOT5_WS_READBACK",
    )
    return sha256(raw).hexdigest()


def _verify_hint(folder, scope, hint, used):
    """Replay the exact acknowledgement and event before attributing a GET."""

    def read(name, digest):
        path = folder / name
        require(
            path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1,
            "SLOT5_WS_READBACK_PATH",
        )
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest, "SLOT5_WS_DIGEST")
        value = json.loads(raw)
        require(canonical_bytes_v1(value) == raw, "SLOT5_WS_CANONICAL")
        return value

    sub = read("subscription.json", hint["subscription"])
    require(type(hint["event_ms"]) is int, "SLOT5_WS_TIME")
    event = read(f"event-{hint['event_ms']}.json", hint["frame"])
    ack = _decode(sub["raw"])
    arg = dict(channel=CHANNEL, instId=scope["native"])
    stamp, expiry = _hint(event["raw"], arg, scope["kind"], event["received_ns"])
    require(
        folder.name == hint["generation"] == sub["generation"] == ack["id"] == event["generation"]
        and folder.parent.name == scope["session"] + "-funding-ws"
        and sub["scope"] == scope
        and ack["event"] == "subscribe"
        and ack["arg"] == arg
        and "code" not in ack
        and sub["connection"] == ack["connId"]
        and sub["connection"]
        and event["subscription"] == hint["subscription"]
        and stamp == event["event_ms"] == hint["event_ms"]
        and sub["received_ns"] <= event["received_ns"] <= hint["known_ns"] <= used
        and used <= expiry == hint["expires_ns"],
        "SLOT5_WS_ATTRIBUTION",
    )
    return sub, event


class FundingHints:
    """One generation, with durable acknowledgement and original exchange frames."""

    def __init__(self, root, config, slot, phase):
        self.scope = _scope(root, config, slot, phase)
        self.root = root
        self.generation = uuid4().hex
        self.folder = root.with_name(root.name + "-funding-ws") / self.generation
        self.arg = dict(channel=CHANNEL, instId=slot.native_id)
        self.stop = Event()
        self.changed = Event()
        self.lock = Lock()
        self.comparisons = Queue(maxsize=4)
        self.pending = None
        self.high = 0
        self.socket = None
        self.failure = None
        self.ack = None
        self.thread = Thread(
            target=self._serve, name="paper5-funding-" + self.generation[:8], daemon=True
        )

    def start(self):
        require_nonlive_write_paths_v1(self.folder)
        require(self.folder.resolve() == self.folder, "SLOT5_WS_REDIRECT")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.changed.set()
        if self.socket is not None:
            with suppress(Exception):
                self.socket.abort()
        self.thread.join(timeout=3)

    def _accept(self, raw, received):
        response = _decode(raw)
        require(
            response.get("event") == "subscribe"
            and "data" not in response
            and response.get("id") == self.generation
            and response.get("arg") == self.arg
            and "code" not in response
            and isinstance(response.get("connId"), str)
            and response["connId"],
            "SLOT5_WS_ACK",
        )
        self.ack = _save(
            self.folder / "subscription.json",
            dict(
                scope=self.scope,
                generation=self.generation,
                connection=response["connId"],
                received_ns=received,
                raw=raw,
            ),
        )
        self.connection = response["connId"]
        self.ack_at = received

    def _push(self, raw, received):
        require(
            self.ack and received >= self.ack_at and not self.stop.is_set(), "SLOT5_WS_NOT_CURRENT"
        )
        require(
            _decode(raw).get("connId", self.connection) == self.connection, "SLOT5_WS_CONNECTION"
        )
        stamp, expires = _hint(raw, self.arg, self.scope["kind"], received)
        if stamp < self.high:
            return
        if stamp == self.high:
            require(_decode(raw) == _decode(self.latest_raw), "SLOT5_WS_CONFLICT")
            return
        self.latest_raw = raw
        digest = _save(
            self.folder / f"event-{stamp}.json",
            dict(
                subscription=self.ack,
                generation=self.generation,
                raw=raw,
                received_ns=received,
                event_ms=stamp,
            ),
        )
        known = time_ns()
        require(known >= received, "SLOT5_WS_CLOCK")
        with self.lock:
            self.high = stamp
            self.pending = dict(
                generation=self.generation,
                subscription=self.ack,
                frame=digest,
                event_ms=stamp,
                known_ns=known,
                expires_ns=expires,
            )
            self.changed.set()

    def _drain(self):
        while True:
            try:
                record = self.comparisons.get_nowait()
            except Empty:
                return
            _verify_hint(self.folder, self.scope, record["hint"], record["compared_ns"])
            _save(self.folder / ("comparison-" + str(record["hint"]["event_ms"]) + ".json"), record)

    def _serve(self):
        try:
            from websocket import WebSocketTimeoutException

            self.socket = sock = _connect()
            if self.stop.is_set():
                return
            sock.send(json.dumps(dict(id=self.generation, op="subscribe", args=[self.arg])))
            ack = sock.recv()
            if self.stop.is_set():
                return
            self._accept(ack, time_ns())
            sock.settimeout(1)
            last = last_event = monotonic()
            ping = False
            while not self.stop.is_set():
                if self.scope["phase"] != "prepare" and monotonic() - last_event > 120:
                    raise ValueError("SLOT5_WS_DATA_TIMEOUT")
                self._drain()
                try:
                    raw = sock.recv()
                except WebSocketTimeoutException:
                    if monotonic() - last > 25:
                        raise ValueError("SLOT5_WS_TIMEOUT")
                    if not ping and monotonic() - last > 18:
                        sock.send("ping")
                        ping = True
                    continue
                received = time_ns()
                if self.stop.is_set():
                    break
                last = monotonic()
                if raw != "pong":
                    before = self.high
                    self._push(raw, received)
                    if self.high > before:
                        last_event = monotonic()
                ping = False
        except (Exception, SystemExit) as exc:
            # No exception from this optional transport can grant an extra GET.
            if not self.stop.is_set():
                reason = str(exc)
                self.failure = (
                    reason if re.fullmatch(r"SLOT5_WS_[A-Z_]+", reason) else type(exc).__name__
                )
        finally:
            self.stop.set()
            with self.lock:
                self.pending = None
                self.changed.set()
            if self.socket is not None:
                with suppress(Exception):
                    self.socket.close(timeout=0.5)
            try:
                self._drain()
            except Exception as exc:
                self.failure = type(exc).__name__
            with suppress(OSError, ValueError, RuntimeError):
                _save(
                    self.folder / "end.json",
                    dict(
                        scope=self.scope,
                        generation=self.generation,
                        subscription=self.ack,
                        highest_ms=self.high,
                        failure=self.failure,
                    ),
                )

    def take(self, now_ns):
        with self.lock:
            hint = self.pending
            if self.stop.is_set() or not hint or hint["known_ns"] > now_ns:
                if self.scope["phase"] == "prepare":
                    self.changed.clear()
                return None
            self.pending = None
            self.changed.clear()
            return (
                hint
                if hint["generation"] == self.generation and now_ns <= hint["expires_ns"]
                else None
            )


@contextmanager
def observe(root, config, slot, phase):
    from src.ops.opening_funding_ws_v1 import independent_paper

    if not independent_paper(root, config) and (
        slot5_run_id(root.name) is None or root.parent != RECEIVER
    ):
        yield None
        return
    hints = FundingHints(root, config, slot, phase)
    hints.start()
    try:
        yield hints
    finally:
        hints.close()


def wait_for_retry(hints, rejected, guard, clock, sleep, timer):
    """At most one authorized retry. Only a confirmed old snapshot can defer it."""
    start = timer()
    sleep(2)
    require(timer() - start >= 2, "SLOT5_OPENING_RETRY_TOO_EARLY")
    if hints is None:
        return None
    path = rejected / "funding-rejected.json"
    require(path.resolve() == path and path.stat().st_nlink == 1, "SLOT5_WS_RETRY_PATH")
    original = json.loads(path.read_bytes())
    require(
        original["request_id"]
        == hints.scope["session"]
        + ":slot5-opening-"
        + rejected.name.removeprefix("opening-market-")
        + ":funding"
        and original["reason"] == "SLOT5_OPENING_FUNDING_STALE"
        and original["terms"]["instId"] == hints.scope["native"]
        and original["body_sha256"] == sha256((rejected / "funding.json").read_bytes()).hexdigest(),
        "SLOT5_WS_ORIGINAL",
    )
    # No response, malformed feed, or broken socket: ordinary timer fallback.
    # An acknowledged stale snapshot may otherwise waste the only extra GET.
    hint = hints.take(time_ns())
    limit = start + 90
    for _ in range(44):
        if not (
            hint is None
            and hints.high
            and not hints.stop.is_set()
            and timer() < limit
            and clock() * 1000 < int(original["terms"]["fundingTime"])
        ):
            break
        guard(extra=True, wait=2)
        hints.changed.wait(min(2, max(0, limit - timer())))
        hint = hints.take(time_ns())
    now = time_ns()
    if hint and (
        hints.stop.is_set()
        or hint["event_ms"] <= original["exchange_ms"]
        or now > hint["expires_ns"]
    ):
        hint = None
    if hint:
        _verify_hint(hints.folder, hints.scope, hint, now)
    return dict(
        scope=hints.scope,
        generation=hints.generation,
        original=original,
        reason="FRESH_WS_HINT" if hint else "TIMER_FALLBACK",
        subscription=hints.ack,
        hint=hint,
        decision_ns=now,
        action="RECHECK_GET_ONLY",
    )


class ObservedReader:
    """Supply the current verified push and keep GET fallback history separate."""

    def __init__(self, reader, hints):
        self.reader, self.hints = reader, hints
        self.slot = reader.slot
        require(
            isinstance(reader, Slot5FundingReader)
            and isinstance(hints, FundingHints)
            and hints.scope["lane"] == "LANE_5"
            and hints.scope["surface"] == "PAPER_EXCHANGE"
            and isinstance(self.slot, IndependentSlot5PaperV1)
            and reader.session == hints.scope["session"]
            and self.slot.lane_id == "LANE_5"
            and self.slot.native_id == hints.scope["native"]
            and self.slot.instrument_id == hints.scope["canonical"]
            and self.slot.instrument_type == hints.scope["kind"]
            and self.slot.quote_currency == hints.scope["quote"]
            and self.slot.settlement_currency == hints.scope["settlement"]
            and not self.slot.delivery_future
            and hints.scope["phase"] in ("run", "resume"),
            "SLOT5_WS_READER",
        )

    def restore(self, root, now):
        require(root == self.hints.root, "SLOT5_WS_RESTORE")
        return self.reader.restore(root, now)

    def current_push(self, label, clock):
        from src.ops.opening_funding_ws_v1 import active_paper

        require(isinstance(self.hints, FundingHints), "PAPER_WS_READER_REQUIRED")
        return active_paper(self, label, clock, _verify_hint)

    def choose(self, observations, bodies, now):
        from src.ops.opening_funding_ws_v1 import FundingPush

        selected = self.reader.choose(observations, bodies, now)
        if isinstance(observations["funding"], FundingPush):
            return selected
        # Compare with the GET that actually arrived, even when the owner
        # subsequently prefers an earlier GET. Never report a WS fill or cost.
        if self.hints.pending is not None and not self.hints.stop.is_set():
            current = FundingGet(observations["funding"], bodies["funding"])
            hint = self.hints.take(int(Decimal(str(current.received)) * NS))
            compared = time_ns()
            if (
                hint is not None
                and hint["known_ns"]
                <= int(Decimal(str(current.received)) * NS)
                <= compared
                <= hint["expires_ns"]
            ):
                record = dict(
                    scope=self.hints.scope,
                    generation=self.hints.generation,
                    compared_ns=compared,
                    selected_get=(
                        selected.selected if selected is not None else current
                    ).reference(),
                    hint=hint,
                    current=current.reference(),
                    observed_unix=now,
                    source="REGULAR_GET",
                    authority="NONE",
                    comparison="CAUGHT_UP"
                    if current.event_ms >= hint["event_ms"]
                    else "GET_BEHIND",
                    used_prior_get=selected is not None,
                    selected_from=(
                        "CURRENT_GET"
                        if selected is None
                        else "OPENING_GET"
                        if selected.selected.receipt.pretrade_decision_id.startswith(
                            self.reader.session + ":slot5-opening-"
                        )
                        else "EARLIER_GET_SAME_SESSION"
                    ),
                )
                try:
                    self.hints.comparisons.put_nowait(record)
                except Full:
                    self.hints.failure = "COMPARISON_QUEUE_FULL"
                    self.hints.stop.set()
        return selected


def save_retry(output, retry, label):
    require(
        label
        == retry["scope"]["session"]
        + ":slot5-opening-"
        + output.name.removeprefix("opening-market-")
        and output.parent.name == retry["scope"]["session"]
        and retry["scope"]["phase"] == "prepare",
        "SLOT5_WS_RETRY_SCOPE",
    )
    if retry["hint"] is not None:
        folder = RECEIVER / (output.parent.name + "-funding-ws") / retry["generation"]
        _verify_hint(folder, retry["scope"], retry["hint"], retry["decision_ns"])
    return _save(output / "slot5-retry.json", dict(retry, next_request_id=label + ":funding"))


def confirm_retry(output, decision_digest, market):
    """Distinguish a retry decision from a completed and admitted capture."""
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import _read

    raw = _read(output / "slot5-retry.json")
    decision = json.loads(raw)
    actual = FundingGet(market.source_observations["funding"], market.original_bodies["funding"])
    require(
        sha256(raw).hexdigest() == decision_digest
        and decision["scope"]["lane"] == "LANE_5"
        and decision["scope"]["session"] == output.parent.name
        and decision["scope"]["native"] == market.slot.native_id
        and decision["next_request_id"] == actual.receipt.pretrade_decision_id
        and decision["original"]["request_id"] != decision["next_request_id"],
        "SLOT5_WS_RETRY_CHANGED",
    )
    _save(
        output / "slot5-retry-result.json",
        dict(
            decision_sha256=decision_digest,
            generation=decision["generation"],
            current=actual.reference(),
            authority="NONE",
        ),
    )


def verify_comparison(root, config, slot, path):
    """Offline only. Verify a diagnostic against the caller's trusted profile and archived GETs.

    A matched pair proves selection by the reader, never execution or admission to learning.
    """
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import _get, _read
    from src.ops.ranked_slot_run_source_v1 import _global_paper_slot

    run_id = slot5_run_id(root.name)
    folder = path.parent
    require(
        run_id
        and root.resolve() == root
        and root.parent == RECEIVER
        and folder.parent == root.with_name(root.name + "-funding-ws")
        and re.fullmatch("[0-9a-f]{32}", folder.name)
        and config["session_id"] == config["independent_slot5_session"] == root.name
        and config["surface"] == "PAPER_EXCHANGE"
        and config["authority"] == "NONE"
        and config["lane"] == slot.lane_id == "LANE_5"
        and isinstance(slot, IndependentSlot5PaperV1)
        and not slot.delivery_future
        and _global_paper_slot(
            config, config["canonical_instrument_id"], config["native_instrument_id"]
        )
        == slot
        and "slot5_prepared_funding_v1" in config["paper_account_opening"],
        "SLOT5_WS_ARCHIVE",
    )
    raw = _read(path)
    record = json.loads(raw, object_pairs_hook=_unique)
    hint = record["hint"]
    phase = record["scope"]["phase"]
    scope = _identity(root, config, slot, phase, run_id)
    require(
        phase in ("run", "resume")
        and scope == record["scope"]
        and record["generation"] == folder.name
        and record["authority"] == "NONE"
        and record["source"] == "REGULAR_GET"
        and raw == canonical_bytes_v1(record)
        and path.name == f"comparison-{hint['event_ms']}.json",
        "SLOT5_WS_COMPARISON",
    )
    _verify_hint(folder, scope, hint, record["compared_ns"])

    def fetch(reference, opening=False):
        label, _, name = reference["request_id"].rpartition(":")
        session, _, poll = label.rpartition(":")
        require(session == root.name and name == "funding", "SLOT5_WS_GET_SESSION")
        if opening:
            require(re.fullmatch(r"slot5-opening-[0-9]{8}T[0-9]{12}Z", poll), "SLOT5_WS_OPENING")
            packet = (
                root.with_name(root.name + "-entry")
                / root.name
                / ("opening-market-" + poll.removeprefix("slot5-opening-"))
            )
            require(str(packet) == config["paper_account_opening"]["market_dir"], "SLOT5_WS_PACKET")
        elif poll == "0":
            packet = root.with_name(root.name + "-inputs")
        else:
            require(re.fullmatch("[0-9a-f]{32}", poll), "SLOT5_WS_POLL")
            packet = root / "public" / poll
        result, mark = _get(packet, _read(packet / "receipts.json"), label)
        result.validate(session, slot, record["observed_unix"], mark.pretrade_decision_id)
        require(result.reference() == reference, "SLOT5_WS_GET_CHANGED")
        return result, mark

    current, observed_mark = fetch(record["current"])
    mark = observed_mark.pretrade_decision_id
    if mark == root.name + ":0:mark":
        reader = Slot5FundingReader(root.name, slot)
        reader.prepare_initial(root, config)
        choice = reader.choose(
            {"funding": current.receipt, "mark": observed_mark},
            {"funding": current.body},
            record["observed_unix"],
        )
        require(
            (choice.selected if choice else current).reference() == record["selected_get"],
            "SLOT5_WS_SELECTION",
        )
    same = record["current"] == record["selected_get"]
    expected = (
        "CURRENT_GET"
        if same
        else "OPENING_GET"
        if mark == root.name + ":0:mark"
        else "EARLIER_GET_SAME_SESSION"
    )
    if not same:
        chosen, _ = fetch(record["selected_get"], expected == "OPENING_GET")
        Slot5FundingSelection(root.name, slot.native_id, current, chosen).validate(
            slot, record["observed_unix"], mark
        )
    require(
        record["used_prior_get"] is (not same)
        and record["selected_from"] == expected
        and hint["known_ns"] <= int(Decimal(str(current.received)) * NS) <= record["compared_ns"]
        and record["comparison"]
        == ("CAUGHT_UP" if current.event_ms >= hint["event_ms"] else "GET_BEHIND"),
        "SLOT5_WS_MEANING",
    )
    return record
