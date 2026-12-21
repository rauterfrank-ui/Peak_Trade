#!/usr/bin/env python3
"""Run one independent cycle or explicitly import completed test archives offline."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Literal

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from src.backtest.cost_config_v0 import resolve_effective_backtest_cost_config  # noqa: E402
from scripts.ops.btc_demo_entry_learning_handoff_v1 import btc_demo_entry_learning_handoff_v1  # noqa: E402
from scripts.ops.paper_episode_learning_handoff_v1 import paper_episode_learning_handoff_v1  # noqa: E402
from scripts.ops.shadow_ddo_learning_handoff_v1 import shadow_ddo_learning_handoff_v1  # noqa: E402
from scripts.ops.independent_learning_window_v1 import PriorWindowV1, window_inputs_v1  # noqa: E402
from scripts.ops.run_offline_ddo_learning_follow_up_v1 import load_offline_research_bars_v1  # noqa: E402
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (  # noqa: E402
    EvaluationReceiptArchiveV1,
)
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1  # noqa: E402
from src.experiments.campaign_reality_gap_return_v1 import route_cost_hypotheses_v1  # noqa: E402
from src.experiments.learning_research_chain_readback_v1 import (  # noqa: E402
    archive_available_v1,
    archive_job_v1,
    check_clock_failure_v1,
    clock_original_v1,
    read_archive_inputs_v1,
    read_learning_research_chain_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1  # noqa: E402
from src.experiments.offline_ddo_research_cycle_v1 import (  # noqa: E402
    OfflineDdoResearchProfileV1,
    run_offline_ddo_research_cycle_v1,
    ResearchCycleTimesV1,
    ResearchFollowUpTimesV1,
    run_offline_paper_ddo_research_cycle_v1,
    run_offline_shadow_ddo_research_cycle_v1,
    run_offline_testnet_ddo_research_cycle_v1,
    validate_research_times_v1,
    validate_research_inputs_v1,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoError  # noqa: E402
from src.learning.deterministic_decision_outcome_v0.learning_state_record_v0 import (  # noqa: E402
    learning_event_time_key_v0,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (  # noqa: E402
    TEST_SOURCE_EXCLUDED,
    offline_test_intake_v1,
    require_learning_surface_v1,
)


from src.learning.deterministic_decision_outcome_v0.ledger_v0 import LEDGER_FILENAME_DEFAULT  # noqa: E402
from src.ops.btc_demo_lane3_v2 import read_btc_demo_first_fill_for_research_v1  # noqa: E402
from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (  # noqa: E402
    closed_paper_episode_ids_v1,
    paper_episode_fee_observation_v1,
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


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("RESEARCH_CLOCK_REQUIRES_TIMEZONE")
    return value.astimezone(timezone.utc)


def _utc(value: datetime) -> str:
    return _as_utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _discover_shadow(campaign: ResearchCampaignV1):
    for run in sorted(campaign.shadow_follow_ups.glob("*")):
        if run.is_symlink() or not (run / "completion.json").is_file():
            continue
        yield {"surface": "SHADOW", "run": str(run)}


def _read_source(workspace, source, campaign):
    slot = campaign.slot
    if slot is not None and (
        slot.surface != source["surface"]
        or source["slot"] != slot.model_dump(mode="json", exclude_none=True)
    ):
        raise ValueError("RESEARCH_SLOT_SURFACE_MISMATCH")
    if source["surface"] == "TESTNET":
        if slot is None or campaign.testnet_root is None:
            raise ValueError("RESEARCH_TESTNET_REQUIRES_EXACT_SLOT_SCOPE")
        lane = campaign.testnet_root / "testnet-state" / slot.lane_id
        if campaign.testnet_source == "BOUNDED_HOST_ENTRY":
            from scripts.ops.btc_demo_bounded_learning_source_v1 import (
                read_bounded_btc_entry_measurement_v1,
            )

            measurement = read_bounded_btc_entry_measurement_v1(campaign.testnet_root)
        else:
            measurement = read_btc_demo_first_fill_for_research_v1(
                campaign.testnet_root, source["episode"]
            )
        filled_at = datetime.fromtimestamp(
            measurement["opening_fill"]["first_fill_time_ms"] / 1000, timezone.utc
        ).isoformat()
        slot.require_source(
            session_id=measurement["session_id"],
            instrument_id=measurement["instrument_id"],
            venue_native_id=measurement["venue_native_id"],
            decision_time=filled_at,
        )
        slot.require_source(
            session_id=measurement["session_id"],
            instrument_id=measurement["instrument_id"],
            venue_native_id=measurement["venue_native_id"],
            decision_time=measurement["envelope_created_utc"],
        )
        return btc_demo_entry_learning_handoff_v1(
            measurement=measurement,
            decision_ledger=lane / "ddo" / LEDGER_FILENAME_DEFAULT,
            output_root=workspace.root,
        ), {}
    if source["surface"] == "PAPER_EXCHANGE":
        archive = _absolute(Path(source["archive"]))
        expected_archive = campaign.paper_runs / slot.session_id if slot is not None else None
        if archive.parent != campaign.paper_runs or (
            expected_archive is not None and archive != expected_archive
        ):
            raise ValueError("RESEARCH_PAPER_ARCHIVE_OUTSIDE_INTAKE")
        output = workspace.safe_path_v1("paper-learning")
        relative = Path("paper-episodes") / source["episode"] / "result.json"
        measurements = {}

        def require_paper_measurement(measurement):
            if slot is not None and slot.n5_selection_digest:
                profile = _read_json(archive / "paper-profile.json")
                if (
                    profile.get("ranked_config", {}).get("n5_source", {}).get("selection_digest")
                    != slot.n5_selection_digest
                ):
                    raise ValueError("RESEARCH_PAPER_N5_SCOPE_MISMATCH")
            if slot is not None:
                bindings = measurement["fill_bindings"]
                if "lane_id" in measurement:
                    times = [
                        binding[field]
                        for binding in bindings
                        for field in ("decision_observed_at_utc", "fill_event_at_utc")
                    ]
                else:
                    times = [bindings[0]["decision_observed_at_utc"]]
                for moment in times:
                    slot.require_source(
                        session_id=measurement["session_id"],
                        instrument_id=measurement["instrument_id"],
                        venue_native_id=measurement["venue_native_id"],
                        decision_time=moment,
                    )
            measurements["paper_fee_observation"] = paper_episode_fee_observation_v1(
                archive, measurement
            )

        handoff = paper_episode_learning_handoff_v1(
            archive_root=archive,
            episode_id=source["episode"],
            output_root=output,
            verify=EvaluationReceiptArchiveV1(output).safe_path_v1(relative).is_file(),
            expected_lane_id=None if slot is None else slot.lane_id,
            require_measurement=require_paper_measurement,
        )
        return handoff, measurements
    run = _absolute(Path(source["run"]))
    profile_path = run / "companion.json"
    if profile_path.exists() or profile_path.is_symlink():
        profile = read_v1(profile_path)
        plan = read_v1(run / "window-plan.json")
        if plan["profile_digest"] != digest_v1(profile):
            raise ValueError("RESEARCH_SHADOW_COMPANION_BINDING_MISMATCH")
        archive = _absolute(Path(profile["evidence_root"]))
        complete = read_v1(run / "completion.json")
    else:
        plan = _read_json(run / "window-plan.json")
        archive = _absolute(Path(plan["shadow_archive"]))
        complete = _read_json(run / "completion.json")
    if not archive.is_relative_to(campaign.shadow_runs) or archive.name != "evidence":
        raise ValueError("SHADOW_RESEARCH_ARCHIVE_OUTSIDE_INTAKE")
    verified_receipts = []
    handoff = shadow_ddo_learning_handoff_v1(
        root=_absolute(run / "learning"),
        cycle_key="i17",
        evidence_root=archive,
        o4_mark_archive=_absolute(run / "o4"),
        outcome_receipt=_absolute(run / "shadow-outcome.json"),
        expected_digest=complete["handoff_digest"],
        verified_receipt_sink=verified_receipts,
    )
    if handoff != complete:
        raise ValueError("RESEARCH_SHADOW_COMPLETION_READBACK_MISMATCH")
    (receipt,) = verified_receipts
    if slot is not None:
        decision = receipt["shadow_decision"]
        if (
            slot.n5_selection_digest
            and decision.get("n5_assignment", {}).get("selection_digest")
            != slot.n5_selection_digest
        ):
            raise ValueError("RESEARCH_SHADOW_N5_SCOPE_MISMATCH")
        if "lane_id" in decision and decision["lane_id"] != slot.lane_id:
            raise ValueError("RESEARCH_SHADOW_LANE_MISMATCH")
        slot.require_source(
            session_id=decision["session_id"],
            instrument_id=decision["canonical_instrument_id"],
            venue_native_id=decision["venue_instrument_id"],
            decision_time=decision["decision_event_time_utc"],
        )
    return handoff, {"shadow_measurement": receipt}


def _history(workspace, instrument, strategy_id, strategy_version, as_of, *, surface=None):
    if surface is not None:
        # A receipt is issued only after completion. A lost completion must not
        # silently reopen previously measured regions as unexplored.
        for path in workspace.safe_path_v1("sources").glob("*.json"):
            receipt = read_v1(path)
            if receipt["source"]["surface"] != surface:
                continue
            name = receipt["learning_digest"] + ".json"
            if not workspace.safe_path_v1(Path("completed") / name).is_file():
                profile = read_v1(workspace.safe_path_v1(Path("jobs") / name))["profile"]
                if (
                    profile["instrument_id"],
                    profile["strategy_id"],
                    profile["strategy_version"],
                ) == (instrument, strategy_id, strategy_version):
                    raise ValueError("RESEARCH_ARCHIVE_MISSING_COMPLETION")
    cutoff = learning_event_time_key_v0(_utc(as_of))
    prior = []
    for path in workspace.safe_path_v1("completed").glob("*.json"):
        row = read_v1(path)
        if (
            row["instrument_id"] == instrument
            and row["strategy_id"] == strategy_id
            and row["strategy_version"] == strategy_version
            and (surface is None or row["source"]["surface"] == surface)
            and row["artifacts"]
        ):
            completed = learning_event_time_key_v0(row["completed_at_utc"])
            if completed <= cutoff:
                if surface is not None:
                    if path.stem != row["learning_digest"]:
                        raise ValueError("RESEARCH_ARCHIVE_COMPLETION_ID")
                    available = archive_available_v1(archive_job_v1(workspace, row), row)
                    if learning_event_time_key_v0(available) > cutoff:
                        continue
                prior.append((completed, row))
    prior.sort(key=lambda item: (item[0], item[1]["learning_digest"]))
    return [row for _, row in prior]


def _profile(template, source, now, has_history):
    """Bind logical phase ordering; the execution ledger records actual wall time."""
    now = _as_utc(now)
    clocks = list(ResearchCycleTimesV1.model_fields)
    ordered = iter(_utc(now + timedelta(microseconds=i + 1)) for i in range(len(clocks) + 4))
    campaign_meta = next(ordered) if has_history else None
    return OfflineDdoResearchProfileV1.model_validate(
        {
            **template,
            "observed_surface": source["surface"],
            "campaign_meta": campaign_meta,
            "times": {key: next(ordered) for key in clocks},
            "follow_up_times": {key: next(ordered) for key in ResearchFollowUpTimesV1.model_fields},
        }
    )


def _legacy_cutoff(packet, template, source):
    """Recognize only the old generator's complete non-UTC clock sequence."""
    raw = packet["profile"]
    first = raw["campaign_meta"] or raw["times"]["baseline_search"]
    local = datetime.fromisoformat(first.replace("Z", "+00:00"))
    if not local.utcoffset():
        raise ValueError("RESEARCH_INVALID_LEGACY_CLOCK")
    cutoff = _as_utc(local) - timedelta(microseconds=1)
    expected = _profile(template, source, cutoff, bool(packet["meta_digests"]))

    def legacy_stamp(value):
        return (
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            .astimezone(local.tzinfo)
            .isoformat(timespec="microseconds")
        )

    fields = expected.model_dump(mode="json", exclude_none=True)
    for group in ("times", "follow_up_times"):
        fields[group] = {k: legacy_stamp(v) for k, v in fields[group].items()}
    fields["campaign_meta"] = (
        legacy_stamp(expected.campaign_meta) if expected.campaign_meta else None
    )
    if fields != raw or not packet["code_sha"]:
        raise ValueError("RESEARCH_INVALID_LEGACY_PROFILE")
    return cutoff


def _correct_input_job(workspace, path, packet, template, input_digest, code):
    """Prove that ONLY the declared inner hashes changed, retaining the original cutoff."""
    selected = ResearchInputV1.model_validate(packet["input"])
    descriptor = _read_json(selected.template)
    old = packet["profile"]
    hashes = ("dataset_sha256", "config_sha256")
    previous = {**descriptor, "profile": {**descriptor["profile"], **{k: old[k] for k in hashes}}}
    first = old["campaign_meta"] or old["times"]["baseline_search"]
    cutoff = _as_utc(datetime.fromisoformat(first.replace("Z", "+00:00"))) - timedelta(
        microseconds=1
    )
    profile = _profile(template, packet["source"], cutoff, bool(packet["meta_digests"]))
    corrected = {
        **profile.model_dump(mode="json", exclude_none=True),
        "campaign_meta": profile.campaign_meta,
    }
    if (
        _input_digest(selected, descriptor) != input_digest
        or _input_digest(selected, previous) != packet["input_digest"]
        or corrected != {**old, **{k: template[k] for k in hashes}}
        or not any(old[k] != corrected[k] for k in hashes)
    ):
        raise ValueError("RESEARCH_CAMPAIGN_ORIGINAL_JOB_CHANGED")
    target = workspace.safe_path_v1(Path("input-recovery") / path.name)
    repaired = dict(
        packet,
        profile=corrected,
        input_digest=input_digest,
        code_sha=code.git_sha,
        original_job_digest=digest_v1(packet),
    )
    if target.exists():
        if read_v1(target) != repaired:
            raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
    elif workspace.safe_path_v1(Path("offline-ddo-research") / path.stem).exists():
        raise ValueError("RESEARCH_LEGACY_EXECUTION_EXISTS")
    # Repeat the immutable publication only after the same checks as a fresh job.
    return target, repaired, {"input_recovery_digest": digest_v1(repaired)}, cutoff


def _resume_archive_job(
    workspace, path, packet, template, source, input_digest, code, now, evidence, bars, cfg
):
    recovery = workspace.safe_path_v1(Path("utc-recovery") / path.name)
    retained = workspace.safe_path_v1(Path("clock-originals") / path.stem)
    if workspace.safe_path_v1(Path("input-recovery") / path.name).exists() and (
        packet is None or packet["input_digest"] == input_digest
    ):
        raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
    if retained.exists() and not recovery.exists():
        raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
    if packet is None:
        if recovery.exists():
            raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
        return path, None, {}, now

    if packet["source"] != source:
        raise ValueError("RESEARCH_CAMPAIGN_ORIGINAL_JOB_CHANGED")
    if packet["input_digest"] != input_digest:
        if recovery.exists() or retained.exists():
            raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
        return _correct_input_job(workspace, path, packet, template, input_digest, code)
    stored = OfflineDdoResearchProfileV1.model_validate(packet["profile"])
    utc = stored.times.baseline_search.endswith("Z")
    run = workspace.safe_path_v1(Path("offline-ddo-research") / path.stem)
    if utc:
        # Ordinary retries keep the frozen profile and generation. Only a
        # demonstrably premature, pre-candidate Meta request qualifies below.
        meta = stored.campaign_meta
        premature = (
            not recovery.exists()
            and meta
            and any(
                row["learning_digest"] in packet["meta_digests"]
                and learning_event_time_key_v0(
                    archive_available_v1(archive_job_v1(workspace, row), row)
                )
                > learning_event_time_key_v0(meta)
                for row in packet["history"]
            )
        )
        if not recovery.exists() and not premature:
            if packet["code_sha"] != code.git_sha:
                raise ValueError("RESEARCH_CAMPAIGN_ORIGINAL_JOB_CHANGED")
            return path, packet, {}, now
        if not meta:
            raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
        cutoff = datetime.fromisoformat(meta.replace("Z", "+00:00")) - timedelta(microseconds=1)
        expected = _profile(template, source, cutoff, True)
        if packet["profile"] != {
            **expected.model_dump(mode="json", exclude_none=True),
            "campaign_meta": expected.campaign_meta,
        }:
            raise ValueError("RESEARCH_INVALID_LEGACY_PROFILE")
    else:
        cutoff = _legacy_cutoff(packet, template, source)
    if cutoff > now:
        raise ValueError("RESEARCH_LEGACY_CLOCK_IN_FUTURE")
    correction = {"original_job_digest": digest_v1(packet)}
    if not recovery.exists():
        if utc:
            correction["clock_original"] = check_clock_failure_v1(
                workspace, path.stem, packet, evidence, bars, cfg
            )
        elif run.exists():
            raise ValueError("RESEARCH_LEGACY_EXECUTION_EXISTS")
        return recovery, None, correction, cutoff

    repaired = read_v1(recovery)
    if (
        repaired["original_job_digest"] != correction["original_job_digest"]
        or ("clock_original" in repaired) != utc
        or repaired["code_sha"] != code.git_sha
        or any(repaired[k] != packet[k] for k in ("input", "input_digest", "source"))
    ):
        raise ValueError("RESEARCH_RECOVERY_BINDING_MISMATCH")
    return recovery, repaired, correction, cutoff


def _retain_clock_original(workspace, digest, expected):
    # The outer workspace lease serializes recovery publication and restart.
    # A stop between publication and rename resumes here on the next tick.
    retained = workspace.safe_path_v1(Path("clock-originals") / digest)
    if not retained.exists():
        run = workspace.safe_path_v1(Path("offline-ddo-research") / digest)
        if not run.is_dir():
            raise ValueError("RESEARCH_CLOCK_ORIGINAL_MISSING")
        with EvaluationReceiptArchiveV1(run).lease_v1():
            if clock_original_v1(run) != expected:
                raise ValueError("RESEARCH_CLOCK_ORIGINAL_CHANGED")
            retained.parent.mkdir(parents=True, exist_ok=True)
            run.rename(retained)
    if clock_original_v1(retained) != expected:
        raise ValueError("RESEARCH_CLOCK_ORIGINAL_CHANGED")


def _input_digest(selected, template):
    return digest_v1(
        {"descriptor": template, "paper_fee_tolerance_bps": selected.paper_fee_tolerance_bps}
    )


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
        _input_digest(selected, template),
    )


def _run_one(workspace, source, handoff, source_measurements, campaign, code, now):
    evidence = handoff["learning_evidence"]
    digest = evidence["content_hash"]
    instrument = evidence["outcome_evidence_provenance"]["instrument_id"]
    receipt = workspace.safe_path_v1(Path("sources") / (digest_v1(source) + ".json"))
    done = workspace.safe_path_v1(Path("completed") / (digest + ".json"))
    if done.exists():
        _verify_completed(workspace, digest, campaign, source)
        publish_v1(receipt, {"source": source, "learning_digest": digest})
        return "ALREADY_COMPLETED"
    path = workspace.safe_path_v1(Path("jobs") / (digest + ".json"))
    if path.exists():
        packet = read_v1(path)
        selected = ResearchInputV1.model_validate(packet["input"])
    else:
        selected = _select_input(campaign, instrument, evidence, now, surface=source["surface"])
        if selected is None:
            return "WAITING_FOR_RESEARCH_INPUT"
        packet = None
    template, bars, config, input_digest = _input_bundle(selected)
    if template["observed_surface"] != source["surface"]:
        raise ValueError("RESEARCH_CAMPAIGN_SURFACE_MISMATCH")
    if template["instrument_id"] != instrument:
        raise ValueError("RESEARCH_CAMPAIGN_INSTRUMENT_MISMATCH")
    if template["gap_dimensions"]:
        raise ValueError("RESEARCH_CAMPAIGN_GAP_REQUIRES_SOURCE_BOUND_MEASUREMENT")
    config = json.loads(config)
    fee = source_measurements.get("paper_fee_observation")
    tolerance = selected.paper_fee_tolerance_bps
    if fee is not None and tolerance is not None:
        policy = {
            "dimension": "fee",
            "scope": "SIMULATED_FILL_FEE_MODEL_PARITY",
            "threshold_bps": tolerance,
            "authority": "NONE",
        }
        template = {
            **template,
            "threshold_policy_digest": digest_v1(policy),
            "gap_dimensions": [
                {
                    "name": "fee",
                    "expected": resolve_effective_backtest_cost_config(config).taker_fee_bps,
                    "observed": float(fee["fee_basis_points"]),
                    "threshold": tolerance,
                    "unit": "bps",
                }
            ],
        }
        source_measurements = {"paper_fee_observation": {**fee, "threshold_policy": policy}}
    original = packet
    research_bars = load_offline_research_bars_v1(bars)
    path, packet, correction, cutoff = _resume_archive_job(
        workspace,
        path,
        packet,
        template,
        source,
        input_digest,
        code,
        now,
        evidence,
        research_bars,
        config,
    )
    new_job = packet is None
    if new_job:
        # History is taken before the experiment and frozen for every retry.
        if "clock_original" in correction:
            # Remove unavailable rows only. Never backfill the old selection
            # with another experiment or with a subsequently received return.
            history = [
                row
                for row in original["history"]
                if learning_event_time_key_v0(
                    archive_available_v1(archive_job_v1(workspace, row), row)
                )
                <= learning_event_time_key_v0(_utc(cutoff))
            ]
            meta_digests = [
                row["learning_digest"]
                for row in history
                if row["learning_digest"] in original["meta_digests"]
            ]
        else:
            history = _history(
                workspace,
                instrument,
                template["strategy_id"],
                template["strategy_version"],
                cutoff,
                surface=source["surface"],
            )
            meta_digests = [row["learning_digest"] for row in history[-campaign.history_jobs :]]
        profile = _profile(template, source, cutoff, bool(meta_digests))
        packet = {
            "source": source,
            "input": selected.model_dump(mode="json"),
            "input_digest": input_digest,
            "code_sha": code.git_sha,
            "profile": {
                **profile.model_dump(mode="json", exclude_none=True),
                "campaign_meta": profile.campaign_meta,
            },
            "history": history,
            "meta_digests": meta_digests,
        }
        from src.experiments.campaign_reality_gap_return_v1 import known_returns_v1

        packet.update(correction)
        returns = known_returns_v1(workspace.root, meta_digests, cutoff)
        if "clock_original" in correction:
            returns = [key for key in original.get("gap_returns", ()) if key in returns]
        if returns:
            packet["gap_returns"] = returns
    request = OfflineDdoResearchProfileV1.model_validate(packet["profile"])
    if request.observed_surface != source["surface"]:
        raise ValueError("RESEARCH_CAMPAIGN_SURFACE_MISMATCH")
    first = request.campaign_meta or request.times.baseline_search
    if learning_event_time_key_v0(first) > learning_event_time_key_v0(
        _utc(now + timedelta(microseconds=1))
    ):
        raise ValueError("RESEARCH_ARCHIVE_FROZEN_CLOCK_IN_FUTURE")
    validate_research_inputs_v1(research_bars, config, request)
    validate_research_times_v1(
        research_bars, request, evidence, has_history=bool(packet["meta_digests"])
    )
    prior_units, coverage = read_archive_inputs_v1(workspace, packet)
    if new_job or "input_recovery_digest" in correction:
        publish_v1(path, packet)
    if "clock_original" in packet:
        _retain_clock_original(workspace, digest, packet["clock_original"])
    runner = {
        "PAPER_EXCHANGE": run_offline_paper_ddo_research_cycle_v1,
        "SHADOW": run_offline_shadow_ddo_research_cycle_v1,
        "TESTNET": run_offline_testnet_ddo_research_cycle_v1,
    }[source["surface"]]
    result = runner(
        workspace.root,
        digest,
        handoff=handoff,
        request=request,
        bars=research_bars,
        cfg=config,
        code=code,
        campaign_history=prior_units,
        campaign_regions=coverage,
        **source_measurements,
    )
    if result["status"] == "MECHANISM_INCOMPLETE":
        return result["status"]
    completed = {
        "authority": "NONE",
        "completed_at_utc": _utc(datetime.now(timezone.utc)),
        "instrument_id": instrument,
        "learning_digest": digest,
        "source": source,
        "result_digest": digest_v1(result),
        "input_digest": input_digest,
        "status": result["status"],
        "strategy_id": template["strategy_id"],
        "strategy_version": template["strategy_version"],
        "artifacts": [
            artifact
            for artifact in (
                result["first_artifact_id"],
                result["next_artifact_id"],
                (result.get("follow_up") or {}).get("artifact_id"),
            )
            if artifact is not None
        ],
    }
    completed["archive_job_digest"] = digest_v1(packet)
    completed["available_at_utc"] = archive_available_v1(packet, completed)
    if "input_recovery_digest" in correction:
        completed.update(correction)
    elif correction:
        completed["utc_recovery_digest"] = digest_v1(packet)
    read_learning_research_chain_v1(workspace.root, digest, completed)
    route_cost_hypotheses_v1(workspace, completed, result, campaign.cost_grids)
    publish_v1(done, completed)
    publish_v1(receipt, {"source": source, "learning_digest": digest})
    return result["status"]


def _select_input(campaign, instrument, evidence, now, *, surface=None):
    observed = datetime.fromisoformat(evidence["observed_at_utc"].replace("Z", "+00:00"))
    if observed >= now:
        return None
    available = {}
    for candidate in campaign.research_inputs.get(instrument, ()):
        profile = _read_json(candidate.template)["profile"]
        if surface is not None and profile["observed_surface"] != surface:
            continue
        timestamp = datetime.fromisoformat(profile["bars_known_at"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("RESEARCH_DATASET_KNOWLEDGE_TIME_REQUIRES_TIMEZONE")
        if timestamp < now:
            if timestamp in available:
                raise ValueError("RESEARCH_CAMPAIGN_AMBIGUOUS_DATASET_VERSION")
            available[timestamp] = candidate
    return available[max(available)] if available else None


def _verify_completed(workspace, digest, campaign, source):
    result = read_v1(workspace.safe_path_v1(Path("offline-ddo-research") / digest / "result.json"))
    completed = read_v1(workspace.safe_path_v1(Path("completed") / (digest + ".json")))
    if (
        completed["source"] != source
        or completed["learning_digest"] != digest
        or result["learning_evidence_digest"] != digest
        or digest_v1(result) != completed["result_digest"]
    ):
        raise ValueError("RESEARCH_CAMPAIGN_RESULT_MISMATCH")
    read_learning_research_chain_v1(workspace.root, digest)
    route_cost_hypotheses_v1(workspace, completed, result, campaign.cost_grids)


def _archive_order(workspace, discovered, scope):
    # Resume after the last attempted source, even if its retry is already due.
    # A position is not stable when archives are added between ticks.
    if scope is None:
        paper = (s for s in discovered if s["surface"] == "PAPER_EXCHANGE")
        shadow = (s for s in reversed(discovered) if s["surface"] == "SHADOW")
        sources = [s for pair in zip_longest(paper, shadow) for s in pair if s is not None]
        name = "mixed"
    else:
        slot = scope.model_dump(mode="json", exclude_none=True)
        sources = [{**s, "slot": slot} for s in discovered]
        name = digest_v1(slot)
    cursor = workspace.safe_path_v1(Path("archive-cursors") / (name + ".json"))
    entries = [(digest_v1(s), s) for s in sources]
    if cursor.is_file():
        last = _read_json(cursor).get("last_source")
        if (
            not isinstance(last, str)
            or len(last) != 64
            or any(c not in "0123456789abcdef" for c in last)
        ):
            raise ValueError("RESEARCH_ARCHIVE_CURSOR_INVALID")
        for pos, (key, _) in enumerate(entries):
            if key == last:
                entries = entries[pos + 1 :] + entries[: pos + 1]
                break
    return cursor, entries


def tick_test_archive_v1(campaign: ResearchCampaignV1, *, code, now=None):
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
        atomic_write_json,
    )

    if now is not None:
        now = _as_utc(now)
    # Validate separation before the archive constructor can create anything.
    state = _absolute(campaign.state)
    if (
        campaign.slot is not None
        and campaign.slot.lane_id
        not in {
            "SHADOW": {"LANE_1", "LANE_4"},
            "PAPER_EXCHANGE": {"LANE_2", "LANE_5"},
            "TESTNET": {"LANE_3"},
        }[campaign.slot.surface]
    ):
        raise ValueError("RESEARCH_SLOT_SURFACE_MISMATCH")
    sources = [
        _absolute(path)
        for path in (campaign.paper_runs, campaign.shadow_follow_ups, campaign.shadow_runs)
    ]
    if campaign.testnet_root is not None:
        sources.append(_absolute(campaign.testnet_root))
    if any(state.is_relative_to(path) or path.is_relative_to(state) for path in [REPO, *sources]):
        raise ValueError("RESEARCH_CAMPAIGN_SEPARATE_WORKSPACE_REQUIRED")
    if any(not path.is_dir() for path in sources):
        raise ValueError("RESEARCH_CAMPAIGN_SOURCE_DIRECTORY_REQUIRED")
    if code.working_tree_status != "CLEAN":
        raise ValueError("RESEARCH_CAMPAIGN_CLEAN_CHECKOUT_REQUIRED")
    workspace = EvaluationReceiptArchiveV1(state)
    jobs = []
    attempted = 0
    clock = (lambda: now) if now is not None else (lambda: datetime.now(timezone.utc))
    with workspace.lease_v1():
        scope = campaign.slot
        discovered = (
            list(_discover_shadow(campaign)) if scope is None or scope.surface == "SHADOW" else []
        )
        if campaign.testnet_root is not None:
            if campaign.testnet_source == "BOUNDED_HOST_ENTRY":
                if (campaign.testnet_root / "original-entry-g17-c1.json").is_file():
                    discovered.append({"surface": "TESTNET", "episode": "bounded-host-entry"})
            else:
                fills = (
                    campaign.testnet_root / "testnet-state" / scope.lane_id / "research-first-fills"
                )
                discovered.extend(
                    {"surface": "TESTNET", "episode": path.stem}
                    for path in sorted(fills.glob("*.json"))
                )
        paper_archives = (
            sorted(campaign.paper_runs.glob("*"))
            if scope is None
            else (campaign.paper_runs / scope.session_id,)
            if scope.surface == "PAPER_EXCHANGE"
            else ()
        )
        for archive in paper_archives:
            if archive.is_symlink() or not (archive / "MANIFEST.sha256").is_file():
                continue
            try:
                discovered.extend(
                    {"surface": "PAPER_EXCHANGE", "archive": str(archive), "episode": episode}
                    for episode in closed_paper_episode_ids_v1(archive)
                )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                jobs.append({"source": str(archive), "status": "BLOCKED", "reason": str(exc)})
        cursor, scheduled = _archive_order(workspace, discovered, scope)
        for source_id, source in scheduled:
            if attempted >= campaign.jobs_per_tick:
                break
            job_time = clock()
            receipt = workspace.safe_path_v1(Path("sources") / (source_id + ".json"))
            retry_path = workspace.safe_path_v1(Path("retry") / (source_id + ".json"))
            try:
                if retry_path.is_file():
                    retry = _read_json(retry_path)
                    if job_time < datetime.fromisoformat(
                        retry["retry_at_utc"].replace("Z", "+00:00")
                    ):
                        continue
                with offline_test_intake_v1(source["surface"]):
                    if receipt.is_file():
                        completed = read_v1(receipt)
                        if completed["source"] != source:
                            raise ValueError("RESEARCH_CAMPAIGN_SOURCE_MISMATCH")
                        handoff, _ = _read_source(workspace, source, campaign)
                        if (
                            handoff["learning_evidence"]["content_hash"]
                            != completed["learning_digest"]
                        ):
                            raise ValueError("RESEARCH_CAMPAIGN_ORIGINAL_CHANGED")
                        _verify_completed(workspace, completed["learning_digest"], campaign, source)
                        continue
                    handoff, measurements = _read_source(workspace, source, campaign)
                    status = _run_one(
                        workspace, source, handoff, measurements, campaign, code, job_time
                    )
                    row = {"source": source, "status": status}
            except (OSError, ValueError, KeyError, TypeError, DdoError) as exc:
                status = "BLOCKED"
                row = {"source": source, "status": status, "reason": str(exc)}
            if status in {"BLOCKED", "MECHANISM_INCOMPLETE", "WAITING_FOR_RESEARCH_INPUT"}:
                atomic_write_json(
                    path=retry_path,
                    payload={
                        **row,
                        "retry_at_utc": _utc(clock() + timedelta(seconds=campaign.retry_seconds)),
                    },
                )
            atomic_write_json(path=cursor, payload={"last_source": source_id})
            jobs.append(row)
            attempted += 1
    return {"authority": "NONE", "jobs": jobs}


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
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--campaign", type=Path)
    mode.add_argument(
        "--test-archive", type=Path, help="Offline intake of completed test evidence only"
    )
    args = parser.parse_args(argv)
    try:
        if args.test_archive is not None:
            archive = ResearchCampaignV1.model_validate(_read_json(args.test_archive))
            result = tick_test_archive_v1(archive, code=inspect_code_provenance_v1(REPO))
        else:
            raw = _read_json(args.campaign)
            if {
                "paper_runs",
                "shadow_runs",
                "shadow_follow_ups",
                "testnet_root",
                "slot",
            } & raw.keys():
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
