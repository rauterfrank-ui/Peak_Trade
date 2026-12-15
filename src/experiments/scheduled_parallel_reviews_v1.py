"""Join parallel evidence to one completed A observation, without changing its decision."""

from datetime import datetime, timezone
import json

from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _safe, _utc, _require
from src.experiments.scheduled_learning_continuation_v1 import _sample


def _candidate(base, binding):
    """Match the original frozen horizon, never choose by realized error."""
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        forecast_measurement_integration_v1 as owner,
    )

    candidates = []
    decision = _utc(binding["measurement"]["decision_at"])
    for path in _safe(base, "evidence/.intelligence-integration-v1").glob("*/model_inference.json"):
        folder = path.parent
        _require(
            path.resolve() == path
            and (folder / "forecast.json").resolve() == folder / "forecast.json",
            "MARKET_REDIRECT",
        )
        key = json.loads(path.read_bytes())["job_key"]
        if (key["instrument_ref"], key["native_instrument_ref"]) != (
            binding["instrument"],
            binding["native"],
        ):
            continue
        _require(folder.name == owner.digest_v1(key), "MARKET_LOCATOR")
        frozen = owner.read_frozen_market_forecast_v1(store_root=base / "evidence", job_key=key)
        pre = frozen["forecast_evidence"]
        request = pre["provenance"]["measured_return_target_v1"]["market_request"]
        if (
            _utc(pre["forecast_created_at_utc"]) <= decision
            and _utc(request["horizon_start_time_utc"]) == decision.ceil("h")
            and request["o4_interval_id"] == "PT1H"
            and request["n_bars"] == 2
            and request["source_kind"] == "RECORDED_PUBLIC_MD"
            and request["price_family"] == "MARK_PRICE"
        ):
            candidates.append(key)
    _require(len(candidates) <= 1, "MARKET_AMBIGUOUS")
    return candidates[0] if candidates else None


def market(work, run_created):
    """Shadow 1 may bind a child. Shadow 4 only reports an earlier frozen forecast."""
    sample = _sample(work)
    data = read_v1(_safe(work, "core/observation.json"))
    binding = data["binding"]
    slot = binding["slot"]
    _require(slot in (1, 4) and data["outcome"]["kind"] == "SHADOW_COUNTERFACTUAL", "MARKET_SHADOW")
    now = datetime.now(timezone.utc).isoformat()
    stored = _safe(work, "core/market-study.json")
    base = _safe(work.parents[2], "market-research-v1")
    if stored.exists():
        _require(slot == 1, "MARKET_VALIDATION_TRAINING")
        row = cycle.prior_market(work, _utc(now), None)
        _require(row is not None, "MARKET_STUDY_CLOCK")
    else:
        key = _candidate(base, binding)
        if key is None:
            return dict(status="NO_MATCHING_FORECAST", decision_consumption_proven=False)
        if slot == 1:
            row = cycle.bind_market_study(work, key, evaluated_at=now)
        else:
            review, plan, jobs = cycle._market_plan(base, data, key, now)
            _require(
                _utc(plan["available_at"])
                < _utc(datetime.fromtimestamp(run_created, timezone.utc)),
                "MARKET_VALIDATION_CLOCK",
            )
            cycle._market_roles(
                base, jobs, slot, register=not _safe(work, "core/market-effect.json").exists()
            )
            return dict(
                status="PARALLEL_MEASUREMENT",
                forecast=review["forecast"],
                calibration=review["calibration"],
                job_key=key,
                model=review["parent"],
                measurement=review["numbers"],
                decision_consumption_proven=False,
                trained=False,
            )
    return dict(
        status="CHILD_VERIFIED",
        decision=sample["decision"],
        study=row["digest"],
        parent=row["parent"],
        child=row["child"],
        job_key=read_v1(stored)["job_key"],
        measurement=row["measurement"],
        decision_consumption_proven=False,
    )


def safety(work):
    """Read the isolated review and its original DDO chain. Never infer a hazard from a veto."""
    from src.experiments import offline_killswitch_learning_v1 as ks

    sample = _sample(work)
    data = read_v1(_safe(work, "core/observation.json"))
    original = data["original"]
    fields = original.get("policy_input") or {}
    path = _safe(work, "core/safety-review.json")
    summary = dict(
        observed_gate=fields.get("trading_gate"),
        original_kill_state_proven=False,
        original_correctness="UNKNOWN",
        can_mutate_safety=False,
        authority="NONE",
    )
    if not path.exists():
        return dict(summary, status="NO_INDEPENDENT_REVIEW", replay_correctness="UNKNOWN")
    row = read_v1(path)
    _require(
        row["decision"] == sample["decision"]
        and row["source"] == sample["source"]
        and row["learning_digest"] == sample["learning_digest"]
        and row["authority"] == "NONE"
        and row["observed_gate"] == fields["trading_gate"]
        and row["original_kill_state_proven"] is False
        and row["can_mutate_safety"] is False,
        "SAFETY_PARENT",
    )
    root = _safe(work, "core/safety")
    manifests = list(root.glob("*/*.json"))
    _require(len(manifests) == 1 and manifests[0].resolve() == manifests[0], "SAFETY_MANIFEST")
    manifest = ks._read(manifests[0], "offline_kill_switch_case_v1")
    review = ks.OfflineKillSwitchReviewV1(**manifest["review"])
    ks._validate(review, row["review"], manifest["evaluation_time_utc"])
    _require(
        manifest["review_sha256"] == row["review"]
        and _utc(manifest["evaluation_time_utc"]) <= datetime.now(timezone.utc)
        and review.config_hash == data["config"]
        and review.repository_sha == sample["scope"]["git_sha"]
        and review.session_id == data["binding"]["session"]
        and _utc(review.decision_time_utc) == _utc(sample["decision_at"])
        and original["decision_refs"]["cycle_id"]
        == f"{review.session_id}:cycle:{review.cycle_index}",
        "SAFETY_REFERENCE",
    )
    ledger = ks.AppendOnlyDdoLedgerV0(_safe(manifests[0].parent, "observations.jsonl"))
    ledger.verify_integrity()
    records = ledger.read_all()
    _require(len(records) in (6, 7), "SAFETY_LEDGER")
    flag, state = records[1], records[-1]
    attribution = ledger.get("ks.attr." + manifests[0].stem)
    provenance = state["outcome_evidence_provenance"]
    _require(
        state["state_scope_id"] == manifests[0].parent.name
        and state["decision_event_ref"] == attribution["decision_event_ref"] == flag["record_id"]
        and flag["decision_time_information_set_ref"] == "ks.review." + row["review"]
        and flag["config_hash"] == review.config_hash
        and provenance["lineage_digest"] == manifest["lineage_digest"]
        and provenance["decision_timestamp_utc"] == review.decision_time_utc
        and provenance["evaluation_timestamp_utc"] == manifest["evaluation_time_utc"]
        and state["last_economic_score"] == "UNKNOWN"
        and state["can_mutate_safety"] is False
        and (flag["decision_type"] == "KILL_SWITCH") == row["blocked_in_replay"]
        and attribution["kill_switch_correctness"] == row["classification"]
        and row["manifest_digest"] == digest_v1(manifest)
        and row["state_digest"] == state["content_hash"]
        and row["attribution_digest"] == attribution["content_hash"],
        "SAFETY_EVIDENCE",
    )
    from src.learning.deterministic_decision_outcome_v0.learning_evidence_record_v1 import (
        validate_learning_evidence_record_v1,
    )

    windows = [v.get("window") for k, v in manifest.items() if k.endswith("_response")]
    _require(len(windows) <= 1, "SAFETY_RESPONSE")
    window = windows[0] if windows else None
    export = validate_learning_evidence_record_v1(row["export"])
    _require(
        export["content_hash"] == row["safety_digest"]
        and export["source_learning_state_record_ref"] == state["record_id"]
        and export["decision_event_ref"] == flag["record_id"]
        and export["evaluation_bundle_fingerprint"] == state["evaluation_bundle_fingerprint"]
        and export["outcome_evidence_provenance"] == provenance
        and export["safety_score_label"] == state["last_safety_score"]
        and export["can_mutate_safety"] is False
        and state["attribution_record_ref"] == attribution["record_id"]
        and flag["cycle_id"] == f"ks.{review.session_id}:cycle:{review.cycle_index}"
        and flag["code_sha"] == ks.capture._repository_code_hash_v1(review.repository_sha),
        "SAFETY_EXPORT",
    )
    return dict(
        summary,
        status="VERIFIED_REPLAY",
        evaluated_at=manifest["evaluation_time_utc"],
        response_bounds_ns=[window["earliest_ns"], window["latest_ns"]] if window else None,
        reference_source=review.source,
        snapshot=review.reference_snapshot_digest,
        condition=review.protected_condition,
        blocked_in_replay=row["blocked_in_replay"],
        safety_score=export["safety_score_label"],
        review=row["review"],
        replay_correctness=attribution["kill_switch_correctness"],
        timing=attribution["kill_switch_timing_label"],
        digest=digest_v1(row),
    )
