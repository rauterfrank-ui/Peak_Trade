"""Bounded Demo session clock, separate from Core/L10 and trading authority."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re

SLOT3_TESTNET_DURATION_SECONDS = 7200
ENTRY_PROBE_ACTION = "START_SLOT3_DEMO_SINGLE_SIGNAL_FROM_FILL"
SEARCH_SECONDS = 3600
_LEGACY_DURATION_SECONDS = 3600
CLOSE_CONFIRMATION_TIMEOUT_SECONDS = 120

_DIGEST = re.compile(r"[0-9a-f]{64}")


def utc_v1(value):
    if type(value) is not str:
        raise ValueError("BTC_DEMO_SESSION_UTC_REQUIRED")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("BTC_DEMO_SESSION_UTC_REQUIRED")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True)
class BoundedDemoSessionRegistrationV1:
    session_id: str
    account_identity: str
    instrument_id: str
    started_at_utc: str
    operator_start_digest: str
    native_id: str
    duration_seconds: int = SLOT3_TESTNET_DURATION_SECONDS
    lane_id: str = "LANE_3"
    execution_environment: str = "TESTNET"

    # Keep the original identity stable for grants, fills and earlier cost receipts.
    interruptions: tuple[tuple[str, str, str], ...] = ()
    clock_digest: str | None = None
    single_signal_probe: bool = False
    first_booking_utc: str | None = None
    first_booking_source: str | None = None

    def __post_init__(self):
        if type(self.interruptions) is list:
            object.__setattr__(
                self, "interruptions", tuple(tuple(row) for row in self.interruptions)
            )

    def original_v1(self):
        record = asdict(self)
        del (
            record["interruptions"],
            record["clock_digest"],
            record["first_booking_utc"],
            record["first_booking_source"],
        )
        if not self.single_signal_probe:
            del record["single_signal_probe"]
        return record

    def record_v1(self):
        record = self.original_v1()
        if self.interruptions or self.first_booking_utc is not None:
            record.update(
                interruptions=[list(item) for item in self.interruptions],
                clock_digest=self.clock_digest,
            )
        if self.first_booking_utc is not None:
            record.update(
                first_booking_utc=self.first_booking_utc,
                first_booking_source=self.first_booking_source,
            )
        return record

    def _clock_digest(self):
        return sha256(
            json.dumps(
                [self.original_v1(), self.interruptions]
                + (
                    [self.first_booking_utc, self.first_booking_source]
                    if self.single_signal_probe
                    else []
                ),
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

    def validate_v1(self):
        self._validated_end()

    def _validated_end(self):
        if (
            not all(
                type(s) is str and s and s == s.strip()
                for s in (self.session_id, self.account_identity, self.instrument_id)
            )
            or type(self.operator_start_digest) is not str
            or not _DIGEST.fullmatch(self.operator_start_digest)
            or type(self.duration_seconds) is not int
            or self.duration_seconds
            not in (SLOT3_TESTNET_DURATION_SECONDS, _LEGACY_DURATION_SECONDS)
            or (self.lane_id, self.execution_environment) != ("LANE_3", "TESTNET")
            or not isinstance(self.native_id, str)
            or not re.fullmatch(r"[A-Z0-9]+-USD_UM(?:_XPERP)?-[0-9]{6}", self.native_id)
        ):
            raise ValueError("BTC_DEMO_SESSION_REGISTRATION_SCOPE_INVALID")
        previous = utc_v1(self.started_at_utc)
        end = previous + timedelta(seconds=self.duration_seconds)
        if type(self.interruptions) is not tuple or self.clock_digest != (
            self._clock_digest() if self.interruptions or self.first_booking_utc else None
        ):
            raise ValueError("SLOT3_CLOCK_CHANGED")
        if type(self.single_signal_probe) is not bool:
            raise ValueError("SLOT3_CLOCK_CHANGED")
        if self.single_signal_probe:
            if (
                self.interruptions
                or self.duration_seconds != SLOT3_TESTNET_DURATION_SECONDS
                or self.session_id.lower().startswith("slot3-demo-scheduled-")
            ):
                raise ValueError("SLOT3_PROBE_SCOPE")
            limit = previous + timedelta(seconds=SEARCH_SECONDS)
            if self.first_booking_utc is not None:
                booked = utc_v1(self.first_booking_utc)
                if not previous <= booked < limit or not _DIGEST.fullmatch(
                    self.first_booking_source or ""
                ):
                    raise ValueError("SLOT3_PROBE_CLOCK")
                return booked + timedelta(seconds=self.duration_seconds)
            end = limit
        if self.first_booking_utc is not None or self.first_booking_source is not None:
            raise ValueError("SLOT3_PROBE_CLOCK")
        seen = set()
        for start, resume, head in self.interruptions:
            begin, until = utc_v1(start), utc_v1(resume)
            if (
                not re.fullmatch(r"slot3-demo-scheduled-[1-9][0-9]*", self.session_id)
                or self.duration_seconds != SLOT3_TESTNET_DURATION_SECONDS
                or not _DIGEST.fullmatch(head)
                or head in seen
                or not previous <= begin < end
                or until <= begin
            ):
                raise ValueError("SLOT3_INTERRUPTION_INVALID")
            seen.add(head)
            end += until - begin
            previous = until
        return end

    @property
    def deadline_utc(self):
        return self._validated_end().isoformat()

    def digest_v1(self):
        self.validate_v1()
        return sha256(
            json.dumps(self.original_v1(), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


def _resume_scheduled_clock_v1(owner, original, interruption, now_utc, expiry_ms):
    """Only the locked host resumes a previously registered RUNNING session."""
    with owner._lock:
        control = owner._bounded_demo_session_control
        if (
            owner._closed_owner
            or owner._storage_failed
            or owner._store is None
            or validate_session_control_v1(owner, control) != original
            or control["phase"] != "RUNNING"
            or interruption["head"] != owner._store.head
            or interruption["registration"] != original.digest_v1()
            or interruption["clock"] != original.clock_digest
        ):
            raise ValueError("SLOT3_RECOVERY_HEAD_CHANGED")
        window = (interruption["at"], now_utc, owner._store.head)
        updated = replace(original, interruptions=original.interruptions + (window,))
        updated = replace(updated, clock_digest=updated._clock_digest())
        if (
            utc_v1(updated.deadline_utc).timestamp() + CLOSE_CONFIRMATION_TIMEOUT_SECONDS
            >= expiry_ms / 1000
        ):
            raise ValueError("SLOT3_RECOVERY_CONTRACT_EXPIRY")
        record = dict(control, registration=updated.record_v1())
        validate_session_control_v1(owner, record)
        owner._bounded_demo_session_control = record
        owner._persist_locked()
        return updated


def validate_session_control_v1(owner, record):
    from src.ops.btc_demo_session_pending_v1 import ENDED_PENDING, validate_pending_end_v1

    if record is None:
        return None
    if type(record) is not dict or record.get("phase") not in {
        ENDED_PENDING,
        "RUNNING",
        "CLOSING",
        "CLOSED",
        "MANUALLY_CLOSED",
        "COMPLETED_NO_ENTRY",
    }:
        raise ValueError("BTC_DEMO_SESSION_CONTROL_INVALID")
    keys = {"registration", "registration_digest", "phase"}
    if record["phase"] == ENDED_PENDING:
        keys.add("pending_end_receipt")
    if record["phase"] in {"CLOSING", "CLOSED"}:
        keys.add("close_plan")
    if record["phase"] == "COMPLETED_NO_ENTRY":
        keys.add("no_entry_receipt")
    if record["phase"] == "CLOSED":
        keys.add("close_receipt")
    if record["phase"] == "MANUALLY_CLOSED":
        keys.update(("close_receipt", "manual_close_originals"))
    if set(record) != keys:
        raise ValueError("BTC_DEMO_SESSION_CONTROL_INVALID")
    # Never infer a longer window when reloading an existing session.
    if type(record["registration"]) is not dict or "duration_seconds" not in record["registration"]:
        raise ValueError("BTC_DEMO_SESSION_CONTROL_INVALID")
    registration = BoundedDemoSessionRegistrationV1(**record["registration"])
    registration.validate_v1()
    from src.ops.slot3_demo_ranked_binding_v1 import (
        RankedDemoBoundV1,
        validate_ranked_budget_binding_v1,
    )

    selected = owner._demo_bound
    if registration.single_signal_probe and not isinstance(selected, RankedDemoBoundV1):
        raise ValueError("SLOT3_PROBE_SCOPE")
    if isinstance(selected, RankedDemoBoundV1):
        if (
            not validate_ranked_budget_binding_v1(selected, account=registration.account_identity)
            or json.loads(selected.upstream_rank_order_witness)["session"]
            != registration.session_id
        ):
            raise ValueError("SLOT3_DEMO_RANKED_REGISTRATION_BINDING_REQUIRED")
    bound = owner._lane_bindings.get("LANE_3", {}).get("bound", {})
    if (
        owner.execution_environment_v1() != "TESTNET"
        or registration.account_identity != owner._account_identity
        or registration.instrument_id != bound.get("instrument_id")
        or registration.native_id != bound.get("venue_native_id")
        or registration.digest_v1() != record["registration_digest"]
    ):
        raise ValueError("BTC_DEMO_SESSION_CONTROL_SCOPE_MISMATCH")
    if record["phase"] in {"CLOSING", "CLOSED"}:
        from src.ops.btc_demo_session_close_v1 import validate_close_plan_v1

        validate_close_plan_v1(owner, registration, record["close_plan"])
    if record["phase"] == "CLOSED":
        from src.ops.btc_demo_session_close_reconciliation_v1 import validate_close_receipt_v1

        validate_close_receipt_v1(owner, record)
    if record["phase"] == "COMPLETED_NO_ENTRY":
        from src.ops.btc_demo_runtime_no_entry_v1 import validate_no_entry_v1

        validate_no_entry_v1(owner, registration, record["no_entry_receipt"])
    if record["phase"] == "MANUALLY_CLOSED":
        from src.ops.btc_demo_manual_close_v1 import validate_manual_close

        validate_manual_close(owner, record)
    if record["phase"] == ENDED_PENDING:
        validate_pending_end_v1(owner, registration, record["pending_end_receipt"])
    return registration


def require_risk_window_v1(owner, *, now_utc):
    registration = validate_session_control_v1(owner, owner._bounded_demo_session_control)
    if registration is None:
        # Existing explicitly called standalone dispatch is not a bounded host.
        # The future bounded-host entrypoint must require a registration.
        return None
    now = utc_v1(now_utc)
    active_since = (
        registration.interruptions[-1][1]
        if registration.interruptions
        else registration.started_at_utc
    )
    if owner._bounded_demo_session_control["phase"] != "RUNNING" or not utc_v1(
        active_since
    ) <= now < utc_v1(registration.deadline_utc):
        raise ValueError("BTC_DEMO_SESSION_NEW_RISK_WINDOW_CLOSED")
    return registration


def register_session_locked_v1(owner, registration, *, expected_head, now_utc):
    if type(registration) is not BoundedDemoSessionRegistrationV1:
        raise ValueError("BTC_DEMO_ORIGINAL_SESSION_REGISTRATION_REQUIRED")
    registration.validate_v1()
    if (
        registration.interruptions
        or registration.first_booking_utc is not None
        or registration.duration_seconds != SLOT3_TESTNET_DURATION_SECONDS
    ):
        raise ValueError("BTC_DEMO_SESSION_REGISTRATION_SCOPE_INVALID")
    if (
        owner._store is None
        or owner._storage_failed
        or owner._closed_owner
        or owner._store.head != expected_head
        or owner._bounded_demo_session_control is not None
        or owner._by_key
        or not 0 <= (utc_v1(now_utc) - utc_v1(registration.started_at_utc)).total_seconds() <= 5
    ):
        raise ValueError("BTC_DEMO_FRESH_SESSION_START_REQUIRED")
    record = dict(
        registration=registration.record_v1(),
        registration_digest=registration.digest_v1(),
        phase="RUNNING",
    )
    validate_session_control_v1(owner, record)
    owner._bounded_demo_session_control = record
    owner._persist_locked()
    return dict(record)
