"""One-way observation of the scheduled Paper 5 driver. Never a fill or a permit."""

from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from time import monotonic
from fractions import Fraction as Q
from decimal import Decimal as D
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.experiments.double_play_study_market_v2 import decode

from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments import double_play_study_control_v1 as control
from src.experiments import double_play_study_sources_v1 as sources
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin
from src.experiments.double_play_shadow_signal_v1 import ns


def check(ok, code):
    if not ok:
        raise ValueError("PAPER5_STUDY_" + code)


def _check_choice(result, snapshot):
    """An observed packet is not proof of use. Compare the independent Paper result."""
    check(result.get("status") not in ("BLOCKED", "REVERSAL_BLOCKED"), "BLOCKED")
    if result.get("status") == "WAIT":
        hashes = result.get("source_hashes")
        check(
            hashes == snapshot["hashes"],
            "WAIT_SOURCES",
        )
    if snapshot["initial_digest"] is not None:
        from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import RESULT

        check(
            result.get(RESULT) == snapshot["initial_digest"]
            and "source_hashes" in result
            and "observed_unix" in result,
            "FUNDING_OPENING",
        )
    check(
        (
            snapshot["funding_observed"] is None
            or "observed_unix" not in result
            or result["observed_unix"] == snapshot["funding_observed"]
        )
        and result.get("funding_selection") == snapshot["funding_selection"]
        and (
            "source_hashes" not in result
            or result["source_hashes"].get("funding") == snapshot["hashes"]["funding"]
        ),
        "FUNDING_SELECTION",
    )
    if "source_hashes" in result:
        check(result["source_hashes"] == snapshot["hashes"], "RESULT_SOURCES")


def _path(receiver, ref):
    root = receiver / ref["session"]
    return (
        root / "initial-result.json"
        if ref["capture"] == "0"
        else root / "public" / ref["capture"] / "result.json"
    )


@accounting_decimal_context_v1()
def _booking(receiver, ref, e, witness, old):
    result = decode(sources.raw(_path(receiver, ref)))
    check(result.get("status") != "WAIT", "FILL_UNCONFIRMED")
    fill = result["fill"]
    target = Q(e["target"])
    delta = target - old
    opened = e["kind"] == "OPEN"
    check(
        result["status"] == ("FIRST_FILL_BOOKED" if opened else "NET_REVERSAL_BOOKED")
        and result["authority"] == "NONE"
        and result["orders_sent"] == result["permits_created"] == 0
        and result["lane_id"] == "LANE_5"
        and result["decision_id"] == e["decision"]
        and pin(result["accounting_output_digest"])
        and fill["side"] == ("BUY" if delta > 0 else "SELL")
        and Q(fill["quantity"]) == abs(delta)
        and Q(fill["mark_price"]) == Q(e["mark"])
        and ns(e["known"]) <= witness["at_ns"] <= ns(fill["event_time_unix"]) <= ns(e["at"]),
        "FILL",
    )
    root = receiver / ref["session"]
    if opened:
        actual = decode(sources.raw(root / "opening-fill.json"))
        plan = decode(sources.raw(root / "opening-plan.json"))
    else:
        prev = result["previous_episode_id"]
        check(prev and "/" not in prev and prev not in (".", ".."), "EPISODE")
        actual = decode(sources.raw(root / "reversals" / (prev + ".json")))
        plan = actual["plan"]
        check(
            Q(result["current_contracts"]) == old and Q(result["target_contracts"]) == target,
            "POSITION",
        )
    snapshot = sources.capture(receiver, ref)
    _check_choice(result, snapshot)
    check(
        actual["fill"] == fill
        and actual["accounting_output_digest"] == result["accounting_output_digest"]
        and plan["decision_id"] == e["decision"]
        and fill["instrument_id"] == snapshot["spec"]["symbol"]
        and plan["source_hashes"] == snapshot["hashes"],
        "ORIGINAL",
    )
    spec = sources.metadata(snapshot["spec"])
    if "quantities" in snapshot:
        bounds = snapshot["quantities"]
        check(
            Q(bounds["minimum"]) <= abs(delta) <= Q(bounds["maximum"])
            and abs(delta) % Q(bounds["lot"]) == 0,
            "QUANTITY",
        )
    book = PaperBookV1.from_okx_v1(e["book"], tick=spec.tick_size, lot=spec.min_qty)
    average, turnover = book.execution_v1(fill["side"], D(fill["quantity"]))
    notional = turnover * spec.contract_size
    direction = 1 if delta > 0 else -1
    impact = (
        max(D(0), direction * (turnover - D(fill["quantity"]) * D(e["mark"]))) * spec.contract_size
    )
    check(
        D(fill["fill_price"]) == average
        and D(fill["notional"]) == notional
        and D(fill["fee"]) == notional * D(snapshot["fee"])
        and D(fill["slippage_cost"]) == impact,
        "COSTS",
    )
    return digest([result, actual, plan])


def settlement_file(root, event):
    return root / ("study-settlement-" + str(ns(event) // 10**6) + ".json")


def _separate(receiver, ref):
    return _path(receiver, ref).with_name("funding-result.json")


def _handoff(receiver, ref, snapshot):
    # The ranked writer can book funding and then decide again on this
    # very poll. The second decision owns result.json, even for an EXIT.
    path = _separate(receiver, ref)
    if path.exists() or path.is_symlink():
        result = decode(sources.raw(path))
        _check_choice(result, snapshot)
        record_settlement(receiver, ref, result, separate=True)
        return result
    return None


def record_settlement(receiver, ref, result, *, separate=False):
    """Keep the original booking poll even when a later WAIT uses another GET."""
    from .double_play_study_peer_v1 import publish_bytes
    from .double_play_comparison_lock_v1 import encode

    root = receiver / ref["session"]
    terms = result["terms"]
    event = terms["event_time_unix"]
    row = decode(sources.raw(root / "funding" / (str(ns(event) // 10**6) + ".json")))
    check(
        result["lane_id"] == "LANE_5"
        and all(result[k] == v for k, v in row.items())
        and result["status"] == "FUNDING_BOOKED",
        "FUNDING_RESULT",
    )
    # A worker may have caught up more than one payment in a single poll.
    # This generation has a single settlement per study point. Never truncate.
    for path in (root / "funding").glob("*.json"):
        prior = decode(sources.raw(path))["terms"]
        check(
            prior["observed_unix"] != terms["observed_unix"] or prior["event_time_unix"] == event,
            "MULTIPLE_SETTLEMENTS",
        )
    packet = dict(ref=ref, result=digest(result), booking=digest(row))
    if separate:
        packet["separate"] = True
    publish_bytes(settlement_file(root, event), encode(packet))
    return packet


def settlement(receiver, ref, payment, *, required):
    """Check the separate funding receipt before using it as a source."""
    return _settled(receiver, ref, payment, required=required)[0]


def _settled(receiver, ref, payment, *, required):
    root = receiver / ref["session"]
    file = settlement_file(root, payment["event"])
    if not required and not file.exists() and not file.is_symlink():
        return None, None
    data = decode(sources.raw(file))
    original = data["ref"]
    check(
        original["session"] == ref["session"]
        and sources.reference(
            receiver, ref["session"], original["capture"], funding=original.get("funding")
        )
        == original,
        "FUNDING_SOURCE",
    )
    snapshot = sources.capture(receiver, original)
    split = _separate(receiver, original)
    separate = split.exists() or split.is_symlink()
    check(data.get("separate", False) is separate, "FUNDING_SOURCE")
    result = decode(sources.raw(split if separate else _path(receiver, original)))
    _check_choice(result, snapshot)
    terms = result["terms"]
    ms = ns(payment["event"]) // 10**6
    raw = snapshot["raw"]
    rates = [r for r in raw["funding-history"] if int(r["fundingTime"]) == ms]
    marks = [c for c in raw["mark-candles"] if int(c[0]) == ms - 60000]
    check(
        len(rates) == len(marks) == 1
        and marks[0][-1] == "1"
        and int(raw["funding"][0]["prevFundingTime"]) == ms
        and int(raw["funding"][0]["fundingTime"]) * 10**6 == ns(payment["next"])
        and Q(rates[0]["realizedRate"]) == Q(payment["realized_rate"])
        and Q(marks[0][4]) == Q(payment["preceding_mark"])
        and all(snapshot["times"][k] >= ms * 10**6 for k in ("funding-history", "mark-candles")),
        "FUNDING_ORIGINAL",
    )
    booked = decode(sources.raw(root / "funding" / (str(ns(payment["event"]) // 10**6) + ".json")))
    check(
        result["status"] == "FUNDING_BOOKED"
        and result["lane_id"] == "LANE_5"
        and all(result[k] == v for k, v in booked.items())
        and data
        == dict(
            ref=original,
            result=digest(result),
            booking=digest(booked),
            **({"separate": True} if separate else {}),
        )
        and snapshot["known_ns"] <= ns(terms["observed_unix"]) <= ns(payment["known"])
        and terms["event_time_unix"] == payment["event"]
        and ("observed" not in snapshot or snapshot["observed"] == terms["observed_unix"]),
        "FUNDING_SOURCE",
    )
    return data, snapshot


def _funding(receiver, ref, payment, position, spec):
    return _payment(receiver, ref, payment, position, spec, required="booking" in payment)[0]


def _payment(receiver, ref, payment, position, spec, *, required):
    event = payment["event"]
    ms = ns(event) // 10**6
    row = decode(sources.raw(receiver / ref["session"] / "funding" / (str(ms) + ".json")))
    terms = row["terms"]
    currency = spec["quote_currency"]
    origin, snapshot = _settled(receiver, ref, payment, required=required)
    if "booking" in payment:
        check(payment["booking"] == digest(origin), "FUNDING_SOURCE")
    if origin is None:
        snapshot = sources.capture(receiver, ref)
    amount = (
        -position
        * Q(spec["contract_size"])
        * Q(payment["preceding_mark"])
        * Q(payment["realized_rate"])
    )
    check(
        row["event_id"] == f"paper-funding:{spec['symbol']}:{ms}"
        and pin(row["accounting_digest"])
        and terms["instrument_id"] == spec["symbol"]
        and terms["currency"] == currency
        and terms["position_side"].lower() == ("long" if position > 0 else "short")
        and Q(terms["position_contracts"]) == abs(position) > 0
        and Q(terms["contract_size"]) == Q(spec["contract_size"])
        and ns(terms["event_time_unix"])
        == ns(event)
        <= ns(terms["observed_unix"])
        <= ns(payment["known"])
        and ns(terms["next_funding_unix"]) == ns(payment["next"])
        and Q(terms["realized_rate"]) == Q(payment["realized_rate"])
        and Q(terms[f"preceding_mark_close_{currency.lower()}"]) == Q(payment["preceding_mark"])
        and Q(row[f"amount_{currency.lower()}"]) == amount
        and all(
            terms["source_hashes"][k] == snapshot["hashes"][k]
            for k in ("funding", "funding-history", "mark-candles")
        ),
        "FUNDING",
    )
    return digest(row), origin


def reconcile(receiver, ctx, *, program=None):
    """Match both original booking files and result files independently of I40."""
    events = ctx["prefix"]
    refs = ctx["archive"]
    witnesses = ctx["witnesses"][1:]  # Shadow precedes Paper.
    check(len(witnesses) == len(events) - 1 and events[-1]["kind"] == "END", "COVERAGE")
    position = Q()
    receipts = []
    # Final source guards still fully reparse each market. For WAIT receipts
    # independently rehash the inputs before reusing a matching interpretation.
    frames = control.originals.frames
    reader = frames.Replay() if frames.active(program or {}) else sources
    for e, ref, w in zip(events, refs, [*witnesses, None], strict=True):
        if e["funding"] is not None:
            receipts.append(_funding(receiver, ref, e["funding"], position, ctx["spec"]))
        if e["kind"] in ("OPEN", "EXIT"):
            receipts.append(_booking(receiver, ref, e, w, position))
            position = Q(e["target"])
        else:
            result = decode(sources.raw(_path(receiver, ref)))
            _check_choice(result, reader.capture(receiver, ref))
            check(result["status"] == "WAIT", "HOLD")
            if e["kind"] != "END":
                check(result["decision_id"] == e["decision"], "HOLD")
            receipts.append(digest(result))
    # Every actual posting in the observation interval must be represented.
    root = receiver / refs[0]["session"]
    end = ns(events[-1]["at"])
    for directory, key, count in (
        ("reversals", "fill", sum(e["kind"] == "EXIT" for e in events)),
        ("funding", "terms", sum(e["funding"] is not None for e in events)),
    ):
        postings = [decode(sources.raw(p))[key] for p in (root / directory).glob("*.json")]
        check(sum(ns(v["event_time_unix"]) <= end for v in postings) == count, "POSTINGS")
    return digest(receipts)


def point(snapshot, ref, kind, decision, target, model, due):
    """Use only the original levels and settled funding. The model supplies
    the prospective comparison clock, frozen forecast and role-specific guards.
    """
    raw = snapshot["raw"]
    mark, book, funding = (raw[k][0] for k in ("mark", "book", "funding"))
    known = model["known"]
    check(snapshot["known_ns"] <= ns(known) < ns(model["at"]) <= ns(model["expires"]), "CLOCK")
    payment = None
    if ns(known) >= ns(due):
        ms = ns(due) // 10**6
        (row,) = [v for v in raw["funding-history"] if int(v["fundingTime"]) == ms]
        (candle,) = [v for v in raw["mark-candles"] if int(v[0]) == ms - 60000 and v[-1] == "1"]
        payment = dict(
            event=due,
            known=known,
            next=int(funding["fundingTime"]) / 1000,
            realized_rate=row["realizedRate"],
            preceding_mark=candle[4],
        )
    e = dict(
        kind=kind,
        decision=decision,
        target=target,
        source=digest([ref, snapshot["hashes"]]),
        known=known,
        at=model["at"],
        expires=model["expires"],
        guards=model["guards"],
        mark=mark["markPx"],
        mark_time=int(mark["ts"]) / 1000,
        book_time=int(book["ts"]) / 1000,
        book={side: [v[:2] for v in book[side]] for side in ("bids", "asks")},
        funding=payment,
    )
    if "booking" in model:
        check(payment is not None and pin(model["booking"]), "FUNDING")
        payment["booking"] = model["booking"]
    if kind == "EXIT":
        e["forecast"] = model["forecast"]
    return e


def diagnosis(exc, phase):
    """Only stable protocol codes cross the journal boundary. No foreign messages."""
    code = "OBSERVATION_ERROR"
    if isinstance(exc, TimeoutError):
        code = "CHANNEL_TIMEOUT"
    elif isinstance(exc, FileNotFoundError):
        code = "ORIGINAL_MISSING"
    elif isinstance(exc, OSError):
        code = "IO_ERROR"
    elif isinstance(exc, ValueError):
        import re

        if re.fullmatch(r"(PEER|PAPER5_STUDY|STUDY|ORIGINAL)_[A-Z0-9_]{1,60}", str(exc)):
            code = str(exc)
    if code.startswith("PEER_") or code == "CHANNEL_TIMEOUT":
        component, remedy = "TRANSPORT", "VERIFY_PEERS"
    elif code.startswith("ORIGINAL_"):
        component, remedy = "ORIGINALS", "RECHECK_SOURCE"
    elif code.startswith("STUDY_TRUST_"):
        component, remedy = "TRUST", "RECHECK_COVERAGE"
    elif code == "IO_ERROR" or code.startswith("STUDY_CAPACITY"):
        component, remedy = "STORAGE", "RECHECK_STORAGE"
    else:
        component, remedy = "PAPER", "REVIEW_OBSERVATION"
    return dict(
        code=code,
        phase=phase,
        component=component,
        remedy=remedy,
        at_ns=control.registration.time_ns(),
        authority="NONE",
    )


class PaperSession:
    """Supply a separately approved model reader and an independent message transport.
    Failures end the research series. They do not clear a normal Paper position.
    """

    def __init__(self, root, expected, trusted, directory, model, transport):
        from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

        check(isinstance(directory, VerifiedDirectory), "TRUST")
        self.directory = directory
        self.root = root
        self.head = expected
        self.key = trusted
        self.model = model
        self.transport = transport
        self._timings = []
        self.failure = None
        self.diagnosis = None
        self.done = False
        self.last = None
        self.pending = None
        self.ack = None

    def _try(self, operation, *args):
        if self.failure or self.done:
            return
        try:
            self._phase = None
            self._timings = []
            operation(*args)
        except Exception as exc:
            phase = getattr(operation, "__name__", "").strip("_").upper()
            if args and isinstance(args[0], str) and args[0] in ("OPEN", "HOLD", "EXIT", "END"):
                phase = args[0]
            elif phase not in ("BEGIN", "MARKET", "AFTER", "FINISH", "RECEIVE"):
                phase = "OBSERVATION"
            self.diagnosis = diagnosis(exc, self._phase or phase)
            if self._timings and self.diagnosis["code"] == "PEER_TIMEOUT":
                self._checkpoint("TIMEOUT")
                self.diagnosis["timing"] = self._timings
            if (
                str(exc) == "REVIEW_EVIDENCE"
                and self.ack
                and any(
                    e["kind"] == "EXIT"
                    and e.get("forecast") is None
                    and e["decision"] not in self.ack["context"].get("continuations", {})
                    for e in self.ack.get("context", {}).get("prefix", [])
                )
            ):
                self.diagnosis = diagnosis(ValueError("PAPER5_STUDY_NO_FORECAST"), "EXIT")
            # Keep the existing observer protocol. The structured diagnosis carries the cause.
            self.failure = type(exc).__name__
            # A rejected study has no fallback to a later market packet.
            try:
                control.abort(
                    self.root,
                    self.key,
                    self.head,
                    "PAPER_OBSERVATION_FAILED",
                    diagnosis=self.diagnosis,
                )
            except Exception:
                # A stale observer cannot abort a different checkpoint.
                self.failure = "UNCONFIRMED_STUDY_ABORT"

    def begin(self, root, revision, instrument):
        self._try(self._begin, root, revision, instrument)

    def archive_error(self):
        self._try(check, False, "ORIGINAL_PUBLICATION")

    def observe(self):
        """Attach only around an independently admitted, regular slot-5 invocation."""
        from scripts.ops.run_zkp_lane1_paper_v1 import observe_paper5

        return observe_paper5(self)

    def scheduled(self, root, *, timeout):
        """Arm the research receiver only. The scheduler retains its normal admission."""
        from scripts.ops.scheduled_test_slots_v1 import host

        check(
            root.parent == self.directory.receiver
            and self.ack is None
            and 0 < timeout < float("inf"),
            "CHANNEL",
        )
        return host.observe_start(root, lambda: self._channel(root, timeout))

    @contextmanager
    def _channel(self, root, timeout):
        import socket
        from concurrent.futures import ThreadPoolExecutor

        parent, child = socket.socketpair()
        with parent, child:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(self._try, self._receive, root, parent, timeout)
                try:
                    yield child.fileno(), float(timeout)
                finally:
                    child.close()
                    future.result()

    def _receive(self, root, parent, timeout):
        from src.experiments import double_play_study_peer_v1 as peer

        with parent, parent.makefile("rb") as f:
            first = True
            while True:
                line = f.readline(65537)
                check(line and len(line) <= 65536 and line.endswith(b"\n"), "DISCONNECTED")
                with peer.budget(monotonic() + timeout):
                    method, *args = decode(line)
                    check(first == (method == "begin"), "SEQUENCE")
                    first = False
                    if method == "begin":
                        path, revision, instrument = args
                        check(path == str(root), "ROOT")
                        self.begin(root, revision, instrument)
                    elif method == "market":
                        capture, spec, hashes, mark, *choice = args
                        check(len(choice) <= 1, "FUNDING_CHANNEL")
                        self.market(
                            capture,
                            SimpleNamespace(
                                native_contract=sources.metadata(spec),
                                source_hashes=hashes,
                                mark=mark,
                                study_funding=choice[0] if choice else None,
                            ),
                        )
                    elif method == "archive_error":
                        raise ValueError("ORIGINAL_PUBLICATION")
                    elif method == "before":
                        self.before(*args)
                    elif method == "after":
                        (path,) = args
                        self.after(Path(path))
                    else:
                        check(method == "finish" and not args, "METHOD")
                        self.finish()
                    if self.failure:
                        return
                parent.sendall(b"+")
                if method == "finish" or self.done:
                    return

    def _begin(self, root, revision, instrument):
        check(self.ack is None, "REUSE")
        self.session = root.name
        self.program = self.directory.get("programs", self.key)
        self.p = read(self.program, self.key)
        self.ack = control.current(
            self.root, program=self.program, trusted=self.key, directory=self.directory
        )
        check(
            root == self.directory.receiver / root.name
            and self.ack["head"] == self.head
            and self.ack["step"] == "PAPER_EVENT"
            and self.ack["context"]["selection"]["body"]["session"] == self.session
            and self.p["request"]["instrument"] == instrument
            and self.directory.get("rules", self.p["rule"])["body"]["revision"] == revision,
            "SCOPE",
        )
        self.fresh_ns = self.directory.get("rules", self.p["rule"])["body"]["fresh_ns"]
        self.end = self.ack["context"]["native"]["body"]["test_terms"]["end"]
        if control.originals.frames.active(self.p):
            from scripts.ops.scheduled_test_slots_v1.journal import DURATION

            # Setup after selection may consume the planned margin. Check the
            # actual writer window before allowing the first research event.
            window = decode(
                control.originals.provenance.bounded(
                    root / "window.json", self.p["originals"]["packet_bytes"]
                )
            )
            reserve = control.originals.frames.finish_reserve(self.p, 5, self.transport.timeout)
            check(
                window["duration_seconds"] == DURATION
                and ns(window["started_at"]) + DURATION * 10**9 + reserve
                <= self.ack["task"]["end_ns"],
                "FINISH_RESERVE",
            )
            if "timing" in self.p["originals"]:
                provenance = control.originals.provenance
                task = self.ack["task"]
                basis = provenance.fetch(self.directory, self.p, task, "basis")
                _, _, _, job = provenance.host(self.directory, self.p, task, revision, basis)
                proof = job["study_start"]["body"]
                check(
                    proof["selection"] == self.ack["context"]["selection"]["sha256"]
                    and proof["head"] == self.head
                    and ns(job["dispatch_at"]) <= ns(window["started_at"]) <= proof["latest_ns"],
                    "START_RECEIPT",
                )
            control.originals.frames.load(
                self.directory, self.p, self.ack["task"], self.ack["context"]
            )

    def market(self, capture, market):
        self._try(self._market, capture, market)

    def _market(self, capture, market):
        if control.registration.time_ns() >= ns(self.end):
            self._finish()
            return
        choice = getattr(market, "study_funding", None)
        if capture != "0" and getattr(market, "funding_selection", None) is not None:
            choice = dict(observed_unix=market.observed_unix, **market.funding_evidence())
        ref = sources.reference(self.directory.receiver, self.session, capture, funding=choice)
        snap = sources.capture(self.directory.receiver, ref)
        check(
            snap["spec"] == market.native_contract.to_dict()
            and market.source_hashes == snap["hashes"]
            and Q(market.mark) == Q(snap["raw"]["mark"][0]["markPx"]),
            "CAPTURE",
        )
        if "originals" in getattr(self, "p", {}):
            control.originals.require_market(snap, ref, self.ack["context"]["original_selection"])
            control.originals.check_capacity(self.directory.receiver / self.session, self.p)
        self.last = (ref, snap)

    def before(self, kind, decision, target):
        self._try(self._emit, kind, decision, target)

    def _checkpoint(self, stage):
        if getattr(self, "p", {}).get("originals", {}).get("measurement"):
            self._timings.append(
                dict(
                    stage=stage,
                    elapsed_ns=int((monotonic() - self._started) * 10**9),
                    remaining_ns=int((self._cutoff - monotonic()) * 10**9),
                )
            )

    def _emit(self, kind, decision, target):
        from src.experiments import double_play_study_peer_v1 as peer

        self._timings = []
        self._phase = kind if kind in ("OPEN", "HOLD", "EXIT", "END") else "OBSERVATION"
        started = monotonic()
        ref, snap = self.last
        ctx = self.ack["context"]
        previous = ctx.get("prefix", [])
        due = ctx["native"]["body"]["test_terms"]["funding_due"]
        for e in previous:
            if e["funding"]:
                due = e["funding"]["next"]
        frames = control.originals.frames
        frame_stop = None
        if frames.active(getattr(self, "p", {})):
            if kind == "EXIT":
                _handoff(self.directory.receiver, ref, snap)
            frames.observe(self, kind, decision, target, ref)
            deadline = self.ack["task"]["end_ns"]
            if kind != "END":
                oldest = min(int(snap["raw"][k][0]["ts"]) for k in ("book", "mark")) * 10**6
                deadline = min(
                    deadline,
                    ns(self.end),
                    oldest + self.fresh_ns,
                    ns(snap["observed"]) + frames.policy(self.p)["delay_ms"] * 10**6,
                    int(snap["raw"]["funding"][0]["fundingTime"]) * 10**6,
                )
            stop = monotonic() + (deadline - control.registration.time_ns()) / 10**9
            if isinstance(self.transport, peer.Exchange):
                stop = min(stop, started + self.transport.timeout)
            self._started, self._cutoff = started, stop
            self._checkpoint("REPLAY")
            frame_stop = stop
            with peer.budget(stop):
                expected = frames.derive(
                    self.directory,
                    self.p,
                    self.ack["task"],
                    ctx,
                    self.head,
                    control.registration.time_ns(),
                )
                self._checkpoint("MODEL")
                model = peer.within_budget(
                    self.model, kind, decision, target, deepcopy(ref), deepcopy(ctx)
                )
                check(
                    digest(expected["data"]) == digest(dict(ref=ref, model=model)), "FRAME_REPLAY"
                )
        else:
            model = self.model(kind, decision, target, deepcopy(ref), deepcopy(ctx))
        event = point(snap, ref, kind, decision, target, model, due)
        if kind == "END":
            check(
                all(v["receipts"] != ref["receipts"] for v in ctx.get("archive", [])),
                "DUPLICATE_TERMINAL",
            )
        prefix = [*previous, event]
        refs = [*ctx.get("archive", []), ref]
        if kind == "END":
            check(event["at"] == self.end and control.registration.time_ns() >= ns(self.end), "END")
            tape = sealed(
                dict(
                    session=self.session,
                    data=self.ack["task"]["window"]["data"],
                    load=ctx["parents"]["load"]["sha256"],
                    model=self.p["request"]["model"],
                    training_allowed=False,
                    completed_ns=control.registration.time_ns(),
                    events=prefix,
                )
            )
            data = dict(kind="END", tape=tape, archive=refs)
        elif kind == "EXIT":
            data = dict(kind="CAPTURE", parents=model["parents"], append=event, ref=ref)
        else:
            data = dict(kind="POINT", append=event, ref=ref)
        message = sealed(
            dict(
                study=self.key,
                parent=self.head,
                producer=self.p["producer"],
                rule=self.p["rule"],
                known_ns=control.registration.time_ns(),
                data=data,
            )
        )
        end_ns = self.ack["task"]["end_ns"]
        if kind != "END":
            end_ns = min(
                end_ns,
                ns(event["at"]),
                ns(event["expires"]),
                min(ns(event["book_time"]), ns(event["mark_time"])) + self.fresh_ns,
                ns(event["funding"]["next"] if event["funding"] else due),
            )
        now = monotonic()
        stop = now + (end_ns - control.registration.time_ns()) / 1e9
        if isinstance(self.transport, peer.Exchange):
            stop = min(stop, started + self.transport.timeout)
        if frame_stop is not None:
            stop = min(stop, frame_stop)
        self._cutoff = stop
        self._checkpoint("SUBMIT")
        with peer.budget(stop):
            token = self._deliver(message, prefix, event)
        if kind == "END":
            self.done = True
        elif kind in ("OPEN", "EXIT"):
            self.pending = (event, token)

    def _deliver(self, message, prefix, event):
        from src.experiments import double_play_study_peer_v1 as peer

        kind = event["kind"]
        self.transport.submit(message)
        self._checkpoint("READBACK")
        check(self.directory.feed(dict(head=self.head), None) == message, "DELIVERY")
        peer.check_time()
        self._advance()
        self._checkpoint("REVIEW")
        check(self.ack["context"]["prefix"] == prefix, "READBACK")
        if kind == "END":
            check(self.ack["step"] == "REVIEW", "MEASUREMENT")
            self.transport.review(self.head, self.ack["context"]["report"]["sha256"])
            self._advance()
            check(self.ack["step"] != "REVIEW", "REVIEW")
            return
        self.transport.review(self.head)
        token = self.directory.get("witnesses", self.head)
        check(
            token["head"] == self.head
            and token["study"] == self.key
            and token["at_ns"] <= control.registration.time_ns() < ns(event["at"]),
            "LATE",
        )
        observe = getattr(self.transport, "observe", None)
        if observe is not None and kind == "EXIT":
            observe(self.ack, event["decision"])
            peer.check_time()
            check(control.registration.time_ns() < ns(event["at"]), "LATE")
        return token

    def _advance(self):
        old = self.head
        self.ack = loop.study_step(
            self.root, expected=old, trusted_program=self.key, directory=self.directory
        )
        self.head = self.ack["head"]
        check(
            self.head != old and not self.ack["action"].startswith(("INVALID_", "MISSED_")),
            "ADVANCE",
        )

    def after(self, path):
        self._try(self._after, path)

    def _after(self, path):
        ref, _ = self.last
        check(path == _path(self.directory.receiver, ref), "PATH")
        result = decode(sources.raw(path))
        _check_choice(result, self.last[1])
        separate = _handoff(self.directory.receiver, ref, self.last[1])
        if self.pending:
            e, w = self.pending
            old = Q() if e["kind"] == "OPEN" else Q(result["current_contracts"])
            _booking(self.directory.receiver, ref, e, w, old)
            self.pending = None
        elif result["status"] == "FUNDING_BOOKED":
            if separate is None:
                record_settlement(self.directory.receiver, ref, result)
            else:
                check(separate == result, "FUNDING_RESULT")
        elif result["status"] == "WAIT":
            if control.originals.frames.active(getattr(self, "p", {})) and not self.ack[
                "context"
            ].get("prefix"):
                # A pre-entry WAIT is documented by the regular writer. There
                # is no position to carry in either comparison account yet.
                return
            # Keep the last fresh non-fill quote for the prescribed terminal
            # valuation. It must not be used twice as a HOLD and as an END.
            if ns(self.end) - self.last[1]["known_ns"] <= self.fresh_ns:
                if control.originals.frames.active(getattr(self, "p", {})):
                    control.originals.frames.reserve(
                        self.directory.receiver / self.session, ref, result
                    )
                return
            self._emit("HOLD", result["decision_id"], None)
        elif result["status"] in (
            "FIRST_FILL_BOOKED",
            "NET_REVERSAL_BOOKED",
            "BLOCKED",
            "REVERSAL_BLOCKED",
        ):
            raise ValueError("PAPER5_STUDY_MISSING_DECISION")

    def finish(self):
        self._try(self._finish)

    def _finish(self):
        check(
            self.last and not self.pending and control.registration.time_ns() >= ns(self.end),
            "EARLY",
        )
        if control.originals.frames.active(getattr(self, "p", {})):
            check(self.ack["context"].get("prefix"), "NO_OPEN")
            check(self.ack["context"].get("captures"), "NO_CAPTURE")
        self._emit("END", "END", None)
