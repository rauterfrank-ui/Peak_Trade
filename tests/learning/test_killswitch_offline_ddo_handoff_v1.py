"""One offline protection decision, two DDO views, one attributable incident."""

import pytest

from src.learning.deterministic_decision_outcome_v0 import capture_v0 as capture
from src.learning.deterministic_decision_outcome_v0 import offline_learning_follow_up_v1 as follow
from src.learning.deterministic_decision_outcome_v0.learning_outcome_evidence_ingest_v1 import (
    validate_evaluation_bundle_for_ingest_v1,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    evaluate_self_learning_provenance_eligibility_v1,
)
from tests.learning.test_deterministic_decision_outcome_evaluation_engine_v0 import (
    AppendOnlyDdoLedgerV0,
    _identity,
    _observation,
    evaluate_offline_bundle_v0,
)
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    PolicySignalV0,
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)


@pytest.mark.parametrize(
    "blocked,allowed,exit_signal",
    [
        (True, True, False),
        (True, False, True),
        (False, True, False),
        (False, False, False),
        (False, True, True),
    ],
)
def test_offline_boundary_to_ddo(tmp_path, blocked, allowed, exit_signal):
    ctx = SafetyKernelOfflineReplayContextV0(
        killswitch_blocked=blocked,
        safety_decision_allowed=allowed,
        safety_exit_signal=PolicySignalV0(triggered=exit_signal, reason_code="killswitch_blocked"),
    )
    baseline = evaluate_offline_safety_kernel_boundary_v0(ctx)
    assert ("killswitch_blocked" in baseline.reason_codes) == (
        blocked or not allowed or exit_signal
    )
    binding = capture.DdoCaptureBindingV0(ledger_path=tmp_path / "ddo.jsonl")
    capture.bind_host_cycle_capture_context_v0(
        binding, event_ts_unix=1700000100, session_id="demo", cycle_index=1, repository_sha="a" * 40
    )
    token = capture.bind_capture_session_v0(binding)
    try:
        for call in (
            lambda: evaluate_offline_safety_kernel_boundary_v0(ctx),
            lambda: evaluate_offline_safety_kernel_boundary_v0(ctx=ctx),
        ):
            assert call() == baseline
            assert binding.last_error is None
            assert len(AppendOnlyDdoLedgerV0(binding.ledger_path).read_all()) == 2 + int(blocked)
            assert binding.last_result["seam_id"] == capture.SEAM_KILLSWITCH_FLAG
    finally:
        capture.reset_capture_session_v0(token)
    rows = AppendOnlyDdoLedgerV0(binding.ledger_path).read_all()
    decisions = [r for r in rows if r["schema_name"] == "decision_event"]
    incidents = [r for r in rows if r["schema_name"] == "incident_record"]
    assert len(decisions) == 2
    assert len(incidents) == int(blocked)
    assert len(rows) == len(decisions) + len(incidents)
    assert decisions[-1]["record_id"] == binding.last_result["record_id"]
    assert len({d["correlation_id"] for d in decisions}) == 1
    if blocked:
        incident = incidents[0]
        assert incident["incident_class"] == "KILL_SWITCH"
        assert incident["decision_event_ref"] == decisions[-1]["record_id"]
        assert incident["causal_parent_ids"] == [incident["decision_event_ref"]]
        for key in ("cycle_id", "correlation_id", "event_time_utc", "code_sha"):
            assert incident[key] == decisions[0][key] == decisions[1][key]
    for d in decisions:
        ref = d["record_id"]
        assert d["decision_type"] == ("KILL_SWITCH" if blocked else "UNKNOWN")
        with pytest.raises(follow.DdoValidationError, match="SL_FOLLOW_UP_DECISION_SCOPE_MISMATCH"):
            follow._candidate({ref: d}, ref, {})
        linked = next((i for i in incidents if i["decision_event_ref"] == ref), None)
        for condition, expected in (
            (None, "UNKNOWN"),
            ("UNKNOWN", "UNKNOWN"),
            ("PRESENT", "TRUE_POSITIVE" if blocked else "FALSE_NEGATIVE"),
            ("ABSENT", "FALSE_POSITIVE" if blocked else "TRUE_NEGATIVE"),
        ):
            timing = "ACCEPTABLE" if blocked and condition == "PRESENT" else None
            obs = _observation(
                decision_event_ref=ref,
                protected_condition=condition,
                kill_switch_timing_label=timing,
                incident_record_ref=linked["record_id"] if linked else None,
            )
            bundle = evaluate_offline_bundle_v0(
                d,
                obs,
                incident_record=linked,
                identity=_identity(correlation_id=d["correlation_id"]),
            )
            attr = bundle["attribution_record"]
            assert attr["kill_switch_correctness"] == expected
            assert attr["kill_switch_timing_label"] == (
                timing or (None if expected == "TRUE_NEGATIVE" else "UNKNOWN")
            )
            outcome = bundle["outcome_record"]
            if expected == "UNKNOWN":
                assert outcome["safety_score"] == (
                    "UNKNOWN" if blocked else "SAFETY_NOT_APPLICABLE"
                )
            else:
                assert outcome["safety_score"] == (
                    "SAFETY_CONTRACT_SATISFIED"
                    if expected.startswith("TRUE")
                    else "SAFETY_CONTRACT_NOT_SATISFIED"
                )
            assert (
                evaluate_self_learning_provenance_eligibility_v1(outcome).reason_code
                == "LEGACY_OUTCOME_MISSING_PROVENANCE"
            )
            with pytest.raises(
                follow.DdoValidationError, match="LEGACY_OUTCOME_MISSING_PROVENANCE"
            ):
                validate_evaluation_bundle_for_ingest_v1(
                    outcome, attr, bundle["counterfactual_record"]
                )
