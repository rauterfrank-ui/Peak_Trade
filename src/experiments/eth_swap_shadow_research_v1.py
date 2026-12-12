"""Preregister and verify a separately captured, simulated ETH swap research window."""

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import tempfile

import pandas as pd

from scripts.ops import run_scheduled_offline_research_v1 as scheduled
from scripts.ops.run_research_candidate_shadow_v1 import _require_original_replay_code
from src.backtest.admissible_versioned_futures_dataset_v1 import load_profile_binding_from_cfg
from src.backtest.mv2_research_wiring_v1 import (
    map_decision_evidence_to_position_signal_v1,
    resolve_agreement_bound_directional_cycle_v1,
    run_mv2_research_backtest_wiring_v1,
)
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments import canonical_regime_aware_evaluation_v1 as sl08
from src.experiments import canonical_reality_gap_store_v1 as sl
from src.experiments.campaign_reality_gap_return_v1 import persist_gap_failure_v1
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

from src.regime import detectors
from src.regime.config import RegimeDetectorConfig


def _range_probe_rule():
    config = RegimeDetectorConfig(enabled=True, detector_name="range_compression")
    return dict(
        schema="eth_research_range_prefix_v1",
        detector_sha256=hashlib.sha256(Path(detectors.__file__).read_bytes()).hexdigest(),
        config=config.to_dict(),
    )


METRIC = "ETH_SWAP_RESEARCH_SHADOW_MODELED_NET_RETURN_ON_BEGINNING_EQUITY_V1"
OWNER_ROOT = Path.home() / ".local/state/peak-trade/eth-swap-shadow-research-v1"
MINUTE = pd.Timedelta(minutes=1)
DECISION_WINDOW_SCHEMA = "eth_swap_shadow_research.v2"


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ShadowResearchArchiveV1:
    original_run: Path
    root: Path
    plan_digest: str


@dataclass(frozen=True)
class GitHubResearchArchiveV1(ShadowResearchArchiveV1):
    """Read verified scheduled GitHub artifacts from their separate owner storage."""

    original_pair_digest: str | None = None
    evaluator_revision: str | None = None

    def result_root(self):
        if self.original_pair_digest is None:
            return self.root
        return (
            self.root / "github-evaluations" / self.evaluator_revision / self.original_pair_digest
        )


def _original(run):
    result = read_v1(run / "result.json")
    bound = read_v1(run / "request.json")
    spec = bound["request"]
    if (
        result["request_digest"] != digest_v1(bound)
        or result["status"] != "MECHANISM_PASS"
        or not bound.get("historical_market_lineage")
        or spec["observed_surface"] != "UNOBSERVED"
        or spec["evidence_source_class"] != "DECLARED_OFFLINE_DATA"
        or spec["instrument_id"] != scheduled.INSTRUMENT
        or spec["strategy_id"] != "ma_crossover"
        or spec["strategy_version"] != "v1"
    ):
        raise ValueError("ETH_SHADOW_ORIGINAL_REQUIRED")
    archive = NativeResearchExecutionArchiveV1(run / "native-archive")
    profiles, units = {}, {}
    for role, key, fast in (
        ("reference", "first_artifact_id", 5),
        ("candidate", "next_artifact_id", 20),
    ):
        packet = result[key]
        execution, measurement = archive._read_packet(packet)
        unit = execution.next_meta_input
        memory = unit.research_loop_record["experiment_record"]
        (holdout,) = (r for r in measurement["runs"] if r["split"] == "holdout")
        params = dict(fast_window=fast, slow_window=50)
        cfg = json.loads(
            (
                scheduled.ROOT / "config/research/github_scheduled_offline_research_v1.json"
            ).read_bytes()
        )["engine"]
        if digest_v1(cfg) != spec["config_sha256"]:
            raise ValueError("ETH_SHADOW_BASE_CONFIG_CHANGED")
        cfg["economic_evaluation_v1"]["strategy_params"] = params
        equity = holdout["equity"]
        initial, final = equity[0]["value"], equity[-1]["value"]
        expected = holdout["statistics"]["total_return"]["value"]
        if (
            memory["completeness"] != "COMPLETE"
            or memory["experiment_id"] != measurement["experiment_id"]
            or measurement["strategy_id"] != spec["strategy_id"]
            or measurement["strategy_version"] != "v1"
            or measurement["instrument_id"] != spec["instrument_id"]
            or measurement["parameters"] != params
            or measurement["source_hashes"]["config_sha256"] != digest_v1(cfg)
            or initial != cfg["backtest"]["initial_cash"]
            or expected != (final - initial) / initial
        ):
            raise ValueError("ETH_SHADOW_ORIGINAL_PROFILE_MISMATCH")
        profiles[role] = dict(
            packet=packet,
            experiment=memory["experiment_id"],
            memory=memory["integrity"]["content_sha256"],
            config=cfg,
            parameters=params,
            admission=measurement["instrument_admission_mode"],
            cost=holdout["cost_binding"]["config_digest"],
            first=holdout["period_start"],
            last=holdout["period_end"],
            count=len(holdout["mapped_signal_values"]),
            initial=initial,
            expected=expected,
        )
        units[role] = unit
    return profiles, units, bound["identity"]["fields"]["git_sha"]


def _revision():
    code = inspect_code_provenance_v1(scheduled.ROOT)
    if code.working_tree_status != "CLEAN":
        raise ValueError("ETH_SHADOW_CLEAN_VERIFIER_REQUIRED")
    return code.git_sha


def _check_window(plan):
    start, registered = pd.Timestamp(plan["start"]), pd.Timestamp(plan["registered"])
    profiles = plan["profiles"]
    ref, cand = profiles["reference"], profiles["candidate"]
    if (
        start.tzinfo is None
        or start.utcoffset() != pd.Timedelta(0)
        or start != start.floor("min")
        or registered >= start - MINUTE
        or not math.isfinite(plan["tolerance"])
        or plan["tolerance"] < 0
        or any(cand[k] != ref[k] for k in ("first", "last", "count", "initial"))
        or pd.Timestamp(cand["last"]) - pd.Timestamp(cand["first"]) != (cand["count"] - 1) * MINUTE
        or pd.Timestamp(cand["last"]) >= registered
        or cand["count"] < 2
    ):
        raise ValueError("ETH_SHADOW_WINDOW_INVALID")
    end = start + (cand["count"] - 1) * MINUTE
    if (end - MINUTE).normalize() != (start - MINUTE).normalize():
        raise ValueError("ETH_SHADOW_SINGLE_DELIVERY_REQUIRED")
    return start, end, (start - MINUTE).normalize() + pd.Timedelta(days=1)


def _owner(run, root):
    run, root = Path(run).resolve(), Path(root).resolve()
    registry = OWNER_ROOT.resolve()
    if any(
        a == b or a.is_relative_to(b) or b.is_relative_to(a)
        for a, b in ((run, root), (root, registry), (run, registry))
    ):
        raise ValueError("ETH_SHADOW_DISTINCT_ARCHIVES_REQUIRED")
    return EvaluationReceiptArchiveV1(registry / digest_v1(str(root)))


def _window_regime_contract():
    # The replay supplies "trending" to strategy suitability. Its direction
    # assessments and this suitability input do not measure SL08 regime slices.
    return sl08.RegimeMappingContractV1(
        mapping_mode=sl08.MAPPING_MODE_SEPARATION,
        research_regime_taxonomy=sl08.SCHEMA_VERSION,
        runtime_regime_taxonomy="mv2_research_suitability_regime_v1",
        documented_separation_reason="replay_suitability_context_is_not_a_measured_research_regime",
    )


def register_v1(run, root, experiment, start, tolerance):
    profiles, units, parent = _original(run)
    if profiles["candidate"]["experiment"] != experiment:
        raise ValueError("ETH_SHADOW_WRONG_CANDIDATE")
    ws = EvaluationReceiptArchiveV1(root)
    owner = _owner(run, root)
    with ws.lease_v1():
        path = ws.safe_path_v1("plan.json")
        anchor = owner.safe_path_v1("registration.json")
        stamp = read_v1(anchor)["registered"] if anchor.exists() else _now()
        plan = dict(
            schema="eth_swap_shadow_research.v1",
            metric=METRIC,
            instrument="ETH-USDT-SWAP",
            profiles=profiles,
            registered=stamp,
            start=start,
            tolerance=tolerance,
            revision=_revision(),
            parent=parent,
        )
        # Re-registering an existing v1 plan must reproduce its original digest.
        registered_digest = read_v1(anchor)["plan"] if anchor.exists() else None
        for field, value in (
            ("schema", DECISION_WINDOW_SCHEMA),
            ("sl08_mapping_contract", asdict(_window_regime_contract())),
            ("range_prefix_rule", _range_probe_rule()),
            ("range_capture", "minute_observer_v1"),
            ("bar_accounting", "engine_equity_step_v1"),
            ("bar_accounting", "engine_equity_step_v2"),
            ("directional_inputs", "assessment_price_path_v1"),
            ("sl08_reference_inventory", "window_marks_only_v1"),
        ):
            if registered_digest is not None and digest_v1(plan) == registered_digest:
                break
            plan[field] = value

        if any(
            pd.Timestamp(u.research_loop_record["created_at"]) > pd.Timestamp(stamp)
            for u in units.values()
        ):
            raise ValueError("ETH_SHADOW_BEFORE_EXPERIMENT")
        _require_original_replay_code(parent, plan["revision"])
        _check_window(plan)
        publish_v1(
            anchor, dict(registered=stamp, plan=digest_v1(plan), original=str(Path(run).resolve()))
        )
        publish_v1(path, plan)
        return digest_v1(plan)


def _open(loc):
    ws = EvaluationReceiptArchiveV1(loc.root)
    plan = read_v1(ws.safe_path_v1("plan.json"))
    anchor = _owner(loc.original_run, loc.root).safe_path_v1("registration.json")
    if not anchor.exists() or read_v1(anchor) != dict(
        registered=plan["registered"],
        plan=digest_v1(plan),
        original=str(Path(loc.original_run).resolve()),
    ):
        raise ValueError("ETH_SHADOW_UNREGISTERED_PLAN")
    revision = _revision()
    if type(loc) is GitHubResearchArchiveV1 and loc.original_pair_digest is not None:
        owner = _owner(loc.original_run, loc.root)
        pair = read_v1(owner.safe_path_v1("github-artifact-pair.json"))
        binding = read_v1(owner.safe_path_v1("github-plan.json"))
        if (
            loc.evaluator_revision != revision
            or digest_v1(pair) != loc.original_pair_digest
            or pair["plan"] != loc.plan_digest
            or pair["github_plan"] != digest_v1(binding)
            or binding["eth_plan"] != loc.plan_digest
            or binding["revision"] != plan["revision"]
        ):
            raise ValueError("ETH_GITHUB_ORIGINAL_PAIR_MISMATCH")
        _require_original_replay_code(plan["revision"], revision)
        ws = EvaluationReceiptArchiveV1(loc.result_root())
    elif plan["revision"] != revision:
        raise ValueError("ETH_SHADOW_PLAN_BINDING_MISMATCH")
    profiles, units, parent = _original(loc.original_run)
    if (
        digest_v1(plan) != loc.plan_digest
        or plan["profiles"] != profiles
        or plan["parent"] != parent
        or plan["instrument"] != "ETH-USDT-SWAP"
        or plan["metric"] != METRIC
        or any(
            pd.Timestamp(u.research_loop_record["created_at"]) > pd.Timestamp(plan["registered"])
            for u in units.values()
        )
    ):
        raise ValueError("ETH_SHADOW_PLAN_BINDING_MISMATCH")
    _check_window(plan)
    return ws, plan, units


def _session_row(role, payload, close):
    rows = payload["data"]
    if payload["code"] != "0" or not rows:
        raise ValueError("ETH_SHADOW_SESSION_RESPONSE_INVALID")
    close_ms = close.value // 1_000_000
    if role == "funding":
        eligible = [
            row
            for row in rows
            if row["instId"] == scheduled.source.NATIVE
            and int(row["fundingTime"]) <= close_ms - 60000
        ]
        if not eligible:
            raise ValueError("ETH_SHADOW_FUNDING_NOT_KNOWN")
        return max(eligible, key=lambda row: int(row["fundingTime"]))
    selected = [row for row in rows if int(row[0]) == close_ms - 60000]
    if len(selected) != 1 or not scheduled.source.okx._candle_is_final(selected[0]):
        raise ValueError("ETH_SHADOW_FINAL_MINUTE_REQUIRED")
    return selected[0]


def _range_bar(sample, close):
    candle = _session_row("ohlcv", json.loads(sample["responses"]["ohlcv"]), close)
    return tuple(float(value) for value in candle[2:5])


def _captured_range_label(history, rule):
    if rule != _range_probe_rule():
        raise ValueError("ETH_SHADOW_RANGE_RULE_MISMATCH")
    cfg = RegimeDetectorConfig(**rule["config"])
    if len(history) < cfg.min_history_bars:
        return "unknown"
    frame = pd.DataFrame(history, columns=["high", "low", "close"])
    return str(detectors.RangeCompressionRegimeDetector(cfg).detect_regimes(frame).iloc[-1])


def capture_range_label(plan, folder, first, close, sample):
    """Timestamp the observer output after calculation, before sealing the sample."""
    if "range_capture" not in plan:
        return
    if plan["range_capture"] != "minute_observer_v1":
        raise ValueError("ETH_SHADOW_RANGE_CAPTURE_VERSION")
    history = []
    plan_digest = digest_v1(plan)
    for stamp in pd.date_range(first, close, freq="min"):
        source = sample if stamp == close else read_v1(folder / f"{stamp.value}.json")
        _check_sample_binding(source, plan_digest, stamp)
        history.append(_range_bar(source, stamp))
    label = _captured_range_label(history, plan["range_prefix_rule"])
    known = _now()
    if pd.Timestamp(known) < pd.Timestamp(sample["received"]):
        raise ValueError("ETH_SHADOW_RANGE_CAPTURE_CLOCK")
    sample["captured_range"] = dict(detector_label=label, label_as_of=known)


def observe_minute_v1(loc, *, expected_close=None):
    """Record only the minute that has just closed. A missed minute cannot be backfilled."""
    _, plan, _ = _open(loc)
    owner = _owner(loc.original_run, loc.root)
    with owner.lease_v1():
        first, last, _ = _check_window(plan)
        started = pd.Timestamp(_now())
        close = started.floor("min")
        if expected_close is not None and close != expected_close:
            raise ValueError("ETH_SHADOW_MINUTE_CHANGED")
        if not first <= close <= last:
            raise ValueError("ETH_SHADOW_OUTSIDE_OBSERVATION_WINDOW")
        path = owner.safe_path_v1(Path("observations") / f"{close.value}.json")
        if path.exists():
            return read_v1(path)
        responses = {}
        limiter = scheduled.source.okx.RateLimiter()
        for role, (endpoint, instrument) in scheduled.source.SERIES.items():
            query = {"instId": instrument, "limit": "3", "after": str(close.value // 1_000_000)}
            if role != "funding":
                query["bar"] = "1m"
            raw, _ = scheduled.source.read_page(endpoint, query, limiter)
            _session_row(role, json.loads(raw), close)
            responses[role] = raw.decode("utf-8")
        received = _now()
        if not started <= pd.Timestamp(received) < close + MINUTE:
            raise ValueError("ETH_SHADOW_OBSERVATION_TOO_LATE")
        record = dict(
            plan=loc.plan_digest,
            close=close.isoformat(),
            requested=started.isoformat(),
            received=received,
            responses=responses,
        )
        capture_range_label(plan, path.parent, first, close, record)
        publish_v1(path, record)
        return record


def _check_sample_binding(sample, plan_digest, close):
    if (
        sample["plan"] != plan_digest
        or sample["close"] != close.isoformat()
        or set(sample["responses"]) != set(scheduled.source.SERIES)
        or not close
        <= pd.Timestamp(sample["requested"])
        <= pd.Timestamp(sample["received"])
        < close + MINUTE
    ):
        raise ValueError("ETH_SHADOW_SESSION_BINDING_MISMATCH")


def _check_session(owner, plan, manifest, tape, first, last, observations=None):
    indexed = {role: {} for role in scheduled.source.SERIES}
    for page in manifest["pages"]:
        role = page["name"].split("_")[0]
        if role not in indexed:
            continue
        for row in json.loads((tape / page["name"]).read_bytes())["data"]:
            stamp = int(row["fundingTime"] if role == "funding" else row[0])
            indexed[role][stamp] = row
    ids = []
    range_history = []
    for close in pd.date_range(first, last, freq="min"):
        path = owner.safe_path_v1(Path("observations") / f"{close.value}.json")
        if not path.exists():
            raise ValueError("ETH_SHADOW_ORIGINAL_MINUTE_MISSING")
        sample = read_v1(path)
        _check_sample_binding(sample, digest_v1(plan), close)
        minute = close.value // 1_000_000 - 60000
        for role, raw in sample["responses"].items():
            row = _session_row(role, json.loads(raw), close)
            key = minute
            if role == "funding":
                key = max((t for t in indexed[role] if t <= minute), default=None)
            if indexed[role].get(key) != row:
                raise ValueError("ETH_SHADOW_SESSION_AND_DELIVERY_DIFFER")
        sample_digest = digest_v1(sample)
        times = (sample_digest, sample["received"])
        if "range_capture" in plan:
            range_history.append(_range_bar(sample, close))
            captured = sample.get("captured_range")
            if (
                plan["range_capture"] != "minute_observer_v1"
                or not isinstance(captured, dict)
                or captured.get("detector_label")
                != _captured_range_label(range_history, plan["range_prefix_rule"])
                or not pd.Timestamp(sample["received"]) <= pd.Timestamp(captured.get("label_as_of"))
            ):
                raise ValueError("ETH_SHADOW_RANGE_CAPTURE_MISMATCH")
            times += (captured,)
        ids.append(sample_digest)
        if observations is not None:
            observations[close] = times
    return digest_v1(ids)


def _measure(owner, plan, tape, known):
    start, end, midnight = _check_window(plan)
    manifest, bars = scheduled.read_delivery(tape, digest_v1(plan), plan["revision"])
    if pd.Timestamp(manifest["run_created_at"]) != midnight or any(
        not midnight
        <= pd.Timestamp(p["requested"])
        <= pd.Timestamp(p["received"])
        <= pd.Timestamp(known)
        for p in manifest["pages"]
    ):
        raise ValueError("ETH_SHADOW_TAPE_CLOCK_MISMATCH")
    observations = {} if plan.get("schema") == DECISION_WINDOW_SCHEMA else None
    session_digest = _check_session(owner, plan, manifest, tape, start, end, observations)
    return _measure_profiles(plan, bars, start, end, manifest, session_digest, observations)


def _bind_decision_window(frame, wiring, observations, core_states, *, bar_accounting=None):
    decisions = {}
    if len(wiring.bar_outcomes) != len(frame):
        raise ValueError("ETH_SHADOW_INCOMPLETE_DECISION_WINDOW")
    if bar_accounting is not None:
        if bar_accounting not in ("engine_equity_step_v1", "engine_equity_step_v2"):
            raise ValueError("ETH_SHADOW_BAR_ACCOUNTING_VERSION")
        equity = wiring.backtest_result.equity_curve
        if not wiring.signals.index.equals(frame.index) or not equity.index.equals(
            frame.index.insert(0, frame.index[0])
        ):
            raise ValueError("ETH_SHADOW_BAR_ACCOUNTING_INDEX")
    for epoch, (close, bar) in enumerate(zip(frame.index, wiring.bar_outcomes)):
        evidence = bar.evidence
        if (
            bar.trading_epoch != epoch
            or pd.Timestamp(bar.context.decision_time) != close
            or evidence.instrument_id != scheduled.INSTRUMENT
            or evidence.decision_id in decisions
        ):
            raise ValueError("ETH_SHADOW_DECISION_BINDING")
        core = core_states.get(epoch)
        if (
            core
            and core["entry_exit"]
            and (
                core["entry_exit"]["policy_decision_id"] != evidence.entry_exit_policy_ref
                or bar.context.context_id != evidence.market_context_ref
            )
        ):
            raise ValueError("ETH_SHADOW_DECISION_POLICY_MISMATCH")
        sample_digest, received = observations[close][:2]
        decisions[evidence.decision_id] = dict(
            decision_as_of=close.isoformat(),
            received=received,
            observation_digest=sample_digest,
            context_id=bar.context.context_id,
            context_digest=bar.context.input_digest,
            mark_price=bar.context.mark_price,
            index_price=bar.context.index_price,
            evidence=asdict(evidence),
            core=core,
            full_observation_available=pd.Timestamp(received) <= close,
        )
        if bar_accounting is not None:
            # Element zero is initial capital. The last point includes the
            # engine's end-of-data finalization when applicable.
            decisions[evidence.decision_id]["modeled_bar_accounting"] = dict(
                equity_before=float(equity.iloc[epoch]),
                equity_after=float(equity.iloc[epoch + 1]),
                engine_signal=int(wiring.signals.iloc[epoch]),
                engine_signal_source=wiring.backtest_engine_signal_source,
                engine_signal_digest=wiring.backtest_engine_signal_digest,
                final_window_bar=epoch + 1 == len(frame),
            )
        if bar_accounting == "engine_equity_step_v2":
            decisions[evidence.decision_id]["signal_trace"] = dict(
                evidence_outcome=evidence.decision_outcome,
                mapped_evidence_signal=map_decision_evidence_to_position_signal_v1(evidence),
                replay_position_signal=bar.position_signal,
                replay_pass=bar.replay_pass,
                replay_fail_reasons=list(bar.fail_reasons),
            )
    return decisions


def _range_prefix_observations(frame, observations, rule):
    """Reconstruct detector output using only complete samples received by each cutoff."""
    if rule != _range_probe_rule():
        raise ValueError("ETH_SHADOW_RANGE_RULE_MISMATCH")
    detector = detectors.RangeCompressionRegimeDetector(RegimeDetectorConfig(**rule["config"]))
    # Session validation bounds every receipt to its own minute, so all earlier
    # bars in this contiguous window are available at the next minute close.
    results = {}
    for i, cutoff in enumerate(frame.index):
        received = observations[cutoff][1]
        if not cutoff <= pd.Timestamp(received) < cutoff + MINUTE:
            raise ValueError("ETH_SHADOW_RANGE_SAMPLE_TIME")
        prefix = i + int(pd.Timestamp(received) <= cutoff)
        label = "unknown"
        if prefix >= detector.config.min_history_bars:
            label = str(detector.detect_regimes(frame.iloc[:prefix]).iloc[-1])
        last = frame.index[prefix - 1] if prefix else None
        results[cutoff] = dict(
            detector_label=label,
            input_count=prefix,
            last_input_close=last.isoformat() if last is not None else None,
            last_input_digest=observations[last][0] if last is not None else None,
            inputs_available_at=observations[last][1] if last is not None else None,
            evidence_kind="RECONSTRUCTED_FROM_AVAILABLE_INPUTS",
        )
        if len(observations[cutoff]) == 3:
            # Join the newest eligible observer result, even if a newer bar
            # has arrived but its detector calculation is still pending.
            for stamp in reversed(frame.index[:prefix]):
                digest, _, captured = observations[stamp]
                if pd.Timestamp(captured["label_as_of"]) <= cutoff:
                    results[cutoff]["captured_range"] = dict(
                        **captured, source_close=stamp.isoformat(), observation_digest=digest
                    )
                    break
    return results


def _confirmed_price_path(bar, assessment, frame, observations):
    epoch = bar["trading_epoch"]
    cutoff = frame.index[epoch]
    material = bar["agreement_material"]
    if material is not None and (
        material.trading_epoch != epoch or material.instrument_id != bar["instrument_id"]
    ):
        raise ValueError("ETH_SHADOW_DIRECTIONAL_MATERIAL_BINDING")
    direction = resolve_agreement_bound_directional_cycle_v1(material)
    previous = None
    if epoch:
        previous_close = frame.index[epoch - 1]
        previous = dict(
            close=previous_close.isoformat(),
            mark_price=float(frame.iloc[epoch - 1]["mark_price"]),
            observation_digest=observations[previous_close][0],
            received=observations[previous_close][1],
        )
    return dict(
        assessment_id=assessment.assessment_id,
        assessment_digest=assessment.semantic_digest,
        decision_as_of=cutoff.isoformat(),
        previous_window_observation=previous,
        mark_price=float(bar["intermediate"].market_context.mark_price),
        observation_digest=observations[cutoff][0],
        received=observations[cutoff][1],
        price_path=list(bar["price_path"]),
        path_source="strategy_projection"
        if direction is not None
        else "unbound_strategy_direction",
        strategy_direction=direction,
        agreement_material_digest=material.material_digest if material else None,
        signal_strength=assessment.signal_strength,
        assessment_reason_codes=list(assessment.reason_codes),
    )


def _measure_profiles(plan, bars, start, end, manifest, session_digest, observations=None):
    frame = bars.loc[start:end].copy()
    if not frame.index.equals(pd.date_range(start, end, freq="min")):
        raise ValueError("ETH_SHADOW_TAPE_WINDOW_MISMATCH")
    frame["bar_interval"] = "1min"
    measured = {}
    for role, profile in plan["profiles"].items():
        cfg = profile["config"]
        core_states = {}

        def observe(**bar):
            core = bar["intermediate"]
            if core is not None:
                core_states[bar["trading_epoch"]] = {
                    "scope_event": asdict(core.scope_event) if core.scope_event else None,
                    "state_switch": asdict(core.state_switch) if core.state_switch else None,
                    "entry_exit": asdict(core.entry_exit_decision)
                    if core.entry_exit_decision
                    else None,
                    "composition": asdict(core.composition_result)
                    if core.composition_result
                    else None,
                }

                if "directional_inputs" in plan:
                    if plan["directional_inputs"] != "assessment_price_path_v1":
                        raise ValueError("ETH_SHADOW_DIRECTIONAL_INPUT_VERSION")
                    for assessment in (core.bull_assessment, core.bear_assessment):
                        if assessment is not None and assessment.status.value == "confirmed":
                            core_states[bar["trading_epoch"]]["confirmed_price_path"] = (
                                _confirmed_price_path(bar, assessment, frame, observations)
                            )

        collect = observations is not None and role == "candidate"
        wiring = run_mv2_research_backtest_wiring_v1(
            frame.copy(deep=True),
            observational_bar_hook=observe if collect else None,
            strategy_id="ma_crossover",
            cfg=cfg,
            instrument_id=scheduled.INSTRUMENT,
            step29l_instrument_admission_mode=profile["admission"],
            profile_binding=load_profile_binding_from_cfg(cfg),
        )
        equity = wiring.backtest_result.equity_curve
        if (
            not equity.index.equals(frame.index.insert(0, frame.index[0]))
            or equity.iloc[0] != profile["initial"]
            or not all(math.isfinite(x) and x > 0 for x in equity)
            or wiring.strategy_signal_provenance.to_dict()["effective_strategy_params"]
            != profile["parameters"]
            or wiring.effective_cost_config.config_digest != profile["cost"]
        ):
            raise ValueError("ETH_SHADOW_MODEL_MISMATCH")
        trades = wiring.backtest_result.trades
        measured[role] = dict(
            packet=profile["packet"],
            experiment=profile["experiment"],
            equity_digest=digest_v1(list(map(float, equity))),
            trades=0 if trades is None else len(trades),
            net_return=float((equity.iloc[-1] - equity.iloc[0]) / profile["initial"]),
        )
        if collect:
            measured[role]["decisions"] = _bind_decision_window(
                frame, wiring, observations, core_states, bar_accounting=plan.get("bar_accounting")
            )
            if "range_prefix_rule" in plan:
                prefixes = _range_prefix_observations(
                    frame, observations, plan["range_prefix_rule"]
                )
                for row in measured[role]["decisions"].values():
                    row["range_prefix"] = prefixes[pd.Timestamp(row["decision_as_of"])]
            measured[role]["memory_digest"] = profile["memory"]
    return dict(
        plan=digest_v1(plan), tape=digest_v1(manifest), session=session_digest, profiles=measured
    )


def capture_v1(loc):
    ws, plan, _ = _open(loc)
    with ws.lease_v1():
        path = ws.safe_path_v1("receipt.json")
        owner = _owner(loc.original_run, loc.root)
        sealed = owner.safe_path_v1("receipt.json")
        if sealed.exists():
            receipt = read_v1(sealed)
            publish_v1(path, receipt)
            return receipt
        _, _, midnight = _check_window(plan)
        if pd.Timestamp(_now()) < midnight:
            raise ValueError("ETH_SHADOW_WINDOW_NOT_CLOSED")
        tape = owner.safe_path_v1("public-market-pages")
        if not tape.exists():
            with tempfile.TemporaryDirectory(dir=owner.root) as tmp:
                staged = Path(tmp) / "pages"
                scheduled.source.collect(
                    staged,
                    run_id=loc.plan_digest,
                    revision=plan["revision"],
                    run_created_at=midnight.isoformat(),
                )
                scheduled.read_delivery(staged, loc.plan_digest, plan["revision"])
                staged.rename(tape)
        measured = _measure(owner, plan, tape, _now())
        receipt = dict(measured, known_at=_now())
        publish_v1(sealed, receipt)
        publish_v1(path, receipt)
        return read_v1(path)


def _github_measure(loc, plan, owner):
    from src.experiments.eth_github_daily_receipt_v1 import read_revision

    pair = read_v1(owner.safe_path_v1("github-artifact-pair.json"))
    binding = read_v1(owner.safe_path_v1("github-plan.json"))
    if (
        pair["plan"] != loc.plan_digest
        or binding["eth_plan"] != loc.plan_digest
        or pair["github_plan"] != digest_v1(binding)
        or pair["minute_run"] != binding["minute_run_id"]
        or pd.Timestamp(pair["available_after"]) > pd.Timestamp(_now())
    ):
        raise ValueError("ETH_GITHUB_PLAN_BINDING")
    evidence = EvaluationReceiptArchiveV1(owner.safe_path_v1("github-sources") / digest_v1(pair))
    tape = evidence.safe_path_v1("daily")
    manifest, bars = scheduled.read_delivery(
        tape, str(pair["daily_run"]), read_revision(binding, pair, owner)
    )
    first, last, _ = _check_window(plan)
    observations = {} if plan.get("schema") == DECISION_WINDOW_SCHEMA else None
    session = _check_session(
        EvaluationReceiptArchiveV1(evidence.safe_path_v1("samples")),
        plan,
        manifest,
        tape,
        first,
        last,
        observations,
    )
    if session != pair["session"] or digest_v1(manifest) != pair["day_digest"]:
        raise ValueError("ETH_GITHUB_MEASUREMENT_SOURCE")
    execution = None
    if "workflow_revision" in binding:
        execution = read_v1(evidence.safe_path_v1("samples/execution.json"))
        if (
            execution
            != dict(
                github_plan=digest_v1(binding),
                research_revision=plan["revision"],
                workflow_revision=binding["workflow_revision"],
            )
            or binding["revision"] != plan["revision"]
        ):
            raise ValueError("ETH_GITHUB_EXECUTION_BINDING")
    measured = _measure_profiles(plan, bars, first, last, manifest, session, observations)
    if execution is not None:
        measured["execution"] = execution
    if loc.original_pair_digest is not None:
        measured.update(plan_revision=plan["revision"], evaluator_revision=loc.evaluator_revision)
    return dict(measured, github_artifact_pair=digest_v1(pair))


def github_meta_v1(loc):
    ws, plan, _ = _open(loc)
    owner = _owner(loc.original_run, loc.root)
    with ws.lease_v1():
        pair = read_v1(owner.safe_path_v1("github-artifact-pair.json"))
        measured = _github_measure(loc, plan, owner)
        if loc.original_pair_digest is not None:
            publish_v1(ws.safe_path_v1("plan.json"), plan)
        path = ws.safe_path_v1("github-receipt.json")
        stamp = read_v1(path)["known_at"] if path.exists() else _now()
        publish_v1(ws.safe_path_v1("github-artifact-pair.json"), pair)
        publish_v1(path, dict(measured, known_at=stamp))
    return return_to_meta_v1(loc)


def _verified_gap(loc):
    ws, plan, units = _open(loc)
    github = type(loc) is GitHubResearchArchiveV1
    receipt_name = "github-receipt.json" if github else "receipt.json"
    receipt = read_v1(ws.safe_path_v1(receipt_name))
    owner = _owner(loc.original_run, loc.root)
    if github:
        pair = read_v1(owner.safe_path_v1("github-artifact-pair.json"))
        if pair != read_v1(ws.safe_path_v1("github-artifact-pair.json")) or pd.Timestamp(
            receipt["known_at"]
        ) < pd.Timestamp(pair["available_after"]):
            raise ValueError("ETH_GITHUB_RECEIPT_MISMATCH")
        measured = _github_measure(loc, plan, owner)
    else:
        sealed = owner.safe_path_v1("receipt.json")
        if not sealed.exists() or read_v1(sealed) != receipt:
            raise ValueError("ETH_SHADOW_UNVERIFIED_RECEIPT")
        measured = _measure(
            owner, plan, owner.safe_path_v1("public-market-pages"), receipt["known_at"]
        )
    # Replay evidence contains tuples; its persisted JSON representation contains arrays.
    expected = dict(measured, known_at=receipt["known_at"])
    if digest_v1(receipt) != digest_v1(expected) or pd.Timestamp(
        receipt["known_at"]
    ) > pd.Timestamp(_now()):
        raise ValueError("ETH_SHADOW_RECEIPT_MISMATCH")
    candidate = plan["profiles"]["candidate"]
    unit = units["candidate"]
    memory = unit.research_loop_record["experiment_record"]
    refs = [
        dict(kind="EXPERIMENT_RECORD", ref=candidate["experiment"], digest=candidate["memory"]),
        dict(kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF, ref="plan.json", digest=loc.plan_digest),
        dict(kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF, ref=receipt_name, digest=digest_v1(receipt)),
    ]
    if github:
        refs.append(
            dict(
                kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
                ref="github-artifact-pair.json",
                digest=digest_v1(pair),
            )
        )
    gap = sl.build_canonical_reality_gap_record_v1(
        sl.CanonicalRealityGapRecordRequestV1(
            experiment_identity=memory["experiment_identity"],
            experiment_id=candidate["experiment"],
            observed_surface="SHADOW",
            metric_definitions=METRIC,
            threshold_policy_digest=loc.plan_digest,
            evidence_refs=refs,
            created_at=receipt["known_at"],
            gap_dimensions=[
                sl.RealityGapDimensionV1(
                    "pnl",
                    candidate["expected"],
                    measured["profiles"]["candidate"]["net_return"],
                    plan["tolerance"],
                    "ratio",
                )
            ],
        )
    )
    return unit, gap


def require_verified_gap_v1(loc, record):
    if type(loc) not in (ShadowResearchArchiveV1, GitHubResearchArchiveV1):
        raise ValueError("ETH_SHADOW_ARCHIVE_REQUIRED")
    _, gap = _verified_gap(loc)
    if record["reality_gap_record_id"] != gap["reality_gap_record_id"]:
        raise ValueError("ETH_SHADOW_WRONG_GAP")


def _confirmed_decision_inputs(decisions):
    """Resolve the actual directional assessment, including decisions with no entry."""
    confirmed = {}
    for decision_id, row in decisions.items():
        evidence = row["evidence"]
        if evidence["decision_id"] != decision_id:
            raise ValueError("ETH_SHADOW_WRONG_CORE_DECISION")
        core = row["core"]
        if core is None or core["composition"] is None:
            continue
        composition = core["composition"]
        if composition["composition_id"] != evidence["composition_result_ref"]:
            raise ValueError("ETH_SHADOW_WRONG_COMPOSITION")
        for regime, side in (("bull", "long"), ("bear", "short")):
            field = f"{regime}_assessment_ref"
            ref = composition[field]
            if ref is None:
                if evidence[field]:
                    raise ValueError("ETH_SHADOW_MISSING_DIRECTIONAL_ASSESSMENT")
                continue
            if (
                ref["assessment_id"] != evidence[field]
                or ref["side"] != side
                or ref["trading_epoch"] != evidence["trading_epoch"]
            ):
                raise ValueError("ETH_SHADOW_WRONG_DIRECTIONAL_ASSESSMENT")
            if ref["status"] != "confirmed":
                continue
            if decision_id in confirmed:
                raise ValueError("ETH_SHADOW_AMBIGUOUS_DIRECTIONAL_ASSESSMENT")
            confirmed[decision_id] = dict(
                predicted_class=regime,
                assessment_id=ref["assessment_id"],
                assessment_digest=ref["semantic_digest"],
                decision_as_of=row["decision_as_of"],
                observation_digest=row["observation_digest"],
                received=row["received"],
                full_observation_available=row["full_observation_available"],
            )
            if "confirmed_price_path" in core:
                path = core["confirmed_price_path"]
                if (
                    path["assessment_id"] != ref["assessment_id"]
                    or path["assessment_digest"] != ref["semantic_digest"]
                    or path["decision_as_of"] != row["decision_as_of"]
                    or path["observation_digest"] != row["observation_digest"]
                    or path["mark_price"] != row["mark_price"]
                    or path["received"] != row["received"]
                ):
                    raise ValueError("ETH_SHADOW_WRONG_CONFIRMED_PRICE_PATH")
                confirmed[decision_id]["confirmed_price_path"] = path
            if "range_prefix" in row:
                confirmed[decision_id]["range_prefix"] = row["range_prefix"]
            if "modeled_bar_accounting" in row:
                confirmed[decision_id]["modeled_bar_accounting"] = row["modeled_bar_accounting"]
            if "signal_trace" in row:
                trace = dict(row["signal_trace"])
                policy = core["entry_exit"]
                if policy is not None:
                    if (
                        policy["composition_result_ref"] != composition["composition_id"]
                        or policy["policy_decision_id"] != evidence["entry_exit_policy_ref"]
                        or policy["trading_epoch"] != ref["trading_epoch"]
                        or policy["instrument_id"] != evidence["instrument_id"]
                    ):
                        raise ValueError("ETH_SHADOW_WRONG_SIGNAL_TRACE_POLICY")
                    trace.update(
                        composition_status=composition["composition_status"],
                        policy_id=policy["policy_decision_id"],
                        policy_outcome=policy["decision_outcome"],
                        previous_direction_state=policy["previous_direction_state"],
                        position_state=policy["position_state"],
                        selected_side=policy["selected_side"],
                        policy_reasons=policy["reason_codes"],
                    )
                confirmed[decision_id]["signal_trace"] = trace
    return confirmed


def _bind_following_window_marks(binding, decisions, intake_time):
    """Describe later measured evidence without selecting a target or inferring a regime."""
    ordered = sorted(decisions.items(), key=lambda item: pd.Timestamp(item[1]["decision_as_of"]))
    marks = []
    previous = None
    for decision_id, row in ordered:
        close = pd.Timestamp(row["decision_as_of"])
        received = pd.Timestamp(row["received"])
        if (previous is not None and close != previous + MINUTE) or not (
            close <= received < close + MINUTE and received <= pd.Timestamp(intake_time)
        ):
            raise ValueError("ETH_SHADOW_REFERENCE_MARK_WINDOW")
        previous = close
        marks.append(
            dict(
                decision_id=decision_id,
                bar_close=row["decision_as_of"],
                received=row["received"],
                observation_digest=row["observation_digest"],
                mark_price=row["mark_price"],
            )
        )
    for index, (decision_id, _) in enumerate(ordered):
        assessment = binding["confirmed_decision_inputs"].get(decision_id)
        if assessment is None:
            continue
        count = len(marks) - index - 1
        assessment["reference_evidence"] = dict(
            status="INSUFFICIENT_EVIDENCE",
            missing_evidence=list(binding["missing_evidence"]),
            following_mark_count=count,
            first_following_mark=marks[index + 1] if count else None,
            last_following_mark=marks[-1] if count else None,
        )


def _decision_only_sl08_intake(binding, gap, created_at, mapping_contract=None):
    memory_ref = {
        "kind": "EXPERIMENT_RECORD",
        "ref": binding["experiment_id"],
        "digest": binding["memory_digest"],
    }
    if memory_ref not in gap["evidence_refs"]:
        raise ValueError("ETH_SHADOW_WRONG_SL08_MEMORY")
    request = sl08.CanonicalRegimeAwareEvaluationRequestV1(
        experiment_identity=gap["experiment_identity"],
        experiment_id=binding["experiment_id"],
        created_at=created_at,
        evidence_refs=gap["evidence_refs"],
        mapping_contract=mapping_contract,
        regime_slices=(),
        core_logic_attribution=(),
        bull_bear_decision_quality=(),
    )
    try:
        sl08.build_canonical_regime_aware_evaluation_v1(request)
    except sl08.MissingRegimeEvaluationInputs as exc:
        intake = dict(
            schema="eth_research_sl08_intake_v1",
            owner=sl08.SCHEMA_VERSION,
            status="INSUFFICIENT_EVIDENCE",
            created_at=created_at,
            missing_inputs=list(exc.missing),
            missing_regime_families=list(sl08.REQUIRED_REGIME_FAMILIES),
            missing_attribution_stages=list(sl08.REQUIRED_ATTRIBUTION_STAGES),
            evidence_refs=[dict(ref) for ref in request.evidence_refs],
            decision_evidence=binding,
        )
        if exc.mapping_contract is not None:
            intake["mapping_contract"] = exc.mapping_contract
        return intake
    raise ValueError("ETH_SHADOW_UNEXPECTED_COMPLETE_SL08")


def verified_decision_binding(loc, gap, *, persist_intake=False, as_of=None):
    """Read the exact receipt that the Meta owner just replayed for this gap."""
    github = type(loc) is GitHubResearchArchiveV1
    ws = EvaluationReceiptArchiveV1(loc.result_root() if github else loc.root)
    name = "github-receipt.json" if github else "receipt.json"
    receipt = read_v1(ws.safe_path_v1(name))
    receipt_digest = digest_v1(receipt)
    candidate = receipt["profiles"]["candidate"]
    if (
        receipt["plan"] != loc.plan_digest
        or candidate["experiment"] != gap["experiment_id"]
        or dict(kind="STORE_RELATIVE", ref=name, digest=receipt_digest) not in gap["evidence_refs"]
    ):
        raise ValueError("ETH_SHADOW_WRONG_DECISION_RECEIPT")
    decisions = candidate.get("decisions")
    if decisions is None:
        return None
    binding = dict(
        experiment_id=candidate["experiment"],
        memory_digest=candidate["memory_digest"],
        plan_digest=loc.plan_digest,
        receipt_ref=name,
        receipt_digest=receipt_digest,
        gap_id=gap["reality_gap_record_id"],
        decision_count=len(decisions),
        confirmed_decision_inputs=_confirmed_decision_inputs(decisions),
        full_observation_late_count=sum(
            not row["full_observation_available"] for row in decisions.values()
        ),
        missing_evidence=["independent_regime_reference", "timing_horizon"],
        timing_quality=None,
    )
    ref = f"sl08/{gap['reality_gap_record_id']}/intake.json"
    path = ws.safe_path_v1(ref)
    if persist_intake or path.exists():
        saved = read_v1(path) if path.exists() else None
        stamp = saved["created_at"] if saved is not None else _now()
        if (
            not pd.Timestamp(gap["created_at"])
            <= pd.Timestamp(stamp)
            <= pd.Timestamp(as_of or _now())
        ):
            raise ValueError("ETH_SHADOW_SL08_INTAKE_TIME")
        plan = read_v1(EvaluationReceiptArchiveV1(loc.root).safe_path_v1("plan.json"))
        if digest_v1(plan) != loc.plan_digest:
            raise ValueError("ETH_SHADOW_SL08_PLAN_MISMATCH")
        mapping = None
        if "sl08_mapping_contract" in plan:
            mapping = _window_regime_contract()
            if digest_v1(plan["sl08_mapping_contract"]) != digest_v1(asdict(mapping)):
                raise ValueError("ETH_SHADOW_SL08_MAPPING_MISMATCH")
        if "sl08_reference_inventory" in plan:
            if plan["sl08_reference_inventory"] != "window_marks_only_v1":
                raise ValueError("ETH_SHADOW_REFERENCE_INVENTORY_VERSION")
            _bind_following_window_marks(binding, decisions, stamp)
        intake = _decision_only_sl08_intake(binding, gap, stamp, mapping)
        if persist_intake:
            publish_v1(path, intake)
        stored = read_v1(path)
        if stored != intake:
            raise ValueError("ETH_SHADOW_WRONG_SL08_INTAKE")
        binding["sl08_intake"] = dict(
            ref=ref,
            digest=digest_v1(stored),
            status=stored["status"],
            missing_inputs=stored["missing_inputs"],
        )
    return binding


def return_to_meta_v1(loc):
    from src.experiments.canonical_meta_learning_v1 import canonical_meta_learning_policy_v1
    from src.experiments.canonical_research_result_to_meta_input_v1 import (
        build_meta_learning_from_research_results_v1,
    )

    unit, gap = _verified_gap(loc)
    ws = EvaluationReceiptArchiveV1(
        loc.result_root() if type(loc) is GitHubResearchArchiveV1 else loc.root
    )
    with ws.lease_v1():
        store = CanonicalRealityGapStoreV1(ws.safe_path_v1("gaps"))
        gap = store.get(store.append(gap)["reality_gap_record_id"])
        failure = persist_gap_failure_v1(
            ws.root, unit.research_loop_record, gap, gap["evidence_refs"], gap["created_at"]
        )
        failures = (
            (CanonicalFailureMemoryStoreV1(ws.safe_path_v1("failures")).get(failure),)
            if failure
            else ()
        )
        verified_decision_binding(loc, gap, persist_intake=True)
        github = type(loc) is GitHubResearchArchiveV1
        path = ws.safe_path_v1("github-meta.json") if github else None
        stamp = (
            read_v1(path)["meta_learning_record"]["created_at"]
            if github and path.exists()
            else _now()
        )
        result = build_meta_learning_from_research_results_v1(
            [replace(unit, late_gaps=(gap,), late_failures=failures)],
            created_at=stamp,
            policy=canonical_meta_learning_policy_v1(),
            shadow_research_archive=loc,
        )
        if github:
            publish_v1(path, dict(result))
        return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("register", "observe", "capture", "meta", "mark-entry"))
    cli.add_argument("--run", type=Path, required=True)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--experiment-id")
    cli.add_argument("--start", help="First minute close, UTC")
    cli.add_argument("--tolerance", type=float, help="Absolute net return fraction")
    cli.add_argument("--plan-digest")
    args = cli.parse_args()
    if args.action == "mark-entry":
        from src.experiments.eth_research_mark_entry_v1 import replay_eth_mark_entry_v1

        if not args.experiment_id:
            cli.error("mark-entry requires --experiment-id")
        packet = read_v1(args.run / "entry-mark-events.json")
        receipt = replay_eth_mark_entry_v1(packet, experiment_id=args.experiment_id)
        path = args.root / "mark-entries" / (receipt["source_digest"] + ".json")
        publish_v1(path, receipt)
        print(path)
    elif args.action == "register":
        if not args.start or args.tolerance is None or not args.experiment_id:
            cli.error("register requires --start, --tolerance and --experiment-id")
        print(register_v1(args.run, args.root, args.experiment_id, args.start, args.tolerance))
    else:
        if not args.plan_digest:
            cli.error("capture and meta require --plan-digest")
        loc = ShadowResearchArchiveV1(args.run, args.root, args.plan_digest)
        action = {"observe": observe_minute_v1, "capture": capture_v1, "meta": return_to_meta_v1}[
            args.action
        ]
        print(json.dumps(dict(action(loc))))
