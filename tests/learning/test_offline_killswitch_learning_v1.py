"""Offline case fixtures only. No operational switch or slot journal."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.experiments.offline_killswitch_learning_v1 import (
    OfflineKillSwitchReviewV1,
    admit_offline_killswitch_v1,
    replay_pin_v1,
)
from src.learning.deterministic_decision_outcome_v0.optimization_provenance_eligibility_v1 import (
    evaluate_optimization_provenance_eligibility_v1,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    evaluate_self_learning_provenance_eligibility_v1,
)
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)

_NOW = "2026-09-01T10:00:00.123456789Z"
_LATER = "2026-09-01T10:00:00.123456790Z"


def _case(blocked=True, condition="PRESENT", allowed=True, **changes):
    context = SafetyKernelOfflineReplayContextV0(
        killswitch_blocked=blocked, safety_decision_allowed=allowed
    )
    review = OfflineKillSwitchReviewV1(
        source="INDEPENDENT_OFFLINE_SAFETY_REVIEW_V1",
        session_id="demo",
        cycle_index=1,
        repository_sha="a" * 40,
        config_hash="b" * 64,
        reference_snapshot_digest=sha256(b"independent test fixture").hexdigest(),
        decision_time_utc=_NOW,
        reference_as_of_utc=_NOW,
        reference_known_at_utc=_NOW,
        protected_condition=condition,
    )
    review = replace(review, **changes)
    return dict(
        expected_replay_sha256=replay_pin_v1(
            review.digest(), evaluate_offline_safety_kernel_boundary_v0(context).input_digest
        ),
        review=review,
        reference_snapshot=b"independent test fixture",
        expected_review_sha256=review.digest(),
        context=context,
        evaluation_time_utc=_LATER,
    )


@pytest.mark.parametrize(
    "blocked,condition,expected",
    [
        (True, "PRESENT", "TRUE_POSITIVE"),
        (True, "ABSENT", "FALSE_POSITIVE"),
        (False, "PRESENT", "FALSE_NEGATIVE"),
        (False, "ABSENT", "TRUE_NEGATIVE"),
    ],
)
def test_review_to_state_and_readback(tmp_path, blocked, condition, expected):
    case = _case(blocked, condition, allowed=False)
    result = admit_offline_killswitch_v1(tmp_path, **case)
    ledger = AppendOnlyDdoLedgerV0(Path(result["ledger_path"]))
    rows = ledger.read_all()
    assert len(rows) == 6 + int(blocked)
    assert rows[1]["record_id"] == result["attribution"]["decision_event_ref"]
    assert (
        rows[1]["decision_time_information_set_ref"]
        == "ks.review." + case["expected_review_sha256"]
    )
    assert result["attribution"]["kill_switch_correctness"] == expected
    assert result["attribution"]["kill_switch_timing_label"] in (None, "UNKNOWN")
    state = rows[-1]
    assert state["state_version"] == 1
    assert state["last_economic_score"] == "UNKNOWN"
    assert state["last_safety_score"] == (
        "SAFETY_CONTRACT_SATISFIED"
        if expected.startswith("TRUE")
        else "SAFETY_CONTRACT_NOT_SATISFIED"
    )
    assert result["learning_evidence"]["safety_score_label"] == state["last_safety_score"]
    assert state["can_mutate_safety"] is result["external_effect_authorized"] is False
    p = state["outcome_evidence_provenance"]
    assert p["decision_timestamp_utc"] == _NOW and p["evaluation_timestamp_utc"] == _LATER
    assert p["outcome_semantic_class"] == "DDO_OBSERVATION_ONLY"
    assert p["ddo_ledger_environment"] == "dev" and p["fill_source_type"] == "NO_FILL"
    assert not evaluate_optimization_provenance_eligibility_v1(result["learning_evidence"]).admitted
    for row in (state, ledger.get(state["outcome_record_ref"])):
        assert (
            evaluate_self_learning_provenance_eligibility_v1(row).reason_code
            == "KILL_SWITCH_REQUIRES_VERIFIED_OFFLINE_HANDOFF"
        )
    assert admit_offline_killswitch_v1(tmp_path, **case)["idempotent_replay"]
    assert ledger.read_all() == rows


@pytest.mark.parametrize(
    "changes",
    [
        {"condition": "UNKNOWN"},
        {"condition": None},
        {"reference_known_at_utc": _LATER},
        {"reference_as_of_utc": _LATER},
        {"source": "PAPER"},
        {"source": "SHADOW"},
        {"source": "TESTNET"},
        {"source": "safety.kernel"},
        {"source": "LIVE"},
        {"config_hash": "UNKNOWN"},
        {"reference_snapshot_digest": "UNKNOWN"},
        {"repository_sha": "UNKNOWN"},
        {"cycle_index": True},
    ],
)
def test_bad_reference_never_creates_learning_state(tmp_path, changes):
    with pytest.raises(DdoValidationError, match="KILL_SWITCH_"):
        admit_offline_killswitch_v1(tmp_path, **_case(**changes))
    assert not list(tmp_path.iterdir())


def test_response_and_review_cannot_be_substituted(tmp_path):
    case = _case()
    for changes, reason in (
        (dict(context=replace(case["context"], killswitch_blocked=False)), "REPLAY_INPUT"),
        (dict(review=replace(case["review"], protected_condition="ABSENT")), "REVIEW_PIN"),
        (dict(reference_snapshot=b"wrong snapshot"), "SNAPSHOT_MISMATCH"),
        (dict(expected_replay_sha256="UNKNOWN"), "REPLAY_INPUT"),
        (dict(evaluation_time_utc="2026-09-01T10:00:00.123456788Z"), "INFORMATION_TIME"),
        (dict(context=replace(case["context"], killswitch_blocked=1)), "NOT_ISOLATED"),
    ):
        with pytest.raises(DdoValidationError, match=reason):
            admit_offline_killswitch_v1(tmp_path, **(case | changes))
    assert not list(tmp_path.iterdir())


def test_two_cycles_and_restarts(tmp_path):
    first = admit_offline_killswitch_v1(tmp_path, **_case())
    second = admit_offline_killswitch_v1(
        tmp_path,
        **_case(
            False,
            cycle_index=3,
            decision_time_utc=_LATER,
            reference_as_of_utc=_LATER,
            reference_known_at_utc=_LATER,
        ),
    )
    state = second["learning_state_record"]
    assert state["prior_state_record_ref"] == first["learning_state_record"]["record_id"]
    assert state["state_version"] == 2
    assert state["last_safety_score"] == "SAFETY_CONTRACT_NOT_SATISFIED"
    ledger = Path(first["ledger_path"])
    before = ledger.read_bytes()
    assert admit_offline_killswitch_v1(tmp_path, **_case())["idempotent_replay"]
    with pytest.raises(DdoValidationError, match="OUT_OF_ORDER"):
        admit_offline_killswitch_v1(tmp_path, **_case(cycle_index=2))
    with pytest.raises(DdoValidationError, match="CASE_CONFLICT"):
        admit_offline_killswitch_v1(tmp_path, **_case(condition="ABSENT"))
    other = admit_offline_killswitch_v1(tmp_path, **_case(config_hash="f" * 64))
    assert other["learning_state_record"]["state_version"] == 1
    assert ledger.read_bytes() == before


def test_missing_state_recovers_from_persisted_bundle(tmp_path, monkeypatch):
    from src.experiments import (
        offline_killswitch_learning_v1 as owner,
    )

    def fail(*args, **kwargs):
        raise OSError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(owner, "ingest_evaluation_bundle_into_learning_state_v1", fail)
        with pytest.raises(OSError, match="interrupted"):
            admit_offline_killswitch_v1(tmp_path, **_case())
    ledger = AppendOnlyDdoLedgerV0(next(tmp_path.rglob("*.jsonl")))
    assert len(ledger.read_all()) == 6
    with pytest.raises(DdoValidationError, match="PENDING_CASE"):
        admit_offline_killswitch_v1(tmp_path, **_case(cycle_index=2))
    assert not evaluate_self_learning_provenance_eligibility_v1(ledger.read_all()[3]).admitted
    result = admit_offline_killswitch_v1(tmp_path, **_case())
    assert len(ledger.read_all()) == 7
    Path(result["manifest_path"]).write_text("{}")
    with pytest.raises(DdoValidationError, match="IMMUTABLE_CONFLICT"):
        admit_offline_killswitch_v1(tmp_path, **_case())
