"""Read one pinned adaptive ETH window report as one offline Meta observation."""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path

from src.backtest.walkforward import _expand_param_grid
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments.canonical_experiment_identity_v1 import build_canonical_experiment_identity_v1
from src.experiments.canonical_experiment_memory_v1 import derive_experiment_id_v1
from src.experiments.canonical_meta_learning_v1 import (
    CanonicalMetaLearningRequestV1,
    HISTORICAL_ETH_FUNCTIONAL_WALK_FORWARD_V1,
    MetaLearningExperimentUnitV1,
    build_canonical_meta_learning_v1,
    canonical_meta_learning_policy_v1,
    canonical_record_payload_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import (
    decode_request_value_v1,
    digest_v1,
    publish_v1,
    read_v1,
)
from src.experiments.canonical_robustness_suite_v1 import (
    canonical_robustness_policy_v1,
    _eval_walk_forward,
    _eval_rolling_oos,
)


def consume(report_path, expected_sha256, output):
    report = read_v1(report_path)
    if digest_v1(report) != expected_sha256:
        raise ValueError("WALK_FORWARD_META_REPORT_DIGEST_MISMATCH")
    cycle = report_path.parent.parent
    source = read_v1(cycle / "request.json")
    result = read_v1(cycle / "result.json")
    binding = report["binding"]
    declaration = source["request"]
    if (
        report_path.parent.name != "walk-forward"
        or report_path.stem != digest_v1(binding)
        or binding["schema"] != "historical_eth_adaptive_walk_forward_v1"
        or binding["scope"] != "RETROSPECTIVE_ADAPTIVE_MA_GRID"
        or binding["instrument"] != declaration["instrument_id"]
        or declaration["instrument_id"] != "inst-eth-usdt-perp"
        or binding["selection_metric"] != "NONANNUAL_TRAIN_SHARPE"
        or binding["candidates"] != _expand_param_grid(declaration["next_axes"])
        or binding["request_digest"] != digest_v1(source)
        or result["request_digest"] != digest_v1(source)
        or binding["research_result_digest"] != digest_v1(result)
        or binding["dataset_sha256"] != declaration["dataset_sha256"]
        or binding["learning_evidence_digest"] != source["learning_evidence"]["content_hash"]
        or source["learning_evidence"]["outcome_semantic_class"] != "REPLAY_HISTORICAL"
    ):
        raise ValueError("WALK_FORWARD_META_RESEARCH_BINDING_MISMATCH")

    folds = report["folds"]
    windows = []
    for fold in folds:
        trial = fold["training"][fold["selected_index"]]
        test = fold["test"]
        if trial["parameters"] != test["parameters"]:
            raise ValueError("WALK_FORWARD_META_SELECTED_PARAMETERS_MISMATCH")
        windows.append(
            dict(
                train_sharpe=trial["scores"]["sharpe"],
                test_sharpe=test["scores"]["sharpe"],
                sample_size=test["sample_size"],
            )
        )
    observations = {"walk_forward_windows": windows}
    policy = canonical_robustness_policy_v1()
    evaluations = [
        _eval_walk_forward(observations, policy),
        _eval_rolling_oos(observations, policy, None),
    ]
    if (
        not folds
        or observations != report["robustness_observations"]
        or evaluations != report["evaluations"]
        or policy != report["policy"]
    ):
        raise ValueError("WALK_FORWARD_META_WINDOW_EVIDENCE_MISMATCH")
    # Identity describes the procedure before knowing which candidate wins each fold.
    template = decode_request_value_v1(source["identity"], ())
    protocol = dict(
        sizes=binding["sizes"],
        ordered_grid=binding["candidates"],
        objective=binding["selection_metric"],
        state="fresh_engine_per_split",
        tie_break="drawdown_return_grid_order",
        version=binding["schema"],
    )
    identity = canonical_record_payload_v1(
        build_canonical_experiment_identity_v1(
            replace(
                template,
                strategy_identity=HISTORICAL_ETH_FUNCTIONAL_WALK_FORWARD_V1,
                strategy_params=protocol,
                split_policy_digest=digest_v1(binding["sizes"]),
            )
        )
    )
    experiment_id = derive_experiment_id_v1(identity["identity_digest"])
    statuses = {row["test_id"]: row["status"] for row in evaluations}
    archive = EvaluationReceiptArchiveV1(output)
    with archive.lease_v1():
        path = archive.safe_path_v1(Path("functional-v2") / (expected_sha256 + ".json"))
        # A retry reuses the actual first intake time, never the simulated market clock.
        when = (
            read_v1(path)["received_at"]
            if path.exists()
            else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        )
        unit = MetaLearningExperimentUnitV1(
            experiment_identity=identity,
            evidence_created_at=when,
            strategy_family="adaptive_ma_walk_forward",
            hypothesis_kind="adaptive_parameter_selection",
            hypothesis_id=HISTORICAL_ETH_FUNCTIONAL_WALK_FORWARD_V1,
            search_space_id=declaration["search_space_id"],
            parameter_region={"protocol_digest": digest_v1(protocol)},
            regime=declaration["regime"],
            time_horizon={"start": folds[0]["test_start"], "end": folds[-1]["test_end"]},
            market_universe=declaration["market_universe"],
            robustness_test_statuses=statuses,
            backtest_metrics={},
        )
        meta = canonical_record_payload_v1(
            build_canonical_meta_learning_v1(
                CanonicalMetaLearningRequestV1(
                    units=(unit,), created_at=when, policy=canonical_meta_learning_policy_v1()
                )
            )
        )
        payload = dict(
            schema="historical_eth_walk_forward_meta_v2",
            evidence_purpose="FUNCTIONAL_ONLY",
            received_at=when,
            report_sha256=expected_sha256,
            protocol=protocol,
            experiment_id=experiment_id,
            experiment_identity=identity,
            robustness_test_statuses=statuses,
            meta=meta,
            authority="NONE",
        )
        publish_v1(path, payload)
        return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--report-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps({"meta_receipt": str(consume(args.report, args.report_sha256, args.output))}))


if __name__ == "__main__":
    main()
