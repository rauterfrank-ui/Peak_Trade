"""Durable handoff of an original Phase10 request, not another scientific memory.

Safe explicit dataclass codec and exact owner locators; no pickle/dynamic import,
new measurement, timestamp replacement, deletion or productive authority.
"""

from __future__ import annotations
from contextlib import contextmanager
from dataclasses import fields, is_dataclass, replace
import fcntl
import hashlib
import json
import os
import tempfile
from typing import Mapping
from src.experiments.offline_learning_permissions_v1 import reject_permission_claims
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target

from src.experiments.canonical_automated_offline_research_loop_v1 import (
    CanonicalAutomatedOfflineResearchLoopRequestV1,
    ResearchHypothesisCandidateV1,
    OfflineExperimentObservationsV1,
    validate_trial_binding_v1,
)
from src.experiments.canonical_experiment_identity_v1 import CanonicalExperimentIdentityRequestV1
from src.experiments.canonical_comparison_ssot_v1 import (
    ComparisonCandidateV1,
    ComparisonCompatibilityContractV1,
    CompatibilityRuleV1,
    comparison_inputs_v1,
)
from src.experiments.canonical_reality_gap_store_v1 import RealityGapDimensionV1
from src.experiments.canonical_advanced_search_v1 import canonical_record_payload_v1


class ResearchRecoveryError(ValueError):
    pass


_TYPES = {
    c.__name__: c
    for c in (
        CanonicalAutomatedOfflineResearchLoopRequestV1,
        ResearchHypothesisCandidateV1,
        OfflineExperimentObservationsV1,
        CanonicalExperimentIdentityRequestV1,
        ComparisonCandidateV1,
        ComparisonCompatibilityContractV1,
        CompatibilityRuleV1,
        RealityGapDimensionV1,
    )
}
_STORE_FIELDS = ("experiment_memory_store", "failure_memory_store", "reality_gap_store")


def encode_request_value_v1(value):
    if hasattr(value, "store_root"):
        return {"store_type": type(value).__name__, "root": str(value.store_root.resolve())}
    if is_dataclass(value):
        return {
            "dataclass": type(value).__name__,
            "fields": {
                f.name: encode_request_value_v1(getattr(value, f.name))
                for f in fields(value)
                if f.name != "allow_unmeasured_reality_gap" or getattr(value, f.name)
            },
        }
    if isinstance(value, Mapping):
        return {"mapping": {k: encode_request_value_v1(v) for k, v in value.items()}}
    if isinstance(value, (list, tuple)):
        return [encode_request_value_v1(v) for v in value]
    if value is None or isinstance(value, (bool, str, int, float)):
        return value
    raise ResearchRecoveryError("PREPARED_UNSUPPORTED_TYPE:" + type(value).__name__)


def decode_request_value_v1(value, owners):
    if isinstance(value, list):
        return [decode_request_value_v1(v, owners) for v in value]
    if isinstance(value, dict):
        if set(value) == {"store_type", "root"}:
            matches = [o for o in owners if encode_request_value_v1(o) == value]
            if len(matches) != 1:
                raise ResearchRecoveryError("PREPARED_OWNER_LOCATOR_MISMATCH")
            return matches[0]
        if set(value) == {"mapping"}:
            return {k: decode_request_value_v1(v, owners) for k, v in value["mapping"].items()}
        if set(value) == {"dataclass", "fields"} and value["dataclass"] in _TYPES:
            cls = _TYPES[value["dataclass"]]
            names = {f.name for f in fields(cls)}
            present = set(value["fields"])
            if present != names and not (
                cls is CanonicalAutomatedOfflineResearchLoopRequestV1
                and present == names - {"allow_unmeasured_reality_gap"}
            ):
                raise ResearchRecoveryError("PREPARED_DATACLASS_FIELDS_MISMATCH")
            return cls(
                **{k: decode_request_value_v1(v, owners) for k, v in value["fields"].items()}
            )
        raise ResearchRecoveryError("PREPARED_CODEC_MISMATCH")
    return value


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest_v1(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_v1(path, body):
    reject_reserved_learning_target(path)
    # Check the same snapshot used for the digest, retry and first write.
    body = json.loads(_bytes(body))
    reject_permission_claims(body, ResearchRecoveryError)
    envelope = {"body": body, "sha256": digest_v1(body)}
    raw = _bytes(envelope)
    if path.is_symlink():
        raise ResearchRecoveryError("RESEARCH_SYMLINK_FORBIDDEN")
    if path.exists():
        if path.read_bytes() != raw:
            raise ResearchRecoveryError("RESEARCH_IMMUTABLE_CONFLICT")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".prepared-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != raw:
                raise ResearchRecoveryError("RESEARCH_IMMUTABLE_CONFLICT")
        for p in (path.parent, *path.parent.parents):
            _sync_dir(p)
    finally:
        os.unlink(temporary)


def read_v1(path):
    if path.is_symlink():
        raise ResearchRecoveryError("RESEARCH_SYMLINK_FORBIDDEN")
    value = json.loads(path.read_bytes())
    if set(value) != {"body", "sha256"} or value["sha256"] != digest_v1(value["body"]):
        raise ResearchRecoveryError("RESEARCH_PACKET_DIGEST_MISMATCH")
    reject_permission_claims(value["body"], ResearchRecoveryError)
    return value["body"]


@contextmanager
def research_step_lease_v1(context):
    path = context.experiment_memory_store.store_root.resolve() / ".research_step_v1.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ResearchRecoveryError("RESEARCH_SYMLINK_FORBIDDEN")
    with path.open("a+b") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ResearchRecoveryError("RESEARCH_STEP_BUSY") from exc
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def journal_root_v1(context):
    return context.experiment_memory_store.store_root.resolve() / ".research_steps_v1"


def intent_digest_v1(request, prior_ids, provider_ref, source_class, meta_policy=None):
    # Caller clocks may advance at resume. Scientific identity/seed/config and
    # explicit input context do not change to evade an already charged trial.
    value = encode_request_value_v1(replace(request, created_at="ORIGINAL_CLOCK_RETAINED"))
    return digest_v1(
        {
            "request": value,
            "prior_ids": list(prior_ids),
            "provider_ref": provider_ref,
            "source_class": source_class,
            "meta_policy": encode_request_value_v1(meta_policy),
        }
    )


def gap_binding_v1(source):
    return digest_v1(
        encode_request_value_v1(
            {
                "observed_surface": source.observed_surface,
                "threshold_policy_digest": source.threshold_policy_digest,
                "gap_dimensions": tuple(source.gap_dimensions),
                "allow_unmeasured_reality_gap": source.allow_unmeasured_reality_gap,
            }
        )
    )


def verify_reused_gap_v1(executed, source):
    """Check the bound archive itself, including when a start journal was re-sealed."""
    from src.experiments.canonical_reality_gap_store_v1 import (
        CanonicalRealityGapRecordRequestV1,
        build_canonical_reality_gap_record_v1,
    )

    gap = executed.next_meta_input.research_loop_record["reality_gap_record"]
    if gap is None:
        if source.allow_unmeasured_reality_gap is True and not source.gap_dimensions:
            return
    elif source.gap_dimensions:
        rebuilt = build_canonical_reality_gap_record_v1(
            CanonicalRealityGapRecordRequestV1(
                experiment_identity=gap["experiment_identity"],
                observed_surface=source.observed_surface,
                threshold_policy_digest=source.threshold_policy_digest,
                gap_dimensions=source.gap_dimensions,
                metric_definitions=gap["metric_definitions"],
                evidence_refs=gap["evidence_refs"],
                created_at=gap["created_at"],
            )
        )
        if rebuilt["reality_gap_record_id"] == gap["reality_gap_record_id"]:
            return
    raise ResearchRecoveryError("RESEARCH_REUSE_GAP_CONFLICT")


def champion_binding_v1(candidate, score):
    return digest_v1({"candidate": encode_request_value_v1(candidate), "score": score})


def measured_champion_binding_v1(context):
    from src.experiments.canonical_native_research_measurements_v1 import native_comparison_score_v1
    from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256

    champion = context.champion
    measured = context.champion_measurements
    receipt = canonical_record_payload_v1(measured.receipt)
    if (
        receipt["content_digest"]
        != compute_content_sha256({k: v for k, v in receipt.items() if k != "content_digest"})
        or receipt["identity_digest"] != champion.experiment_identity["identity_digest"]
        or receipt["source_authenticated"] is not False
        or receipt["productive_apply_authorized"] is not False
    ):
        raise ResearchRecoveryError("RESEARCH_CHAMPION_RECEIPT_CONFLICT")
    score = native_comparison_score_v1(
        receipt,
        champion.experiment_identity,
        measured.observations.metrics,
        context.time_horizon,
        observed_returns=measured.observations.robustness_observations["returns"],
    )
    return champion_binding_v1(champion, score)


def _check_regime_plan(context, started, artifacts, results, start):
    """Match the original high-volatility proposal to the evidence used at this start."""
    eid = started["experiment_id"]
    name = f"sl08/{eid}/high-vol.json"
    refs = [a for a in artifacts if a["ref"] == name]
    if (
        not refs
        and "start_high_vol" not in results
        and "regime_plan_digest" not in started
        and "regime_proposal_id" not in started
    ):
        return
    from src.experiments.high_vol_research_followup_v1 import (
        recurring_high_vol,
        reference_for_start,
    )

    path = context.experiment_memory_store.store_root / name
    if (
        len(refs) != 1
        or refs[0]["kind"] != "STORE_RELATIVE"
        or refs[0]["digest"] != started.get("regime_plan_digest")
        or results.get("start_high_vol") != 1
        or not path.is_file()
        or path.parent.is_symlink()
        or path.parent.parent.is_symlink()
    ):
        raise ResearchRecoveryError("REGIME_PLAN_ARCHIVE_MISMATCH")
    plan = read_v1(path)
    feedback = started["feedback"]
    if not feedback or digest_v1(plan) != started["regime_plan_digest"]:
        raise ResearchRecoveryError("REGIME_PLAN_ARCHIVE_MISMATCH")
    proposal = recurring_high_vol(feedback["meta_input_binding"]["meta_learning_record"])
    if not proposal or proposal["proposal_id"] != started.get("regime_proposal_id"):
        raise ResearchRecoveryError("REGIME_PLAN_PROPOSAL_MISMATCH")
    (candidate,) = [c for c in started["search"]["candidates"] if c["experiment_id"] == eid]
    observation, reason = reference_for_start(
        plan["observation"]["reference"],
        instrument="inst-eth-usdt-perp",
        source_class=started["source_class"],
        decision_time=start,
    )
    expected = dict(
        proposal,
        observation=observation,
        instrument="inst-eth-usdt-perp",
        source_class=started["source_class"],
        decision_as_of=start,
        experiment_id=eid,
        hypothesis_id=candidate["hypothesis_id"],
        parameter_region=candidate["parameter_region"],
    )
    if (
        reason
        or candidate["offline_experiment_request"]["regime"] != "high_vol"
        or digest_v1(expected) != digest_v1(plan)
    ):
        raise ResearchRecoveryError("REGIME_PLAN_SOURCE_MISMATCH")


def verify_owner_records_v1(executed, context):
    loop = executed.next_meta_input.research_loop_record
    memory = loop["experiment_record"]
    if "start_high_vol" in memory["regime_results"] or any(
        a["ref"].startswith("sl08/") for a in memory["artifacts"]
    ):
        start_path = journal_root_v1(context) / memory["experiment_id"] / "started.json"
        if not start_path.is_file():
            raise ResearchRecoveryError("REGIME_PLAN_MISSING_START")
        _check_regime_plan(
            context,
            read_v1(start_path),
            memory["artifacts"],
            memory["regime_results"],
            executed.next_meta_input.time_horizon["start"],
        )
    if hasattr(context, "champion"):
        report = loop["challenger_report"]
        cid = loop["champion_experiment_id"]
        champion = context.champion
        if (
            context.champion_measurements.receipt["experiment_id"] != cid
            or measured_champion_binding_v1(context)
            != champion_binding_v1(champion, report["scores"][cid])
            or (
                "comparison_inputs" in report
                and canonical_record_payload_v1(report["comparison_inputs"]["candidates"][0])
                != comparison_inputs_v1([champion], None)["candidates"][0]
            )
        ):
            raise ResearchRecoveryError("RESEARCH_CHAMPION_REUSE_CONFLICT")
    rows = [
        (context.experiment_memory_store, loop["experiment_record"], "experiment_id"),
    ]
    if loop["reality_gap_record"] is not None:
        rows.append(
            (context.reality_gap_store, loop["reality_gap_record"], "reality_gap_record_id")
        )
    rows += [
        (context.failure_memory_store, r, "failure_record_id") for r in loop["failure_records"]
    ]
    for owner, expected, key in rows:
        actual = owner.get(expected[key])
        if digest_v1(canonical_record_payload_v1(actual)) != digest_v1(
            canonical_record_payload_v1(expected)
        ):
            raise ResearchRecoveryError("RESEARCH_ORIGINAL_OWNER_READBACK_MISMATCH")


def research_request_key_v1(intent, search_time, execution_time, meta_time):
    return digest_v1(
        {
            "intent": intent,
            "search_created_at": search_time,
            "execution_created_at": execution_time,
            "meta_created_at": meta_time,
        }
    )


def _check_archive_binding(started, prepared, request, executed, receipt):
    evidence = canonical_record_payload_v1(executed.evidence)
    if (
        evidence["experiment_id"] != started["experiment_id"]
        or evidence["provider_ref"] != started["provider_ref"]
        or evidence["declared_evidence_source_class"] != started["source_class"]
        or digest_v1(evidence["search_record"]) != digest_v1(started["search"])
        or digest_v1(prepared["receipt"]) != digest_v1(receipt)
    ):
        raise ResearchRecoveryError("RESEARCH_ARCHIVE_TRIAL_MISMATCH")
    try:
        validate_trial_binding_v1(evidence["research_loop_record"], request)
    except ValueError as exc:
        raise ResearchRecoveryError("RESEARCH_PREPARED_TRIAL_MISMATCH") from exc


def finish_prepared_v1(path, archive, context):
    from src.experiments.canonical_native_research_session_v1 import (
        _validate_measurement,
        NativeResearchSessionStepV1,
    )
    from src.experiments.canonical_search_candidate_research_execution_v1 import (
        run_search_candidate_research_execution_v1,
    )

    prepared = read_v1(path / "prepared.json")
    started = read_v1(path / "started.json")
    if (
        prepared.get("schema_version") != "research_prepared_execution.v1"
        or started.get("schema_version") != "research_started.v1"
        or started.get("experiment_id") != path.name
    ):
        raise ResearchRecoveryError("RESEARCH_PREPARED_SCHEMA_OR_IDENTITY_MISMATCH")
    if prepared["started_digest"] != digest_v1(started):
        raise ResearchRecoveryError("PREPARED_STARTED_MISMATCH")
    if prepared["archive_root"] != str(archive.root):
        raise ResearchRecoveryError("PREPARED_ARCHIVE_LOCATOR_MISMATCH")
    request = decode_request_value_v1(
        prepared["request"], [getattr(context, n) for n in _STORE_FIELDS]
    )
    if not isinstance(request, CanonicalAutomatedOfflineResearchLoopRequestV1):
        raise ResearchRecoveryError("PREPARED_PHASE10_REQUEST_REQUIRED")
    if started.get("gap_binding") != gap_binding_v1(request) or (
        hasattr(context, "gap_dimensions") and gap_binding_v1(context) != gap_binding_v1(request)
    ):
        raise ResearchRecoveryError("PREPARED_GAP_CONFLICT")
    selected = next(
        h for h in request.hypotheses if h.hypothesis_id == request.selected_hypothesis_id
    )
    _check_regime_plan(
        context,
        started,
        request.experiment_observations.artifacts,
        request.experiment_observations.regime_results,
        selected.time_horizon["start"],
    )
    # A store-only recovery worker has the retained start but no provider context.
    binding = champion_binding_v1(request.champion, request.champion_score)
    if started.get("champion_binding") != binding or (
        hasattr(context, "champion") and measured_champion_binding_v1(context) != binding
    ):
        raise ResearchRecoveryError("PREPARED_CHAMPION_CONFLICT")
    from src.experiments.canonical_search_candidate_research_execution_v1 import (
        validate_feedback_v1,
    )

    if path != journal_root_v1(context) / started["experiment_id"] or path.resolve() != path:
        raise ResearchRecoveryError("RESEARCH_STEP_PATH_MISMATCH")
    meta_time = started.get("unused_meta_created_at")
    if started["feedback"] is not None:
        validate_feedback_v1(started["feedback"], started["search"])
        meta_time = started["feedback"]["meta_input_binding"]["meta_learning_record"]["created_at"]
    if started["request_key"] != research_request_key_v1(
        started["intent_digest"], started["search"]["created_at"], request.created_at, meta_time
    ):
        raise ResearchRecoveryError("PREPARED_REQUEST_KEY_MISMATCH")
    if digest_v1(encode_request_value_v1(request)) != digest_v1(prepared["request"]):
        raise ResearchRecoveryError("RESEARCH_REQUEST_ENCODING_MISMATCH")
    if any(getattr(request, name) is not getattr(context, name) for name in _STORE_FIELDS):
        raise ResearchRecoveryError("PREPARED_OWNER_LOCATOR_MISMATCH")
    if (path / "ack.json").exists():
        ack = read_v1(path / "ack.json")
        if set(ack) != {"artifact_id", "prepared_digest"} or ack["prepared_digest"] != digest_v1(
            prepared
        ):
            raise ResearchRecoveryError("RESEARCH_ARCHIVE_ACK_MISMATCH")
        original, receipt = archive._read_packet(ack["artifact_id"])
        _check_archive_binding(started, prepared, request, original, receipt)
        verify_reused_gap_v1(original, request)
        verify_owner_records_v1(original, context)
        return NativeResearchSessionStepV1(
            started["search"], started["feedback"], original, ack["artifact_id"], "REUSE_ARCHIVED"
        )
    dry = replace(
        request, experiment_memory_store=None, failure_memory_store=None, reality_gap_store=None
    )
    validated = run_search_candidate_research_execution_v1(
        search_record=started["search"],
        experiment_id=started["experiment_id"],
        created_at=request.created_at,
        experiment_provider=lambda candidate: dry,
        provider_ref=started["provider_ref"],
        evidence_source_class=started["source_class"],
    )
    _validate_measurement(prepared["receipt"], validated)
    executed = run_search_candidate_research_execution_v1(
        search_record=started["search"],
        experiment_id=started["experiment_id"],
        created_at=request.created_at,
        experiment_provider=lambda candidate: request,
        provider_ref=started["provider_ref"],
        evidence_source_class=started["source_class"],
    )
    _validate_measurement(prepared["receipt"], executed)
    key = archive.append(executed, prepared["receipt"])
    original, receipt = archive._read_packet(key)
    _check_archive_binding(started, prepared, request, original, receipt)
    verify_owner_records_v1(original, context)
    publish_v1(path / "ack.json", {"artifact_id": key, "prepared_digest": digest_v1(prepared)})
    return NativeResearchSessionStepV1(
        started["search"], started["feedback"], executed, key, "RESUMED_AND_ARCHIVED"
    )
