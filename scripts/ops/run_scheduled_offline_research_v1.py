"""Independent, bounded Phase-10 research on the scheduler's archived public data."""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil

import pandas as pd

from scripts.ops import scheduled_research_market_data_v1 as source
from scripts.ops.stage_okx_economic_research_dataset_from_raw_staging_v1 import (
    normalize_economic_research_bars,
)
from src.evaluation.golden_vectors.contracts.models import ProtectedSemanticDigestsV1
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import source_tree_digest_v1
from src.evaluation.golden_vectors.integration.offline_native_learning_replay_v1 import (
    evaluate_offline_native_learning_replay_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import encode_request_value_v1
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments.canonical_experiment_identity_v1 import (
    CanonicalExperimentIdentityRequestV1,
    inspect_code_provenance_v1,
)
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_meta_learning_v1 import canonical_meta_learning_policy_v1
from src.experiments.canonical_native_research_measurements_v1 import (
    NativeResearchExecutionContextV1,
    NativeResearchExperimentProviderV1,
    native_research_identity_sources_v1,
    native_research_input_hashes_v1,
)
from src.experiments.canonical_native_research_session_v1 import (
    NativeResearchExecutionArchiveV1,
    measure_native_research_champion_v1,
    run_native_research_session_step_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.canonical_robustness_suite_v1 import (
    canonical_robustness_policy_v1,
    derive_robustness_policy_digest_v1,
)
from src.trading.master_v2.canonical_volatility_estimate_materializer_v1 import (
    materialize_volatility_estimate_on_bars_v1,
)

ROOT = Path(__file__).resolve().parents[2]
INSTRUMENT = source.okx.CANONICAL_INSTRUMENT_ID
OWNER_FILES = {
    "feature_pipeline_digest": "src/trading/master_v2/canonical_volatility_estimate_materializer_v1.py",
    "market_context_contract_digest": "src/trading/master_v2/canonical_market_context_v1.py",
    "bull_bear_logic_digest": "src/trading/master_v2/directional_assessment_v1.py",
    "state_switch_logic_digest": "src/trading/master_v2/bull_bear_state_switch_scenario_binding_adapter_v0.py",
    "survival_logic_digest": "src/trading/master_v2/survival_assessment_v1.py",
    "suitability_logic_digest": "src/trading/master_v2/suitability_binding_v1.py",
    "double_play_logic_digest": "src/trading/master_v2/double_play_composition_matrix_v1.py",
    "entry_position_exit_logic_digest": "src/trading/master_v2/double_play_entry_exit_policy_v0.py",
}


def now():
    return source.utc_text(datetime.now(timezone.utc))


def read_delivery(folder, run_id, revision):
    manifest = json.loads((folder / "source.json").read_bytes())
    if (manifest["schema"], manifest["instrument"], manifest["run_id"], manifest["revision"]) != (
        "github_scheduled_okx_research_v1",
        source.NATIVE,
        run_id,
        revision,
    ):
        raise ValueError("SCHEDULED_SOURCE_BINDING_MISMATCH")
    midnight = pd.Timestamp(manifest["run_created_at"]).tz_convert("UTC").normalize()
    start, end = midnight - pd.Timedelta(days=1), midnight - pd.Timedelta(minutes=1)
    if (pd.Timestamp(manifest["start"]), pd.Timestamp(manifest["end"])) != (start, end):
        raise ValueError("SCHEDULED_WINDOW_MISMATCH")
    minutes = set(range(start.value // 1_000_000, midnight.value // 1_000_000, 60_000))
    candles = {key: set() for key in ("ohlcv", "mark", "index")}
    names = set()
    for page in manifest["pages"]:
        name = page["name"]
        match = re.fullmatch(r"(instrument|ohlcv|mark|index|funding)_p[0-9]{4}\.json", name)
        if not match or name in names:
            raise ValueError("INVALID_SOURCE_PAGE")
        role = match[1]
        endpoint, instrument = source.SERIES.get(
            role, ("/api/v5/public/instruments", source.NATIVE)
        )
        path = folder / name
        if (
            path.is_symlink()
            or page["path"] != endpoint
            or page["params"]["instId"] != instrument
            or hashlib.sha256(path.read_bytes()).hexdigest() != page["sha256"]
        ):
            raise ValueError("SOURCE_PAGE_BINDING_MISMATCH")
        payload = json.loads(path.read_bytes())
        if payload["code"] != "0" or not payload["data"]:
            raise ValueError("SOURCE_RESPONSE_INCOMPLETE")
        if pd.Timestamp(page["received"]) < max(midnight, pd.Timestamp(page["requested"])):
            raise ValueError("SOURCE_TIME_INVALID")
        for row in payload["data"]:
            if role == "funding" and row["instId"] != source.NATIVE:
                raise ValueError("FUNDING_INSTRUMENT_MISMATCH")
            if role in candles and int(row[0]) in minutes:
                stamp = int(row[0])
                if not source.okx._candle_is_final(row) or stamp in candles[role]:
                    raise ValueError("AMBIGUOUS_OR_UNFINALIZED_MINUTE")
                if any(not math.isfinite(float(v)) or float(v) <= 0 for v in row[1:5]):
                    raise ValueError("INVALID_SOURCE_PRICE")
                candles[role].add(stamp)
        names.add(name)
    if any(stamps != minutes for stamps in candles.values()):
        raise ValueError("SOURCE_MINUTES_INCOMPLETE")
    if {p.name for p in folder.iterdir()} != names | {"source.json"}:
        raise ValueError("UNDECLARED_INPUT")
    (instrument,) = json.loads((folder / "instrument_p0000.json").read_bytes())["data"]
    source.okx.validate_eth_usdt_swap_instrument(instrument)
    bars, checks = normalize_economic_research_bars(
        raw_dir=folder, start_utc=manifest["start"], end_utc=manifest["end"]
    )
    grid = pd.date_range(manifest["start"], manifest["end"], freq="min")
    if not checks.passed or len(grid) != 1440 or not bars.index.equals(grid):
        raise ValueError("COMPLETE_DAILY_RESEARCH_GRID_REQUIRED")
    # The native MV2 decision consumes final OHLC at the market event time.
    # Preserve the exchange open stamps in the source pages and label decisions at close.
    bars.index = bars.index + pd.Timedelta(minutes=1)
    bars["decision_time"] = bars.index
    if not bars["volume"].map(math.isfinite).all():
        raise ValueError("INVALID_SOURCE_VOLUME")
    bars = materialize_volatility_estimate_on_bars_v1(bars).bars
    tail = bars.index[-21:]
    rows_by_open = {int(t.timestamp()) * 1000 - 60_000 for t in tail}
    pages = []
    for page in manifest["pages"]:
        if page["name"].startswith("mark_p"):
            raw = (folder / page["name"]).read_text()
            if any(int(row[0]) in rows_by_open for row in json.loads(raw)["data"]):
                pages.append({"page": page, "raw": raw})
    bars.attrs["regime_mark_reference"] = dict(
        instrument=INSTRUMENT, manifest=manifest, pages=pages, end_close=tail[-1].isoformat()
    )
    return manifest, bars


def load_history(folder, expected_run, current_start, evidence_class, config):
    """Apply one boundary to prior experiments, Meta and the SL08 Mark reference."""
    campaign = dict(
        series="independent_eth_2026_12_15",
        config_sha256=digest_v1(config),
        start=current_start,
    )
    if (folder is None) != (expected_run is None):
        raise ValueError("PREVIOUS_ARCHIVE_AND_RUN_REQUIRED_TOGETHER")
    if folder is None:
        return campaign, {}, None
    previous = read_v1(folder / "result.json")
    if (
        previous["source_run_id"] != expected_run
        or previous["source_class"] != evidence_class
        or previous["instrument"] != INSTRUMENT
        or previous["authority"] != "NONE"
        or previous["evaluation"]["mechanism_status"] != "PASS"
        or not pd.Timestamp(previous["window_end"]) < pd.Timestamp(current_start)
    ):
        raise ValueError("PREVIOUS_SCHEDULE_BINDING_MISMATCH")
    # The pre-cutover result has no campaign stamp. Never open its archive or
    # feed its Mark tail into follow-up research. A broken new stamp is an error.
    if "campaign" not in previous and "archived_predecessor_run_id" not in previous:
        return campaign, {}, None
    prior = previous.get("campaign")
    if (
        not isinstance(prior, dict)
        or set(prior) != set(campaign)
        or prior["series"] != campaign["series"]
        or not re.fullmatch(r"[a-f0-9]{64}", prior["config_sha256"])
        or not pd.Timestamp(prior["start"]) <= pd.Timestamp(previous["window_end"])
    ):
        raise ValueError("PREVIOUS_CAMPAIGN_INVALID")
    if prior["config_sha256"] != campaign["config_sha256"]:
        return campaign, {}, None

    ids = previous["history_ids"]
    if not 1 <= len(ids) <= 12 or len(set(ids)) != len(ids):
        raise ValueError("PREVIOUS_CAMPAIGN_HISTORY_INVALID")
    archive = NativeResearchExecutionArchiveV1(folder / "archive")
    history = {}
    for key in ids:
        executed = archive.get(key)
        horizon = executed.evidence["time_horizon"]
        # The exchange labels opens, while the measurement uses minute closes.
        if not (
            pd.Timestamp(prior["start"])
            < pd.Timestamp(horizon["start"])
            <= pd.Timestamp(horizon["end"])
            <= pd.Timestamp(previous["window_end"]) + pd.Timedelta(minutes=1)
        ):
            raise ValueError("EXPERIMENT_OUTSIDE_CAMPAIGN")
        history[key] = executed.next_meta_input
    reference = previous.get("mark_reference")
    if reference is not None and digest_v1(reference["manifest"]) != previous["source_digest"]:
        raise ValueError("PREVIOUS_MARK_SOURCE_MISMATCH")
    return prior, history, reference


def run_research(bars, manifest, output, *, evidence_class, previous=None, previous_run=None):
    config = json.loads(
        (ROOT / "config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )
    cfg = config["engine"]
    params = cfg["economic_evaluation_v1"]["strategy_params"]
    policy = canonical_robustness_policy_v1()
    provenance = inspect_code_provenance_v1(ROOT)
    if provenance.git_sha != manifest["revision"]:
        raise ValueError("SOURCE_CODE_REVISION_MISMATCH")
    owner_digests = {
        field: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        for field, path in OWNER_FILES.items()
    }
    identity = CanonicalExperimentIdentityRequestV1(
        git_sha=provenance.git_sha,
        working_tree_status=provenance.working_tree_status,
        dirty_paths_digest=provenance.dirty_paths_digest,
        strategy_identity="ma_crossover.v1",
        strategy_params=params,
        dataset_digest=native_research_input_hashes_v1(bars, cfg)["dataset_sha256"],
        seed=config["search_seed"],
        environment={
            "python_version": platform.python_version(),
            "python_implementation": platform.python_implementation(),
        },
        **owner_digests,
        **native_research_identity_sources_v1(cfg, instrument_id=INSTRUMENT, bars=bars),
    )
    campaign, history, previous_reference = load_history(
        previous, previous_run, manifest["start"], evidence_class, config
    )
    history_options = dict(campaign_history=tuple(history.values()))
    if history:
        history_options.update(
            meta_policy=canonical_meta_learning_policy_v1(), meta_created_at=now()
        )

    def space(fast_windows):
        return search.SearchSpaceV1(
            "scheduled.ma_crossover.v1",
            (
                search.SearchAxisV1("fast_window", tuple(fast_windows)),
                search.SearchAxisV1("slow_window", (params["slow_window"],)),
            ),
        )

    base = search.CanonicalAdvancedSearchRequestV1(
        identity_template=identity,
        search_space=space([params["fast_window"]]),
        search_method=search.SEARCH_METHOD_BOUNDED_DETERMINISTIC_CONSTRAINED_REGION_SEARCH,
        search_method_version=search.SEARCH_METHOD_VERSION,
        seed=identity.seed,
        budget=1,
        search_space_cardinality_limit=16,
        objective=search.canonical_advanced_search_objective_v1(),
        constraint=search.canonical_advanced_search_constraint_v1(),
        created_at=now(),
        parent_hypothesis_id="scheduled.ma_crossover.fast_window",
        lineage_kind="ROOT",
        hypothesis_kind="trend_following",
        strategy_family="ma_crossover",
        regime="unstratified",
        robustness_policy_digest=derive_robustness_policy_digest_v1(policy),
    )
    initial = search.build_canonical_advanced_search_v1(base)
    (candidate,) = (row for row in initial["candidates"] if row["status"] == "PROPOSED")
    horizon = {"start": source.utc_text(bars.index[0]), "end": source.utc_text(bars.index[-1])}
    champion = measure_native_research_champion_v1(
        candidate=candidate,
        bars=bars,
        cfg=cfg,
        strategy_id="ma_crossover",
        strategy_version="v1",
        instrument_id=INSTRUMENT,
        time_horizon=horizon,
        market_universe=[INSTRUMENT],
        robustness_policy=policy,
        created_at=now(),
    )
    ctx = NativeResearchExecutionContextV1(
        identity_template=identity,
        champion=champion.candidate,
        champion_measurements=champion.measurements,
        created_at=now(),
        time_horizon=horizon,
        market_universe=[INSTRUMENT],
        gap_dimensions=(),
        observed_surface="UNOBSERVED",
        threshold_policy_digest=digest_v1({"gap_measurement": "deferred"}),
        robustness_policy=policy,
        allow_unmeasured_reality_gap=True,
        experiment_memory_store=CanonicalExperimentMemoryStoreV1(output / "memory"),
        failure_memory_store=CanonicalFailureMemoryStoreV1(output / "failures"),
        reality_gap_store=CanonicalRealityGapStoreV1(output / "gaps"),
    )
    provider = NativeResearchExperimentProviderV1(bars, cfg, "ma_crossover", "v1", INSTRUMENT, ctx)
    archive = NativeResearchExecutionArchiveV1(output / "archive")
    common = dict(
        archive=archive,
        provider_ref="NativeResearchExperimentProviderV1.scheduled_okx",
        evidence_source_class=evidence_class,
    )
    first_request = replace(
        base, search_space=space(config["first_fast_windows"]), created_at=now()
    )
    first = run_native_research_session_step_v1(
        search_request=first_request,
        provider=replace(provider, context=replace(ctx, created_at=now())),
        prior_artifact_ids=(),
        **history_options,
        **common,
    )
    if not first.artifact_id:
        raise ValueError("FIRST_MEASURED_EXPERIMENT_REQUIRED")
    # Reopen the first measured record at the archive boundary before the Meta/Suche step.
    first_loop = archive.get(first.artifact_id).next_meta_input.research_loop_record
    meta_time = now()
    next_request = replace(base, search_space=space(config["next_fast_windows"]), created_at=now())
    second = run_native_research_session_step_v1(
        search_request=next_request,
        provider=replace(provider, context=replace(ctx, created_at=now())),
        prior_artifact_ids=(first.artifact_id,),
        campaign_history=tuple(history.values()),
        meta_policy=canonical_meta_learning_policy_v1(),
        meta_created_at=meta_time,
        continuation_artifact_ids=(first.artifact_id,),
        **common,
    )
    feedback = second.feedback_record
    if not feedback or not any(
        row["experiment_id"] == first_loop["selected_experiment_id"]
        for row in feedback["meta_input_binding"]["source_bindings"]
    ):
        raise ValueError("NEXT_SEARCH_WITHOUT_FIRST_EXPERIMENT")
    result = {
        "source_run_id": manifest["run_id"],
        "source_digest": digest_v1(manifest),
        "source_class": evidence_class,
        "first_hypothesis": first_loop["selected_hypothesis_id"],
        "first_artifact_id": first.artifact_id,
        "next_hypothesis": None,
        "next_artifact_id": second.artifact_id,
        "search_status": second.status,
        "feedback": search.canonical_record_payload_v1(feedback),
        "authority": "NONE",
    }
    if second.artifact_id:
        loop = archive.get(second.artifact_id).next_meta_input.research_loop_record
        if (
            loop["selected_hypothesis_id"] == result["first_hypothesis"]
            or loop["reality_gap_record"] is not None
        ):
            raise ValueError("INDEPENDENT_SUCCESSOR_MISMATCH")
        result["next_hypothesis"] = loop["selected_hypothesis_id"]
    if second.artifact_id is None:
        raise ValueError("NO_MEASURED_SUCCESSOR")
    hashes = native_research_input_hashes_v1(bars, cfg)
    protected = {
        domain: {
            "schema_version": "1.0.0",
            "digest_hex": hashlib.sha256((ROOT / path).read_bytes()).hexdigest(),
        }
        for domain, path in {
            "ranking_universe": "config/ops/productive_futures_ranking_producer_v1.toml",
            "selection": "config/ops/single_selected_future_policy_v1.toml",
        }.items()
    }
    evaluation = evaluate_offline_native_learning_replay_v1(
        output / "evaluation",
        archive=archive,
        first_id=first.artifact_id,
        next_id=second.artifact_id,
        bound={
            "identity": encode_request_value_v1(identity),
            "source_tree_digest": source_tree_digest_v1(),
            "request": {**hashes, "evidence_source_class": evidence_class},
            "delivery": digest_v1(manifest),
        },
        seed=identity.seed,
        created_at=now(),
        protected=ProtectedSemanticDigestsV1.model_validate(protected),
    )
    result["evaluation"] = evaluation
    result["follow_up_status"] = "HELD_BY_EVALUATION"
    new_ids = [first.artifact_id, second.artifact_id]
    if "regime_mark_reference" in bars.attrs:
        result["mark_reference"] = {
            **bars.attrs["regime_mark_reference"],
            "source_class": evidence_class,
        }
    if evaluation["mechanism_status"] == "PASS":
        meta_time = now()
        follow = run_native_research_session_step_v1(
            search_request=replace(next_request, created_at=now()),
            provider=replace(provider, context=replace(ctx, created_at=now())),
            prior_artifact_ids=tuple(new_ids),
            continuation_artifact_ids=tuple(new_ids),
            regime_followup_inputs={"reference": previous_reference},
            campaign_history=tuple(history.values()),
            meta_policy=canonical_meta_learning_policy_v1(),
            meta_created_at=meta_time,
            **common,
        )
        result["follow_up_status"] = follow.status
        result["follow_up_hypothesis"] = None
        if follow.artifact_id:
            from src.experiments.canonical_regime_aware_evaluation_v1 import read_sl08_reference

            record = archive.get(follow.artifact_id).next_meta_input.research_loop_record
            if record["experiment_record"]["regime_results"].get("start_high_vol"):
                result["sl08_start_reference"] = read_sl08_reference(
                    ctx.experiment_memory_store, record["selected_experiment_id"]
                )
            new_ids.append(follow.artifact_id)
            result["follow_up_hypothesis"] = archive.get(
                follow.artifact_id
            ).next_meta_input.research_loop_record["selected_hypothesis_id"]
    result["instrument"] = INSTRUMENT
    result["window_end"] = manifest["end"]
    result["campaign"] = campaign
    result["archived_predecessor_run_id"] = previous_run if not history else None
    result["previous_run_id"] = previous_run if history else None
    result["prior_experiments_read"] = [
        unit.research_loop_record["selected_experiment_id"] for unit in history.values()
    ]
    if history:
        bindings = first.feedback_record["meta_input_binding"]["source_bindings"]
        if set(result["prior_experiments_read"]) != {unit["experiment_id"] for unit in bindings}:
            raise ValueError("PREVIOUS_MEASUREMENTS_NOT_CONSUMED")
    # Preserve a bounded rolling sample large enough for the owner's associative policy.
    result["history_ids"] = (list(history) + new_ids)[-12:]
    for key in result["history_ids"]:
        if key in history:
            shutil.copyfile(previous / "archive" / (key + ".json"), archive.root / (key + ".json"))
            archive.get(key)
    publish_v1(output / "result.json", result)
    return read_v1(output / "result.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivery", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-run")
    args = parser.parse_args()
    if (os.environ.get("GITHUB_EVENT_NAME"), os.environ.get("GITHUB_REF")) != (
        "schedule",
        "refs/heads/main",
    ):
        parser.error("Scheduled default-branch delivery required")
    manifest, bars = read_delivery(
        args.delivery, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"]
    )
    if bool(args.previous) != bool(args.previous_run):
        parser.error("Previous archive and run ID must be bound together")
    result = run_research(
        bars,
        manifest,
        args.output,
        evidence_class="DECLARED_OFFLINE_DATA",
        previous=args.previous,
        previous_run=args.previous_run,
    )
    print(json.dumps({key: value for key, value in result.items() if key != "feedback"}, indent=2))
    if result["evaluation"]["mechanism_status"] != "PASS":
        raise SystemExit("Scheduled research held by evaluation")
