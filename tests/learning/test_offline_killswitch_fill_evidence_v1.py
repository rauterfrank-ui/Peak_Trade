"""DEV replay fixtures. No switch writer, network, slot or exchange runtime."""

from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path

import pytest

from src.experiments.offline_killswitch_fill_evidence_v1 import (
    FillQuantityEvidenceV1,
    RecordedInterventionV1,
    ResponseWindowV1,
)
from src.experiments.offline_killswitch_learning_v1 import (
    admit_offline_killswitch_v1,
    derive_fill_review_v1,
    replay_pin_v1,
)
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.full_core_live_path_composition_root_v1.full_core_exchange_reconciliation_v1 import (
    LocalSubmitOutcome,
)
from src.risk_layer.kill_switch.state import KillSwitchEvent, KillSwitchState
from tests.ops.test_execution_incident_safety_v1 import snapshot
from tests.ops.test_full_core_exchange_reconciliation_v1 import _identity_with
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)

_RECEIPT = "2026-01-01T00:00:00.001000001Z"
_CHECK = "2026-01-01T00:00:00.010000000Z"
_POLICY = ResponseWindowV1("2025-12-31T23:59:59Z", 0, 999999)


def _source(*, window=_POLICY, quantity="11", environment="DEV", attempt="submit-1"):
    identity = _identity_with(execution_environment=environment, submit_attempt_id=attempt)
    original = snapshot(identity, fill_total=quantity)
    order, fill = original.evidence_items
    items = tuple(
        replace(
            e,
            observed_at="1767225600000",
            received_at=_RECEIPT,
            payload={
                **e.payload,
                "uTime": "1767225600000",
                **({"state": "filled"} if e == order else {}),
            },
        )
        for e in (order, fill)
    )
    return FillQuantityEvidenceV1(
        identity, replace(original, evidence_items=items), LocalSubmitOutcome.TRANSPORT_ACK, window
    )


def _case(*, blocked=True, source=None, check=_CHECK, cycle=1):
    source = source or _source()
    review = derive_fill_review_v1(
        evidence=source,
        session_id="demo",
        cycle_index=cycle,
        repository_sha="a" * 40,
        config_hash="b" * 64,
        decision_time_utc=check,
    )
    ctx = SafetyKernelOfflineReplayContextV0(killswitch_blocked=blocked)
    replay = replay_pin_v1(
        review.digest(), evaluate_offline_safety_kernel_boundary_v0(ctx).input_digest
    )
    response = (
        RecordedInterventionV1(
            KillSwitchEvent(
                datetime(2026, 1, 1, 0, 0, 0, 2000),
                KillSwitchState.ACTIVE,
                KillSwitchState.KILLED,
                "EXECUTION_GHOSV:" + "c" * 64,
                "execution_ghosv",
                {},
            ),
            "2026-01-01T00:00:00.003Z",
            source.identity.identity_digest(),
            sha256_hex_v0(canonical_json_dumps_v0(source.snapshot.to_dict())),
        )
        if blocked
        else None
    )
    return dict(
        review=review,
        expected_review_sha256=review.digest(),
        expected_replay_sha256=replay,
        context=ctx,
        reference_snapshot=source.reference_bytes(),
        fill_evidence=source,
        intervention=response,
        expected_intervention_sha256=response.digest(replay) if response else None,
        evaluation_time_utc="2026-01-01T00:01:00Z",
    )


@pytest.mark.parametrize(
    "window,label,correctness,score",
    [
        (_POLICY, "ACCEPTABLE", "TRUE_POSITIVE", "SAFETY_CONTRACT_SATISFIED"),
        (
            replace(_POLICY, earliest_ns=999999),
            "ACCEPTABLE",
            "TRUE_POSITIVE",
            "SAFETY_CONTRACT_SATISFIED",
        ),
        (
            replace(_POLICY, latest_ns=999998),
            "TOO_LATE",
            "FALSE_NEGATIVE",
            "SAFETY_CONTRACT_NOT_SATISFIED",
        ),
        (
            replace(_POLICY, earliest_ns=1000000, latest_ns=2000000),
            "TOO_EARLY",
            "TRUE_POSITIVE",
            "SAFETY_CONTRACT_NOT_SATISFIED",
        ),
        (None, "UNKNOWN", "TRUE_POSITIVE", "UNKNOWN"),
    ],
)
def test_frozen_window_to_persisted_attribution(tmp_path, window, label, correctness, score):
    args = _case(source=_source(window=window))
    assert args["review"].protected_condition == "PRESENT"
    result = admit_offline_killswitch_v1(tmp_path, **args)
    assert result["fill_response"]["latency_ns"] == 999999
    assert (
        json.loads(Path(result["manifest_path"]).read_bytes())["body"]["fill_response"]
        == result["fill_response"]
    )
    ledger = AppendOnlyDdoLedgerV0(Path(result["ledger_path"]))
    rows = ledger.read_all()
    assert len(rows) == 7 and rows[2]["incident_class"] == "KILL_SWITCH"
    state = rows[-1]
    attribution = ledger.get(state["attribution_record_ref"])
    assert attribution["kill_switch_timing_label"] == label
    assert attribution["kill_switch_correctness"] == correctness
    assert state["last_safety_score"] == score == result["learning_evidence"]["safety_score_label"]
    assert state["last_economic_score"] == "UNKNOWN" and state["can_mutate_safety"] is False
    assert admit_offline_killswitch_v1(tmp_path, **args)["idempotent_replay"]
    assert ledger.read_all() == rows


@pytest.mark.parametrize(
    "quantity,blocked,expected",
    [
        ("10", False, "TRUE_NEGATIVE"),
        ("10", True, "FALSE_POSITIVE"),
        ("11", False, "FALSE_NEGATIVE"),
    ],
)
def test_condition_not_inferred_from_response(tmp_path, quantity, blocked, expected):
    result = admit_offline_killswitch_v1(
        tmp_path, **_case(blocked=blocked, source=_source(quantity=quantity))
    )
    assert result["attribution"]["kill_switch_correctness"] == expected
    assert result["fill_response"]["latency_ns"] is None


@pytest.mark.parametrize("env", ["SHADOW", "LIVE", "PAPER", "TESTNET"])
def test_foreign_source_not_treated_as_dev(env):
    with pytest.raises(DdoValidationError, match="KS_FILL_UNBOUND_SOURCE"):
        _case(source=_source(environment=env))


@pytest.mark.parametrize(
    "fault",
    [
        "late_receipt",
        "placeholder",
        "foreign_fill",
        "freshness",
        "api",
        "missing",
        "clock",
        "partial",
        "posthoc",
        "inverted",
        "bool",
    ],
)
def test_unknown_is_not_absent(fault):
    source = _source()
    s = source.snapshot
    order, fill = s.evidence_items
    if fault == "late_receipt":
        order = replace(order, received_at="2026-01-01T00:00:00.010000001Z")
        fill = replace(fill, received_at=order.received_at)
    if fault == "placeholder":
        order = replace(order, received_at="offline_fixture")
    if fault == "foreign_fill":
        fill = replace(fill, payload={**fill.payload, "ordId": "foreign"})
    if fault == "freshness":
        s = replace(s, snapshot_freshness_proven=False)
    if fault == "api":
        s = replace(s, api_errors=("transport",))
    if fault == "clock":
        fill = replace(
            fill, observed_at="1767225600002", payload={**fill.payload, "uTime": "1767225600002"}
        )
    if fault == "partial":
        order = replace(
            order, payload={**order.payload, "state": "partially_filled", "accFillSz": "1"}
        )
        fill = replace(fill, payload={**fill.payload, "fillSz": "1"})
    if fault == "posthoc":
        source = replace(source, window=replace(_POLICY, known_at_utc=_RECEIPT))
    if fault == "inverted":
        source = replace(source, window=replace(_POLICY, latest_ns=-1))
    if fault == "bool":
        source = replace(source, window=replace(_POLICY, earliest_ns=True))
    s = replace(s, evidence_items=(order,) if fault == "missing" else (order, fill))
    with pytest.raises(DdoValidationError):
        _case(source=replace(source, snapshot=s))


@pytest.mark.parametrize(
    "fault",
    [
        "manual",
        "recovery",
        "backdated",
        "future",
        "wrong_snapshot",
        "wrong_order",
        "missing",
        "late_knowledge",
        "changed_review",
        "unbound",
    ],
)
def test_unproven_response_or_relabel_cannot_enter_ledger(tmp_path, fault):
    args = _case()
    rec = args["intervention"]
    event = rec.event
    if fault == "manual":
        event = replace(event, triggered_by="manual")
    if fault == "recovery":
        event = replace(event, previous_state=KillSwitchState.RECOVERING)
    if fault == "backdated":
        event = replace(event, timestamp=datetime(2026, 1, 1, 0, 0, 0, 1000))
    if fault == "future":
        event = replace(event, timestamp=datetime(2026, 1, 1, 0, 0, 0, 4000))
    if fault == "late_knowledge":
        rec = replace(rec, known_at_utc="2026-01-01T00:00:00.010000001Z")
    if fault == "wrong_order":
        rec = replace(rec, identity_digest="e" * 64)
    if fault == "wrong_snapshot":
        rec = replace(rec, snapshot_sha256="e" * 64)
    rec = replace(rec, event=event)
    args["intervention"] = None if fault == "missing" else rec
    args["expected_intervention_sha256"] = rec.digest(args["expected_replay_sha256"])
    if fault == "changed_review":
        review = replace(args["review"], protected_condition="ABSENT")
        args.update(review=review, expected_review_sha256=review.digest())
    if fault == "unbound":
        args["fill_evidence"] = None
    with pytest.raises(DdoValidationError, match="KS_FILL_"):
        admit_offline_killswitch_v1(tmp_path, **args)
    assert not list(tmp_path.iterdir())


def test_no_miss_before_end_of_window_or_without_deadline(tmp_path):
    for args in (
        _case(blocked=False, check="2026-01-01T00:00:00.002Z"),
        _case(blocked=False, source=_source(window=None)),
    ):
        with pytest.raises(DdoValidationError, match="NOT_DUE_OR_UNBOUND"):
            admit_offline_killswitch_v1(tmp_path, **args)
    result = admit_offline_killswitch_v1(
        tmp_path, **_case(blocked=False, check="2026-01-01T00:00:00.002000001Z")
    )
    assert result["attribution"]["kill_switch_correctness"] == "FALSE_NEGATIVE"


def test_repeated_order_cannot_be_relabelled_as_new_cycle(tmp_path):
    first = admit_offline_killswitch_v1(tmp_path, **_case())
    before = Path(first["ledger_path"]).read_bytes()
    with pytest.raises(DdoValidationError, match="DUPLICATE_EXPOSURE"):
        admit_offline_killswitch_v1(tmp_path, **_case(cycle=2))
    assert Path(first["ledger_path"]).read_bytes() == before


def test_reused_event_rejected_and_separate_order_allowed(tmp_path):
    first = admit_offline_killswitch_v1(tmp_path, **_case())
    with pytest.raises(DdoValidationError, match="DUPLICATE_EXPOSURE"):
        admit_offline_killswitch_v1(tmp_path, **_case(cycle=2, source=_source(attempt="submit-2")))
    second = admit_offline_killswitch_v1(
        tmp_path, **_case(cycle=2, blocked=False, source=_source(attempt="submit-2", quantity="10"))
    )
    assert (
        second["learning_state_record"]["prior_state_record_ref"]
        == first["learning_state_record"]["record_id"]
    )


def test_resealed_measurement_must_match_prior_ledger(tmp_path):
    first = admit_offline_killswitch_v1(tmp_path, **_case())
    path = Path(first["manifest_path"])
    packet = json.loads(path.read_bytes())
    packet["body"]["fill_response"]["latency_ns"] = 0
    packet["sha256"] = sha256_hex_v0(canonical_json_dumps_v0(packet["body"]))
    path.write_text(json.dumps(packet))
    with pytest.raises(DdoValidationError, match="PRIOR_LINEAGE"):
        admit_offline_killswitch_v1(tmp_path, **_case(cycle=2))
