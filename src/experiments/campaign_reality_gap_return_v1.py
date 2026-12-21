"""Append verified late I17 observations to campaign research memory."""

from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    require_learning_surface_v1,
)
from src.experiments.canonical_advanced_search_v1 import canonical_record_payload_v1 as plain
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_failure_memory_v1 import (
    CanonicalFailureMemoryRecordRequestV1,
    FAILURE_CLASS_TO_FAILED_GATE,
    build_canonical_failure_memory_record_v1,
    validate_failure_parent_v1,
)
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments import canonical_reality_gap_store_v1 as sl
from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (
    learning_event_time_key_v0 as time_key,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)


def derive_late_failure_v1(loop, gap):
    """Derive the only admissible SL03 consequence from the retained SL02 parent."""
    memory = loop["experiment_record"]
    sl.validate_gap_parent_v1(memory, gap)
    refs = gap["evidence_refs"]
    stamp = gap["created_at"]
    if gap["overall_disposition"] == sl.DISPOSITION_REJECTED_REALITY_GAP:
        failure = build_canonical_failure_memory_record_v1(
            CanonicalFailureMemoryRecordRequestV1(
                experiment_identity=memory["experiment_identity"],
                experiment_id=memory["experiment_id"],
                hypothesis_id=memory["hypothesis_id"],
                failure_class=gap["overall_disposition"],
                failed_gate=FAILURE_CLASS_TO_FAILED_GATE[gap["overall_disposition"]],
                rejection_reason=gap["overall_disposition"],
                regime=loop["robustness_evidence"]["regime"],
                parameter_region=loop["robustness_evidence"]["parameter_region"],
                cost_sensitivity={},
                instability_indicators={},
                evidence_refs=refs,
                created_at=stamp,
                robustness_policy_digest=loop["robustness_evidence"]["robustness_policy_digest"],
            )
        )
        validate_failure_parent_v1(memory, failure)
        return failure
    return None


def persist_gap_failure_v1(base, loop, gap, refs, stamp, *, verify=False):
    if plain(refs) != plain(gap["evidence_refs"]) or stamp != gap["created_at"]:
        raise ValueError("GAP_FAILURE_SOURCE_MISMATCH")
    failure = derive_late_failure_v1(loop, gap)
    failure_id = None
    if failure is not None:
        store = CanonicalFailureMemoryStoreV1(base / "failures")
        failure_id = failure["failure_record_id"]
        if not verify:
            store.append(failure)
        if store.get(failure_id) != failure:
            raise ValueError("GAP_FAILURE_READBACK_CHANGED")
    return failure_id


def _check_source(dimensions):
    require_learning_surface_v1(dimensions["observed_surface"])
    # The paired I17 producer emits Shadow evidence only. A changed label cannot admit it.
    if dimensions.get("schema_version") == "i17_reality_gap_inputs.v1":
        require_learning_surface_v1(sl.OBSERVED_SURFACE_SHADOW)
        if dimensions["observed_surface"] != sl.OBSERVED_SURFACE_SHADOW:
            raise ValueError("I17_OBSERVATION_SURFACE_MISMATCH")


def _observation(dimensions):
    if dimensions.get("schema_version") != "i17_reality_gap_inputs.v1":
        return None
    return dimensions["observed_plan_digest"], dimensions["observed_market_sequence_sha256"]


def _measurement(dimensions):
    # Keep the original receipt pin on disk. Compare normalized amounts only
    # for retries; all non-numeric fields and the entire pair must still agree.
    fields = dict(dimensions)
    original = fields.pop("observed_receipt_digest")
    fields["observed_measurement_digest"] = fields.get("observed_measurement_digest", original)
    return fields


def original_return_v1(workspace, dimensions):
    """Recover the first binding, including a write interrupted before ready.json."""
    observation = _observation(dimensions)
    if observation is None:
        return dimensions
    _check_source(dimensions)
    original = None
    for path in workspace.safe_path_v1("late-observations").glob("*/dimensions.json"):
        saved = read_v1(workspace.safe_path_v1(path.relative_to(workspace.root)))
        if _observation(saved) != observation:
            continue
        if digest_v1(saved) != path.parent.name:
            raise ValueError("GAP_RETURN_SOURCE_CHANGED")
        # A legacy receipt can be verified against its exact original pin.
        if saved != {k: v for k, v in dimensions.items() if k != "observed_measurement_digest"}:
            if _measurement(saved) != _measurement(dimensions):
                raise ValueError("GAP_RETURN_OBSERVATION_CONFLICT")
        if original is not None:
            raise ValueError("GAP_RETURN_DUPLICATE_OBSERVATION")
        original = saved
    return original if original is not None else dimensions


def publish_gap_return_v1(state, plan, dimensions):
    return _gap_return(state, plan, dimensions, verify=False)


def _gap_return(state, plan, dimensions, *, verify):
    _check_source(dimensions)
    workspace = EvaluationReceiptArchiveV1(state)
    digest = plan["learning_digest"]
    completed = read_v1(workspace.safe_path_v1(Path("completed") / (digest + ".json")))
    if completed["learning_digest"] != digest or dimensions["observed_plan_digest"] != digest_v1(
        plan
    ):
        raise ValueError("GAP_RETURN_PLAN_MISMATCH")
    archive = NativeResearchExecutionArchiveV1(
        workspace.safe_path_v1(Path("offline-ddo-research") / digest / "native-archive")
    )
    if not plan["profiles"] or plan["profiles"].keys() != dimensions["profiles"].keys():
        raise ValueError("GAP_RETURN_ROLES_MISMATCH")
    with nullcontext() if verify else workspace.lease_v1():
        if not verify:
            dimensions = original_return_v1(workspace, dimensions)
        key = digest_v1(dimensions)
        base = workspace.safe_path_v1(Path("late-observations") / key)
        clock = base / "received.json"
        stamp = (
            read_v1(clock)["at"]
            if verify or clock.exists()
            else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        )
        source = dimensions["source_data_known_at_utc"]
        if source.endswith("+00:00"):
            source = source[:-6] + "Z"
        if time_key(stamp) < time_key(source):
            raise ValueError("GAP_RETURN_FUTURE_OBSERVATION")
        rows = []
        prepared = []
        for role, profile in sorted(plan["profiles"].items()):
            obs = dimensions["profiles"][role]
            packet = obs["packet"]
            if packet != profile["packet"] or packet not in completed["artifacts"]:
                raise ValueError("GAP_RETURN_PACKET_MISMATCH")
            execution, measurement = archive._read_packet(packet)
            loop = execution.next_meta_input.research_loop_record
            memory = loop["experiment_record"]
            if (
                memory["completeness"] != "COMPLETE"
                or memory["experiment_id"] != profile["experiment_id"]
                or measurement["parameters"] != profile["parameters"]
            ):
                raise ValueError("GAP_RETURN_EXPERIMENT_MISMATCH")
            refs = [
                dict(
                    kind="EXPERIMENT_RECORD",
                    ref=memory["experiment_id"],
                    digest=memory["integrity"]["content_sha256"],
                ),
                dict(
                    kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
                    ref=f"late-observations/{key}/dimensions.json",
                    digest=key,
                ),
            ]
            gap = sl.build_canonical_reality_gap_record_v1(
                sl.CanonicalRealityGapRecordRequestV1(
                    experiment_identity=memory["experiment_identity"],
                    experiment_id=memory["experiment_id"],
                    observed_surface=dimensions["observed_surface"],
                    metric_definitions=dimensions["metric_definitions"],
                    threshold_policy_digest=dimensions["threshold_policy_digest"],
                    gap_dimensions=[sl.RealityGapDimensionV1(**v) for v in obs["gap_dimensions"]],
                    evidence_refs=refs,
                    created_at=stamp,
                )
            )
            derive_late_failure_v1(loop, gap)
            prepared.append((loop, gap, refs))
        if len({g["experiment_id"] for _, g, _ in prepared}) != len(prepared):
            raise ValueError("GAP_RETURN_DUPLICATE_EXPERIMENT")
        if not verify:
            publish_v1(base / "plan.json", plan)
            publish_v1(base / "dimensions.json", dimensions)
            publish_v1(clock, {"at": stamp})
        store = CanonicalRealityGapStoreV1(base / "gaps")
        for loop, gap, refs in prepared:
            if not verify:
                store.append(gap)
            if store.get(gap["reality_gap_record_id"]) != gap:
                raise ValueError("GAP_RETURN_SOURCE_CHANGED")
            failure_id = persist_gap_failure_v1(base, loop, gap, refs, stamp, verify=verify)
            rows.append(
                dict(
                    experiment_id=gap["experiment_id"],
                    gap=gap["reality_gap_record_id"],
                    failure=failure_id,
                )
            )
        ready = dict(learning_digest=digest, received=stamp, records=rows)
        path = base / "ready.json"
        if not verify and not path.exists():
            # Only now have both records and any derived failures been read back.
            # Retrying an interrupted write must not backdate this boundary.
            available = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            completed_pair = dict(ready, available_at_utc=available)
            gap_available_at_v1(completed_pair)
            publish_v1(path, completed_pair)
        saved = read_v1(path)
        if "available_at_utc" in saved:
            ready["available_at_utc"] = gap_available_at_v1(saved)
        if saved != ready:
            raise ValueError("GAP_RETURN_RECEIPT_MISMATCH")
        if verify:
            return [(loop, gap, derive_late_failure_v1(loop, gap)) for loop, gap, _ in prepared]
    return key


def gap_available_at_v1(receipt):
    """Legacy receipts prove arrival only, never the first complete publication."""
    if "available_at_utc" not in receipt:
        return None
    available = receipt["available_at_utc"]
    if time_key(available) < time_key(receipt["received"]):
        raise ValueError("GAP_RETURN_COMPLETION_BEFORE_RECEIPT")
    return available


def known_returns_v1(root, history, now):
    if now.utcoffset() is None:
        raise ValueError("GAP_RETURN_AWARE_CLOCK_REQUIRED")
    cutoff = time_key(now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
    found = []
    for path in sorted((root / "late-observations").glob("*/ready.json")):
        receipt = read_v1(path)
        if receipt["learning_digest"] not in history:
            continue
        available = gap_available_at_v1(receipt)
        if available is not None and time_key(available) <= cutoff:
            found.append(path.parent.name)
    if len(found) > 1:
        # Never choose between competing historical pins by directory order.
        _selected_dimensions(root, found)
    return found


def _selected_dimensions(root, keys):
    if len(set(keys)) != len(keys):
        raise ValueError("GAP_RETURN_DUPLICATE")
    observations = set()
    selected = []
    for key in keys:
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("INVALID_RETURN_DIGEST")
        base = EvaluationReceiptArchiveV1(root).safe_path_v1(Path("late-observations") / key)
        dimensions = read_v1(base / "dimensions.json")
        if digest_v1(dimensions) != key:
            raise ValueError("GAP_RETURN_SOURCE_CHANGED")
        # Also protect frozen selections created by older writers.
        observation = _observation(dimensions)
        if observation is not None:
            if observation in observations:
                raise ValueError("GAP_RETURN_DUPLICATE_OBSERVATION")
            observations.add(observation)
        selected.append((base, dimensions))
    return selected


def with_returns_v1(unit, root, keys):
    gaps, failures = list(unit.late_gaps), list(unit.late_failures)
    for base, dimensions in _selected_dimensions(root, keys):
        _check_source(dimensions)
        plan = read_v1(base / "plan.json")
        for loop, gap, failure in _gap_return(root, plan, dimensions, verify=True):
            if gap["experiment_id"] != unit.research_loop_record["selected_experiment_id"]:
                continue
            if loop["integrity"] != unit.research_loop_record["integrity"]:
                raise ValueError("GAP_RETURN_WRONG_MEMORY")
            gaps.append(plain(gap))
            if failure is not None:
                failures.append(plain(failure))
    return replace(unit, late_gaps=tuple(gaps), late_failures=tuple(failures))


def route_cost_hypotheses_v1(workspace, completed, result, grids):
    """Keep the Meta cost investigation distinct from the strategy parameter search."""
    from src.experiments.f2_meta_cost_model_follow_up_v1 import (
        build_f2_meta_cost_model_follow_up_v1,
    )

    from src.experiments.canonical_meta_learning_v1 import validate_canonical_meta_learning_v1

    # Check every stage before the first durable request, even without a cost grid.
    records = []
    for feedback in (
        result.get("campaign_meta_feedback"),
        result.get("meta_feedback"),
        (result.get("follow_up") or {}).get("meta_feedback"),
    ):
        if not feedback:
            continue
        meta = plain(feedback["meta_input_binding"]["meta_learning_record"])
        validate_canonical_meta_learning_v1(meta)
        records.append(meta)
    for meta in records:
        for proposal in meta["research_proposals"]:
            if proposal["target_kind"] != "cost_model" or proposal["kind"] != "INVESTIGATE":
                continue
            request = dict(
                learning_digest=completed["learning_digest"],
                instrument_id=completed["instrument_id"],
                meta_learning_identity=meta["meta_learning_identity"],
                proposal=proposal,
                authority="NONE",
            )
            folder = workspace.safe_path_v1(Path("cost-hypotheses") / digest_v1(request))
            publish_v1(folder / "request.json", request)
            grid = grids.get(proposal["target"])
            if grid is None:
                continue
            assessment = build_f2_meta_cost_model_follow_up_v1(
                meta_record=meta,
                expected_meta_identity=meta["meta_learning_identity"],
                proposal_id=proposal["proposal_id"],
                f2_result_path=grid.archive,
                expected_f2_execution_digest=grid.execution_digest,
            )
            if assessment["instrument_id"] != completed["instrument_id"]:
                raise ValueError("F2_COST_RETURN_INSTRUMENT_MISMATCH")
            publish_v1(folder / "assessment.json", assessment)
