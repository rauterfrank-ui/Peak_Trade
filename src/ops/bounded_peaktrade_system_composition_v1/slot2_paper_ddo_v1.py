"""Deferred observation for occupied ranked Slot 2 and independent Slot 5 Paper swaps. No execution authority."""

from collections import deque
from dataclasses import dataclass
from threading import Event, Lock, Thread
import logging
import json
from pathlib import Path

from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
    AppendOnlyDdoLedgerV0,
    validate_canonical_record_v0,
)
from src.ops.current_mf_n5_full_autonomy_occupied_lane_mv2_dp_decision_state_addressing_join_v1.constants_v1 import (
    DDO_LEARNING_CAPTURE_LEDGER_BASENAME_V1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.first_entry_mark_clock_v2 import ENTRY_MARK_STATE_DIRECTORY
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    canonical_bytes_v1,
    durable_bytes_v1,
    exclusive_v1,
    fsync_dir_v1,
    immutable_json_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
    Slot2PaperObserverV1,
)
from .slot2_paper_ddo_memory_v1 import Slot2PaperDdoMemory
from .slot2_paper_scope_watch_v1 import watches_slot2
from .scheduled_turn_observer_v1 import Observer as TurnObserver, witness


@dataclass(frozen=True)
class Slot2PaperDdoHandoff:
    root: Path
    profile_digest: str
    lane: str = "LANE_2"

    def __post_init__(self):
        if self.lane not in ("LANE_2", "LANE_5"):
            raise ValueError("PAPER_DDO_LANE_REQUIRED")

    @classmethod
    def for_session(cls, host):
        if not watches_slot2(host) or host.profile["authority"] != "NONE":
            raise ValueError("SLOT2_DDO_PAPER_ONLY")
        return cls(host.root, canonical_digest_v1(host.profile), host.slot.lane_id)

    @property
    def directory(self):
        return self.root / ("slot5-ddo" if self.lane == "LANE_5" else "slot2-ddo")

    @property
    def ledger_path(self):
        return (
            self.root
            / ENTRY_MARK_STATE_DIRECTORY
            / self.lane
            / DDO_LEARNING_CAPTURE_LEDGER_BASENAME_V1
        )

    def _context(self):
        path = self.root / "paper-profile.json"
        if any(
            p.resolve() != p
            for p in (
                path,
                self.directory,
                self.directory / "cycles",
                self.directory / "receipts",
                self.ledger_path,
            )
        ):
            raise ValueError("SLOT2_DDO_PATH_CHANGED")
        profile = json.loads(path.read_bytes())
        binding = profile["binding"]
        if (
            canonical_digest_v1(profile) != self.profile_digest
            or profile["execution_environment"] != "INTERNAL_SIMULATED_EXECUTION"
            or profile["authority"] != "NONE"
            or profile["venue_order_transport"] is not False
            or binding["lane_id"] != self.lane
            or (
                self.lane == "LANE_5"
                and profile["ranked_config"].get("independent_slot5_session") != self.root.name
            )
            or binding["session_id"] != self.root.name
            or profile["ranked_config"]["session_id"] != self.root.name
            or profile["ranked_config"]["lane"] != self.lane
            or profile["instrument_binding"]["venue_native_id"] != binding["venue_native_id"]
            or profile["instrument_binding"]["instrument_id"] != binding["instrument_id"]
        ):
            raise ValueError("SLOT2_DDO_PROFILE_CHANGED")
        return dict(
            profile=self.profile_digest,
            session=self.root.name,
            lane=self.lane,
            instrument=binding["venue_native_id"],
            revision=profile["repository_sha"],
            authority="NONE",
        )

    def publish(self, host, market, cycle, observer):
        """Freeze one observation batch. No ledger access and no claim of a fill."""
        return self._store(self._freeze(host, market, cycle, observer, self._context()))

    def _freeze(self, host, market, cycle, observer, context):
        scope = read_occupied_scope_mark_snapshot_v1(host.cursor_root)
        mark = scope["mark"]
        if (
            self != self.for_session(host)
            or host.cursor_root != self.ledger_path.parent
            or market.slot != host.slot
            or market.slot.native_id != context["instrument"]
            or market.mark_payload["data"][0]["instId"] != context["instrument"]
            or cycle.replay_pass != "true"
            or cycle.cycle_id != mark["cycle_id"]
            or mark["position_episode_id"] != host.episode.identity.episode_id
            or mark["event_unix"] != market.market_event_unix
            or mark["mark_payload_sha256"] != canonical_digest_v1(market.mark_payload)
            or observer.ledger_path is not None
            or observer.capture_correlation_id != "ddo.corr." + mark["cycle_id"]
            or not observer.capture_cycle_id
            or observer.persisted_ids
            or observer.capture_repository_sha != context["revision"]
            or not observer.last_result
            or observer.last_result.get("ok") is not True
        ):
            raise ValueError("SLOT2_DDO_UNBOUND_CYCLE")
        batch = dict(
            context=context,
            cycle=mark["cycle_id"],
            episode=mark["position_episode_id"],
            decision=cycle.replay.evidence.decision_id,
            seal=mark["seal_id"],
            scope=scope["digest"],
            regime=scope["snapshot"]["regime"],
            switched=mark["switch_condition_met"],
            event=mark["event_unix"],
            received=market.mark_acquired_at,
            mark_hash=market.source_hashes["mark"],
            capture=observer.capture_cycle_id,
            correlation=observer.capture_correlation_id,
            records=observer.captured_records,
        )
        self._name(batch)
        return canonical_bytes_v1(dict(batch=batch, digest=canonical_digest_v1(batch)))

    def _decode(self, raw, context):
        record = json.loads(raw)
        batch = record["batch"]
        if (
            batch["context"] != context
            or record["digest"] != canonical_digest_v1(batch)
            or canonical_bytes_v1(record) != raw
        ):
            raise ValueError("SLOT2_DDO_BATCH_MISMATCH")
        return record

    def _store(self, raw):
        record = self._decode(raw, self._context())
        name = self._name(record["batch"])
        path = self.directory / "cycles" / name
        if path.is_symlink():
            raise ValueError("SLOT2_DDO_PATH_CHANGED")
        # A previous attempt can fail after rename but before directory sync.
        existing = path.exists()
        immutable_json_v1(path, record)
        if existing:
            for folder in (path.parent, self.directory, self.root):
                fsync_dir_v1(folder)
        if path.read_bytes() != raw:
            raise ValueError("SLOT2_DDO_PACKET_READBACK_FAILED")
        return record["digest"]

    def _name(self, batch):
        cycle = batch["cycle"]
        prefix = f"{self.root.name}:occupied:{int(batch['event'] * 1000)}"
        if (
            cycle
            not in (prefix + ":" + self.lane, prefix + ":" + batch["mark_hash"] + ":" + self.lane)
            or not batch["capture"].startswith(cycle + ":cycle:")
            or batch["correlation"] != "ddo.corr." + cycle
            or not all(batch[k] for k in ("records", "decision", "seal", "scope", "episode"))
        ):
            raise ValueError("SLOT2_DDO_CYCLE_MISMATCH")
        epoch = int(batch["capture"].rsplit(":", 1)[1])
        return f"{epoch:020d}-{canonical_digest_v1(cycle)}.json"

    def _read_packet(self, path, context):
        if path.is_symlink():
            raise ValueError("SLOT2_DDO_PATH_CHANGED")
        packet = json.loads(path.read_bytes())
        batch = packet["batch"]
        if (
            packet["digest"] != canonical_digest_v1(batch)
            or batch["context"] != context
            or self._name(batch) != path.name
        ):
            raise ValueError("SLOT2_DDO_BATCH_MISMATCH")
        return packet

    def _bookings(self, context):
        """Read only the Paper owner's immutable reversal commits, never replay a fill."""
        profile = json.loads((self.root / "paper-profile.json").read_bytes())
        if canonical_digest_v1(profile) != self.profile_digest:
            raise ValueError("SLOT2_DDO_PROFILE_CHANGED")
        binding = profile["instrument_binding"]["selection_integrity_digest"]
        by_decision = {}
        by_cycle = {}
        for path in (self.root / "reversals").glob("*.json"):
            if path.resolve() != path:
                raise ValueError("SLOT2_DDO_PATH_CHANGED")
            record = json.loads(path.read_bytes())
            plan, fill = record["plan"], record["fill"]
            decision, cycle = plan["decision_id"], plan["cycle_id"]
            if (
                not decision
                or decision in by_decision
                or cycle in by_cycle
                or not cycle.startswith(context["session"] + ":occupied:")
                or not cycle.endswith(":" + context["lane"])
                or plan["binding_digest"] != binding
                or plan["episode_id"] != path.stem
                or fill["instrument_id"] != context["instrument"]
                or fill["fill_id"] != "direct-reversal:" + canonical_digest_v1(plan)
            ):
                raise ValueError("SLOT2_DDO_FOREIGN_BOOKING")
            by_decision[decision] = record
            by_cycle[cycle] = decision
        return by_decision, by_cycle

    @staticmethod
    def _check_booking(batch, bookings):
        by_decision, by_cycle = bookings
        decision = batch["decision"]
        record = by_decision.get(decision)
        if record is None and batch["cycle"] not in by_cycle:
            return
        # A pending switch can execute on a later mark. Bind to the original
        # episode and L10 evidence, not the execution packet's price or hash.
        if (
            by_cycle.get(batch["cycle"]) != decision
            or batch["switched"] is not True
            or (batch["regime"], record["fill"]["side"]) not in {("bull", "BUY"), ("bear", "SELL")}
            or record["plan"]["episode_id"] != batch["episode"]
            or record["plan"]["scope_seal_id"] != batch["seal"]
            or record["plan"]["scope_digest"] != batch["scope"]
        ):
            raise ValueError("SLOT2_DDO_BOOKING_MISMATCH")

    @staticmethod
    def _validate_rows(batch):
        for row in batch["records"]:
            validate_canonical_record_v0(row)
            if row["cycle_id"] != batch["capture"] or row["correlation_id"] != batch["correlation"]:
                raise ValueError("SLOT2_DDO_FOREIGN_RECORD")

    def drain(self):
        """One consumer per session. Resume unacknowledged packets in cycle order."""
        context = self._context()
        ledger = AppendOnlyDdoLedgerV0(self.ledger_path, reuse_validated_append_index=True)
        completed = []
        expected = {}
        pending = []
        if ledger.writer_lock_path().is_symlink():
            raise ValueError("SLOT2_DDO_PATH_CHANGED")
        with exclusive_v1(self.directory / ".consumer.lock"):
            bookings = self._bookings(context)
            cycles = self.directory / "cycles"
            receipts = self.directory / "receipts"
            if any(not (cycles / p.name).is_file() for p in receipts.glob("*.json")):
                raise ValueError("SLOT2_DDO_PACKET_MISSING")
            for path in sorted(cycles.glob("*.json")):
                ack = self.directory / "receipts" / path.name
                if ack.is_symlink():
                    raise ValueError("SLOT2_DDO_PATH_CHANGED")
                packet = self._read_packet(path, context)
                batch = packet["batch"]
                self._check_booking(batch, bookings)
                records = batch["records"]
                ids = [r["record_id"] for r in records]
                receipt = dict(
                    batch=packet["digest"],
                    decision=batch["decision"],
                    records=ids,
                    status="DDO_APPENDED",
                    authority="NONE",
                )
                if len(set(ids)) != len(ids) or set(ids).intersection(expected):
                    raise ValueError("SLOT2_DDO_DUPLICATE_RECORD")
                expected.update(zip(ids, records, strict=True))
                if ack.exists():
                    if json.loads(ack.read_bytes()) != receipt:
                        raise ValueError("SLOT2_DDO_RECEIPT_MISMATCH")
                    continue
                self._validate_rows(batch)
                for row in records:
                    result = ledger.append(row)
                    if (
                        result.status not in {"APPENDED", "IDEMPOTENT_REPLAY"}
                        or result.record_id != row["record_id"]
                    ):
                        raise ValueError("SLOT2_DDO_APPEND_UNPROVEN")
                pending.append((ack, receipt))
            # Only the consumer pays for the cold read. A prior receipt alone
            # cannot prove that the journal still contains the original rows.
            if expected:
                actual = {
                    r["record_id"]: dict(r) for r in ledger.read_all() if r["record_id"] in expected
                }
                if actual != expected:
                    raise ValueError("SLOT2_DDO_READBACK_MISMATCH")
            for ack, receipt in pending:
                immutable_json_v1(ack, receipt)
                completed.append(receipt)
        return completed

    def missing_decisions(self):
        """Audit a closed probe against independent Paper outcomes, never invent lost rows."""
        context = self._context()
        # A crash can leave a committed reversal without either a timing
        # receipt or a public result. Its decision still requires a packet.
        bookings = self._bookings(context)
        by_decision, _ = bookings
        expected = set(by_decision)
        for path in (self.root / "public").glob("*/result.json"):
            if path.resolve() != path:
                raise ValueError("SLOT2_DDO_PATH_CHANGED")
            result = json.loads(path.read_bytes())
            if result["status"] in ("WAIT", "NET_REVERSAL_BOOKED") and result.get("decision_id"):
                expected.add(result["decision_id"])
        for path in (self.root / "confirmations").glob("*.json"):
            if path.resolve() != path:
                raise ValueError("SLOT2_DDO_PATH_CHANGED")
            confirm = json.loads(path.read_bytes())
            if (
                confirm["lane"] != context["lane"]
                or confirm["session"] != context["session"]
                or confirm["native_id"] != context["instrument"]
            ):
                raise ValueError("SLOT2_DDO_FOREIGN_CONFIRMATION")
            record = by_decision.get(confirm["decision_id"])
            if (
                record is None
                or confirm["cycle_id"] != record["plan"]["cycle_id"]
                or confirm["binding_digest"] != record["plan"]["binding_digest"]
                or confirm["fill_id"] != record["fill"]["fill_id"]
                or confirm["execution_mark_sha256"] != record["plan"]["source_hashes"]["mark"]
            ):
                raise ValueError("SLOT2_DDO_FOREIGN_CONFIRMATION")
        for path in (self.directory / "cycles").glob("*.json"):
            batch = self._read_packet(path, context)["batch"]
            self._check_booking(batch, bookings)
            expected.discard(batch["decision"])
        return sorted(expected)


class Slot2PaperDdoBuffer:
    """One Paper producer and one separate consumer. RAM acceptance is not a durable ACK."""

    def __init__(self, handoff, *, capacity):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("SLOT2_DDO_CAPACITY_REQUIRED")
        self.handoff = handoff
        self._context = handoff._context()
        self._capacity = capacity
        self._items = deque()
        self._consumer = Lock()
        self.gaps = 0
        self.memory = None
        self.recovered = 0
        self.memory_error = None
        self._prior = deque()
        self._prior_bookings = None
        self.turn_observer = None

    def enable_restart(self):
        """Driver lock held. Accept only the original session's complete packets."""
        try:
            self.memory = Slot2PaperDdoMemory(self.handoff, self._capacity)
        except (ImportError, OSError, ValueError, AttributeError, MemoryError) as exc:
            self.memory_error = type(exc).__name__
            return
        self._prior.extend(self.memory.recover())

    @property
    def pending(self):
        return len(self._prior) + len(self._items)

    def restore_one(self):
        """Consumer only. Check pre-crash identities before publishing any recovered row."""
        if not self._prior:
            return False
        if self._prior_bookings is None:
            self._prior_bookings = self.handoff._bookings(self._context)
        _, pos, raw = self._prior[0]
        try:
            batch = self.handoff._decode(raw, self._context)["batch"]
            self.handoff._name(batch)
            self.handoff._check_booking(batch, self._prior_bookings)
            self.handoff._validate_rows(batch)
        except Exception:
            self.memory.rejected += 1
        else:
            self.handoff._store(raw)
            self.recovered += 1
        self.memory.release(pos)
        self._prior.popleft()
        return True

    def offer(self, host, market, cycle, observer):
        """Never wait for consumer I/O. Report every rejected decision to the caller."""
        decision = cycle.replay.evidence.decision_id
        if self.pending >= self._capacity:
            reason = "BUFFER_FULL"
        else:
            try:
                raw = self.handoff._freeze(host, market, cycle, observer, self._context)
            except (OSError, ValueError, TypeError, LookupError, AttributeError) as exc:
                reason = f"CAPTURE_REJECTED:{type(exc).__name__}"
            else:
                try:
                    pos = self.memory.put(raw) if self.memory else None
                except (OSError, ValueError, OverflowError, MemoryError) as exc:
                    self.memory_error = type(exc).__name__
                    pos = None
                commitment = None
                if self.turn_observer is not None:
                    try:
                        commitment = self.turn_observer.observe(raw, market)
                    except Exception:
                        # A missing research read must never reject a buffered DDO packet.
                        self.turn_observer = None
                self._items.append((pos, raw, commitment))
                return dict(status="BUFFERED", decision=decision, authority="NONE")
        self.gaps += 1
        return dict(status="OBSERVATION_GAP", decision=decision, reason=reason, authority="NONE")

    def persist_one(self):
        """Consumer only. Keep the oldest packet on any error, including ENOSPC."""
        with self._consumer:
            if not self._items:
                return None
            pos, raw, commitment = self._items[0]
            if commitment is not None:
                # The research write must never block DDO recovery or be retried on replay.
                self._items[0] = (pos, raw, None)
                try:
                    witness(self.handoff.directory, commitment)
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "TURN_WITNESS_FAILED %s", type(exc).__name__
                    )
            digest = self.handoff._store(raw)
            if pos is not None:
                self.memory.release(pos)
            self._items.popleft()
            return digest


class Slot2PaperDdoWriter:
    """One writer for the driver's occupied interval, including an open-session resume."""

    def __init__(self, host, *, capacity=768):
        self.host = host
        self.handoff = Slot2PaperDdoHandoff.for_session(host)
        self.observer = Slot2PaperObserverV1(self.handoff.ledger_path, lane=self.handoff.lane)
        self.buffer = None
        self.capacity = capacity
        self._wake = Event()
        self._stop = Event()
        self._thread = Thread(
            target=self._consume,
            name="slot5-paper-ddo" if self.handoff.lane == "LANE_5" else "slot2-paper-ddo",
        )
        self._gaps = []
        self._error = None
        self._failures = 0

    def __enter__(self):
        if self.host._slot2_ddo is not None:
            raise ValueError("SLOT2_DDO_WRITER_ALREADY_ATTACHED")
        self.host._slot2_ddo = self
        try:
            self.buffer = Slot2PaperDdoBuffer(self.handoff, capacity=self.capacity)
            self.buffer.enable_restart()
            if self.handoff.lane == "LANE_5":
                try:
                    self.buffer.turn_observer = TurnObserver.open(self.handoff, self.host.profile)
                except Exception as exc:
                    logging.getLogger(__name__).warning("TURN_LOAD_FAILED %s", type(exc).__name__)
            self._wake.set()
            self._thread.start()
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            # Even a failed observer must not restore synchronous writes on the Core path.
            self._failed(exc)
        return self

    def observe(self, host, market, cycle):
        decision = cycle.replay.evidence.decision_id
        if host is not self.host or self.buffer is None or self._thread.ident is None:
            self._gaps.append(dict(decision=decision, reason="WRITER_UNAVAILABLE"))
            return
        report = self.buffer.offer(host, market, cycle, self.observer.capture)
        if report["status"] == "BUFFERED":
            self._wake.set()
        else:
            self._gaps.append(report)

    def _failed(self, exc):
        self._failures += 1
        self._error = type(exc).__name__

    def _consume(self):
        # Persist every original packet promptly. Amortise the full ledger read
        # across batches. Always check existing packets again at window end.
        pending_readback = 0
        starting = True
        while True:
            self._wake.wait()
            self._wake.clear()
            closing = self._stop.is_set()
            try:
                if starting:
                    while self.buffer.restore_one():
                        pass
                    starting = False
                    if self.handoff.directory.exists() and not closing:
                        self.handoff.drain()
                while self.buffer.persist_one() is not None:
                    pending_readback += 1
                    if pending_readback >= 128:
                        pending_readback = 0
                        self.handoff.drain()
                if closing:
                    self.handoff.drain()
                    self._error = None
            except Exception as exc:
                self._failed(exc)
                if not closing:
                    self._stop.wait(0.25)
                    self._wake.set()
            if closing:
                return

    def __exit__(self, *exc_info):
        self.host._slot2_ddo = None
        self._stop.set()
        self._wake.set()
        if self._thread.ident is not None:
            self._thread.join()
        memory = self.buffer.memory if self.buffer else None
        if memory is not None:
            try:
                memory.close()
            except OSError as exc:
                self._failed(exc)
        # This is a separate observation report. Never edit a booking or its digest.
        try:
            try:
                missing = self.handoff.missing_decisions()
            except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
                # A rejected source means coverage is unknown. Never leave an
                # earlier successful report as the latest status in this case.
                self._failed(exc)
                missing = None
            pending = self.buffer.pending if self.buffer else 0
            rejected = memory.rejected if memory else 0
            complete = not (missing or self._error or self._gaps or pending or rejected)
            count = sum(1 for _ in (self.handoff.directory / "cycles").glob("*.json"))
            status = "DDO_VERIFIED" if count else "NO_DDO_PACKETS"
            report = dict(
                status=status if complete else "DDO_INCOMPLETE",
                packets=count,
                restart_memory=dict(
                    mode="POSIX_SHM" if memory else "PROCESS_ONLY",
                    error=self.buffer.memory_error if self.buffer else self._error,
                    recovered=self.buffer.recovered if self.buffer else 0,
                    rejected=rejected,
                    oversized=memory.unprotected if memory else 0,
                ),
                authority="NONE",
                context=self.handoff._context(),
                rejected=self._gaps,
                missing_packets=missing,
                pending=pending,
                failures=self._failures,
                error=self._error,
            )
            path = self.handoff.directory / "status.json"
            if path.is_symlink():
                raise ValueError("SLOT2_DDO_PATH_CHANGED")
            durable_bytes_v1(path, canonical_bytes_v1(report))
            if not complete:
                logging.getLogger(__name__).warning("SLOT2_DDO_INCOMPLETE %s", path)
        except Exception as exc:
            logging.getLogger(__name__).warning("SLOT2_DDO_REPORT_FAILED %s", type(exc).__name__)
        if self.buffer and self.buffer.turn_observer is not None:
            try:
                self.buffer.turn_observer.save(self.handoff.directory)
            except Exception as exc:
                logging.getLogger(__name__).warning("TURN_READ_FAILED %s", type(exc).__name__)
