"""Observe the first fresh public quote after registration and return it to research Meta."""

import argparse
from contextvars import ContextVar
import http.client
import json
import math
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from src.backtest.cost_config_v0 import resolve_economic_research_execution_cost_binding
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments import canonical_reality_gap_store_v1 as sl
from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.campaign_reality_gap_return_v1 import persist_gap_failure_v1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_meta_learning_v1 import canonical_meta_learning_policy_v1
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.canonical_research_result_to_meta_input_v1 import (
    build_meta_learning_from_research_results_v1,
)


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


_remaining = ContextVar("quote_timeout", default=10.0)


def _fetch_quote(native="ETH-USDT-SWAP", kind="SWAP"):
    target = urlsplit(quote.ticker_url(native, kind))
    connection = http.client.HTTPSConnection(target.hostname, timeout=min(10.0, _remaining.get()))
    try:
        connection.request("GET", target.path + "?" + target.query)
        response = connection.getresponse()
        data = response.read(65537)
        if response.status != 200 or len(data) > 65536:
            raise ValueError("RESEARCH_QUOTE_HTTP_RESPONSE_INVALID")
        return data.decode("utf-8")
    finally:
        connection.close()


def observe_for_meta_v1(run, output, experiment_id, tolerance_bps):
    request = read_v1(run / "request.json")
    result = read_v1(run / "result.json")
    spec = request["request"]
    if (
        result["status"] != "MECHANISM_PASS"
        or result["request_digest"] != digest_v1(request)
        or spec["observed_surface"] != "UNOBSERVED"
        or not request.get("historical_market_lineage")
        or spec["evidence_source_class"] != "DECLARED_OFFLINE_DATA"
    ):
        raise ValueError("HISTORICAL_RESEARCH_RUN_REQUIRED")
    packet = result["next_artifact_id"]
    execution, measurement = NativeResearchExecutionArchiveV1(run / "native-archive")._read_packet(
        packet
    )
    unit = execution.next_meta_input
    memory = unit.research_loop_record["experiment_record"]
    if (
        memory["experiment_id"] != experiment_id
        or memory["completeness"] != "COMPLETE"
        or measurement["instrument_id"] != "inst-eth-usdt-perp"
        or measurement["parameters"] != {"fast_window": 20, "slow_window": 50}
        or measurement["strategy_id"] != "ma_crossover"
    ):
        raise ValueError("ORIGINAL_ETH_MA_EXPERIMENT_REQUIRED")
    cfg_path = (
        Path(__file__).resolve().parents[2]
        / "config/research/github_scheduled_offline_research_v1.json"
    )
    cfg = json.loads(cfg_path.read_bytes())["engine"]
    cfg["economic_evaluation_v1"]["strategy_params"] = measurement["parameters"]
    if digest_v1(cfg) != measurement["source_hashes"]["config_sha256"]:
        raise ValueError("RESEARCH_QUOTE_ORIGINAL_COST_CONFIG_MISMATCH")
    cost = resolve_economic_research_execution_cost_binding(cfg)
    if (
        type(tolerance_bps) not in (int, float)
        or not math.isfinite(tolerance_bps)
        or tolerance_bps < 0
    ):
        raise ValueError("FINITE_NONNEGATIVE_TOLERANCE_REQUIRED")
    fields = dict(
        source=quote.URL,
        metric=quote.METRIC,
        artifact=packet,
        experiment_id=experiment_id,
        identity_digest=memory["experiment_identity"]["identity_digest"],
        memory_digest=memory["integrity"]["content_sha256"],
        config_digest=digest_v1(cfg),
        model_half_spread_bps=cost.conservative_half_spread_bps,
        tolerance_bps=tolerance_bps,
    )
    workspace = EvaluationReceiptArchiveV1(output / "research-public-spread" / experiment_id)
    with workspace.lease_v1():
        plan_path = workspace.safe_path_v1("plan.json")
        if not plan_path.exists():
            publish_v1(plan_path, dict(fields, registered=_now()))
        plan = read_v1(plan_path)
        if plan != dict(fields, registered=plan["registered"]):
            raise ValueError("RESEARCH_QUOTE_REGISTERED_PLAN_CHANGED")
        path = workspace.safe_path_v1("observation.json")
        if not path.exists():
            raw = _fetch_quote()
            proof = dict(plan=plan, response_utf8=raw, received=_now())
            quote.observed_bps(proof)
            publish_v1(path, proof)
        proof = read_v1(path)
        if proof["plan"] != plan:
            raise ValueError("RESEARCH_QUOTE_WRONG_OBSERVATION")
        enriched = spread_unit_v1(workspace, unit, proof)
        return build_meta_learning_from_research_results_v1(
            [enriched],
            created_at=_now(),
            policy=canonical_meta_learning_policy_v1(),
        )


def spread_unit_v1(workspace, unit, proof, *, verify=False):
    fields = proof["plan"]
    memory = unit.research_loop_record["experiment_record"]
    experiment_id = memory["experiment_id"]
    if fields["memory_digest"] != memory["integrity"]["content_sha256"] or quote._instant(
        fields["registered"]
    ) < quote._instant(memory["created_at"]):
        raise ValueError("RESEARCH_QUOTE_ORIGINAL_MEMORY_REQUIRED")
    if read_v1(workspace.safe_path_v1("observation.json")) != proof:
        raise ValueError("RESEARCH_QUOTE_WRONG_OBSERVATION")
    refs = [
        dict(kind="EXPERIMENT_RECORD", ref=experiment_id, digest=fields["memory_digest"]),
        dict(
            kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
            ref="observation.json",
            digest=digest_v1(proof),
        ),
    ]
    gap = sl.build_canonical_reality_gap_record_v1(
        sl.CanonicalRealityGapRecordRequestV1(
            experiment_identity=memory["experiment_identity"],
            experiment_id=experiment_id,
            observed_surface=quote.SURFACE,
            metric_definitions=quote.METRIC,
            threshold_policy_digest=digest_v1(fields),
            gap_dimensions=[
                sl.RealityGapDimensionV1(
                    "spread",
                    fields["model_half_spread_bps"],
                    quote.observed_bps(proof),
                    fields["tolerance_bps"],
                    "bps",
                )
            ],
            evidence_refs=refs,
            created_at=proof["received"],
            research_quote_evidence=proof,
        )
    )
    store = CanonicalRealityGapStoreV1(workspace.safe_path_v1("gaps"))
    gap_id = gap["reality_gap_record_id"]
    if not verify:
        store.append(gap)
    if store.get(gap_id) != gap:
        raise ValueError("SPREAD_RETURN_CHANGED")
    failure_id = persist_gap_failure_v1(
        workspace.root, unit.research_loop_record, gap, refs, proof["received"], verify=verify
    )
    failures = (
        (CanonicalFailureMemoryStoreV1(workspace.safe_path_v1("failures")).get(failure_id),)
        if failure_id
        else ()
    )
    return replace(unit, late_gaps=(store.get(gap_id),), late_failures=failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--tolerance-bps", required=True, type=float)
    args = parser.parse_args()
    print(
        json.dumps(
            dict(observe_for_meta_v1(args.run, args.output, args.experiment_id, args.tolerance_bps))
        )
    )
