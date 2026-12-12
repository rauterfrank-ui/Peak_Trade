"""Opt-in handoff for isolated ranked Slot 2 Paper probes. No host activation."""

from dataclasses import dataclass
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
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from .slot2_paper_scope_watch_v1 import watches_slot2


@dataclass(frozen=True)
class Slot2PaperDdoHandoff:
    root: Path
    profile_digest: str

    @classmethod
    def for_session(cls, host):
        if not watches_slot2(host) or host.profile["authority"] != "NONE":
            raise ValueError("SLOT2_DDO_PAPER_ONLY")
        return cls(host.root, canonical_digest_v1(host.profile))

    @property
    def directory(self):
        return self.root / "slot2-ddo"

    @property
    def ledger_path(self):
        return (
            self.root
            / ENTRY_MARK_STATE_DIRECTORY
            / "LANE_2"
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
            or binding["lane_id"] != "LANE_2"
            or binding["session_id"] != self.root.name
            or profile["ranked_config"]["session_id"] != self.root.name
        ):
            raise ValueError("SLOT2_DDO_PROFILE_CHANGED")
        return dict(
            profile=self.profile_digest,
            session=self.root.name,
            lane="LANE_2",
            instrument=binding["venue_native_id"],
            revision=profile["repository_sha"],
            authority="NONE",
        )

    def publish(self, host, market, cycle, observer):
        """Freeze one observation batch. No ledger access and no claim of a fill."""
        context = self._context()
        scope = read_occupied_scope_mark_snapshot_v1(host.cursor_root)
        mark = scope["mark"]
        if (
            self != self.for_session(host)
            or host.cursor_root != self.ledger_path.parent
            or market.slot != host.slot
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
        name = self._name(batch)
        path = self.directory / "cycles" / name
        if path.is_symlink():
            raise ValueError("SLOT2_DDO_PATH_CHANGED")
        record = dict(batch=batch, digest=canonical_digest_v1(batch))
        immutable_json_v1(path, record)
        return record["digest"]

    def _name(self, batch):
        cycle = batch["cycle"]
        prefix = f"{self.root.name}:occupied:{int(batch['event'] * 1000)}"
        if (
            cycle not in (prefix + ":LANE_2", prefix + ":" + batch["mark_hash"] + ":LANE_2")
            or not batch["capture"].startswith(cycle + ":cycle:")
            or batch["correlation"] != "ddo.corr." + cycle
            or not all(batch[k] for k in ("records", "decision", "seal", "scope", "episode"))
        ):
            raise ValueError("SLOT2_DDO_CYCLE_MISMATCH")
        epoch = int(batch["capture"].rsplit(":", 1)[1])
        return f"{epoch:020d}-{canonical_digest_v1(cycle)}.json"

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
            cycles = self.directory / "cycles"
            receipts = self.directory / "receipts"
            if any(not (cycles / p.name).is_file() for p in receipts.glob("*.json")):
                raise ValueError("SLOT2_DDO_PACKET_MISSING")
            for path in sorted(cycles.glob("*.json")):
                ack = self.directory / "receipts" / path.name
                if path.is_symlink() or ack.is_symlink():
                    raise ValueError("SLOT2_DDO_PATH_CHANGED")
                packet = json.loads(path.read_bytes())
                batch = packet["batch"]
                if (
                    packet["digest"] != canonical_digest_v1(batch)
                    or batch["context"] != context
                    or self._name(batch) != path.name
                ):
                    raise ValueError("SLOT2_DDO_BATCH_MISMATCH")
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
                for row in records:
                    validate_canonical_record_v0(row)
                    if (
                        row["cycle_id"] != batch["capture"]
                        or row["correlation_id"] != batch["correlation"]
                    ):
                        raise ValueError("SLOT2_DDO_FOREIGN_RECORD")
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
