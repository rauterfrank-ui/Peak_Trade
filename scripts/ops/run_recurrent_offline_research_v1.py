#!/usr/bin/env python3
"""Process an explicitly bound learning cycle in its own offline workspace."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Literal

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from scripts.ops.independent_learning_window_v1 import PriorWindowV1, window_inputs_v1  # noqa: E402
from scripts.ops.run_offline_ddo_learning_follow_up_v1 import load_offline_research_bars_v1  # noqa: E402
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (  # noqa: E402
    EvaluationReceiptArchiveV1,
)
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1  # noqa: E402
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1  # noqa: E402
from src.experiments.offline_ddo_research_cycle_v1 import (  # noqa: E402
    OfflineDdoResearchProfileV1,
    run_offline_ddo_research_cycle_v1,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoError  # noqa: E402
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (  # noqa: E402
    TEST_SOURCE_EXCLUDED,
    require_learning_surface_v1,
)


class ResearchInputV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    template: Path
    bars: Path
    config: Path
    paper_fee_tolerance_bps: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ResearchSlotScopeV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lane_id: Literal["LANE_1", "LANE_2", "LANE_3", "LANE_4", "LANE_5"]
    surface: Literal["PAPER_EXCHANGE", "SHADOW", "TESTNET"]
    session_id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_-]+$")
    instrument_id: str = Field(min_length=1)
    venue_native_id: str = Field(min_length=1)
    n5_selection_digest: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda value: value is None
    )
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def validate_window(self):
        if (
            self.starts_at.utcoffset() is None
            or self.ends_at.utcoffset() is None
            or self.ends_at - self.starts_at
            not in (
                (timedelta(hours=1), timedelta(hours=2))
                if self.surface == "TESTNET"
                or (self.surface == "PAPER_EXCHANGE" and self.n5_selection_digest)
                else (timedelta(hours=2),)
            )
        ):
            raise ValueError("RESEARCH_SLOT_TWO_HOUR_WINDOW_REQUIRED")
        return self

    def require_source(self, *, session_id, instrument_id, venue_native_id, decision_time):
        moment = datetime.fromisoformat(decision_time.replace("Z", "+00:00"))
        if (
            (session_id, instrument_id, venue_native_id)
            != (self.session_id, self.instrument_id, self.venue_native_id)
            or moment.utcoffset() is None
            or not self.starts_at <= moment < self.ends_at
        ):
            raise ValueError("RESEARCH_SLOT_SOURCE_SCOPE_MISMATCH")


class CostResearchGridV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    archive: Path
    execution_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class ResearchCampaignV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Path
    paper_runs: Path
    shadow_follow_ups: Path
    shadow_runs: Path
    research_inputs: dict[str, list[ResearchInputV1]]
    cost_grids: dict[str, CostResearchGridV1] = Field(
        default_factory=dict, exclude_if=lambda grids: not grids
    )
    jobs_per_tick: int = Field(gt=0, strict=True)
    history_jobs: int = Field(gt=0, strict=True)
    retry_seconds: int = Field(gt=0, strict=True)
    slot: ResearchSlotScopeV1 | None = None
    testnet_root: Path | None = None
    testnet_source: Literal["BOUNDED_HOST_ENTRY"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_slot(self):
        if self.testnet_source is not None and self.testnet_root is None:
            raise ValueError("RESEARCH_BOUNDED_HOST_REQUIRES_TESTNET_ROOT")
        if (self.testnet_root is not None) != (
            self.slot is not None and self.slot.surface == "TESTNET"
        ):
            raise ValueError("RESEARCH_TESTNET_REQUIRES_EXACT_SLOT_SCOPE")
        if self.slot is not None and (
            set(self.research_inputs) != {self.slot.instrument_id}
            or (self.testnet_root is not None and self.slot.lane_id != "LANE_3")
        ):
            raise ValueError("RESEARCH_INPUT_OUTSIDE_SLOT_SCOPE")
        return self


def _absolute(path: Path) -> Path:
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError(f"RESEARCH_CANONICAL_ABSOLUTE_PATH_REQUIRED:{path}")
    return path


def _read_json(path: Path) -> dict:
    data = json.loads(_absolute(path).read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"RESEARCH_OBJECT_REQUIRED:{path}")
    return data


def _utc(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _history(workspace, instrument, strategy_id, strategy_version, as_of):
    prior = []
    for path in workspace.safe_path_v1("completed").glob("*.json"):
        row = read_v1(path)
        if (
            row["instrument_id"] == instrument
            and row["strategy_id"] == strategy_id
            and row["strategy_version"] == strategy_version
            and row["artifacts"]
            and row["completed_at_utc"] <= _utc(as_of)
        ):
            prior.append(row)
    prior.sort(key=lambda row: (row["completed_at_utc"], row["learning_digest"]))
    return prior


def _input_bundle(selected):
    bars = _absolute(selected.bars).read_bytes()
    config = _absolute(selected.config).read_bytes()
    template = _read_json(selected.template)
    contract_keys = {
        "schema_version",
        "instrument_id",
        "bars_csv_sha256",
        "backtest_json_sha256",
        "profile",
    }
    if set(template) != contract_keys or template["schema_version"] != "offline_research_input.v1":
        raise ValueError("RESEARCH_INPUT_DESCRIPTOR_INVALID")
    if (
        sha256(bars).hexdigest() != template["bars_csv_sha256"]
        or sha256(config).hexdigest() != template["backtest_json_sha256"]
        or template["profile"]["instrument_id"] != template["instrument_id"]
    ):
        raise ValueError("RESEARCH_INPUT_FILE_BINDING_MISMATCH")
    return (
        template["profile"],
        bars,
        config,
        digest_v1(
            {
                "descriptor": template,
                "paper_fee_tolerance_bps": selected.paper_fee_tolerance_bps,
            }
        ),
    )


def _select_input(campaign, instrument, evidence, now):
    observed = datetime.fromisoformat(evidence["observed_at_utc"].replace("Z", "+00:00"))
    if observed >= now:
        return None
    available = {}
    for candidate in campaign.research_inputs.get(instrument, ()):
        profile = _read_json(candidate.template)["profile"]
        timestamp = datetime.fromisoformat(profile["bars_known_at"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("RESEARCH_DATASET_KNOWLEDGE_TIME_REQUIRES_TIMEZONE")
        if timestamp < now:
            if timestamp in available:
                raise ValueError("RESEARCH_CAMPAIGN_AMBIGUOUS_DATASET_VERSION")
            available[timestamp] = candidate
    return available[max(available)] if available else None


class AdditionalPairDayV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Path
    cycle: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    offline_pair_receipt_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class PriorResearchPairV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Path
    cycle: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    system_receipt_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    meta_at: str
    offline_pair_receipt_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    additional_days: tuple[AdditionalPairDayV1, ...] = ()

    @model_validator(mode="after")
    def validate_days(self):
        if self.additional_days and (
            len(self.additional_days) != 2 or self.offline_pair_receipt_id is None
        ):
            raise ValueError("THREE_EXPLICIT_OFFLINE_PAIR_DAYS_REQUIRED")
        return self


class IndependentLearningCampaignV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["independent_learning_campaign.v1"]
    state: Path
    cycle: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile: Path
    bars: Path
    config: Path
    prior_pair: PriorResearchPairV1 | None = None
    prior_window: PriorWindowV1 | None = None

    @model_validator(mode="after")
    def unique_history(self):
        if self.prior_pair is not None and self.prior_window is not None:
            raise ValueError("ONE_EXPLICIT_RESEARCH_HISTORY_REQUIRED")
        return self


def _verified_prior_pair(prior, profile, bars, cfg):
    import pandas as pd
    from scripts.ops.independent_learning_economics_v1 import compare_learning_pair_v1
    from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
        offline_pair_assessment_v1,
        validate_numeric_packet_v1,
    )
    from src.experiments.canonical_native_research_session_v1 import (
        NativeResearchExecutionArchiveV1,
    )
    from src.learning.deterministic_decision_outcome_v0.offline_learning_follow_up_v1 import (
        export_completed_offline_learning_evidence_v1,
    )

    source = EvaluationReceiptArchiveV1(_absolute(prior.state))
    run = EvaluationReceiptArchiveV1(
        source.safe_path_v1(Path("offline-ddo-research") / prior.cycle)
    )
    job = read_v1(run.safe_path_v1("result.json"))
    bound = read_v1(run.safe_path_v1("request.json"))
    original = bound["request"]
    require_learning_surface_v1(original["observed_surface"])
    ddo = export_completed_offline_learning_evidence_v1(
        source.root, prior.cycle, plan_digest=bound["plan_digest"]
    )
    if (
        ddo != bound["learning_evidence"]
        or original["observed_surface"] != "UNOBSERVED"
        or pd.Timestamp(prior.meta_at) <= pd.Timestamp(original["times"]["evaluation"])
        or original["gap_dimensions"]
        or job["request_digest"] != digest_v1(bound)
        or job["status"] != "MECHANISM_PASS"
        or prior.system_receipt_id != job["evaluation"]["receipt_id"]
        or any(
            original[k] != getattr(profile, k)
            for k in ("instrument_id", "strategy_id", "strategy_version")
        )
        or pd.Timedelta(bars["bar_interval"].iloc[0]) != pd.Timedelta(minutes=1)
    ):
        raise ValueError("PRIOR_INDEPENDENT_RESEARCH_PAIR_MISMATCH")
    archive = EvaluationReceiptArchiveV1(run.safe_path_v1("gvef/evidence"))
    system = archive.get_v1("system", prior.system_receipt_id)
    domain = archive.get_v1("domain", system["domains"]["self_learning"]["receipt_id"])
    refs = domain["numeric_evidence"]
    if (
        system["plan"]["change_id"] != "offline-ddo-research:" + job["request_digest"]
        or system["mechanism_status"] != "PASS"
        or domain["status"] != "PASS"
        or [r["original_artifact_id"] for r in refs]
        != [job["first_artifact_id"], job["next_artifact_id"]]
    ):
        raise ValueError("PRIOR_GVEF_PAIR_MISMATCH")
    packets = NativeResearchExecutionArchiveV1(run.safe_path_v1("native-archive"))
    units = []
    for ref in refs:
        measurement = validate_numeric_packet_v1(archive, ref)
        if measurement["instrument_id"] != profile.instrument_id:
            raise ValueError("PRIOR_INSTRUMENT_MISMATCH")
        units.append(packets.get(ref["original_artifact_id"]).next_meta_input)
    reproduced = None
    feedback = None
    if prior.offline_pair_receipt_id is not None:
        body = archive.get_v1("offline_pair", prior.offline_pair_receipt_id)
        comparison = read_v1(run.safe_path_v1("economic-comparison.json"))
        reproduced = compare_learning_pair_v1(
            source, prior.cycle, job, comparison["public_delivery_digest"], verify_only=True
        )
        if (
            body != offline_pair_assessment_v1(archive, reproduced, body["known_at"])
            or pd.Timestamp(body["known_at"]) > pd.Timestamp(prior.meta_at)
            or bars.index.min() <= pd.Timestamp(body["liquidation_utc"])
            or cfg["economic_evaluation_v1"]["strategy_params"]
            != reproduced["arms"]["reference"]["parameters"]
        ):
            raise ValueError("OFFLINE_REPLICATION_CONTEXT_MISMATCH")
        feedback = {"id": prior.offline_pair_receipt_id, "body": body}
    return tuple(units), feedback, reproduced


def _prior_research_inputs(prior, profile, bars, cfg):
    from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
        offline_pair_panel_assessment_v1,
    )

    units, receipt, comparison = _verified_prior_pair(prior, profile, bars, cfg)
    if not prior.additional_days:
        return units, receipt
    days = [(receipt, comparison)]
    for day in prior.additional_days:
        source = prior.model_copy(update={**day.model_dump(), "additional_days": ()})
        _, verified, result = _verified_prior_pair(source, profile, bars, cfg)
        days.append((verified, result))
    return units, offline_pair_panel_assessment_v1(days, prior.meta_at)


def tick_research_campaign_v1(campaign, *, code, now=None):
    if isinstance(campaign, ResearchCampaignV1):
        raise ValueError(TEST_SOURCE_EXCLUDED)
    if code.working_tree_status != "CLEAN":
        raise ValueError("RESEARCH_CAMPAIGN_CLEAN_CHECKOUT_REQUIRED")
    root = _absolute(campaign.state)
    workspace = EvaluationReceiptArchiveV1(root)
    inputs = []
    for relative in (campaign.profile, campaign.bars, campaign.config):
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("LEARNING_WORKSPACE_INPUT_REQUIRED")
        inputs.append(_absolute(workspace.safe_path_v1(relative)))
    profile_path, bars_path, config_path = inputs
    profile = OfflineDdoResearchProfileV1.model_validate_json(profile_path.read_bytes())
    require_learning_surface_v1(profile.observed_surface)
    bars = load_offline_research_bars_v1(bars_path.read_bytes())
    cfg = _read_json(config_path)
    continuation = {}
    prior = campaign.prior_window or campaign.prior_pair
    if prior is not None:
        if isinstance(prior, PriorWindowV1):
            history, receipt = window_inputs_v1(prior, profile, bars, cfg)
        else:
            history, receipt = _prior_research_inputs(prior, profile, bars, cfg)
        profile = profile.model_copy(update={"campaign_meta": prior.meta_at})
        continuation = {"campaign_history": history, "offline_pair_receipt": receipt}
    result = run_offline_ddo_research_cycle_v1(
        root,
        campaign.cycle,
        plan_digest=campaign.plan_digest,
        request=profile,
        bars=bars,
        cfg=cfg,
        **continuation,
        code=code,
    )
    return {"authority": "NONE", "jobs": [result]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        raw = _read_json(args.campaign)
        if {"paper_runs", "shadow_runs", "shadow_follow_ups", "testnet_root", "slot"} & raw.keys():
            raise ValueError(TEST_SOURCE_EXCLUDED)
        campaign = IndependentLearningCampaignV1.model_validate(raw)
        result = tick_research_campaign_v1(campaign, code=inspect_code_provenance_v1(REPO))
    except (OSError, ValueError, KeyError, TypeError, DdoError) as exc:
        parser.exit(2, f"Offline research tick stopped: {exc}\n")
    print(json.dumps(result, sort_keys=True), flush=True)
    return (
        2
        if any(
            row["status"] in {"BLOCKED", "MECHANISM_BLOCKED", "MECHANISM_INCOMPLETE"}
            for row in result["jobs"]
        )
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
