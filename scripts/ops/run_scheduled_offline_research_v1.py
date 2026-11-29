"""Independent, bounded Phase-10 research on the scheduler's archived public data."""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re

import pandas as pd

from scripts.ops import scheduled_research_market_data_v1 as source
from scripts.ops.stage_okx_economic_research_dataset_from_raw_staging_v1 import normalize_economic_research_bars
from src.experiments import canonical_advanced_search_v1 as search
from src.experiments.canonical_experiment_identity_v1 import CanonicalExperimentIdentityRequestV1, inspect_code_provenance_v1
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_meta_learning_v1 import canonical_meta_learning_policy_v1
from src.experiments.canonical_native_research_measurements_v1 import (
    NativeResearchExecutionContextV1, NativeResearchExperimentProviderV1,
    native_research_identity_sources_v1, native_research_input_hashes_v1,
)
from src.experiments.canonical_native_research_session_v1 import (
    NativeResearchExecutionArchiveV1, measure_native_research_champion_v1, run_native_research_session_step_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.canonical_robustness_suite_v1 import canonical_robustness_policy_v1, derive_robustness_policy_digest_v1
from src.trading.master_v2.canonical_volatility_estimate_materializer_v1 import materialize_volatility_estimate_on_bars_v1

ROOT = Path(__file__).resolve().parents[2]
INSTRUMENT = source.okx.CANONICAL_INSTRUMENT_ID
OWNER_FILES = {
    "feature_pipeline_digest":"src/trading/master_v2/canonical_volatility_estimate_materializer_v1.py",
    "market_context_contract_digest":"src/trading/master_v2/canonical_market_context_v1.py",
    "bull_bear_logic_digest":"src/trading/master_v2/directional_assessment_v1.py",
    "state_switch_logic_digest":"src/trading/master_v2/bull_bear_state_switch_scenario_binding_adapter_v0.py",
    "survival_logic_digest":"src/trading/master_v2/survival_assessment_v1.py",
    "suitability_logic_digest":"src/trading/master_v2/suitability_binding_v1.py",
    "double_play_logic_digest":"src/trading/master_v2/double_play_composition_matrix_v1.py",
    "entry_position_exit_logic_digest":"src/trading/master_v2/double_play_entry_exit_policy_v0.py",
}


def now():
    return source.utc_text(datetime.now(timezone.utc))


def read_delivery(folder, run_id, revision):
    manifest = json.loads((folder/"source.json").read_bytes())
    if (manifest["schema"],manifest["instrument"],manifest["run_id"],manifest["revision"]) != (
        "github_scheduled_okx_research_v1", source.NATIVE,run_id,revision):
        raise ValueError("SCHEDULED_SOURCE_BINDING_MISMATCH")
    names = set()
    for page in manifest["pages"]:
        name = page["name"]
        match = re.fullmatch(r"(instrument|ohlcv|mark|index|funding)_p[0-9]{4}\.json",name)
        if not match or name in names:
            raise ValueError("INVALID_SOURCE_PAGE")
        role = match[1]
        endpoint, instrument = source.SERIES.get(role, ("/api/v5/public/instruments",source.NATIVE))
        path = folder/name
        if (path.is_symlink() or page["path"] != endpoint or page["params"]["instId"] != instrument
                or hashlib.sha256(path.read_bytes()).hexdigest() != page["sha256"]):
            raise ValueError("SOURCE_PAGE_BINDING_MISMATCH")
        names.add(name)
    if {p.name for p in folder.iterdir()} != names|{"source.json"}:
        raise ValueError("UNDECLARED_INPUT")
    instrument, = json.loads((folder/"instrument_p0000.json").read_bytes())["data"]
    source.okx.validate_eth_usdt_swap_instrument(instrument)
    bars, checks = normalize_economic_research_bars(raw_dir=folder,start_utc=manifest["start"],end_utc=manifest["end"])
    grid = pd.date_range(manifest["start"],manifest["end"],freq="min")
    if not checks.passed or len(grid)!=1440 or not bars.index.equals(grid):
        raise ValueError("COMPLETE_DAILY_RESEARCH_GRID_REQUIRED")
    bars=materialize_volatility_estimate_on_bars_v1(bars).bars
    return manifest,bars


def run_research(bars, manifest, output, *, evidence_class):
    config = json.loads((ROOT/"config/research/github_scheduled_offline_research_v1.json").read_bytes())
    cfg=config["engine"]
    params=cfg["economic_evaluation_v1"]["strategy_params"]
    policy=canonical_robustness_policy_v1()
    provenance=inspect_code_provenance_v1(ROOT)
    if provenance.git_sha != manifest["revision"]:
        raise ValueError("SOURCE_CODE_REVISION_MISMATCH")
    owner_digests={field:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for field,path in OWNER_FILES.items()}
    identity=CanonicalExperimentIdentityRequestV1(
        git_sha=provenance.git_sha,working_tree_status=provenance.working_tree_status,
        dirty_paths_digest=provenance.dirty_paths_digest,strategy_identity="ma_crossover.v1",
        strategy_params=params,dataset_digest=native_research_input_hashes_v1(bars,cfg)["dataset_sha256"],
        seed=config["search_seed"],environment={"python_version":platform.python_version(),"python_implementation":platform.python_implementation()},
        **owner_digests,**native_research_identity_sources_v1(cfg,instrument_id=INSTRUMENT,bars=bars),
    )
    def space(fast_windows):
        return search.SearchSpaceV1("scheduled.ma_crossover.v1",(
            search.SearchAxisV1("fast_window",tuple(fast_windows)),search.SearchAxisV1("slow_window",(params["slow_window"],))))
    base=search.CanonicalAdvancedSearchRequestV1(identity_template=identity,search_space=space([params["fast_window"]]),
        search_method=search.SEARCH_METHOD_BOUNDED_DETERMINISTIC_CONSTRAINED_REGION_SEARCH,search_method_version=search.SEARCH_METHOD_VERSION,
        seed=identity.seed,budget=1,search_space_cardinality_limit=16,objective=search.canonical_advanced_search_objective_v1(),
        constraint=search.canonical_advanced_search_constraint_v1(),created_at=now(),parent_hypothesis_id="scheduled.ma_crossover.fast_window",
        lineage_kind="ROOT",hypothesis_kind="trend_following",strategy_family="ma_crossover",regime="unstratified",
        robustness_policy_digest=derive_robustness_policy_digest_v1(policy))
    initial=search.build_canonical_advanced_search_v1(base)
    candidate,=(row for row in initial["candidates"] if row["status"]=="PROPOSED")
    horizon={"start":manifest["start"],"end":manifest["end"]}
    champion=measure_native_research_champion_v1(candidate=candidate,bars=bars,cfg=cfg,strategy_id="ma_crossover",strategy_version="v1",
        instrument_id=INSTRUMENT,time_horizon=horizon,market_universe=[INSTRUMENT],robustness_policy=policy,created_at=now())
    ctx=NativeResearchExecutionContextV1(identity_template=identity,champion=champion.candidate,champion_measurements=champion.measurements,
        created_at=now(),time_horizon=horizon,market_universe=[INSTRUMENT],gap_dimensions=(),observed_surface="UNOBSERVED",
        threshold_policy_digest=digest_v1({"gap_measurement":"deferred"}),robustness_policy=policy,
        allow_unmeasured_reality_gap=True,experiment_memory_store=CanonicalExperimentMemoryStoreV1(output/"memory"),
        failure_memory_store=CanonicalFailureMemoryStoreV1(output/"failures"),reality_gap_store=CanonicalRealityGapStoreV1(output/"gaps"))
    provider=NativeResearchExperimentProviderV1(bars,cfg,"ma_crossover","v1",INSTRUMENT,ctx)
    archive=NativeResearchExecutionArchiveV1(output/"archive")
    common=dict(archive=archive,provider_ref="NativeResearchExperimentProviderV1.scheduled_okx",evidence_source_class=evidence_class)
    first_request=replace(base,search_space=space(config["first_fast_windows"]),created_at=now())
    first=run_native_research_session_step_v1(search_request=first_request,provider=replace(provider,context=replace(ctx,created_at=now())),
        prior_artifact_ids=(),**common)
    if not first.artifact_id:
        raise ValueError("FIRST_MEASURED_EXPERIMENT_REQUIRED")
    # Reopen the first measured record at the archive boundary before the Meta/Suche step.
    first_loop=archive.get(first.artifact_id).next_meta_input.research_loop_record
    meta_time=now()
    next_request=replace(base,search_space=space(config["next_fast_windows"]),created_at=now())
    second=run_native_research_session_step_v1(search_request=next_request,provider=replace(provider,context=replace(ctx,created_at=now())),
        prior_artifact_ids=(first.artifact_id,),meta_policy=canonical_meta_learning_policy_v1(),meta_created_at=meta_time,
        continuation_artifact_ids=(first.artifact_id,),**common)
    feedback=second.feedback_record
    if not feedback or not any(row["experiment_id"]==first_loop["selected_experiment_id"] for row in feedback["meta_input_binding"]["source_bindings"]):
        raise ValueError("NEXT_SEARCH_WITHOUT_FIRST_EXPERIMENT")
    result={"source_run_id":manifest["run_id"],"source_digest":digest_v1(manifest),"source_class":evidence_class,
        "first_hypothesis":first_loop["selected_hypothesis_id"],"first_artifact_id":first.artifact_id,
        "next_hypothesis":None,"next_artifact_id":second.artifact_id,"search_status":second.status,
        "feedback":search.canonical_record_payload_v1(feedback),"authority":"NONE"}
    if second.artifact_id:
        loop=archive.get(second.artifact_id).next_meta_input.research_loop_record
        if loop["selected_hypothesis_id"]==result["first_hypothesis"] or loop["reality_gap_record"] is not None:
            raise ValueError("INDEPENDENT_SUCCESSOR_MISMATCH")
        result["next_hypothesis"]=loop["selected_hypothesis_id"]
    publish_v1(output/"result.json",result)
    return read_v1(output/"result.json")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivery",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    if (os.environ.get("GITHUB_EVENT_NAME"), os.environ.get("GITHUB_REF"))!=("schedule","refs/heads/main"):
        parser.error("Scheduled default-branch delivery required")
    manifest,bars=read_delivery(args.delivery,os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"])
    result=run_research(bars,manifest,args.output,evidence_class="DECLARED_OFFLINE_DATA")
    print(json.dumps({key:value for key,value in result.items() if key!="feedback"},indent=2))
