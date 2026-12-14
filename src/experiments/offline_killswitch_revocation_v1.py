"""DEV-only replay of a signed withdrawal of the currently active release."""

from dataclasses import asdict, dataclass
import re

from src.experiments.offline_killswitch_fill_evidence_v1 import _ns
from src.experiments.offline_killswitch_integrity_v1 import IntegrityEvidenceV1, ProjectionReadV1
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.ops.filegate_recovery_authority_v1 import (
    FilegateAuthorityError,
    verify_filegate_revocation_v1,
)
from src.ops.full_core_live_path_composition_root_v1.durable_filegate_join_v1 import (
    BOOLEAN_READER,
    JOIN_SOURCE_READER,
    JOIN_SEAM_ID,
    DurableFilegateJoinEvidenceV1,
    DurableKillSwitchEvidenceStatusV1,
)

REVOCATION_SOURCE = "DEV_FILEGATE_REVOCATION_V1"


def _reader(value, path, blocked):
    if (
        type(value) is not DurableFilegateJoinEvidenceV1
        or value.state_path != path
        or value.state_name != ("KILLED" if blocked else "ACTIVE")
        or value.evidence_status != DurableKillSwitchEvidenceStatusV1.TRUSTED_PRESENT.value
        or value.blocked is not blocked
        or value.boolean_reader_blocked is not blocked
        or value.contradictory is not False
        or value.env_overlay_used_as_durable_evidence is not False
        or value.join_seam_id != JOIN_SEAM_ID
        or value.source_reader != JOIN_SOURCE_READER
        or value.reason_codes != ("DURABLE_FILEGATE_TRUSTED_PRESENT", BOOLEAN_READER)
    ):
        raise DdoValidationError("KS_R06_READER_UNPROVEN")


@dataclass(frozen=True)
class RevocationEvidenceV1:
    active: IntegrityEvidenceV1
    issuer_hex: str
    revocation: dict
    received_utc: str
    prior_reader: DurableFilegateJoinEvidenceV1

    def reference_bytes(self):
        return canonical_json_dumps_v0(
            dict(
                source=REVOCATION_SOURCE,
                active=sha256_hex_v0(self.active.reference_bytes().decode()),
                issuer=self.issuer_hex,
                envelope=self.revocation,
                received=self.received_utc,
                reader=asdict(self.prior_reader),
            )
        ).encode()

    def assess(self, session_id, decision_time_utc):
        if (
            type(self.active) is not IntegrityEvidenceV1
            or self.active.assess(session_id, decision_time_utc)[0] != "ABSENT"
        ):
            raise DdoValidationError("KS_R06_ACTIVE_UNPROVEN")
        b = self.active.before
        _reader(self.prior_reader, self.active.store_id, False)
        if not _ns(b.known_at_utc) <= _ns(self.received_utc) <= _ns(decision_time_utc):
            raise DdoValidationError("KS_R06_RECEIPT_TIME")
        try:
            target = verify_filegate_revocation_v1(self.revocation, self.issuer_hex)
        except FilegateAuthorityError as err:
            raise DdoValidationError("KS_R06_SIGNATURE") from err
        if target != b.verify()["filegate_release_sha256"]:
            raise DdoValidationError("KS_R06_OTHER_RELEASE")
        return "PRESENT", self.received_utc, target


@dataclass(frozen=True)
class RevocationResponseV1:
    after: ProjectionReadV1
    causes: tuple[str, ...]
    revoked_sha256: str
    reader: DurableFilegateJoinEvidenceV1
    observed_utc: str

    def digest(self, replay_pin):
        return sha256_hex_v0(
            canonical_json_dumps_v0(
                dict(
                    replay=replay_pin,
                    after=self.after.facts(),
                    causes=self.causes,
                    revoked=self.revoked_sha256,
                    reader=asdict(self.reader),
                    observed=self.observed_utc,
                )
            )
        )

    def measure(self, evidence, review, blocked, replay_pin, pin):
        condition, receipt, target = evidence.assess(review.session_id, review.decision_time_utc)
        active = evidence.active
        a = self.after
        if (
            type(a) is not ProjectionReadV1
            or self.digest(replay_pin) != pin
            or blocked is not True
            or condition != review.protected_condition
            or receipt != review.reference_known_at_utc
            or target != self.revoked_sha256
            or self.causes != ("R06",)
            or a.generation != active.before.generation + 1
            or a.published != a.authority_projection
        ):
            raise DdoValidationError("KS_R06_RESPONSE_MISMATCH")
        p = a.verify()
        event = p.get("filegate_stop_id")
        if (
            p["state"] != "KILLED"
            or p.get("trigger_reason") != "FILEGATE_RELEASE_REVOKED"
            or p.get("filegate_release_sha256") is not None
            or type(event) is not str
            or not re.fullmatch("[0-9a-f]{32}", event)
            or type(p.get("killed_at")) is not str
        ):
            raise DdoValidationError("KS_R06_STOP_UNPROVEN")
        _reader(self.reader, active.store_id, True)
        trigger = p["killed_at"] + "Z"
        if (
            not _ns(receipt)
            <= _ns(trigger)
            <= _ns(a.known_at_utc)
            <= _ns(self.observed_utc)
            <= _ns(review.decision_time_utc)
        ):
            raise DdoValidationError("KS_R06_CHRONOLOGY")
        # A sampled veto bounds the first effect. Only score unambiguous intervals.
        lo = _ns(trigger) - _ns(receipt)
        hi = _ns(self.observed_utc) - _ns(receipt)
        w = active.window
        timing = "UNKNOWN"
        if w:
            if lo > w.latest_ns:
                timing = "TOO_LATE"
            elif hi < w.earliest_ns:
                timing = "TOO_EARLY"
            elif w.earliest_ns <= lo and hi <= w.latest_ns:
                timing = "ACCEPTABLE"
        return dict(
            condition=condition,
            known_at_utc=receipt,
            trigger_utc=trigger,
            veto_observed_utc=self.observed_utc,
            trigger_latency_ns=lo,
            veto_upper_bound_ns=hi,
            timing=timing,
            incident_id=event,
            history_sha256=pin,
            identity_digest=target,
            before=active.before.facts(),
            after=a.facts(),
            causes=self.causes,
            window=asdict(w) if w else None,
            issuer=evidence.issuer_hex,
        )
