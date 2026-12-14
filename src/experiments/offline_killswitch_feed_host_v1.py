"""Independent DEV observations for R01/R02. No switch state or recovery input."""

from dataclasses import asdict, dataclass
import re

from src.experiments.offline_killswitch_fill_evidence_v1 import _ns
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.ops.canonical_local_launcher_and_process_supervision_v1.models_v1 import ProcessIdentityV1
from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import InstrumentRefV1
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.ws_channel_normalizers_v1 import (
    normalize_ws_payload_to_canonical_facts_v1,
    PublicWsNormalizeError,
)


def _bound(*items):
    return all(type(x) is str and x and x.strip() == x and x != "UNKNOWN" for x in items)


@dataclass(frozen=True)
class ObservationScopeV1:
    environment: str
    account: str
    session_id: str
    assignment_id: str
    valid_from_utc: str
    valid_until_utc: str


@dataclass(frozen=True)
class MarkReceiptV1:
    sequence: int
    captured_utc: str
    message: dict


@dataclass(frozen=True)
class MarkStreamV1:
    instrument: InstrumentRefV1
    session_id: str
    first_sequence: int
    last_sequence: int
    complete_through_utc: str
    receipts: tuple[MarkReceiptV1, ...]


@dataclass(frozen=True)
class FeedObservationV1:
    scope: ObservationScopeV1
    required: tuple[InstrumentRefV1, ...]
    streams: tuple[MarkStreamV1, ...]


@dataclass(frozen=True)
class HostObservationV1:
    """One supervised child. Return code uses the POSIX subprocess convention."""

    scope: ObservationScopeV1
    host: str
    boot: str
    expected: ProcessIdentityV1
    observed_host: str
    observed_boot: str
    observed: ProcessIdentityV1
    running_seen_utc: str
    exit_observed_utc: str
    returncode: int
    control_log_through_utc: str
    stop_requested_utc: str | None


def assignment_pin_v1(o):
    """Seal the expected scope independently before observing the outcome."""
    if type(o) is FeedObservationV1:
        target = dict(channel="mark-price", required=[asdict(i) for i in o.required])
    elif type(o) is HostObservationV1:
        target = dict(host=o.host, boot=o.boot, process=asdict(o.expected))
    else:
        raise DdoValidationError("KS_OBSERVATION_REQUIRED")
    return sha256_hex_v0(canonical_json_dumps_v0(dict(scope=asdict(o.scope), target=target)))


def observation_pin_v1(observation, decision_utc):
    return sha256_hex_v0(
        canonical_json_dumps_v0(
            dict(
                source=type(observation).__name__,
                observation=asdict(observation),
                decision=decision_utc,
            )
        )
    )


def _mark(stream, scope, decision):
    if (
        type(stream) is not MarkStreamV1
        or stream.session_id != scope.session_id
        or type(stream.first_sequence) is not int
        or type(stream.last_sequence) is not int
        or stream.first_sequence < 0
        or type(stream.receipts) is not tuple
        or not stream.receipts
        or stream.last_sequence - stream.first_sequence + 1 != len(stream.receipts)
        or _ns(stream.complete_through_utc) != decision
    ):
        raise DdoValidationError("KS_R01_INCOMPLETE")
    previous_capture = _ns(scope.valid_from_utc)
    event = 0
    intervals = []

    def record_until(last_ns):
        # The next capture supersedes this mark at its own timestamp.
        first_ns = max(previous_capture, event + PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS * 10**9 + 1)
        if first_ns <= last_ns:
            intervals.append(dict(event_ns=event, first_ns=first_ns, last_ns=last_ns))

    native = stream.instrument.venue_native_id
    for sequence, r in enumerate(stream.receipts, stream.first_sequence):
        if type(r) is not MarkReceiptV1 or type(r.sequence) is not int or r.sequence != sequence:
            raise DdoValidationError("KS_R01_SEQUENCE")
        msg = r.message
        if (
            type(msg) is not dict
            or type(msg.get("arg")) is not dict
            or msg["arg"].get("channel") != "mark-price"
            or msg["arg"].get("instId") != native
            or type(msg.get("data")) is not list
            or len(msg["data"]) != 1
        ):
            raise DdoValidationError("KS_R01_CHANNEL")
        try:
            facts = normalize_ws_payload_to_canonical_facts_v1(
                msg,
                instrument_ref=stream.instrument.to_dict(),
                captured_at=r.captured_utc,
                session_id=scope.session_id,
            )
        except (PublicWsNormalizeError, ValueError) as err:
            raise DdoValidationError("KS_R01_MARK") from err
        if len(facts) != 1 or facts[0]["fact_kind"] != "MarkPriceFactV1":
            raise DdoValidationError("KS_R01_MARK")
        ts = facts[0]["timestamps"]["venue_event_time_ms"] * 1000000
        capture = _ns(r.captured_utc)
        if not (event < ts <= capture <= decision and previous_capture <= capture):
            raise DdoValidationError("KS_R01_TIME")
        if event:
            record_until(capture - 1)
        previous_capture, event = capture, ts
    record_until(decision)
    age = decision - event
    fresh = classify_live_mark_price_freshness_v1(age_seconds=age / 10**9)
    return dict(
        native=native,
        event_ns=event,
        captured_ns=previous_capture,
        age_ns=age,
        delivery_ns=previous_capture - event,
        stale=fresh.stale,
        stale_intervals=intervals,
    )


def _feed(o, decision):
    if (
        type(o.required) is not tuple
        or not o.required
        or type(o.streams) is not tuple
        or len(o.streams) != len(o.required)
        or any(
            type(i) is not InstrumentRefV1
            or i.venue != "okx_eea"
            or not _bound(*asdict(i).values())
            or not re.fullmatch("[a-f0-9]{64}", i.mapping_provenance_digest)
            for i in o.required
        )
        or len({i.venue_native_id for i in o.required}) != len(o.required)
        or len({i.canonical_instrument_id for i in o.required}) != len(o.required)
        or any(
            type(s) is not MarkStreamV1 or type(s.instrument) is not InstrumentRefV1
            for s in o.streams
        )
        or set(o.required) != {s.instrument for s in o.streams}
    ):
        raise DdoValidationError("KS_R01_SCOPE")
    marks = [_mark(s, o.scope, decision) for s in o.streams]
    return dict(
        cause="R01",
        finding="STALE_MARK" if any(m["stale"] for m in marks) else "FRESH_MARKS",
        marks=marks,
    )


def _host(o, decision):
    p = o.expected
    if (
        type(p) is not ProcessIdentityV1
        or type(o.observed) is not ProcessIdentityV1
        or not _bound(o.host, o.boot, p.process_start_identity, p.cmdline_fingerprint)
        or not re.fullmatch("[a-f0-9]{64}", p.cmdline_fingerprint)
        or any(
            type(v) is not int or v <= 0 for v in (p.pid, p.pgid, o.observed.pid, o.observed.pgid)
        )
        or (o.host, o.boot, p) != (o.observed_host, o.observed_boot, o.observed)
        or type(o.returncode) is not int
        or not -127 <= o.returncode <= 255
    ):
        raise DdoValidationError("KS_R02_IDENTITY_OR_EXIT")
    start = _ns(o.scope.valid_from_utc)
    seen = _ns(o.running_seen_utc)
    end = _ns(o.exit_observed_utc)
    if not start <= seen < end <= decision or _ns(o.control_log_through_utc) != decision:
        raise DdoValidationError("KS_R02_TIME")
    if o.stop_requested_utc is not None:
        if not start <= _ns(o.stop_requested_utc) <= end:
            raise DdoValidationError("KS_R02_STOP_TIME")
        finding = "EXIT_WITH_STOP_REQUEST"
    elif o.returncode == 0:
        finding = "ZERO_EXIT"
    elif o.returncode < 0:
        finding = "SIGNALLED_WITHOUT_STOP_REQUEST"
    else:
        finding = "NONZERO_EXIT_WITHOUT_STOP_REQUEST"
    return dict(
        cause="R02",
        finding=finding,
        returncode=o.returncode,
        last_running_utc=o.running_seen_utc,
        exit_observed_utc=o.exit_observed_utc,
    )


def assess_observation_v1(
    observation, *, session_id, decision_utc, expected_assignment_sha256, expected_sha256
):
    """Report facts as of the cutoff. Neither observation establishes a duty to kill."""
    if type(observation) not in (FeedObservationV1, HostObservationV1):
        raise DdoValidationError("KS_OBSERVATION_REQUIRED")
    s = observation.scope
    decision = _ns(decision_utc)
    if (
        type(s) is not ObservationScopeV1
        or s.environment != "DEV"
        or s.session_id != session_id
        or not _bound(s.account, s.session_id, s.assignment_id)
        or not _ns(s.valid_from_utc) <= decision < _ns(s.valid_until_utc)
        or assignment_pin_v1(observation) != expected_assignment_sha256
        or observation_pin_v1(observation, decision_utc) != expected_sha256
    ):
        raise DdoValidationError("KS_OBSERVATION_BINDING")
    result = (
        _feed(observation, decision)
        if type(observation) is FeedObservationV1
        else _host(observation, decision)
    )
    return dict(
        **result,
        scope=asdict(s),
        decision_utc=decision_utc,
        reference_sha256=expected_sha256,
        assignment_sha256=expected_assignment_sha256,
        protected_condition="UNKNOWN",
        learning_admitted=False,
    )
