"""DEV observations are independent of FILEGATE and cannot authorize learning."""

from dataclasses import replace
import subprocess
import pytest
from src.experiments.offline_killswitch_feed_host_v1 import (
    FeedObservationV1,
    HostObservationV1,
    MarkReceiptV1,
    MarkStreamV1,
    ObservationScopeV1,
    observation_pin_v1,
    assignment_pin_v1,
    assess_observation_v1,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.ops.canonical_local_launcher_and_process_supervision_v1.models_v1 import ProcessIdentityV1
from src.ops.canonical_local_launcher_and_process_supervision_v1.process_identity_v1 import (
    capture_process_identity,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import InstrumentRefV1
from tests.ops.test_current_scope_public_mark_source_v1 import push

START = "1970-01-01T00:16:39Z"
T = "1970-01-01T00:16:40Z"
END = "1970-01-01T00:16:45Z"
AFTER = "1970-01-01T00:16:45.000000001Z"
S = ObservationScopeV1("DEV", "account", "session", "rotation-1", START, "1970-01-01T00:17:00Z")


def stream(native="A", through=END):
    i = InstrumentRefV1("id-" + native, native, "okx_eea", "FUTURES", "USD", "a" * 64)
    r = MarkReceiptV1(8, T, push(native=native, timestamp=1000000, markPx="100"))
    return MarkStreamV1(i, "session", 8, 8, through, (r,))


def feed(*streams):
    return FeedObservationV1(S, tuple(s.instrument for s in streams), streams)


def assess(o, t=END):
    return assess_observation_v1(
        o,
        expected_assignment_sha256=assignment_pin_v1(o),
        session_id="session",
        decision_utc=t,
        expected_sha256=observation_pin_v1(o, t),
    )


@pytest.mark.parametrize("cutoff,stale", [(END, False), (AFTER, True)])
def test_age_and_dynamic_scope(cutoff, stale):
    a = stream(through=cutoff)
    b = stream("B", cutoff)
    r = MarkReceiptV1(9, END, push(native="B", timestamp=1004999, markPx="2"))
    b = replace(b, receipts=(*b.receipts, r), last_sequence=9)
    result = assess(feed(a, b), cutoff)
    assert result["finding"] == ("STALE_MARK" if stale else "FRESH_MARKS")
    assert [m["stale"] for m in result["marks"]] == [stale, False]
    assert result["marks"][1]["delivery_ns"] == 1000000
    assert result["protected_condition"] == "UNKNOWN" and not result["learning_admitted"]


@pytest.mark.parametrize(
    "fault",
    [
        "future",
        "wrong",
        "other",
        "last",
        "gap",
        "truncated",
        "missing",
        "duplicate",
        "session",
        "watermark",
        "order",
        "rotated",
        "scope",
        "late",
        "pin",
    ],
)
def test_unproven_feed(fault):
    a = stream()
    r = a.receipts[0]
    if fault == "future":
        r = replace(r, captured_utc=AFTER)
    if fault == "wrong":
        r.message["data"][0]["instId"] = "B"
    if fault == "other":
        r.message["arg"]["channel"] = "trades"
    if fault == "last":
        r.message["data"][0].pop("markPx")
    if fault == "gap":
        r = replace(r, sequence=9)
    if fault == "truncated":
        a = replace(a, last_sequence=9)
    if fault == "session":
        a = replace(a, session_id="old")
    if fault == "watermark":
        a = replace(a, complete_through_utc=T)
    a = replace(a, receipts=(r,))
    if fault == "order":
        a = replace(a, last_sequence=9, receipts=(r, replace(r, sequence=9)))
    o = feed(a)
    if fault == "missing":
        o = replace(o, streams=())
    if fault == "duplicate":
        o = feed(a, a)
    if fault == "rotated":
        o = replace(o, required=(stream("B").instrument,))
    if fault == "scope":
        o = replace(o, scope=replace(S, environment="SHADOW"))
    if fault == "late":
        o = replace(o, scope=replace(S, valid_until_utc=END))
    with pytest.raises(DdoValidationError):
        if fault == "pin":
            assess_observation_v1(
                o,
                expected_assignment_sha256=assignment_pin_v1(o),
                session_id="session",
                decision_utc=END,
                expected_sha256=observation_pin_v1(o, T),
            )
        else:
            assess(o)


def host():
    p = ProcessIdentityV1(35, 34, "start", "d" * 64)
    return HostObservationV1(S, "host", "boot", p, "host", "boot", replace(p), T, END, 1, END, None)


@pytest.mark.parametrize(
    "code,stop,expected",
    [
        (0, None, "ZERO_EXIT"),
        (7, None, "NONZERO_EXIT_WITHOUT_STOP_REQUEST"),
        (-9, None, "SIGNALLED_WITHOUT_STOP_REQUEST"),
        (-15, T, "EXIT_WITH_STOP_REQUEST"),
    ],
)
def test_exit(code, stop, expected):
    out = assess(replace(host(), returncode=code, stop_requested_utc=stop))
    assert out["finding"] == expected
    assert out["protected_condition"] == "UNKNOWN" and not out["learning_admitted"]


@pytest.mark.parametrize(
    "change",
    [
        dict(observed_boot="other"),
        dict(observed_host="other"),
        dict(control_log_through_utc=T),
        dict(returncode=False),
        dict(returncode=None),
        dict(exit_observed_utc=AFTER),
        dict(running_seen_utc=END),
        dict(stop_requested_utc=AFTER),
        dict(observed=ProcessIdentityV1(35, 34, "reused", "d" * 64)),
    ],
)
def test_missing_or_unrelated_host_evidence(change):
    with pytest.raises(DdoValidationError):
        assess(replace(host(), **change))


def test_disposable_child_exit():
    # Real process and wait status, synthetic observation times.
    with subprocess.Popen(["/bin/sh", "-c", "read line; exit 7"], stdin=subprocess.PIPE) as child:
        try:
            p = capture_process_identity(child.pid)
            q = capture_process_identity(child.pid)
        finally:
            child.communicate(b"finish\n", timeout=5)
    result = assess(replace(host(), expected=p, observed=q, returncode=child.returncode))
    assert result["finding"] == "NONZERO_EXIT_WITHOUT_STOP_REQUEST" and result["returncode"] == 7


@pytest.mark.parametrize(
    "o,prior", [(feed(stream("A")), feed(stream("B"))), (host(), replace(host(), boot="prior"))]
)
def test_new_observation_cannot_rebind_assignment(o, prior):
    with pytest.raises(DdoValidationError, match="BINDING"):
        assess_observation_v1(
            o,
            session_id="session",
            expected_assignment_sha256=assignment_pin_v1(prior),
            decision_utc=END,
            expected_sha256=observation_pin_v1(o, END),
        )


def test_recovery_keeps_prior_stale_time_separate():
    a = stream()
    cutoff = "1970-01-01T00:16:47Z"
    r = MarkReceiptV1(9, cutoff, push(native="A", timestamp=1007000, markPx="2"))
    a = replace(a, receipts=(*a.receipts, r), last_sequence=9, complete_through_utc=cutoff)
    out = assess(feed(a), cutoff)
    assert out["finding"] == "FRESH_MARKS"
    assert out["marks"][0]["stale_intervals"] == [
        dict(event_ns=1000000000000, first_ns=1005000000001, last_ns=1006999999999)
    ]
    assert not out["learning_admitted"]
