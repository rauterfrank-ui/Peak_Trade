"""Optimization experiment evidence v1 — typed M4 return payload (optimization universe).

Projects a completed M4 experiment-plane result into a versioned evidence record for
self-learning return-input validation. Does not mutate learning state or invoke meta-learning.
"""

from __future__ import annotations

import hashlib
import logging
from types import MappingProxyType
from typing import Any, Final, Mapping

from src.experiments.canonical_advanced_search_v1 import (
    SCHEMA_VERSION as ADVANCED_SEARCH_SCHEMA_VERSION,
)
from src.experiments.canonical_champion_challenger_v1 import (
    SCHEMA_VERSION as CHAMPION_CHALLENGER_SCHEMA_VERSION,
    validate_canonical_champion_challenger_result_v1,
)
from src.experiments.canonical_optimizable_envelope_v1 import (
    ENVELOPE_CONTRACT_VERSION,
    SCHEMA_VERSION as OPTIMIZABLE_ENVELOPE_SCHEMA_VERSION,
)
from src.experiments.canonical_optimization_universe_experiment_plane_v1 import (
    PLANE_STATUS_COMPLETE,
    PROPOSAL_DISPOSITION,
    _derive_plane_identity,
    SCHEMA_VERSION as EXPERIMENT_PLANE_SCHEMA_VERSION,
)
from src.experiments.canonical_optimization_universe_learning_input_v1 import (
    SCHEMA_VERSION as OPTIMIZATION_LEARNING_INPUT_SCHEMA_VERSION,
)
from src.experiments.canonical_robustness_suite_v1 import (
    SCHEMA_VERSION as ROBUSTNESS_SUITE_SCHEMA_VERSION,
    validate_canonical_robustness_evidence_v1,
)
from src.learning.deterministic_decision_outcome_v0.common_v0 import (
    SCHEMA_VERSION_LEARNING_EVIDENCE_RECORD_V1,
)
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256, is_valid_sha256_hex

SCHEMA_VERSION: Final[str] = "canonical_optimization_experiment_evidence_v1"
OPTIMIZATION_EXPERIMENT_EVIDENCE_DOMAIN: Final[str] = (
    "peak_trade.optimization_experiment_evidence.v1"
)
DIGEST_ALGORITHM: Final[str] = "sha256"
UNIVERSE_CLASS_OPTIMIZATION: Final[str] = "OPTIMIZATION_UNIVERSE"
EVIDENCE_CLASS_OPTIMIZATION_EXPERIMENT: Final[str] = "OPTIMIZATION_EXPERIMENT_EVIDENCE"

CLASS_SEARCH_EVIDENCE: Final[str] = "SEARCH_EVIDENCE"
CLASS_CHALLENGER_EVIDENCE: Final[str] = "CHALLENGER_EVIDENCE"
CLASS_OOS_EVIDENCE: Final[str] = "OOS_EVIDENCE"
CLASS_ROBUSTNESS_EVIDENCE: Final[str] = "ROBUSTNESS_EVIDENCE"
CLASS_ECONOMIC_EVIDENCE: Final[str] = "ECONOMIC_EVIDENCE"
CLASS_FAILURE_EVIDENCE: Final[str] = "FAILURE_EVIDENCE"
CLASS_META_EVIDENCE_SOURCE_REF: Final[str] = "META_EVIDENCE_SOURCE_REF"

REQUIRED_EVIDENCE_CLASSES: Final[frozenset[str]] = frozenset(
    {
        CLASS_SEARCH_EVIDENCE,
        CLASS_CHALLENGER_EVIDENCE,
        CLASS_OOS_EVIDENCE,
        CLASS_ROBUSTNESS_EVIDENCE,
        CLASS_ECONOMIC_EVIDENCE,
        CLASS_FAILURE_EVIDENCE,
        CLASS_META_EVIDENCE_SOURCE_REF,
    }
)

OPTIMIZATION_PRODUCTIVE_AUTHORITY: Final[str] = "NONE"
EXTERNAL_EFFECT_AUTHORIZED: Final[bool] = False
PROPOSAL_NOT_AUTHORITY: Final[bool] = True

_LOGGER = logging.getLogger(__name__)


class CanonicalOptimizationExperimentEvidenceError(ValueError):
    """Fail-closed optimization experiment evidence build/validation error."""


def _json_safe(value: Any) -> Any:
    if isinstance(value, MappingProxyType):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _oos_statuses(robust):
    return {
        t["test_id"]: t["status"]
        for t in robust["test_results"]
        if t["test_id"]
        in {"TRAIN_VALIDATION_HOLDOUT", "WALK_FORWARD", "ROLLING_OOS", "PURGED_SPLIT", "EMBARGO"}
    }


def _challenger_slice(report, robust):
    """Only the M4 single-search-candidate path has this projection."""
    try:
        validate_canonical_champion_challenger_result_v1(report)
        candidate = report["comparison_inputs"]["candidates"][1]
        identity = robust["experiment_identity"]
        if not (
            list(report["challenger_experiment_ids"]) == [robust["experiment_id"]]
            and report["created_at"] == robust["created_at"]
            and candidate["experiment_identity"] == identity
            and candidate["metric_definitions"] == robust["metric_definition_version"]
            and candidate["robustness_suite_version"] == robust["robustness_suite_version"]
            and candidate["evidence_refs"]
            == [
                dict(
                    kind="SEARCH_CANDIDATE",
                    ref=robust["candidate_ref"],
                    digest=identity["identity_digest"],
                )
            ]
        ):
            raise ValueError("unbound comparison")
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise CanonicalOptimizationExperimentEvidenceError("CHALLENGER_BINDING_MISMATCH") from exc
    return {
        "schema_version": CHAMPION_CHALLENGER_SCHEMA_VERSION,
        "evaluation_digest": compute_content_sha256(_json_safe(report)),
        "evaluation": _json_safe(report),
        "overall_disposition": report["research_recommendation"],
        "preferred_challenger_experiment_id": report["preferred_challenger_experiment_id"],
        "proposal_disposition": PROPOSAL_DISPOSITION,
    }


def derive_optimization_experiment_evidence_id_v1(*, plane_identity: str) -> str:
    digest = hashlib.sha256(plane_identity.encode("utf-8")).hexdigest()
    return f"opt.exp_ev.{digest[:40]}"


def build_optimization_experiment_evidence_from_plane_v1(
    plane_result: Mapping[str, Any],
) -> MappingProxyType[str, Any]:
    if plane_result.get("schema_version") != EXPERIMENT_PLANE_SCHEMA_VERSION:
        raise CanonicalOptimizationExperimentEvidenceError("PLANE_SCHEMA_VERSION_MISMATCH")
    if plane_result.get("status") != PLANE_STATUS_COMPLETE:
        raise CanonicalOptimizationExperimentEvidenceError("PLANE_STATUS_NOT_COMPLETE")
    chain = plane_result.get("chain")
    if not isinstance(chain, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("PLANE_CHAIN_MISSING")
    plane_identity = str(plane_result.get("plane_identity") or "")
    if not is_valid_sha256_hex(plane_identity):
        raise CanonicalOptimizationExperimentEvidenceError("PLANE_IDENTITY_INVALID")

    learning_input = chain.get("learning_input_validation")
    if not isinstance(learning_input, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("LEARNING_INPUT_VALIDATION_MISSING")
    learning_evidence_digest = learning_input.get("learning_evidence_digest")
    if not is_valid_sha256_hex(str(learning_evidence_digest or "")):
        raise CanonicalOptimizationExperimentEvidenceError("LEARNING_EVIDENCE_DIGEST_INVALID")

    offline_context = chain.get("offline_research_context")
    if not isinstance(offline_context, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("OFFLINE_CONTEXT_MISSING")
    envelope_resolution = offline_context.get("envelope_resolution")
    if not isinstance(envelope_resolution, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("ENVELOPE_RESOLUTION_MISSING")

    selected = chain.get("selected_candidate")
    challenger_eval = chain.get("challenger_evaluation")
    proposal = chain.get("proposal")
    failure_evidence = chain.get("failure_evidence")
    if not isinstance(selected, Mapping) or not isinstance(challenger_eval, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("CANDIDATE_OR_EVALUATION_MISSING")
    if not isinstance(proposal, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("PROPOSAL_MISSING")
    if failure_evidence is None:
        failure_evidence = []

    search_identity = str(chain.get("search_identity") or "")
    if not is_valid_sha256_hex(search_identity):
        raise CanonicalOptimizationExperimentEvidenceError("SEARCH_IDENTITY_INVALID")

    robustness_digest = chain.get("robustness_evidence_digest")
    if not isinstance(robustness_digest, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("ROBUSTNESS_EVIDENCE_DIGEST_MISSING")

    robust = chain.get("robustness_evidence")
    validate_canonical_robustness_evidence_v1(robust)
    challenger_slice = _challenger_slice(challenger_eval, robust)
    if not (
        proposal.get("challenger_evaluation_identity") == challenger_eval["evaluation_identity"]
        and proposal.get("challenger_evaluation_disposition")
        == challenger_slice["overall_disposition"]
        and "preferred_challenger_experiment_id" in proposal
        and proposal["preferred_challenger_experiment_id"]
        == challenger_slice["preferred_challenger_experiment_id"]
        and proposal.get("identity_digest") == robust["experiment_identity"]["identity_digest"]
        and proposal.get("search_identity") == search_identity
        and proposal.get("disposition") == PROPOSAL_DISPOSITION
        and proposal.get("proposal_not_authority") is True
        and proposal.get("promotion_authority") == "NONE"
        and proposal.get("external_effect_authorized") is False
        and proposal.get("productive_config_mutation") is False
        and plane_result.get("champion_promotion_authority") == "NONE"
    ):
        raise CanonicalOptimizationExperimentEvidenceError("CHALLENGER_PROPOSAL_MISMATCH")
    if not (
        plane_identity
        == _derive_plane_identity(
            evidence_digest=learning_evidence_digest,
            evaluation_digest=challenger_eval["integrity"]["content_sha256"],
            robustness_digest=robust["integrity"]["content_sha256"],
            search_identity=search_identity,
            candidate_ref=robust["candidate_ref"],
        )
        and robust["integrity"] == robustness_digest
        and robust["experiment_id"] == selected["experiment_id"] == proposal["experiment_id"]
        and robust["candidate_ref"] == selected["candidate_ref"] == proposal["candidate_ref"]
        and robust["robustness_suite_identity"] == proposal["robustness_suite_identity"]
        and robust["aggregate_status"] == proposal["robustness_status"]
    ):
        raise CanonicalOptimizationExperimentEvidenceError("ROBUSTNESS_BINDING_MISMATCH")

    mi_lineage = chain.get("mi_lineage_refs")
    mi_lineage_digest = None
    if isinstance(mi_lineage, Mapping):
        digest_candidate = mi_lineage.get("lineage_digest")
        if is_valid_sha256_hex(str(digest_candidate or "")):
            mi_lineage_digest = str(digest_candidate)

    evidence_slices = {
        CLASS_SEARCH_EVIDENCE: {
            "search_identity": search_identity,
            "schema_version": ADVANCED_SEARCH_SCHEMA_VERSION,
            "candidate_ref": selected.get("candidate_ref"),
            "experiment_id": selected.get("experiment_id"),
        },
        CLASS_CHALLENGER_EVIDENCE: challenger_slice,
        CLASS_OOS_EVIDENCE: {
            "schema_version": ROBUSTNESS_SUITE_SCHEMA_VERSION,
            "observation_kind": "OFFLINE_OOS_PROJECTION",
            "test_statuses": _oos_statuses(robust),
            "robustness_evidence_integrity": dict(robustness_digest),
        },
        CLASS_ROBUSTNESS_EVIDENCE: {
            "schema_version": ROBUSTNESS_SUITE_SCHEMA_VERSION,
            "aggregate_status": robust["aggregate_status"],
            "evidence": _json_safe(robust),
            "robustness_suite_identity": proposal.get("robustness_suite_identity"),
            "robustness_evidence_integrity": dict(robustness_digest),
        },
        CLASS_ECONOMIC_EVIDENCE: {
            "evidence_kind": "OPAQUE_LINEAGE_REF_ONLY",
            "source_learning_evidence_digest": str(learning_evidence_digest),
            "numeric_calibration_authority": "NONE",
            "mi_enriched_lineage_digest": mi_lineage_digest,
        },
        CLASS_FAILURE_EVIDENCE: {
            "failure_evidence_count": int(chain.get("failure_evidence_count") or 0),
            "failure_records_digest": compute_content_sha256(
                {"failure_evidence": _json_safe(list(failure_evidence))}
            ),
            "failure_records": _json_safe(list(failure_evidence)),
        },
        CLASS_META_EVIDENCE_SOURCE_REF: {
            "meta_learning_ingest_status": "NOT_INGESTED_M6_DEFERRED",
            "capability_ref": "peak_trade.canonical_meta_learning.v1",
            "schema_version": "canonical_meta_learning_v1",
        },
    }
    missing_classes = REQUIRED_EVIDENCE_CLASSES - frozenset(evidence_slices.keys())
    if missing_classes:
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_CLASS_MISSING")

    version_bindings = {
        "experiment_plane_schema_version": EXPERIMENT_PLANE_SCHEMA_VERSION,
        "optimization_learning_input_schema_version": OPTIMIZATION_LEARNING_INPUT_SCHEMA_VERSION,
        "learning_evidence_record_schema_version": SCHEMA_VERSION_LEARNING_EVIDENCE_RECORD_V1,
        "optimizable_envelope_schema_version": OPTIMIZABLE_ENVELOPE_SCHEMA_VERSION,
        "optimizable_envelope_contract_version": ENVELOPE_CONTRACT_VERSION,
        "advanced_search_schema_version": ADVANCED_SEARCH_SCHEMA_VERSION,
        "robustness_suite_schema_version": ROBUSTNESS_SUITE_SCHEMA_VERSION,
        "champion_challenger_schema_version": CHAMPION_CHALLENGER_SCHEMA_VERSION,
    }

    reproducibility_body = {
        "plane_identity": plane_identity,
        "learning_evidence_digest": str(learning_evidence_digest),
        "search_identity": search_identity,
        "candidate_ref": selected.get("candidate_ref"),
        "evidence_slices": evidence_slices,
        "version_bindings": version_bindings,
    }
    if mi_lineage_digest is not None:
        reproducibility_body["mi_enriched_lineage_digest"] = mi_lineage_digest
    reproducibility_digest = compute_content_sha256(reproducibility_body)
    record_id = derive_optimization_experiment_evidence_id_v1(plane_identity=plane_identity)

    canonical: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "domain": OPTIMIZATION_EXPERIMENT_EVIDENCE_DOMAIN,
        "record_id": record_id,
        "universe_class": UNIVERSE_CLASS_OPTIMIZATION,
        "evidence_class": EVIDENCE_CLASS_OPTIMIZATION_EXPERIMENT,
        "plane_identity": plane_identity,
        "source_plane_schema_version": EXPERIMENT_PLANE_SCHEMA_VERSION,
        "learning_evidence_digest": str(learning_evidence_digest),
        "envelope_resolution_digest": str(envelope_resolution.get("result_digest")),
        "template_identity_digest": chain.get("template_identity_digest"),
        "candidate_experiment_id": selected.get("experiment_id"),
        "candidate_ref": selected.get("candidate_ref"),
        "version_bindings": version_bindings,
        "evidence_slices": evidence_slices,
        "provenance": {
            "source": "canonical_optimization_universe_experiment_plane_v1",
            "plane_result_digest": plane_result.get("result_digest"),
            "offline_context_digest": offline_context.get("context_digest"),
            "decision_config_ref": plane_result.get("decision_config"),
            "mi_enriched_m4_intake_digest": (
                dict(chain.get("mi_enriched_m4_intake") or {}).get("intake_digest")
                if isinstance(chain.get("mi_enriched_m4_intake"), Mapping)
                else None
            ),
            "mi_lineage_refs": (
                _json_safe(dict(mi_lineage)) if isinstance(mi_lineage, Mapping) else None
            ),
        },
        "reproducibility_digest": reproducibility_digest,
        "optimization_productive_authority": OPTIMIZATION_PRODUCTIVE_AUTHORITY,
        "external_effect_authorized": EXTERNAL_EFFECT_AUTHORIZED,
        "proposal_not_authority": PROPOSAL_NOT_AUTHORITY,
        "learning_state_mutation": False,
        "meta_learning_ingest": False,
    }
    canonical["content_hash"] = compute_content_sha256(
        _json_safe({key: value for key, value in canonical.items() if key != "content_hash"})
    )
    validated = validate_optimization_experiment_evidence_v1(canonical)
    _LOGGER.debug("built optimization experiment evidence id=%s", record_id)
    return validated


def validate_optimization_experiment_evidence_v1(
    payload: Mapping[str, Any],
) -> MappingProxyType[str, Any]:
    if not isinstance(payload, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_MUST_BE_MAPPING")
    if (
        payload.get("schema_version") != SCHEMA_VERSION
        or payload.get("domain") != OPTIMIZATION_EXPERIMENT_EVIDENCE_DOMAIN
    ):
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_SCHEMA_VERSION_MISMATCH")
    if payload.get("universe_class") != UNIVERSE_CLASS_OPTIMIZATION:
        raise CanonicalOptimizationExperimentEvidenceError("UNIVERSE_CLASS_INVALID")
    if payload.get("evidence_class") != EVIDENCE_CLASS_OPTIMIZATION_EXPERIMENT:
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_CLASS_INVALID")
    if payload.get("optimization_productive_authority") != "NONE":
        raise CanonicalOptimizationExperimentEvidenceError("PRODUCTIVE_AUTHORITY_MUST_BE_NONE")
    for flag in ("learning_state_mutation", "meta_learning_ingest", "external_effect_authorized"):
        if payload.get(flag) is not False:
            raise CanonicalOptimizationExperimentEvidenceError(f"{flag.upper()}_MUST_BE_FALSE")
    digest = payload.get("reproducibility_digest")
    if not is_valid_sha256_hex(str(digest or "")):
        raise CanonicalOptimizationExperimentEvidenceError("REPRODUCIBILITY_DIGEST_INVALID")
    slices = payload.get("evidence_slices")
    if not isinstance(slices, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_SLICES_MISSING")
    if frozenset(slices.keys()) != REQUIRED_EVIDENCE_CLASSES:
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_SLICES_INCOMPLETE")
    if payload.get("content_hash") != compute_content_sha256(
        _json_safe({key: value for key, value in payload.items() if key != "content_hash"})
    ):
        raise CanonicalOptimizationExperimentEvidenceError("EVIDENCE_CONTENT_HASH_MISMATCH")
    plane_identity = payload.get("plane_identity")
    if payload.get("federated_projection") is not True and (
        not is_valid_sha256_hex(str(plane_identity or ""))
        or payload.get("source_plane_schema_version") != EXPERIMENT_PLANE_SCHEMA_VERSION
        or payload.get("record_id")
        != derive_optimization_experiment_evidence_id_v1(plane_identity=plane_identity)
    ):
        raise CanonicalOptimizationExperimentEvidenceError(
            "NATIVE_PLANE_EVIDENCE_IDENTITY_MISMATCH"
        )
    versions = payload.get("version_bindings")
    if not isinstance(versions, Mapping):
        raise CanonicalOptimizationExperimentEvidenceError("REPRODUCIBILITY_INPUT_INVALID")
    # Recheck each producer's original scope; content_hash has a different scope.
    try:
        if payload.get("federated_projection") is True:
            provenance = payload.get("provenance")
            if not isinstance(provenance, Mapping):
                raise CanonicalOptimizationExperimentEvidenceError("REPRODUCIBILITY_INPUT_INVALID")
            reproducibility_body = {
                "surface_execution_identity": payload["surface_execution_identity"],
                "surface_id": provenance["surface_id"],
                "surface_execution_digest": provenance["surface_execution_digest"],
                "surface_native_evidence_digest": provenance["surface_native_evidence_digest"],
                "envelope_identity": provenance["envelope_identity"],
                "evidence_slices": slices,
                "version_bindings": versions,
            }
        else:
            search = slices[CLASS_SEARCH_EVIDENCE]
            economic = slices[CLASS_ECONOMIC_EVIDENCE]
            if not isinstance(search, Mapping) or not isinstance(economic, Mapping):
                raise CanonicalOptimizationExperimentEvidenceError("REPRODUCIBILITY_INPUT_INVALID")
            robust_slice = slices[CLASS_ROBUSTNESS_EVIDENCE]
            robust = robust_slice["evidence"]
            validate_canonical_robustness_evidence_v1(robust)
            challenger = slices[CLASS_CHALLENGER_EVIDENCE]
            if (
                not isinstance(challenger, Mapping)
                or challenger != _challenger_slice(challenger.get("evaluation"), robust)
                or payload.get("candidate_experiment_id") != robust["experiment_id"]
                or payload.get("proposal_not_authority") is not True
            ):
                raise CanonicalOptimizationExperimentEvidenceError("CHALLENGER_READBACK_MISMATCH")
            if not (
                robust["aggregate_status"] == robust_slice["aggregate_status"]
                and robust["robustness_suite_identity"] == robust_slice["robustness_suite_identity"]
                and robust["experiment_id"] == search["experiment_id"]
                and robust["candidate_ref"] == search["candidate_ref"] == payload["candidate_ref"]
                and robust["integrity"]
                == robust_slice["robustness_evidence_integrity"]
                == slices[CLASS_OOS_EVIDENCE]["robustness_evidence_integrity"]
                and _oos_statuses(robust) == slices[CLASS_OOS_EVIDENCE]["test_statuses"]
                and plane_identity
                == _derive_plane_identity(
                    evidence_digest=payload["learning_evidence_digest"],
                    evaluation_digest=challenger["evaluation"]["integrity"]["content_sha256"],
                    robustness_digest=robust["integrity"]["content_sha256"],
                    search_identity=search["search_identity"],
                    candidate_ref=robust["candidate_ref"],
                )
            ):
                raise CanonicalOptimizationExperimentEvidenceError("ROBUSTNESS_READBACK_MISMATCH")
            reproducibility_body = {
                "plane_identity": plane_identity,
                "learning_evidence_digest": payload["learning_evidence_digest"],
                "search_identity": search["search_identity"],
                "candidate_ref": payload["candidate_ref"],
                "evidence_slices": slices,
                "version_bindings": versions,
            }
            mi_lineage_digest = economic.get("mi_enriched_lineage_digest")
            if is_valid_sha256_hex(str(mi_lineage_digest or "")):
                reproducibility_body["mi_enriched_lineage_digest"] = str(mi_lineage_digest)
    except KeyError as exc:
        raise CanonicalOptimizationExperimentEvidenceError(
            f"REPRODUCIBILITY_INPUT_MISSING:{exc.args[0]}"
        ) from exc
    if digest != compute_content_sha256(_json_safe(reproducibility_body)):
        raise CanonicalOptimizationExperimentEvidenceError("REPRODUCIBILITY_DIGEST_MISMATCH")
    return MappingProxyType(dict(payload))
