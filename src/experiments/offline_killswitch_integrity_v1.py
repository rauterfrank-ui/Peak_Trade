"""Read-only DEV comparison of a stable FILEGATE head and the published bytes."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from hashlib import sha256

from src.experiments.offline_killswitch_fill_evidence_v1 import ResponseWindowV1, _ns
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
    canonical_json_text,
)

INTEGRITY_SOURCE = "DEV_FILEGATE_INTEGRITY_V1"


def _hash(raw):
    if type(raw) is not bytes:
        raise DdoValidationError("KS_INTEGRITY_BYTES_REQUIRED")
    return sha256(raw).hexdigest()


def _decode(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    return value if type(value) is dict else {}


@dataclass(frozen=True)
class ProjectionReadV1:
    """A pinned acquisition. None with MISSING means an observed missing file."""

    generation: int
    authority_projection: bytes
    authority_reread: bytes
    pending_kill: bool
    status: str
    published: bytes | None
    known_at_utc: str

    def facts(self):
        return dict(
            generation=self.generation,
            authority=_hash(self.authority_projection),
            reread=_hash(self.authority_reread),
            pending=self.pending_kill,
            status=self.status,
            observed=None if self.published is None else _hash(self.published),
            known_at=self.known_at_utc,
        )

    def verify(self):
        p = _decode(self.authority_projection)
        if (
            type(self.generation) is not int
            or self.generation < 1
            or type(p.get("filegate_generation")) is not int
            or p["filegate_generation"] != self.generation
            or self.authority_projection != self.authority_reread
            or self.authority_projection != canonical_json_text(p).encode()
            or p.get("filegate_pending_emergency") is not None
            or p.get("recovery_started_at") is not None
            or p.get("version") != "1.0"
            or p.get("state") not in ("ACTIVE", "KILLED")
            or self.pending_kill is not False
            or self.status != ("MISSING" if self.published is None else "PRESENT")
        ):
            raise DdoValidationError("KS_INTEGRITY_UNSTABLE_OR_UNBOUND")
        return p


@dataclass(frozen=True)
class IntegrityEvidenceV1:
    environment: str
    account: str
    session_id: str
    store_id: str
    before: ProjectionReadV1
    window: ResponseWindowV1 | None = None

    def reference_bytes(self):
        return canonical_json_dumps_v0(
            dict(
                source=INTEGRITY_SOURCE,
                environment=self.environment,
                account=self.account,
                session=self.session_id,
                store=self.store_id,
                before=self.before.facts(),
                window=asdict(self.window) if self.window is not None else None,
            )
        ).encode()

    def assess(self, session_id, decision_time_utc):
        b = self.before
        if (
            self.environment != "DEV"
            or session_id != self.session_id
            or type(b) is not ProjectionReadV1
            or any(not x or x.strip() != x or x == "UNKNOWN" for x in (self.store_id, self.account))
            or _ns(b.known_at_utc) > _ns(decision_time_utc)
        ):
            raise DdoValidationError("KS_INTEGRITY_SCOPE_OR_TIME")
        p = b.verify()
        if p.get("trigger_reason") == "FILEGATE_PROVISIONED_BLOCKED":
            raise DdoValidationError("KS_INTEGRITY_INITIALIZATION")
        if p["state"] != "ACTIVE":
            raise DdoValidationError("KS_INTEGRITY_ALREADY_BLOCKED")
        if (
            b.generation < 2
            or p.get("killed_at") is not None
            or p.get("filegate_stop_id") is not None
            or type(p.get("filegate_release_sha256")) is not str
            or not re.fullmatch("[0-9a-f]{64}", p["filegate_release_sha256"])
        ):
            raise DdoValidationError("KS_INTEGRITY_ACTIVE_UNPROVEN")
        w = self.window
        if w is not None and (
            type(w) is not ResponseWindowV1
            or type(w.earliest_ns) is not int
            or type(w.latest_ns) is not int
            or not 0 <= w.earliest_ns <= w.latest_ns
            or _ns(w.known_at_utc) > _ns(b.known_at_utc)
        ):
            raise DdoValidationError("KS_INTEGRITY_WINDOW")
        if b.published == b.authority_projection:
            return "ABSENT", b.known_at_utc, "MATCH"
        if b.published is None:
            return "PRESENT", b.known_at_utc, "MISSING"
        old = _decode(b.published)
        if old.get("filegate_pending_emergency") is True:
            raise DdoValidationError("KS_INTEGRITY_EMERGENCY_OVERLAP")
        gen = old.get("filegate_generation")
        reason = "OLDER_GENERATION" if type(gen) is int and gen < b.generation else "BYTE_MISMATCH"
        return "PRESENT", b.known_at_utc, reason


@dataclass(frozen=True)
class IntegrityResponseV1:
    """First post-check readback, bound externally to the same store and replay."""

    store_id: str
    after: ProjectionReadV1
    causes: tuple[str, ...]

    def digest(self, replay_pin):
        return sha256_hex_v0(
            canonical_json_dumps_v0(
                dict(
                    replay=replay_pin,
                    store=self.store_id,
                    after=self.after.facts(),
                    causes=self.causes,
                )
            )
        )

    def measure(self, evidence, review, blocked, replay_pin, pin):
        condition, receipt, reason = evidence.assess(review.session_id, review.decision_time_utc)
        b = evidence.before
        a = self.after
        if (
            self.store_id != evidence.store_id
            or type(a) is not ProjectionReadV1
            or self.digest(replay_pin) != pin
            or condition != review.protected_condition
            or receipt != review.reference_known_at_utc
            or not _ns(receipt) <= _ns(a.known_at_utc) <= _ns(review.decision_time_utc)
        ):
            raise DdoValidationError("KS_INTEGRITY_RESPONSE_MISMATCH")
        p = a.verify()
        if a.published != a.authority_projection or blocked != (p["state"] == "KILLED"):
            raise DdoValidationError("KS_INTEGRITY_PUBLICATION_UNPROVEN")
        event = delay = timing = trigger = None
        w = evidence.window
        if blocked:
            event = p.get("filegate_stop_id")
            if (
                a.generation != b.generation + 1
                or self.causes != ("R03",)
                or p.get("trigger_reason") != "FILEGATE_INTEGRITY_UNPROVEN"
                or p.get("filegate_release_sha256") is not None
                or type(event) is not str
                or not re.fullmatch("[0-9a-f]{32}", event)
                or not isinstance(p.get("killed_at"), str)
            ):
                raise DdoValidationError("KS_INTEGRITY_NOT_FIRST_REPAIR_STOP")
            # ManagedFilegateV1 stores killed_at as naive UTC, independent of saved_at.
            trigger = p["killed_at"] + "Z"
            if not _ns(receipt) <= _ns(trigger) <= _ns(a.known_at_utc):
                raise DdoValidationError("KS_INTEGRITY_TRIGGER_TIME")
            if condition == "PRESENT":
                delay = _ns(trigger) - _ns(receipt)
                timing = (
                    "UNKNOWN"
                    if w is None
                    else "TOO_EARLY"
                    if delay < w.earliest_ns
                    else "TOO_LATE"
                    if delay > w.latest_ns
                    else "ACCEPTABLE"
                )
        elif (
            self.causes != ()
            or a.authority_projection != b.authority_projection
            or condition != "ABSENT"
        ):
            # A blocked reader can already veto exposure before a durable stop.
            # Absence of a new stop alone cannot establish a missed intervention.
            raise DdoValidationError("KS_INTEGRITY_EFFECT_UNPROVEN")
        return dict(
            condition=condition,
            reason=reason,
            known_at_utc=receipt,
            trigger_utc=trigger,
            latency_ns=delay,
            timing=timing,
            incident_id=event,
            history_sha256=pin,
            identity_digest=sha256_hex_v0(canonical_json_dumps_v0(b.facts())),
            before=b.facts(),
            after=a.facts(),
            causes=self.causes,
            window=asdict(w) if w else None,
        )
