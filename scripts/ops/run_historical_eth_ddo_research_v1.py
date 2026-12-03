"""Consume an explicitly pinned historical ETH replay and archived schedule delivery offline."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from src.learning.deterministic_decision_outcome_v0.o4_n_bars_bar_evidence_bridge_contracts_v1 import (
    ARCHIVED_MARK_SESSION,
)
from src.research.historical_eth_walk_forward_v1 import prepare_windows, measure_windows
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from scripts.ops import run_scheduled_offline_research_v1 as scheduled
from src.backtest.mv2_research_wiring_v1 import (
    STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0,
)
from src.experiments.offline_ddo_research_cycle_v1 import OfflineDdoResearchRequestV1, _run_research
from src.learning.deterministic_decision_outcome_v0 import offline_learning_follow_up_v1 as follow
from src.learning.deterministic_decision_outcome_v0.learning_outcome_evidence_ingest_v1 import (
    validate_evaluation_bundle_for_ingest_v1,
)
from src.research.offline_recorded_mark_horizon_source_v1 import aggregate_recorded_mark_minutes
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_v1.ddo_o4_n_bars_snapshot_materialization_v1 import (
    build_o4_n_bars_bar_evidence_snapshot_v1,
)


def load_market(delivery, manifest, scope, start):
    first_ms = pd.Timestamp(start).value // 1_000_000
    stop_ms = first_ms + scope["n_bars"] * 3_600_000
    pages = []
    for page in manifest["pages"]:
        if not page["name"].startswith("mark_"):
            continue
        raw = (delivery / page["name"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != page["sha256"]:
            raise ValueError("HISTORICAL_MARK_PAGE_CHANGED")
        payload = json.loads(raw)
        if any(first_ms <= int(row[0]) < stop_ms for row in payload["data"]):
            # The scheduled collector accepts only HTTP 200 / OKX 0 responses.
            record = dict(
                endpoint=page["path"],
                query_params=page["params"],
                raw_response_sha256=page["sha256"],
                http_status=200,
                okx_code=payload["code"],
                response_time_utc=page["received"],
                request_time_utc=page["requested"],
            )
            pages.append(dict(raw_sha256=page["sha256"], payload=payload, request_record=record))
    (metadata,) = json.loads((delivery / "instrument_p0000.json").read_bytes())["data"]
    binding = dict(
        venue="OKX",
        canonical_instrument_id=scheduled.INSTRUMENT,
        native_instrument_id=manifest["instrument"],
        instrument_metadata=metadata,
    )
    return aggregate_recorded_mark_minutes(
        pages=pages,
        instrument_binding=binding,
        canonical_instrument_id=scheduled.INSTRUMENT,
        native_instrument_id=manifest["instrument"],
        horizon_start_utc=start,
        n_bars=scope["n_bars"],
        repository_sha=manifest["revision"],
    )


def run(args):
    request = OfflineDdoResearchRequestV1.model_validate_json(args.request.read_bytes())
    if (
        request.instrument_id != scheduled.INSTRUMENT
        or request.market_universe != [scheduled.INSTRUMENT]
        or request.observed_surface != "UNOBSERVED"
        or request.gap_dimensions
        or request.evidence_source_class != "DECLARED_OFFLINE_DATA"
        or (request.strategy_id, request.strategy_version) != ("ma_crossover", "v1")
    ):
        raise ValueError("HISTORICAL_ETH_REQUEST_SCOPE_MISMATCH")
    owner_digests = {
        key: hashlib.sha256((scheduled.ROOT / path).read_bytes()).hexdigest()
        for key, path in scheduled.OWNER_FILES.items()
    }
    if request.identity_sources.model_dump() != owner_digests:
        raise ValueError("HISTORICAL_ETH_RESEARCH_OWNER_MISMATCH")
    manifest, bars = scheduled.read_delivery(args.delivery, args.run_id, args.source_revision)
    plan = follow._read_plan(args.plan.parent, args.plan_digest)
    if args.plan.name != "plan.json":
        raise ValueError("HISTORICAL_PLAN_PATH_MISMATCH")
    scope = plan["request"]["scope"]
    if (scope["instrument_id"], scope["native_instrument_id"]) != (
        scheduled.INSTRUMENT,
        manifest["instrument"],
    ):
        raise ValueError("HISTORICAL_ETH_PLAN_SCOPE_MISMATCH")
    if not args.ledger.is_file():
        raise ValueError("HISTORICAL_LEDGER_REQUIRED")
    ledger = follow.AppendOnlyDdoLedgerV0(args.ledger)
    ledger.verify_integrity()
    records = follow.ledger_records_index_v1(ledger)
    state = records[args.state_ref]
    evidence = follow.export_learning_evidence_from_state_v1(state)
    ref = evidence["decision_event_ref"]
    selected = follow._candidate(records, ref, scope)
    provenance = evidence["outcome_evidence_provenance"]
    bundle = validate_evaluation_bundle_for_ingest_v1(
        records[state["outcome_record_ref"]],
        records[state["attribution_record_ref"]],
        records[state["counterfactual_record_ref"]],
    )
    if (
        selected != plan["selected"]
        or request.learning_evidence_digest != evidence["content_hash"]
        or bundle["evaluation_bundle_fingerprint"] != state["evaluation_bundle_fingerprint"]
        or bundle["outcome"]["decision_event_ref"] != ref
        or bundle["outcome"]["outcome_evidence_provenance"] != provenance
        or evidence["outcome_semantic_class"] != "REPLAY_HISTORICAL"
        or provenance["market_observation_source"] != "REPLAY_HISTORICAL"
        or provenance["ddo_ledger_environment"] != "dev"
        or provenance["decision_source"] != "REPLAY_SEMANTIC"
        or provenance["external_capital_flow_class"] != "NONE"
        or provenance["outcome_scalar_kind"] != "LOG_RETURN"
        or provenance["evaluation_horizon"] != "N_BARS"
        or (provenance["instrument_id"], provenance["venue_native_id"])
        != (scheduled.INSTRUMENT, manifest["instrument"])
    ):
        raise ValueError("HISTORICAL_ETH_LEARNING_BINDING_MISMATCH")
    market = load_market(args.delivery, manifest, scope, plan["horizon_start_time_utc"])
    receipts = market["bar_receipts"]
    if market["price_family"] != "MARK_PRICE" or any(
        receipt["bar"]["session_id"] != ARCHIVED_MARK_SESSION for receipt in receipts
    ):
        raise ValueError("HISTORICAL_ETH_MARK_SOURCE_MISMATCH")
    snapshot = build_o4_n_bars_bar_evidence_snapshot_v1(
        decision_event_ref=ref,
        decision_event=records[ref],
        n_bars=scope["n_bars"],
        o4_bars=[receipt["bar"] for receipt in receipts],
    )
    pipe = follow.run_offline_n_bars_horizon_pipeline_v1(
        records[ref], snapshot, outcome_scalar_kind="LOG_RETURN"
    )
    measured = dict(pipe["materialization"].measurement_evidence_artifact)
    lineage = follow._digest(
        dict(original=selected, plan=args.plan_digest, source=market, measurement=measured)
    )
    if (
        lineage != provenance["lineage_digest"]
        or measured["actual_outcome_ref"] != evidence["actual_outcome_ref"]
        or pd.Timestamp(evidence["observed_at_utc"])
        < max(pd.Timestamp(r["available_at_utc"]) for r in receipts)
    ):
        raise ValueError("HISTORICAL_ETH_MARK_LINEAGE_MISMATCH")
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    if (
        start.tzinfo is None
        or end.tzinfo is None
        or start <= pd.Timestamp(measured["evaluation_time_utc"])
        or start not in bars.index
        or end not in bars.index
        or start > end
        or pd.Timestamp(request.bars_known_at)
        < max(pd.Timestamp(page["received"]) for page in manifest["pages"])
    ):
        raise ValueError("HISTORICAL_ETH_RESEARCH_WINDOW_MISMATCH")
    bars = bars.loc[start:end].copy()
    bars["bar_interval"] = "1min"
    cfg = json.loads(
        (scheduled.ROOT / "config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )["engine"]
    sizes = getattr(args, "walk_forward", None)
    if sizes is not None:
        splits, candidates = prepare_windows(bars, sizes, request.next_axes)
    result = _run_research(
        args.root.resolve(),
        args.cycle,
        binding=dict(
            historical_plan_digest=args.plan_digest,
            historical_state_hash=state["content_hash"],
            historical_market_lineage=lineage,
            source_manifest_digest=scheduled.digest_v1(manifest),
        ),
        evidence=evidence,
        request=request,
        bars=bars,
        cfg=cfg,
        code=scheduled.inspect_code_provenance_v1(scheduled.ROOT),
        allow_unmeasured_reality_gap=True,
        admission_mode=STEP29L_INSTRUMENT_ADMISSION_LEGACY_RESEARCH_SINGLETON_V0,
    )
    if sizes is None:
        return result
    workspace = EvaluationReceiptArchiveV1(args.root)
    binding = dict(
        schema="historical_eth_adaptive_walk_forward_v1",
        request_digest=result["request_digest"],
        research_result_digest=scheduled.digest_v1(result),
        dataset_sha256=request.dataset_sha256,
        learning_evidence_digest=evidence["content_hash"],
        instrument=request.instrument_id,
        sizes=dict(zip(("train", "test", "step"), sizes)),
        candidates=candidates,
        selection_metric="NONANNUAL_TRAIN_SHARPE",
        scope="RETROSPECTIVE_ADAPTIVE_MA_GRID",
    )
    relative = (
        Path("offline-ddo-research")
        / args.cycle
        / "walk-forward"
        / (scheduled.digest_v1(binding) + ".json")
    )
    path = workspace.safe_path_v1(relative)
    if not path.exists():
        publish_v1(
            path,
            {
                "binding": binding,
                **measure_windows(bars, cfg, request.instrument_id, splits, candidates),
            },
        )
    report = read_v1(path)
    if report["binding"] != binding:
        raise ValueError("WALK_FORWARD_BINDING_MISMATCH")
    return {
        **result,
        "walk_forward_report": {"path": str(relative), "sha256": scheduled.digest_v1(report)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "request", "ledger", "plan", "delivery"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("cycle", "state-ref", "plan-digest", "source-revision", "run-id", "start", "end"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument(
        "--walk-forward",
        nargs=3,
        type=int,
        metavar=("TRAIN", "TEST", "STEP"),
        help="Publish adaptive MA selection windows (minute bars) for the request next_axes grid",
    )
    print(json.dumps(run(parser.parse_args()), sort_keys=True))


if __name__ == "__main__":
    main()
