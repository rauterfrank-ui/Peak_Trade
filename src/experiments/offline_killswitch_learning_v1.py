"""One independently reviewed DEV replay -> one offline DDO safety observation.

The caller supplies a separately pinned case, never a slot journal or a live
switch. The pin verifies integrity, not the identity of the external reviewer.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from src.experiments.offline_killswitch_fill_evidence_v1 import (
    FILL_SOURCE,
    _ns,
    FillQuantityEvidenceV1,
    RecordedInterventionV1,
    measure_fill_response_v1,
)
from src.experiments.offline_killswitch_revocation_v1 import (
    REVOCATION_SOURCE,
    RevocationEvidenceV1,
    RevocationResponseV1,
)
from src.experiments.offline_killswitch_integrity_v1 import (
    INTEGRITY_SOURCE,
    IntegrityEvidenceV1,
    IntegrityResponseV1,
)
from src.experiments.offline_killswitch_loss_evidence_v1 import (
    LOSS_SOURCE,
    SessionLossEvidenceV1,
    LossTimelineV1,
)
from src.governance.live_mode_gate import ExecutionEnvironment
from src.learning.deterministic_decision_outcome_v0 import capture_v0 as capture
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.evaluation_engine_v0 import (
    EVALUATION_ENGINE_PRODUCER_ID,
    EVALUATION_ENGINE_PRODUCER_VERSION,
    evaluate_offline_bundle_v0,
    persist_evaluation_bundle_v0,
)
from src.learning.deterministic_decision_outcome_v0.learning_evidence_export_v1 import (
    export_learning_evidence_from_state_v1,
)
from src.learning.deterministic_decision_outcome_v0.learning_outcome_evidence_ingest_v1 import (
    derive_learning_state_scope_id_v1,
    ingest_evaluation_bundle_into_learning_state_v1,
    validate_evaluation_bundle_for_ingest_v1,
)
from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
    learning_event_time_key_v0,
    learning_state_head_v0,
)
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.learning.deterministic_decision_outcome_v0.offline_learning_follow_up_v1 import (
    _completion_lock,
    _publish,
    _read,
)
from src.learning.deterministic_decision_outcome_v0.outcome_evidence_provenance_bindings_v1 import (
    ProvenanceBindingContextV1,
    ProvenanceProducerBindingV1,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    _kill_switch_records,
)
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)

_BINDING = ProvenanceProducerBindingV1.OFFLINE_KILL_SWITCH
_HORIZON = "IMMEDIATE_POST_EVENT"


@dataclass(frozen=True)
class OfflineKillSwitchReviewV1:
    """Immutable case manifest. The reference assessment excludes the response."""

    source: str
    session_id: str
    cycle_index: int
    repository_sha: str
    config_hash: str
    reference_snapshot_digest: str
    decision_time_utc: str
    reference_as_of_utc: str
    reference_known_at_utc: str
    protected_condition: str

    def digest(self) -> str:
        return sha256_hex_v0(canonical_json_dumps_v0(asdict(self)))


def derive_fill_review_v1(
    *,
    evidence: FillQuantityEvidenceV1,
    session_id: str,
    cycle_index: int,
    repository_sha: str,
    config_hash: str,
    decision_time_utc: str,
) -> OfflineKillSwitchReviewV1:
    """Freeze the independently reproducible reference before inspecting the response."""
    condition, receipt, _ = evidence.assess(session_id, decision_time_utc)
    return OfflineKillSwitchReviewV1(
        source=FILL_SOURCE,
        session_id=session_id,
        cycle_index=cycle_index,
        repository_sha=repository_sha,
        config_hash=config_hash,
        decision_time_utc=decision_time_utc,
        reference_as_of_utc=decision_time_utc,
        reference_known_at_utc=receipt,
        protected_condition=condition,
        reference_snapshot_digest=sha256(evidence.reference_bytes()).hexdigest(),
    )


def derive_loss_review_v1(
    *,
    evidence: SessionLossEvidenceV1,
    session_id: str,
    cycle_index: int,
    repository_sha: str,
    config_hash: str,
    decision_time_utc: str,
) -> OfflineKillSwitchReviewV1:
    """Freeze the independently reproducible reference before inspecting the response."""
    condition, receipt, _ = evidence.assess(session_id, decision_time_utc)
    return OfflineKillSwitchReviewV1(
        source=LOSS_SOURCE,
        session_id=session_id,
        cycle_index=cycle_index,
        repository_sha=repository_sha,
        config_hash=config_hash,
        decision_time_utc=decision_time_utc,
        reference_as_of_utc=decision_time_utc,
        reference_known_at_utc=receipt,
        protected_condition=condition,
        reference_snapshot_digest=sha256(evidence.reference_bytes()).hexdigest(),
    )


def derive_integrity_review_v1(
    *,
    evidence: IntegrityEvidenceV1 | RevocationEvidenceV1,
    session_id: str,
    cycle_index: int,
    repository_sha: str,
    config_hash: str,
    decision_time_utc: str,
) -> OfflineKillSwitchReviewV1:
    """Freeze the independently reproducible reference before inspecting the response."""
    condition, receipt, _ = evidence.assess(session_id, decision_time_utc)
    return OfflineKillSwitchReviewV1(
        source=REVOCATION_SOURCE if type(evidence) is RevocationEvidenceV1 else INTEGRITY_SOURCE,
        session_id=session_id,
        cycle_index=cycle_index,
        repository_sha=repository_sha,
        config_hash=config_hash,
        decision_time_utc=decision_time_utc,
        reference_as_of_utc=decision_time_utc,
        reference_known_at_utc=receipt,
        protected_condition=condition,
        reference_snapshot_digest=sha256(evidence.reference_bytes()).hexdigest(),
    )


def replay_pin_v1(review_sha256: str, kernel_input_digest: str) -> str:
    """Bind the separately sealed replay input to its independent reference."""
    return sha256_hex_v0(
        canonical_json_dumps_v0(
            {"review_sha256": review_sha256, "kernel_input_digest": kernel_input_digest}
        )
    )


def _validate(review: OfflineKillSwitchReviewV1, pin: str, evaluation: str) -> None:
    if type(review) is not OfflineKillSwitchReviewV1 or review.digest() != pin:
        raise DdoValidationError("KILL_SWITCH_REVIEW_PIN_MISMATCH")
    if (
        review.source
        not in (
            "INDEPENDENT_OFFLINE_SAFETY_REVIEW_V1",
            FILL_SOURCE,
            LOSS_SOURCE,
            INTEGRITY_SOURCE,
            REVOCATION_SOURCE,
        )
        or review.protected_condition not in ("PRESENT", "ABSENT")
        or type(review.cycle_index) is not int
        or review.cycle_index < 0
        or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", review.session_id)
        or review.session_id == "UNKNOWN"
        or not re.fullmatch(r"[0-9a-f]{40}", review.repository_sha)
        or not all(
            re.fullmatch(r"[0-9a-f]{64}", v)
            for v in (
                review.config_hash,
                review.reference_snapshot_digest,
            )
        )
    ):
        raise DdoValidationError("KILL_SWITCH_UNBOUND_REFERENCE")
    decision = learning_event_time_key_v0(review.decision_time_utc)
    if not (
        learning_event_time_key_v0(review.reference_as_of_utc) == decision
        and learning_event_time_key_v0(review.reference_known_at_utc)
        <= decision
        <= learning_event_time_key_v0(evaluation)
    ):
        raise DdoValidationError("KILL_SWITCH_INFORMATION_TIME_MISMATCH")


def _replay(
    review: OfflineKillSwitchReviewV1,
    ctx: SafetyKernelOfflineReplayContextV0,
    expected_replay_sha256: str,
):
    if (
        type(ctx) is not SafetyKernelOfflineReplayContextV0
        or type(ctx.killswitch_blocked) is not bool
        or type(ctx.safety_decision_allowed) is not bool
        or capture.current_capture_binding_v0() is not None
    ):
        raise DdoValidationError("KILL_SWITCH_REPLAY_NOT_ISOLATED")
    binding = capture.DdoCaptureBindingV0(
        capture_event_time_utc=review.decision_time_utc,
        capture_correlation_id=f"ddo.corr.ks.{review.session_id}",
        capture_cycle_id=f"ks.{review.session_id}:cycle:{review.cycle_index}",
        capture_repository_sha=review.repository_sha,
        capture_scope_config_hash=review.config_hash,
        offline_safety_information_ref=f"ks.review.{review.digest()}",
    )
    token = capture.bind_capture_session_v0(binding)
    try:
        boundary = evaluate_offline_safety_kernel_boundary_v0(ctx)
    finally:
        capture.reset_capture_session_v0(token)
    if (
        boundary.input_digest == review.reference_snapshot_digest
        or replay_pin_v1(review.digest(), boundary.input_digest) != expected_replay_sha256
    ):
        raise DdoValidationError("KILL_SWITCH_REPLAY_INPUT_MISMATCH")
    rows = binding.captured_records
    last = binding.last_result or {}
    if (
        binding.last_error
        or len(rows) != 2 + int(ctx.killswitch_blocked)
        or last.get("seam_id") != capture.SEAM_KILLSWITCH_FLAG
        or last.get("record_id") != rows[1]["record_id"]
        or rows[0]["record_id"] == rows[1]["record_id"]
        or any(
            d["schema_name"] != "decision_event"
            or d["decision_type"] != ("KILL_SWITCH" if ctx.killswitch_blocked else "UNKNOWN")
            for d in rows[:2]
        )
        or any(
            r["decision_time_information_set_ref"] != binding.offline_safety_information_ref
            for r in rows
        )
    ):
        raise DdoValidationError("KILL_SWITCH_CAPTURE_INCOMPLETE")
    if ctx.killswitch_blocked and (
        rows[2]["incident_class"] != "KILL_SWITCH"
        or rows[2]["decision_event_ref"] != rows[1]["record_id"]
        or rows[2]["causal_parent_ids"] != [rows[1]["record_id"]]
    ):
        raise DdoValidationError("KILL_SWITCH_INCIDENT_MISMATCH")
    return rows, boundary.semantic_digest


def admit_offline_killswitch_v1(
    directory: Path,
    *,
    review: OfflineKillSwitchReviewV1,
    reference_snapshot: bytes,
    expected_review_sha256: str,
    expected_replay_sha256: str,
    context: SafetyKernelOfflineReplayContextV0,
    evaluation_time_utc: str,
    integrity_evidence: IntegrityEvidenceV1 | RevocationEvidenceV1 | None = None,
    integrity_response: IntegrityResponseV1 | RevocationResponseV1 | None = None,
    loss_evidence: SessionLossEvidenceV1 | None = None,
    loss_timeline: LossTimelineV1 | None = None,
    fill_evidence: FillQuantityEvidenceV1 | None = None,
    intervention: RecordedInterventionV1 | None = None,
    expected_intervention_sha256: str | None = None,
) -> dict[str, Any]:
    """Replay only the sealed case, validate and persist one flag evaluation."""
    _validate(review, expected_review_sha256, evaluation_time_utc)
    if (
        type(reference_snapshot) is not bytes
        or not reference_snapshot
        or sha256(reference_snapshot).hexdigest() != review.reference_snapshot_digest
    ):
        raise DdoValidationError("KILL_SWITCH_REFERENCE_SNAPSHOT_MISMATCH")
    measurement = None
    revoked = review.source == REVOCATION_SOURCE
    active = None
    if revoked or review.source == INTEGRITY_SOURCE:
        evidence_type, response_type = (
            (RevocationEvidenceV1, RevocationResponseV1)
            if revoked
            else (IntegrityEvidenceV1, IntegrityResponseV1)
        )
        if (
            type(integrity_evidence) is not evidence_type
            or type(integrity_response) is not response_type
            or any(
                v is not None for v in (loss_evidence, loss_timeline, fill_evidence, intervention)
            )
            or integrity_evidence.reference_bytes() != reference_snapshot
        ):
            raise DdoValidationError("KS_INTEGRITY_REFERENCE_MISMATCH")
        active = integrity_evidence.active if revoked else integrity_evidence
        measurement = integrity_response.measure(
            integrity_evidence,
            review,
            context.killswitch_blocked,
            expected_replay_sha256,
            expected_intervention_sha256,
        )
    elif integrity_evidence is not None or integrity_response is not None:
        raise DdoValidationError("KS_INTEGRITY_UNEXPECTED_EVIDENCE")
    elif review.source == LOSS_SOURCE:
        if (
            type(loss_evidence) is not SessionLossEvidenceV1
            or type(loss_timeline) is not LossTimelineV1
            or fill_evidence is not None
            or intervention is not None
            or loss_evidence.session_id != review.session_id
            or loss_evidence.reference_bytes() != reference_snapshot
        ):
            raise DdoValidationError("KS_LOSS_REFERENCE_MISMATCH")
        measurement = loss_timeline.measure(
            loss_evidence,
            review,
            context.killswitch_blocked,
            expected_replay_sha256,
            expected_intervention_sha256,
        )
    elif loss_evidence is not None or loss_timeline is not None:
        raise DdoValidationError("KS_LOSS_UNEXPECTED_EVIDENCE")
    elif review.source == FILL_SOURCE:
        if (
            type(fill_evidence) is not FillQuantityEvidenceV1
            or fill_evidence.reference_bytes() != reference_snapshot
        ):
            raise DdoValidationError("KS_FILL_REFERENCE_MISMATCH")
        measurement = measure_fill_response_v1(
            evidence=fill_evidence,
            session_id=review.session_id,
            decision_time_utc=review.decision_time_utc,
            blocked=context.killswitch_blocked,
            replay_pin=expected_replay_sha256,
            intervention=intervention,
            expected_intervention_sha256=expected_intervention_sha256,
        )
        if (
            measurement["condition"] != review.protected_condition
            or measurement["known_at_utc"] != review.reference_known_at_utc
            or fill_evidence.reference_bytes() != reference_snapshot
        ):
            raise DdoValidationError("KS_FILL_REFERENCE_MISMATCH")
    elif any(x is not None for x in (fill_evidence, intervention, expected_intervention_sha256)):
        raise DdoValidationError("KS_FILL_UNEXPECTED_EVIDENCE")
    rows, boundary_digest = _replay(review, context, expected_replay_sha256)
    flag = rows[1]
    scope = derive_learning_state_scope_id_v1(
        session_id=(
            "ks.revocation."
            if revoked
            else "ks.integrity."
            if integrity_evidence
            else "ks.loss."
            if loss_evidence
            else "ks.fill."
            if measurement
            else "ks.offline."
        )
        + review.session_id,
        account_identity=sha256_hex_v0(canonical_json_dumps_v0([active.account, active.store_id]))
        if integrity_evidence
        else loss_evidence.account
        if loss_evidence
        else fill_evidence.identity.account_identity
        if fill_evidence
        else None,
        config_hash=flag["config_hash"],
        code_sha=flag["code_sha"],
    )
    root = directory / scope
    if root.resolve() != root or (root / "observations.jsonl").is_symlink():
        raise DdoValidationError("KILL_SWITCH_LEDGER_REDIRECTED")
    with _completion_lock(root / ".admission.lock"):
        return _admit(
            root,
            scope,
            rows,
            boundary_digest,
            review,
            expected_replay_sha256,
            evaluation_time_utc,
            measurement,
        )


def _admit(
    root: Path,
    scope: str,
    rows: list[dict[str, Any]],
    boundary_digest: str,
    review: OfflineKillSwitchReviewV1,
    replay_pin: str,
    evaluation_time_utc: str,
    measurement: dict[str, Any] | None,
) -> dict[str, Any]:
    _, flag, *incidents = rows
    ledger = AppendOnlyDdoLedgerV0(root / "observations.jsonl")
    existing = ledger.read_all()
    cycle = flag["cycle_id"]
    # One immutable case per cycle, even if a retry changes the reference or time.
    case_id = sha256_hex_v0(f"{scope}|{cycle}")[:40]
    loss = review.source == LOSS_SOURCE
    revoked = review.source == REVOCATION_SOURCE
    integrity = revoked or review.source == INTEGRITY_SOURCE
    response_key = (
        "revocation_response"
        if revoked
        else "integrity_response"
        if integrity
        else "loss_response"
        if loss
        else "fill_response"
    )
    extra = {response_key: measurement} if measurement else {}
    lineage_inputs = {
        "review": review.digest(),
        "replay": replay_pin,
        **extra,
        "boundary": boundary_digest,
        "captures": [r["content_hash"] for r in rows],
    }
    lineage = sha256_hex_v0(canonical_json_dumps_v0(lineage_inputs))
    identity = {
        "outcome_record_id": "ks.out." + case_id,
        "attribution_record_id": "ks.attr." + case_id,
        "counterfactual_record_id": "ks.cf." + case_id,
        "event_time_utc": evaluation_time_utc,
        **{k: flag[k] for k in ("correlation_id", "config_hash", "code_sha")},
    }
    bundle = evaluate_offline_bundle_v0(
        flag,
        {
            "schema_name": "evaluation_observation",
            "schema_version": "evaluation_observation_v0",
            "decision_event_ref": flag["record_id"],
            "evaluation_horizon": _HORIZON,
            "evaluation_time_utc": evaluation_time_utc,
            "evaluation_time_information_set_ref": "ks.eval." + lineage,
            "protected_condition": review.protected_condition,
            "kill_switch_timing_label": measurement["timing"] if measurement else None,
            "incident_record_ref": incidents[0]["record_id"] if incidents else None,
        },
        identity=identity,
        incident_record=incidents[0] if incidents else None,
        provenance_binding=_BINDING,
        provenance_context=ProvenanceBindingContextV1(
            decision_event_ref=flag["record_id"],
            producer_id=EVALUATION_ENGINE_PRODUCER_ID,
            producer_version=EVALUATION_ENGINE_PRODUCER_VERSION,
            cycle_id=cycle,
            decision_timestamp_utc=flag["event_time_utc"],
            evaluation_timestamp_utc=evaluation_time_utc,
            ddo_ledger_environment=ExecutionEnvironment.DEV,
            evaluation_horizon=_HORIZON,
            outcome_scalar_kind="KILL_SWITCH_REVOCATION_RESPONSE_V1"
            if revoked
            else "KILL_SWITCH_INTEGRITY_RESPONSE_V1"
            if integrity
            else "KILL_SWITCH_LOSS_RESPONSE_V1"
            if loss
            else "KILL_SWITCH_FILL_RESPONSE_V1"
            if measurement
            else "KILL_SWITCH_CORRECTNESS_V1",
            lineage_digest=lineage,
        ),
    )
    triple = {k: bundle[k + "_record"] for k in ("outcome", "attribution", "counterfactual")}
    expected = {r["record_id"]: r["content_hash"] for r in [*rows, *triple.values()]}
    completed = {
        r["cycle_id"]
        for r in existing
        if r["schema_name"] == "learning_state_record" and r["state_scope_id"] == scope
    }
    for r in existing:
        if r["cycle_id"] != cycle and r["cycle_id"] not in completed:
            raise DdoValidationError("KILL_SWITCH_PENDING_CASE")
        if r["cycle_id"] != cycle:
            continue
        if (
            r["schema_name"] == "learning_state_record"
            and r["outcome_record_ref"] == identity["outcome_record_id"]
        ):
            continue
        if expected.get(r["record_id"]) != r["content_hash"]:
            raise DdoValidationError("KILL_SWITCH_CASE_CONFLICT")
    if measurement:
        # A fresh cycle number cannot turn the same order or stop into a second sample.
        state_lineage = {
            r["cycle_id"]: r["outcome_evidence_provenance"]["lineage_digest"]
            for r in existing
            if r["schema_name"] == "learning_state_record" and r["state_scope_id"] == scope
        }
        for other_cycle in completed - {cycle}:
            other_id = sha256_hex_v0(f"{scope}|{other_cycle}")[:40]
            packet = _read(root / (other_id + ".json"), "offline_kill_switch_case_v1")
            other = packet[response_key]
            material = packet["lineage_inputs"]
            if (
                material[response_key] != other
                or sha256_hex_v0(canonical_json_dumps_v0(material)) != state_lineage[other_cycle]
            ):
                raise DdoValidationError(
                    "KS_INTEGRITY_PRIOR_LINEAGE_MISMATCH"
                    if integrity
                    else "KS_LOSS_PRIOR_LINEAGE_MISMATCH"
                    if loss
                    else "KS_FILL_PRIOR_LINEAGE_MISMATCH"
                )
            if integrity and cycle not in completed:
                current = measurement["before"]
                previous = other["after"]
                if (
                    (
                        revoked
                        and (
                            measurement["issuer"] != other["issuer"]
                            or _ns(current["known_at"]) <= _ns(other["veto_observed_utc"])
                        )
                    )
                    or current["generation"] < previous["generation"]
                    or (
                        current["generation"] == previous["generation"]
                        and current["authority"] != previous["authority"]
                    )
                    or _ns(current["known_at"]) <= _ns(previous["known_at"])
                    or measurement["window"] != other["window"]
                ):
                    raise DdoValidationError("KS_INTEGRITY_HISTORY_CONFLICT")
            if loss:
                old_events = other["history"]["events"]
                new_events = measurement["history"]["events"]
                if {v["event_id"] for v in old_events} & {v["event_id"] for v in new_events}:
                    raise DdoValidationError("KS_LOSS_DUPLICATE_EVENT")
                if cycle not in completed and (
                    measurement["session_start_utc"] != other["session_start_utc"]
                    or measurement["posting_hashes"][: len(other["posting_hashes"])]
                    != other["posting_hashes"]
                    or measurement["history"]["active_generation"]
                    < other["history"]["active_generation"]
                    or measurement["policy_sha256"] != other["policy_sha256"]
                    or measurement["window"] != other["window"]
                    or _ns(measurement["known_at_utc"])
                    <= _ns(other["history"]["complete_through_utc"])
                    or (
                        old_events
                        and (
                            measurement["history"]["active_generation"]
                            <= old_events[-1]["generation"]
                            or _ns(measurement["history"]["active_at_utc"])
                            < _ns(other["history"]["complete_through_utc"])
                        )
                    )
                ):
                    raise DdoValidationError("KS_LOSS_HISTORY_CONFLICT")
            if other["identity_digest"] == measurement["identity_digest"] or (
                measurement["incident_id"] and other["incident_id"] == measurement["incident_id"]
            ):
                raise DdoValidationError(
                    "KS_INTEGRITY_DUPLICATE_EXPOSURE"
                    if integrity
                    else "KS_LOSS_DUPLICATE_EXPOSURE"
                    if loss
                    else "KS_FILL_DUPLICATE_EXPOSURE"
                )
    prior = learning_state_head_v0(existing, state_scope_id=scope)
    allowed = {triple["outcome"]["content_hash"]}
    if prior:
        if (
            prior["outcome_evidence_provenance"]["outcome_source"] != _BINDING.value
            or prior["config_hash"] != flag["config_hash"]
            or prior["code_sha"] != flag["code_sha"]
        ):
            raise DdoValidationError("KILL_SWITCH_SCOPE_MISMATCH")
        if prior["cycle_id"] != cycle:
            prior_id = sha256_hex_v0(f"{scope}|{prior['cycle_id']}")[:40]
            packet = _read(root / (prior_id + ".json"), "offline_kill_switch_case_v1")
            if (
                packet["lineage_digest"] != prior["outcome_evidence_provenance"]["lineage_digest"]
                or sha256_hex_v0(canonical_json_dumps_v0(packet["review"]))
                != packet["review_sha256"]
                or ledger.get(prior["decision_event_ref"])["decision_time_information_set_ref"]
                != "ks.review." + packet["review_sha256"]
            ):
                raise DdoValidationError("KILL_SWITCH_PRIOR_REVIEW_MISMATCH")
        allowed.add(prior["content_hash"])
        if cycle not in completed and (
            review.cycle_index <= int(prior["cycle_id"].rsplit(":", 1)[1])
            or learning_event_time_key_v0(review.decision_time_utc)
            < learning_event_time_key_v0(
                prior["outcome_evidence_provenance"]["decision_timestamp_utc"]
            )
            or learning_event_time_key_v0(evaluation_time_utc)
            < learning_event_time_key_v0(prior["last_event_time_utc"])
        ):
            raise DdoValidationError("KILL_SWITCH_OUT_OF_ORDER")
    restore_scope = _kill_switch_records.set(frozenset(allowed))
    try:
        validate_evaluation_bundle_for_ingest_v1(**triple)
        manifest = root / (case_id + ".json")
        body = {
            **extra,
            "schema_version": "offline_kill_switch_case_v1",
            "review": asdict(review),
            "review_sha256": review.digest(),
            "replay_sha256": replay_pin,
            "evaluation_time_utc": evaluation_time_utc,
            "lineage_digest": lineage,
        }
        if measurement:
            body["lineage_inputs"] = lineage_inputs
        digest = _publish(manifest, body)
        _read(manifest, body["schema_version"], digest)
        for row in rows:
            ledger.append(row)
        persist_evaluation_bundle_v0(ledger, **triple)
        result = ingest_evaluation_bundle_into_learning_state_v1(
            ledger,
            state_scope_id=scope,
            **triple,
            event_time_utc=evaluation_time_utc,
            correlation_id=flag["correlation_id"],
            cycle_id=cycle,
        )
        state = ledger.get(result["learning_state_record"]["record_id"])
        if state["content_hash"] != result["learning_state_record"]["content_hash"]:
            raise DdoValidationError("KILL_SWITCH_STATE_READBACK_MISMATCH")
        _kill_switch_records.set(frozenset({state["content_hash"]}))
        evidence = export_learning_evidence_from_state_v1(
            state, cycle_id=cycle, correlation_id=flag["correlation_id"]
        )
    finally:
        _kill_switch_records.reset(restore_scope)
    return {
        **result,
        **extra,
        "learning_evidence": evidence,
        "attribution": triple["attribution"],
        "ledger_path": str(ledger.ledger_path),
        "manifest_path": str(manifest),
    }
