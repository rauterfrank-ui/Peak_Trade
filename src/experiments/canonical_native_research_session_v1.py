"""Caller-bounded measured research with durable feedback, never productive apply.

Additive composition of original master sections 3.1/15/22 and existing Phase1-12
owners. New implementation, not recovered historical executable bytes. Each call
performs at most one explicit experiment. Data, gap truth and all policies remain
caller-owned; there is no service, market loader or autonomous champion swap.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Mapping, Sequence

import pandas as pd

from src.experiments.canonical_advanced_search_v1 import (
    CanonicalAdvancedSearchRequestV1,
    build_canonical_advanced_search_v1,
    canonical_record_payload_v1,
)
from src.experiments.canonical_comparison_ssot_v1 import ComparisonCandidateV1
from src.experiments.canonical_experiment_identity_v1 import domain_separated_digest
from src.experiments.canonical_experiment_memory_v1 import derive_experiment_id_v1
from src.experiments.canonical_failure_memory_v1 import (
    derive_hypothesis_fingerprint_v1,
    validate_failure_parent_v1,
)
from src.experiments.canonical_meta_learning_v1 import MetaLearningPolicyV1
from src.experiments.canonical_native_research_measurements_v1 import (
    NativeResearchExperimentProviderV1,
    NativeResearchMeasurementsV1,
    measure_native_research_candidate_v1,
    native_research_input_hashes_v1,
    native_comparison_score_v1,
)
from src.experiments.canonical_robustness_suite_v1 import (
    CanonicalRobustnessSuiteRequestV1,
    build_canonical_robustness_evidence_v1,
    derive_robustness_policy_digest_v1,
)
from src.experiments.canonical_search_candidate_research_execution_v1 import (
    ExecutedSearchResearchV1,
    _time_key,
    build_research_execution_gvef_reference_v1,
    read_research_execution_gvef_reference_v1,
    run_search_candidate_research_execution_v1,
)
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    ResearchResultMetaInputV1,
    run_research_result_meta_search_feedback_v1,
)
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256
from src.backtest.mv2_research_wiring_v1 import (
    STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0,
    _ensure_supported_instrument,
)


class NativeResearchSessionError(ValueError):
    """No evidence, context or durable identity is silently substituted."""


def _plain(value: Any) -> Any:
    return canonical_record_payload_v1(value)


def _bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _validate_measurement(receipt: Mapping[str, Any], executed: ExecutedSearchResearchV1) -> None:
    body = _plain(receipt)
    if body.get("content_digest") != compute_content_sha256(
        {k: v for k, v in body.items() if k != "content_digest"}
    ):
        raise NativeResearchSessionError("MEASUREMENT_DIGEST_MISMATCH")
    loop = executed.next_meta_input.research_loop_record
    if (body.get("experiment_id"), body.get("identity_digest")) != (
        loop["selected_experiment_id"],
        loop["experiment_record"]["experiment_identity"]["identity_digest"],
    ):
        raise NativeResearchSessionError("MEASUREMENT_EXECUTION_IDENTITY_MISMATCH")
    if (
        body.get("schema_version") != "canonical_native_research_measurements_v1"
        or body.get("productive_apply_authorized") is not False
        or body.get("funding_unit_signal_is_actual_quantity") is not False
        or type(body.get("engine_invocations")) is not int
    ):
        raise NativeResearchSessionError("MEASUREMENT_SCOPE_MISMATCH")
    if body.get("source_authenticated") is not False:
        raise NativeResearchSessionError("SOURCE_AUTHENTICATION_NOT_ESTABLISHED")
    _ensure_supported_instrument(
        body["instrument_id"],
        admission_mode=body.get(
            "instrument_admission_mode", STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0
        ),
    )
    identity = loop["experiment_record"]["experiment_identity"]
    if identity["strategy_params_digest"] != domain_separated_digest(
        "strategy_params", body["parameters"]
    ) or identity["dataset_digest"] != domain_separated_digest(
        "dataset", {"source_digest": body["source_hashes"]["dataset_sha256"]}
    ):
        raise NativeResearchSessionError("MEASUREMENT_INPUT_IDENTITY_MISMATCH")
    try:
        score = native_comparison_score_v1(
            body,
            identity,
            loop["experiment_record"]["metrics"],
            executed.next_meta_input.time_horizon,
            observed_returns=loop["robustness_evidence"].get("observations", {}).get("returns"),
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise NativeResearchSessionError(f"MEASUREMENT_METRIC_BINDING_MISMATCH:{exc}") from exc
    if loop["challenger_report"]["scores"][body["experiment_id"]] != score:
        raise NativeResearchSessionError("MEASUREMENT_COMPARISON_SCORE_MISMATCH")
    runs = {row["split"]: row for row in body["runs"]}
    if body["engine_invocations"] != 4 or set(runs) != {"full", "train", "validation", "holdout"}:
        raise NativeResearchSessionError("FOUR_ACTUAL_MEASUREMENTS_REQUIRED")
    # Reuse the same dated, independently reset splits as the scheduled panel.
    from src.experiments.scheduled_research_evaluation_v1 import _returns, _splits

    try:
        _, metrics = _splits(body)
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise NativeResearchSessionError("MEASUREMENT_SPLIT_MISMATCH") from exc
    observations = loop["robustness_evidence"].get("observations")
    if observations is not None and compute_content_sha256(
        _plain(observations["split_metrics"])
    ) != compute_content_sha256(metrics):
        raise NativeResearchSessionError("MEASUREMENT_SPLIT_METRICS_MISMATCH")
    if observations is not None and "rolling_holdout_returns" in observations:
        if list(observations["rolling_holdout_returns"]) != _returns(runs["holdout"]).tolist():
            raise NativeResearchSessionError("MEASUREMENT_HOLDOUT_RETURNS_MISMATCH")
    for split, name in (
        ("full", "engine_pre_funding_sharpe"),
        ("holdout", "engine_pre_funding_oos_sharpe"),
    ):
        stat = runs[split]["statistics"]["sharpe"]
        if (
            stat["status"] != "COMPUTED"
            or loop["experiment_record"]["metrics"].get(name) != stat["value"]
        ):
            raise NativeResearchSessionError("MEASUREMENT_METRIC_BINDING_MISMATCH")


@dataclass(frozen=True)
class MeasuredNativeResearchChampionV1:
    candidate: ComparisonCandidateV1
    measurements: NativeResearchMeasurementsV1
    robustness_evidence: Mapping[str, Any]


def measure_native_research_champion_v1(
    *,
    candidate: Mapping[str, Any],
    bars: pd.DataFrame,
    cfg: Mapping[str, Any],
    strategy_id: str,
    strategy_version: str,
    instrument_id: str,
    time_horizon: Mapping[str, str],
    market_universe: Sequence[str],
    robustness_policy: Mapping[str, Any],
    created_at: str,
    instrument_admission_mode: str = STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0,
) -> MeasuredNativeResearchChampionV1:
    """Measure an explicitly named research baseline and evaluate its real observations.

    A BLOCKED/FAIL robustness verdict is retained. Version declarations in the
    comparison candidate come from the actual Phase4 output, not missing defaults.
    """
    if (
        set(time_horizon) != {"start", "end"}
        or bars.empty
        or (
            pd.Timestamp(time_horizon["start"]) != bars.index[0]
            or pd.Timestamp(time_horizon["end"]) != bars.index[-1]
        )
    ):
        raise NativeResearchSessionError("CHAMPION_BAR_HORIZON_MISMATCH")
    identity = candidate["experiment_identity"]
    fingerprint = derive_hypothesis_fingerprint_v1(
        identity_digest=identity["identity_digest"],
        hypothesis_id=candidate["hypothesis_id"],
        parameter_region=candidate["parameter_region"],
        regime=candidate["offline_experiment_request"]["regime"],
        robustness_policy_digest=derive_robustness_policy_digest_v1(robustness_policy),
        parent_lineage_ref=identity["parent_lineage"]["parent_lineage_ref"],
    )
    if fingerprint != candidate["hypothesis_fingerprint"]:
        raise NativeResearchSessionError("CHAMPION_SEARCH_POLICY_FINGERPRINT_MISMATCH")
    hashes = native_research_input_hashes_v1(bars, cfg)
    measured = measure_native_research_candidate_v1(
        candidate=candidate,
        bars=bars,
        cfg=cfg,
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        instrument_id=instrument_id,
        instrument_admission_mode=instrument_admission_mode,
        expected_dataset_sha256=hashes["dataset_sha256"],
        expected_config_sha256=hashes["config_sha256"],
    )

    def ref(field: str) -> dict[str, str]:
        return {"kind": "IDENTITY_DIGEST_BOUND", "digest": identity[field]}

    robustness = build_canonical_robustness_evidence_v1(
        CanonicalRobustnessSuiteRequestV1(
            experiment_identity=identity,
            candidate_ref=candidate["candidate_ref"],
            dataset_ref=ref("dataset_digest"),
            split_policy_ref=ref("split_policy_digest"),
            cost_model_ref=ref("cost_model_digest"),
            risk_policy_ref=ref("risk_policy_digest"),
            seed=identity["seed"],
            created_at=created_at,
            robustness_policy=robustness_policy,
            observations=measured.observations.robustness_observations,
            hypothesis_id=candidate["hypothesis_id"],
            regime=candidate["offline_experiment_request"]["regime"],
            parameter_region=candidate["parameter_region"],
            experiment_id=candidate["experiment_id"],
            promotion_intent="FORBIDDEN",
        )
    )
    return MeasuredNativeResearchChampionV1(
        ComparisonCandidateV1(
            experiment_identity=identity,
            robustness_suite_version=robustness["robustness_suite_version"],
            metric_definitions=robustness["metric_definition_version"],
            time_horizon=dict(time_horizon),
            market_universe=tuple(market_universe),
            experiment_id=candidate["experiment_id"],
            evidence_refs=(
                {
                    "kind": "ROBUSTNESS_EVIDENCE",
                    "ref": candidate["candidate_ref"],
                    "digest": robustness["integrity"]["content_sha256"],
                },
            ),
        ),
        measured,
        robustness,
    )


class NativeResearchExecutionArchiveV1:
    """Atomic append-only packets: exact numeric execution plus measured provenance.

    Single-packet creation is atomic. Existing Phase2/3/7 stores are independent
    owners; this archive does not claim a distributed transaction across them.
    """

    def __init__(self, root: Path | str):
        self.root = Path(root).resolve()
        if self.root.exists() and not self.root.is_dir():
            raise NativeResearchSessionError("ARCHIVE_DIRECTORY_REQUIRED")

    def _path(self, artifact_id: str) -> Path:
        if not isinstance(artifact_id, str) or not re.fullmatch(r"[0-9a-f]{64}", artifact_id):
            raise NativeResearchSessionError("CONTENT_ADDRESS_REQUIRED")
        path = self.root / (artifact_id + ".json")
        if path.is_symlink():
            raise NativeResearchSessionError("ARCHIVE_SYMLINK_FORBIDDEN")
        return path

    def append(
        self, executed: ExecutedSearchResearchV1, measurement_receipt: Mapping[str, Any]
    ) -> str:
        _validate_measurement(measurement_receipt, executed)
        reference = build_research_execution_gvef_reference_v1(
            executed, artifact_ref="execution.json"
        )
        body = {
            "schema_version": "native_research_execution_archive_packet_v1",
            "gvef_reference": _plain(reference.learning_artifact),
            "execution_utf8": reference.artifact_bytes.decode(),
            "measurement_receipt": _plain(measurement_receipt),
        }
        raw = _bytes(body)
        artifact_id = hashlib.sha256(raw).hexdigest()
        path = self._path(artifact_id)
        self.root.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".packet-", dir=self.root)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != raw:
                    raise NativeResearchSessionError("ARCHIVE_CONTENT_CONFLICT")
            directory_fd = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            os.unlink(temporary)
        self.get(artifact_id)
        return artifact_id

    def get(self, artifact_id: str) -> ExecutedSearchResearchV1:
        return self._read_packet(artifact_id)[0]

    def _read_packet(self, artifact_id: str) -> tuple[ExecutedSearchResearchV1, Mapping[str, Any]]:
        raw = self._path(artifact_id).read_bytes()
        if hashlib.sha256(raw).hexdigest() != artifact_id:
            raise NativeResearchSessionError("ARCHIVE_BYTE_DIGEST_MISMATCH")
        body = json.loads(raw)
        if (
            body.get("schema_version") != "native_research_execution_archive_packet_v1"
            or set(body)
            != {"schema_version", "gvef_reference", "execution_utf8", "measurement_receipt"}
            or body["gvef_reference"]["artifact_ref"] != "execution.json"
            or _bytes(body) != raw
        ):
            raise NativeResearchSessionError("ARCHIVE_SCHEMA_MISMATCH")
        executed = read_research_execution_gvef_reference_v1(
            body["gvef_reference"], artifact_bytes=body["execution_utf8"].encode()
        )
        _validate_measurement(body["measurement_receipt"], executed)
        return executed, body["measurement_receipt"]


@dataclass(frozen=True)
class NativeResearchSessionStepV1:
    search_record: Mapping[str, Any]
    feedback_record: Mapping[str, Any] | None
    execution: ExecutedSearchResearchV1 | None
    artifact_id: str | None
    status: str


def run_native_research_session_step_v1(
    *,
    search_request: CanonicalAdvancedSearchRequestV1,
    provider: NativeResearchExperimentProviderV1,
    archive: NativeResearchExecutionArchiveV1,
    prior_artifact_ids: Sequence[str],
    provider_ref: str,
    evidence_source_class: str,
    meta_created_at: str | None = None,
    meta_policy: MetaLearningPolicyV1 | None = None,
    continuation_artifact_ids: Sequence[str] = (),
    offline_pair_receipt: Mapping[str, Any] | None = None,
    campaign_history: Sequence[ResearchResultMetaInputV1] = (),
    campaign_regions: Sequence[Mapping[str, Any]] = (),
    regime_followup_inputs: Mapping[str, Any] | None = None,
) -> NativeResearchSessionStepV1:
    """One measured/reused/resumed trial. Continuation ids identify prior measured coverage."""
    kwargs = dict(
        search_request=search_request,
        provider=provider,
        archive=archive,
        prior_artifact_ids=prior_artifact_ids,
        provider_ref=provider_ref,
        evidence_source_class=evidence_source_class,
        meta_created_at=meta_created_at,
        meta_policy=meta_policy,
        continuation_artifact_ids=continuation_artifact_ids,
        offline_pair_receipt=offline_pair_receipt,
        campaign_history=campaign_history,
        campaign_regions=campaign_regions,
        regime_followup_inputs=regime_followup_inputs,
    )
    from src.experiments.canonical_research_prepared_execution_v1 import research_step_lease_v1

    ctx = kwargs["provider"].context
    _ensure_supported_instrument(
        provider.instrument_id, admission_mode=ctx.instrument_admission_mode
    )
    if any(
        getattr(ctx, n) is None
        for n in ("experiment_memory_store", "failure_memory_store", "reality_gap_store")
    ):
        raise NativeResearchSessionError("EXPLICIT_EXISTING_MEMORY_STORES_REQUIRED")
    with research_step_lease_v1(ctx):
        return _run_native_research_session_step_locked_v1(**kwargs)


def _run_native_research_session_step_locked_v1(
    *,
    search_request: CanonicalAdvancedSearchRequestV1,
    provider: NativeResearchExperimentProviderV1,
    archive: NativeResearchExecutionArchiveV1,
    prior_artifact_ids: Sequence[str],
    provider_ref: str,
    evidence_source_class: str,
    meta_created_at: str | None = None,
    meta_policy: MetaLearningPolicyV1 | None = None,
    continuation_artifact_ids: Sequence[str] = (),
    offline_pair_receipt: Mapping[str, Any] | None = None,
    campaign_history: Sequence[ResearchResultMetaInputV1] = (),
    campaign_regions: Sequence[Mapping[str, Any]] = (),
    regime_followup_inputs: Mapping[str, Any] | None = None,
) -> NativeResearchSessionStepV1:
    """Resume explicit measured packets and read current Failure/Gap owners before Search.

    At most one candidate executes. Exhaustion is a result, not forced retesting.
    An explicit retest follows existing Search/Phase10 policy. No clocks, implicit
    gap values, automatic champion replacement or ongoing background loop.
    """
    if search_request.budget != 1:
        raise NativeResearchSessionError("EXPLICIT_SINGLE_ATTEMPT_BUDGET_REQUIRED")
    ctx = provider.context
    if any(
        store is None
        for store in (ctx.experiment_memory_store, ctx.failure_memory_store, ctx.reality_gap_store)
    ):
        raise NativeResearchSessionError("EXPLICIT_EXISTING_MEMORY_STORES_REQUIRED")
    if len(set(prior_artifact_ids)) != len(prior_artifact_ids):
        raise NativeResearchSessionError("DUPLICATE_PRIOR_ARTIFACT_FORBIDDEN")
    if len(set(continuation_artifact_ids)) != len(continuation_artifact_ids):
        raise NativeResearchSessionError("DUPLICATE_CONTINUATION_ARTIFACT_FORBIDDEN")
    # Do not permit a second policy/identity under the provider's exact template.
    if search_request.identity_template != ctx.identity_template:
        raise NativeResearchSessionError("SEARCH_PROVIDER_TEMPLATE_MISMATCH")
    if search_request.retest_reason != ctx.retest_reason:
        raise NativeResearchSessionError("SEARCH_PROVIDER_RETEST_REASON_MISMATCH")
    from src.experiments.canonical_research_prepared_execution_v1 import (
        journal_root_v1,
        intent_digest_v1,
        research_request_key_v1,
        measured_champion_binding_v1,
        gap_binding_v1,
        read_v1,
        finish_prepared_v1,
        publish_v1,
        encode_request_value_v1,
        digest_v1,
        verify_owner_records_v1,
        ResearchRecoveryError,
    )
    from src.experiments.canonical_research_preflight_v1 import research_preflight_v1

    intent = intent_digest_v1(
        search_request, prior_artifact_ids, provider_ref, evidence_source_class, meta_policy
    )
    if regime_followup_inputs is not None:
        intent = digest_v1(
            {"base_intent": intent, "regime_followup_inputs": regime_followup_inputs}
        )
    if offline_pair_receipt is not None:
        if not campaign_history:
            raise NativeResearchSessionError("OFFLINE_PAIR_REQUIRES_BOUND_HISTORY")
        intent = digest_v1({"base_intent": intent, "offline_pair_receipt": offline_pair_receipt})
    if campaign_history or campaign_regions:
        intent = digest_v1(
            {
                "base_intent": intent,
                "campaign_history": [
                    _plain(unit.research_loop_record)["integrity"] for unit in campaign_history
                ],
                **(
                    {
                        "late_gap_ids": [
                            g["reality_gap_record_id"]
                            for u in campaign_history
                            for g in u.late_gaps
                        ]
                    }
                    if any(u.late_gaps for u in campaign_history)
                    else {}
                ),
                "campaign_regions": _plain(campaign_regions),
            }
        )
    archived_experiments = None
    if continuation_artifact_ids:
        archived_experiments = _continuation_bindings_v1(
            archive,
            provider,
            search_request,
            artifact_ids=continuation_artifact_ids,
            provider_ref=provider_ref,
            evidence_source_class=evidence_source_class,
        )
        intent = digest_v1({"base_intent": intent, "continuation_artifacts": archived_experiments})
    context_digest = digest_v1(
        encode_request_value_v1(
            replace(ctx, created_at="ORIGINAL_CLOCK_RETAINED", existing_failure_records=())
        )
    )
    request_key = research_request_key_v1(
        intent, search_request.created_at, ctx.created_at, meta_created_at
    )

    def resume(path):
        started = read_v1(path / "started.json")
        prepared = read_v1(path / "prepared.json")
        (selected,) = (
            c
            for c in started["search"]["candidates"]
            if c["experiment_id"] == started["experiment_id"] and c["status"] == "PROPOSED"
        )
        _require_measurement_inputs_v1(provider, selected, prepared["receipt"])
        if (
            started["provider_ref"] != provider_ref
            or started["source_class"] != evidence_source_class
        ):
            raise ResearchRecoveryError("RESEARCH_PROVIDER_OR_SOURCE_CONFLICT")
        return finish_prepared_v1(path, archive, ctx)

    incomplete = []
    unrelated_pending = False
    for path in sorted(journal_root_v1(ctx).glob("*/started.json")):
        started = read_v1(path)
        if (path.parent / "ack.json").exists() and started["request_key"] == request_key:
            if started["context_digest"] != context_digest:
                raise ResearchRecoveryError("PREPARED_ORIGINAL_CONTEXT_CONFLICT")
            if started["intent_digest"] != intent:
                raise ResearchRecoveryError("RESEARCH_INTENT_CONFLICT")
            return resume(path.parent)
        if not (path.parent / "ack.json").exists():
            if started["intent_digest"] == intent:
                if started["context_digest"] != context_digest:
                    raise ResearchRecoveryError("PREPARED_ORIGINAL_CONTEXT_CONFLICT")
                incomplete.append(path.parent)
            else:
                unrelated_pending = True
    # A previous trial may have published only part of its owner records.
    # Do not let a different search consume that partial history.
    if unrelated_pending and not incomplete:
        raise ResearchRecoveryError("OTHER_RESEARCH_STEP_INCOMPLETE")
    if len(incomplete) > 1:
        raise ResearchRecoveryError("MULTIPLE_INCOMPLETE_RESEARCH_STEPS")
    if incomplete:
        if not (incomplete[0] / "prepared.json").exists():
            raise ResearchRecoveryError("MEASUREMENT_UNCERTAIN_ORIGINAL_REQUEST_MISSING")
        return resume(incomplete[0])
    failures = ctx.failure_memory_store.list_records()
    for failure in failures:
        validate_failure_parent_v1(
            ctx.experiment_memory_store.get(failure["experiment_id"]), failure
        )
    from src.experiments.canonical_reality_gap_store_v1 import (
        validate_gap_parent_v1,
        DISPOSITION_REJECTED_REALITY_GAP,
    )

    gaps = ctx.reality_gap_store.list_records()
    for gap in gaps:
        validate_gap_parent_v1(ctx.experiment_memory_store.get(gap["experiment_id"]), gap)

    def gap_source(row):
        return (row["experiment_id"], row["created_at"], digest_v1(_plain(row["evidence_refs"])))

    if sorted(
        gap_source(g) for g in gaps if g["overall_disposition"] == DISPOSITION_REJECTED_REALITY_GAP
    ) != sorted(
        gap_source(f) for f in failures if f["failure_class"] == DISPOSITION_REJECTED_REALITY_GAP
    ):
        raise NativeResearchSessionError("UNPAIRED_REALITY_GAP_FAILURE")
    if archived_experiments:
        search_time = _time_key(search_request.created_at)
        if any(_time_key(row["created_at"]) > search_time for row in (*failures, *gaps)):
            raise NativeResearchSessionError("CONTINUATION_MEMORY_AFTER_SEARCH")
    # Caller-supplied lists are accepted only if identical to the durable owners.
    for supplied, stored in (
        (search_request.failure_records, failures),
        (ctx.existing_failure_records, failures),
        (search_request.reality_gap_records, gaps),
    ):
        if supplied and _plain(supplied) != _plain(stored):
            raise NativeResearchSessionError("DURABLE_MEMORY_CONTEXT_MISMATCH")
    request = replace(
        search_request, failure_records=tuple(failures), reality_gap_records=tuple(gaps)
    )
    if campaign_regions:
        # Same dataset and execution profile. A fresh learning parent changes the
        # experiment ID, so coverage must be matched by the actual parameter region.
        candidates = build_canonical_advanced_search_v1(request)["candidates"]
        covered = {
            digest_v1(row["parameter_region"]): row["artifact_id"] for row in campaign_regions
        }
        archived_experiments = {
            **(archived_experiments or {}),
            **{
                row["experiment_id"]: covered[digest_v1(_plain(row["parameter_region"]))]
                for row in candidates
                if row.get("experiment_id")
                and digest_v1(_plain(row["parameter_region"])) in covered
            },
        }
    feedback = None
    regime_plan = None
    if prior_artifact_ids or campaign_history:
        if meta_created_at is None or meta_policy is None:
            raise NativeResearchSessionError("EXPLICIT_META_CONTEXT_REQUIRED")
        inputs = [
            *campaign_history,
            *(archive.get(key).next_meta_input for key in prior_artifact_ids),
        ]

        def search_with_meta(current_request):
            return run_research_result_meta_search_feedback_v1(
                inputs,
                offline_pair_receipt=offline_pair_receipt,
                created_at=meta_created_at,
                policy=meta_policy,
                next_search_request=current_request,
                compatibility_contract=ctx.compatibility_contract,
                archived_experiment_artifacts=archived_experiments,
            )

        feedback = search_with_meta(request)
        if regime_followup_inputs is not None:
            from src.experiments.high_vol_research_followup_v1 import (
                recurring_high_vol,
                reference_for_start,
                followup_request,
            )

            meta = feedback["meta_input_binding"]["meta_learning_record"]
            plan = recurring_high_vol(meta)
            if plan is not None:
                if (
                    provider.strategy_id != "ma_crossover"
                    or provider.instrument_id != "inst-eth-usdt-perp"
                ):
                    raise NativeResearchSessionError("UNSUPPORTED_REGIME_FOLLOWUP")
                cohort = [
                    unit
                    for unit in inputs
                    if unit.research_loop_record["selected_experiment_id"]
                    in plan["source_experiments"]
                ]
                if not all(
                    tuple(unit.market_universe) == tuple(ctx.market_universe)
                    and unit.research_loop_record["experiment_record"]["experiment_identity"][
                        "strategy_identity"
                    ]
                    == ctx.identity_template.strategy_identity
                    for unit in cohort
                ):
                    raise NativeResearchSessionError("REGIME_PROPOSAL_SOURCE_SCOPE_MISMATCH")
                observation, reason = reference_for_start(
                    regime_followup_inputs.get("reference"),
                    instrument=provider.instrument_id,
                    source_class=evidence_source_class,
                    decision_time=ctx.time_horizon["start"],
                )
                if reason:
                    return NativeResearchSessionStepV1(
                        feedback["next_search_record"], feedback, None, None, "HELD_" + reason
                    )
                regime_plan = dict(
                    plan,
                    observation=observation,
                    instrument=provider.instrument_id,
                    source_class=evidence_source_class,
                    decision_as_of=ctx.time_horizon["start"],
                )
                request = followup_request(request)
                feedback = search_with_meta(request)
        search = feedback["next_search_record"]
    else:
        if meta_created_at is not None or meta_policy is not None:
            raise NativeResearchSessionError("META_WITHOUT_PRIOR_EVIDENCE_FORBIDDEN")
        search = build_canonical_advanced_search_v1(
            request, archived_experiment_artifacts=archived_experiments
        )
    proposed = [row for row in search["candidates"] if row["status"] == "PROPOSED"]
    if not proposed:
        return NativeResearchSessionStepV1(search, feedback, None, None, "NO_PROPOSED_CANDIDATE")
    if len(proposed) != 1:
        raise NativeResearchSessionError("SINGLE_PROPOSED_CANDIDATE_REQUIRED")
    selected = proposed[0]
    step_path = journal_root_v1(ctx) / selected["experiment_id"]
    disposition, reused = research_preflight_v1(
        candidate=selected,
        context=ctx,
        archive=archive,
        step_path=step_path,
        retest_reason=search_request.retest_reason,
    )
    if regime_plan is not None:
        regime_plan.update(
            experiment_id=selected["experiment_id"],
            hypothesis_id=selected["hypothesis_id"],
            parameter_region=_plain(selected["parameter_region"]),
        )
        ref_path = f"sl08/{selected['experiment_id']}/high-vol.json"
        if disposition in {"REUSE_ARCHIVED", "RESUME_INCOMPLETE"}:
            previous_start = read_v1(step_path / "started.json")
            if previous_start.get("regime_plan_digest") != digest_v1(regime_plan):
                raise ResearchRecoveryError("REGIME_FOLLOWUP_PREVIOUS_BINDING_MISMATCH")
    if disposition == "REUSE_ARCHIVED":
        key, original = reused
        if (
            original.evidence["provider_ref"],
            original.evidence["declared_evidence_source_class"],
        ) != (provider_ref, evidence_source_class):
            raise ResearchRecoveryError("RESEARCH_PROVIDER_OR_SOURCE_CONFLICT")
        _require_reuse_inputs_v1(provider, selected, archive, key)
        return NativeResearchSessionStepV1(
            original.next_meta_input.search_record, None, original, key, disposition
        )
    if disposition == "RESUME_INCOMPLETE":
        return resume(step_path)
    started = {
        "schema_version": "research_started.v1",
        "intent_digest": intent,
        "context_digest": context_digest,
        "champion_binding": measured_champion_binding_v1(ctx),
        "gap_binding": gap_binding_v1(ctx),
        "request_key": request_key,
        "experiment_id": selected["experiment_id"],
        "search": _plain(search),
        "feedback": _plain(feedback),
        "provider_ref": provider_ref,
        "source_class": evidence_source_class,
    }
    if feedback is None and meta_created_at is not None:
        started["unused_meta_created_at"] = meta_created_at
    if regime_plan is not None:
        started["regime_plan_digest"] = digest_v1(regime_plan)
        started["regime_proposal_id"] = regime_plan["proposal_id"]
        publish_v1(ctx.experiment_memory_store.store_root / ref_path, regime_plan)
    publish_v1(step_path / "started.json", started)
    captured = []
    observer = provider.measurement_observer

    def collect(measurement: NativeResearchMeasurementsV1) -> None:
        captured.append(_plain(measurement.receipt))
        if observer is not None:
            observer(measurement)

    bound_provider = replace(
        provider,
        context=replace(ctx, existing_failure_records=tuple(failures)),
        measurement_observer=collect,
    )

    def experiment_provider(candidate):
        original = bound_provider(candidate)
        if regime_plan is None:
            return original
        body = read_v1(ctx.experiment_memory_store.store_root / ref_path)
        if (
            digest_v1(body) != started["regime_plan_digest"]
            or candidate["experiment_id"] != body["experiment_id"]
        ):
            raise NativeResearchSessionError("REGIME_PLAN_START_BINDING_MISMATCH")
        observed = original.experiment_observations
        return replace(
            original,
            experiment_observations=replace(
                observed,
                regime_results={**observed.regime_results, "start_high_vol": 1},
                artifacts=(
                    *observed.artifacts,
                    dict(kind="STORE_RELATIVE", ref=ref_path, digest=digest_v1(body)),
                ),
            ),
        )

    def prepare(original_request):
        if len(captured) != 1:
            raise NativeResearchSessionError("EXACTLY_ONE_MEASUREMENT_RECEIPT_REQUIRED")
        dry = replace(
            original_request,
            experiment_memory_store=None,
            failure_memory_store=None,
            reality_gap_store=None,
        )
        validated = run_search_candidate_research_execution_v1(
            search_record=search,
            experiment_id=selected["experiment_id"],
            created_at=original_request.created_at,
            experiment_provider=lambda candidate: dry,
            provider_ref=provider_ref,
            evidence_source_class=evidence_source_class,
        )
        _validate_measurement(captured[0], validated)
        publish_v1(
            step_path / "prepared.json",
            {
                "schema_version": "research_prepared_execution.v1",
                "started_digest": digest_v1(started),
                "archive_root": str(archive.root),
                "request": encode_request_value_v1(original_request),
                "receipt": captured[0],
            },
        )

    executed = run_search_candidate_research_execution_v1(
        search_record=search,
        experiment_id=proposed[0]["experiment_id"],
        created_at=ctx.created_at,
        experiment_provider=experiment_provider,
        prepared_request_hook=prepare,
        provider_ref=provider_ref,
        evidence_source_class=evidence_source_class,
    )
    if len(captured) != 1:
        raise NativeResearchSessionError("EXACTLY_ONE_MEASUREMENT_RECEIPT_REQUIRED")
    key = archive.append(executed, captured[0])
    original, stored_receipt = archive._read_packet(key)
    if digest_v1(_plain(original.evidence)) != digest_v1(_plain(executed.evidence)) or digest_v1(
        stored_receipt
    ) != digest_v1(captured[0]):
        raise ResearchRecoveryError("RESEARCH_ARCHIVE_TRIAL_MISMATCH")
    verify_owner_records_v1(original, ctx)
    publish_v1(
        step_path / "ack.json",
        {"artifact_id": key, "prepared_digest": digest_v1(read_v1(step_path / "prepared.json"))},
    )
    return NativeResearchSessionStepV1(search, feedback, executed, key, "EXECUTED_AND_ARCHIVED")


def _continuation_bindings_v1(
    archive: NativeResearchExecutionArchiveV1,
    provider: NativeResearchExperimentProviderV1,
    search_request: CanonicalAdvancedSearchRequestV1,
    *,
    artifact_ids: Sequence[str],
    provider_ref: str,
    evidence_source_class: str,
) -> dict[str, str]:
    from src.experiments.canonical_research_prepared_execution_v1 import (
        digest_v1,
        journal_root_v1,
        finish_prepared_v1,
        read_v1,
        verify_owner_records_v1,
    )

    context = provider.context
    champion_id = derive_experiment_id_v1(
        str(context.champion.experiment_identity["identity_digest"])
    )
    search_time = _time_key(search_request.created_at)
    bindings = {}
    for artifact_id in artifact_ids:
        executed, receipt = archive._read_packet(artifact_id)
        source = executed.next_meta_input
        loop = source.research_loop_record
        gap = loop["reality_gap_record"]
        experiment_id = loop["selected_experiment_id"]
        if _time_key(loop["created_at"]) > search_time:
            raise NativeResearchSessionError("CONTINUATION_ARCHIVE_AFTER_SEARCH")
        if (
            executed.evidence["provider_ref"] != provider_ref
            or executed.evidence["declared_evidence_source_class"] != evidence_source_class
            or source.time_horizon != context.time_horizon
            or tuple(source.market_universe) != tuple(context.market_universe)
            or loop["champion_experiment_id"] != champion_id
            or loop["hypothesis_preparation"]["robustness_policy_digest"]
            != search_request.robustness_policy_digest
            or (gap is None and not context.allow_unmeasured_reality_gap)
            or (
                gap is not None
                and (
                    gap["threshold_policy_digest"] != context.threshold_policy_digest
                    or gap["observed_surface"] != context.observed_surface
                )
            )
        ):
            raise NativeResearchSessionError("CONTINUATION_ARCHIVE_CONTEXT_MISMATCH")
        verify_owner_records_v1(executed, context)
        step_path = journal_root_v1(context) / experiment_id
        if step_path.exists() and (
            not (step_path / "ack.json").is_file()
            or read_v1(step_path / "ack.json")
            != {
                "artifact_id": artifact_id,
                "prepared_digest": digest_v1(read_v1(step_path / "prepared.json")),
            }
        ):
            raise NativeResearchSessionError("CONTINUATION_ORIGINAL_STEP_NOT_ACKNOWLEDGED")
        if step_path.exists():
            finish_prepared_v1(step_path, archive, context)
        (selected,) = (
            row
            for row in source.search_record["candidates"]
            if row["experiment_id"] == experiment_id and row["status"] == "PROPOSED"
        )
        _require_measurement_inputs_v1(provider, selected, receipt)
        if experiment_id in bindings:
            raise NativeResearchSessionError("MULTIPLE_CONTINUATION_PACKETS_FOR_EXPERIMENT")
        bindings[experiment_id] = artifact_id
    return bindings


def _require_reuse_inputs_v1(provider, selected, archive, key):
    from src.experiments.canonical_research_prepared_execution_v1 import (
        verify_reused_gap_v1,
    )

    original, receipt = archive._read_packet(key)
    _require_measurement_inputs_v1(provider, selected, receipt)
    verify_reused_gap_v1(original, provider.context)


def _require_measurement_inputs_v1(provider, selected, receipt):
    from src.experiments.canonical_research_prepared_execution_v1 import ResearchRecoveryError

    ctx = provider.context
    if (
        receipt.get(
            "instrument_admission_mode", STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0
        )
        != ctx.instrument_admission_mode
    ):
        raise ResearchRecoveryError("RESEARCH_REUSE_INSTRUMENT_ADMISSION_CONFLICT")
    cfg = _plain(provider.base_cfg)
    cfg["economic_evaluation_v1"]["strategy_params"] = {
        **dict(ctx.identity_template.strategy_params),
        **dict(selected["parameter_region"]),
    }
    if native_research_input_hashes_v1(provider.bars, cfg) != receipt["source_hashes"] or (
        provider.strategy_id,
        provider.strategy_version,
        provider.instrument_id,
    ) != (receipt["strategy_id"], receipt["strategy_version"], receipt["instrument_id"]):
        raise ResearchRecoveryError("RESEARCH_REUSE_INPUT_CONFLICT")
