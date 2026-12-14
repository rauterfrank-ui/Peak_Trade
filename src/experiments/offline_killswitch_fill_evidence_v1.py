"""Read-only DEV replay of one fill-integrity check. No state-file or venue access."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
    learning_event_time_key_v0,
)
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.ops.execution_ghosv_fill_quantity_v1 import build_execution_fill_quantity_incident_v1
from src.ops.full_core_live_path_composition_root_v1.full_core_exchange_reconciliation_offline_provider_v1 import (
    SIMULATION_OFFLINE,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_exchange_reconciliation_v1 import (
    EvidenceLayer,
    FullCoreExchangeReconciliationIdentityV1,
    FullCoreExchangeReconciliationSnapshotV1,
    LocalSubmitOutcome,
    OUTCOME_CONFIRMED_FILLED,
    RECONCILIATION_PROVIDER_OFFLINE_STUB,
    adjudicate_full_core_exchange_reconciliation_v1,
)
from src.risk_layer.kill_switch.state import KillSwitchEvent, KillSwitchState, validate_transition

FILL_SOURCE = "DEV_FILL_QUANTITY_INTEGRITY_V1"


def _ns(utc: str) -> int:
    second, fraction = learning_event_time_key_v0(utc)
    delta = second - datetime(1970, 1, 1)
    return (delta.days * 86400 + delta.seconds) * 10**9 + int(fraction)


@dataclass(frozen=True)
class ResponseWindowV1:
    """Predeclared offline assessment window from receipt, both ends inclusive."""

    known_at_utc: str
    earliest_ns: int
    latest_ns: int


@dataclass(frozen=True)
class FillQuantityEvidenceV1:
    identity: FullCoreExchangeReconciliationIdentityV1
    snapshot: FullCoreExchangeReconciliationSnapshotV1
    local_submit_outcome: LocalSubmitOutcome
    window: ResponseWindowV1 | None = None

    def reference_bytes(self) -> bytes:
        return canonical_json_dumps_v0(
            {
                "source": FILL_SOURCE,
                "identity_digest": self.identity.identity_digest(),
                "snapshot": self.snapshot.to_dict(),
                "submit": self.local_submit_outcome.value,
                "window": asdict(self.window) if self.window is not None else None,
            }
        ).encode()

    def assess(self, session_id: str, decision_time_utc: str) -> tuple[str, str, str]:
        """Determine condition without access to the response or subsequent economics."""
        i, s = self.identity, self.snapshot
        if (
            type(i) is not FullCoreExchangeReconciliationIdentityV1
            or type(s) is not FullCoreExchangeReconciliationSnapshotV1
            or i.execution_environment != "DEV"
            or s.provider != RECONCILIATION_PROVIDER_OFFLINE_STUB
            or s.simulation_mode != SIMULATION_OFFLINE
            or type(self.local_submit_outcome) is not LocalSubmitOutcome
            or self.local_submit_outcome
            in {LocalSubmitOutcome.NOT_SUBMITTED, LocalSubmitOutcome.TRANSPORT_REJECT}
            or s.transport_failures
            or s.snapshot_freshness_proven is not True
            or any(
                type(v) is not str or not v or v.strip() != v or v == "UNKNOWN"
                for v in (
                    i.account_identity,
                    i.instrument_id,
                    i.native_id,
                    i.clordid,
                    i.submit_attempt_id,
                    i.envelope_identity,
                    i.envelope_digest,
                )
            )
        ):
            raise DdoValidationError("KS_FILL_UNBOUND_SOURCE")
        orders = [e for e in s.evidence_items if e.layer is EvidenceLayer.EXCHANGE_ORDER_STATE]
        fills = [e for e in s.evidence_items if e.layer is EvidenceLayer.EXCHANGE_FILL_STATE]
        if len(orders) != 1 or not fills or len(s.evidence_items) != 1 + len(fills):
            raise DdoValidationError("KS_FILL_INCOMPLETE_WITNESSES")
        order = orders[0].payload
        venue_id = order.get("ordId")
        if (
            type(venue_id) is not str
            or not venue_id.strip()
            or venue_id.strip() != venue_id
            or not order.get("sz")
            or not order.get("accFillSz")
            or any(
                not (f.payload.get("fillId") or f.payload.get("tradeId"))
                or not f.payload.get("fillSz")
                for f in fills
            )
        ):
            raise DdoValidationError("KS_FILL_INCOMPLETE_WITNESSES")
        # Require one atomic acquisition. A fixture placeholder, a later poll or
        # an exchange timestamp alone cannot establish decision-time knowledge.
        receipt = orders[0].received_at
        known = _ns(receipt)
        for item in s.evidence_items:
            if (
                item.freshness_proven is not True
                or item.response_status != "200"
                or item.environment != "DEV"
                or item.account != i.account_identity
                or item.instrument != i.instrument_id
                or item.payload.get("ordId") != venue_id
                or item.payload.get("clOrdId") != i.clordid
                or item.payload.get("instId") != i.native_id
                or item.received_at != receipt
                or not re.fullmatch(r"[1-9][0-9]{12}", item.observed_at)
                or item.observed_at != str(item.payload.get("uTime") or item.payload.get("cTime"))
                or int(item.observed_at) * 10**6 > known
                or known > _ns(decision_time_utc)
            ):
                raise DdoValidationError("KS_FILL_WITNESS_MISMATCH")
        w = self.window
        if w is not None and (
            type(w) is not ResponseWindowV1
            or type(w.earliest_ns) is not int
            or type(w.latest_ns) is not int
            or not 0 <= w.earliest_ns <= w.latest_ns
            or _ns(w.known_at_utc) > min(int(e.observed_at) * 10**6 for e in s.evidence_items)
        ):
            raise DdoValidationError("KS_FILL_INVALID_WINDOW")
        args = dict(identity=i, snapshot=s, local_submit_outcome=self.local_submit_outcome)
        decision = adjudicate_full_core_exchange_reconciliation_v1(**args)
        incident = build_execution_fill_quantity_incident_v1(
            session_id=session_id,
            observed_at=datetime.fromisoformat(receipt[:-1] + "+00:00"),
            decision=decision,
            **args,
        )
        if incident is not None:
            return "PRESENT", receipt, incident.reconciliation_reason
        if decision.outcome == OUTCOME_CONFIRMED_FILLED and decision.reconciliation_complete:
            return "ABSENT", receipt, decision.outcome
        raise DdoValidationError("KS_FILL_UNRESOLVED")


@dataclass(frozen=True)
class RecordedInterventionV1:
    """Externally bound DEV event and original reconciliation references."""

    event: KillSwitchEvent
    known_at_utc: str
    identity_digest: str
    snapshot_sha256: str

    def digest(self, replay_pin: str) -> str:
        return sha256_hex_v0(
            canonical_json_dumps_v0(
                {
                    "replay": replay_pin,
                    "event": self.event.to_dict(),
                    "identity_digest": self.identity_digest,
                    "snapshot_sha256": self.snapshot_sha256,
                    "known_at_utc": self.known_at_utc,
                }
            )
        )


def measure_fill_response_v1(
    *,
    evidence: FillQuantityEvidenceV1,
    session_id: str,
    decision_time_utc: str,
    blocked: bool,
    replay_pin: str,
    intervention: RecordedInterventionV1 | None,
    expected_intervention_sha256: str | None,
) -> dict[str, Any]:
    condition, receipt, reason = evidence.assess(session_id, decision_time_utc)
    w = evidence.window
    result = {
        "identity_digest": evidence.identity.identity_digest(),
        "snapshot_sha256": sha256_hex_v0(canonical_json_dumps_v0(evidence.snapshot.to_dict())),
        "incident_id": None,
        "condition": condition,
        "reason": reason,
        "known_at_utc": receipt,
        "window": asdict(w) if w else None,
        "trigger_utc": None,
        "latency_ns": None,
        "timing": None,
        "intervention_sha256": None,
    }
    if not blocked:
        if intervention is not None or expected_intervention_sha256 is not None:
            raise DdoValidationError("KS_FILL_CONTRADICTORY_RESPONSE")
        if condition == "PRESENT" and (
            w is None or _ns(decision_time_utc) - _ns(receipt) <= w.latest_ns
        ):
            raise DdoValidationError("KS_FILL_RESPONSE_NOT_DUE_OR_UNBOUND")
        return result
    if (
        type(intervention) is not RecordedInterventionV1
        or type(intervention.event) is not KillSwitchEvent
        or intervention.identity_digest != result["identity_digest"]
        or intervention.snapshot_sha256 != result["snapshot_sha256"]
        or intervention.digest(replay_pin) != expected_intervention_sha256
    ):
        raise DdoValidationError("KS_FILL_MISSING_OR_FOREIGN_TRANSITION")
    event = intervention.event
    if (
        event.previous_state is not KillSwitchState.ACTIVE
        or event.new_state is not KillSwitchState.KILLED
        or event.triggered_by != "execution_ghosv"
        or not re.fullmatch(r"EXECUTION_GHOSV:[a-f0-9]{64}", event.trigger_reason)
    ):
        raise DdoValidationError("KS_FILL_NOT_FIRST_EXECUTION_STOP")
    validate_transition(event.previous_state, event.new_state)
    # KillSwitch.trigger records datetime.utcnow(), i.e. naive UTC at microsecond resolution.
    ts = event.timestamp
    utc = (
        (ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc))
        .isoformat()
        .replace("+00:00", "Z")
    )
    if not _ns(receipt) <= _ns(utc) <= _ns(intervention.known_at_utc) <= _ns(decision_time_utc):
        raise DdoValidationError("KS_FILL_TRANSITION_TIME_MISMATCH")
    delay = _ns(utc) - _ns(receipt)
    result.update(
        trigger_utc=utc,
        intervention_known_at_utc=intervention.known_at_utc,
        incident_id=event.trigger_reason.split(":", 1)[1],
        intervention_sha256=expected_intervention_sha256,
    )
    if condition == "PRESENT":
        result["latency_ns"] = delay
        if w is None:
            result["timing"] = "UNKNOWN"
        else:
            result["timing"] = (
                "TOO_EARLY"
                if delay < w.earliest_ns
                else "TOO_LATE"
                if delay > w.latest_ns
                else "ACCEPTABLE"
            )
    return result
