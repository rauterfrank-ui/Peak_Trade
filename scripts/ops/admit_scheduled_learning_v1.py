"""Consume confirmed scheduled sessions in a separate offline process. No archive import CLI."""

from scripts.ops.autonomy_control_v1.steuerung import consumer_revision, replay_point
import argparse
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time

from scripts.ops import paper_episode_learning_handoff_v1 as paper
from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops import shadow_ddo_learning_handoff_v1 as shadow
from scripts.ops.capture_offline_learning_mark_window_v1 import capture_public_mark_window_v1
from scripts.ops.run_i17_shadow_learning_companion_v1 import _MAX_END_AGE_SECONDS
from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    _shadow_outcome_receipt,
)
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.scheduled_test_slots_v1.__main__ import checked_run, github
from scripts.ops.scheduled_test_slots_v1.journal import require, SURFACES
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from src.experiments.canonical_optimization_universe_learning_input_v1 import (
    CanonicalOptimizationUniverseLearningInputRequestV1,
    STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT,
    validate_canonical_optimization_universe_learning_input_v1,
)
from src.learning.deterministic_decision_outcome_v0 import (
    self_learning_provenance_eligibility_v1 as gate,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
    exclusive_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_observation_scope_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

BASE = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1"
STORE = BASE.parent / "scheduled-learning-v1"
APPROVAL = host.LocalApproval("Codex", "Frank")


_research_copy = ContextVar("scheduled_research_copy", default=None)


def _research_paths():
    return _research_copy.get() or (BASE, STORE)


def _stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None, "UTC_REQUIRED")
    return dt.timestamp()


def _case_path(run, slot, item):
    base, store = _research_paths()
    key = item["review_key"]
    require(re.fullmatch("[0-9a-f]{64}", key) and slot in SURFACES, "INVALID_MEASUREMENT")
    root = store / run.session(slot) / key
    require(root.resolve() == root and not root.is_relative_to(base), "UNBOUND_LEARNING_ROOT")
    require_nonlive_write_paths_v1(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def _binding(run, slot, row, evidence, root):
    base, _ = _research_paths()
    parent = base / "inputs" / str(run.id)
    generation = review._read(parent / "generation.json")
    require(
        generation["identity"] == run.identity()
        and re.fullmatch("capture-[0-9a-f]{32}", generation["folder"])
        and type(generation["round"]) is int,
        "GENERATION_CHANGED",
    )
    inventory = review._read(
        parent / generation["folder"] / f"universe-acquisition-{generation['round']}.json"
    )
    matches = [m for m in inventory["instruments_payload"]["data"] if m["instId"] == row["native"]]
    venue = review._read(evidence / "venue_instrument_binding.json")
    require(
        len(matches) == 1
        and venue["venue"] == "OKX"
        and venue["lane_id"] == f"LANE_{slot}"
        and venue["venue_instrument_id"] == row["native"]
        and venue["canonical_instrument_id"] == row["instrument"]
        and venue["mapping_digest"] == row["mapping_digest"]
        and venue["n5_assignment"]["selection_digest"] == row["observed_selection"],
        "O4_MAPPING_CHANGED",
    )
    data = json.dumps(
        dict(venue, native_instrument_id=row["native"], instrument_metadata=matches[0]),
        sort_keys=True,
        allow_nan=False,
    ).encode()
    path = root / "binding.json"
    if not path.exists():
        durable_bytes_v1(path, data)
    require(review._regular(path).read_bytes() == data, "O4_BINDING_CHANGED")
    return path, sha256(data).hexdigest()


@accounting_decimal_context_v1()
def _shadow(run, slot, row, session, root):
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    evidence = shadow_evidence(session, slot, manifest_digest=row["manifest_digest"])
    archive = root / "o4"
    end = _stamp(row["measurement_end"])
    require(
        end <= time.time() and (archive.exists() or time.time() <= end + _MAX_END_AGE_SECONDS),
        "O4_OUTSIDE_CAPTURE_WINDOW",
    )
    path, digest = _binding(run, slot, row, evidence, root)
    require(archive.resolve() == archive, "O4_REDIRECTED")
    capture = capture_public_mark_window_v1(
        output=archive,
        start_utc=row["measurement_start"],
        hours=2,
        binding_path=path,
        binding_sha256=digest,
        repository_sha=run.sha,
    )
    require(
        end <= _stamp(capture["available_at_utc"]) <= min(time.time(), end + _MAX_END_AGE_SECONDS),
        "O4_AVAILABILITY_MISMATCH",
    )
    receipt_path = root / "outcome.json"
    receipt = _shadow_outcome_receipt(
        argparse.Namespace(
            evidence_root=evidence,
            o4_mark_archive=archive,
            decision_event_ref=row["decision_ref"],
            n_bars=2,
            max_end_age_seconds=_MAX_END_AGE_SECONDS,
            evaluated_at_utc=capture["available_at_utc"],
            verify_outcome_receipt=receipt_path if receipt_path.exists() else None,
            outcome_receipt_out=receipt_path,
        )
    )
    selected = receipt["shadow_decision"]
    market = receipt["market_observation"]
    request = market["request"]
    require(
        selected["decision_event_ref"] == row["decision_ref"]
        and selected["shadow_manifest_sha256"] == row["manifest_digest"]
        and selected["session_id"] == run.session(slot)
        and selected["repository_sha"] == run.sha
        and selected["decision_semantic_digest"] == row["decision_digest"]
        and selected["decision_input_digest"] == row["input_digest"]
        and request["n_bars"] == 2
        and request["horizon_start_time_utc"] == row["measurement_start"]
        and request["max_end_age_seconds"] == _MAX_END_AGE_SECONDS
        and market["evaluated_at_utc"] == capture["available_at_utc"],
        "O4_RECEIPT_CHANGED",
    )
    records, decision, fixture = shadow._original_records(evidence, selected)
    require(not fixture, "FIXTURE_EXCLUDED")
    bundle, *_ = shadow._evaluate(receipt, records, trading_epoch=decision.trading_epoch)
    source = (evidence, archive, receipt_path, root / "ledger", row["review_key"])

    def handoff():
        args = dict(
            evidence_root=evidence,
            o4_mark_archive=archive,
            outcome_receipt=receipt_path,
            root=root / "ledger",
            cycle_key=row["review_key"],
        )
        result = shadow.shadow_ddo_learning_handoff_v1(**args)
        require(
            shadow.shadow_ddo_learning_handoff_v1(**args, expected_digest=result["handoff_digest"])
            == result,
            "SHADOW_READBACK_CHANGED",
        )
        return result

    return bundle["outcome"], receipt["exact_content_digest"], source, handoff


@accounting_decimal_context_v1()
def read_offline_paper_comparison_v1(folder, result_key, *, tape, plan, development, version):
    """Cold research read. No scheduler queue, permit, or training intake."""
    from scripts.ops.offline_paper_cycle_v1 import read_cycle, checked, digest

    report, events = read_cycle(folder, result_key)
    session = checked(folder / "session.json", report["session"])
    require(
        session["authority"] == report["authority"] == "NONE"
        and session["plan"] == plan
        and session["development"] == development
        and session["model"] == version
        and session["tape"] == tape
        and digest([session["session"], [row["point"] for row in events]]) == tape,
        "PAPER_COMPARISON_INCOMPLETE_OR_CHANGED",
    )
    return report["feedback"]


def _paper(run, slot, row, item, session, root):
    lane = f"LANE_{slot}"
    m = review.read_paper_episode_outcome_v1(
        session, item["episode"], expected_lane_id=lane, include_decision_evidence=True
    )
    require(
        m["outcome_digest"] == item["digest"]
        and m["session_id"] == run.session(slot)
        and m["repository_sha"] == run.sha
        and m["currency"] == item["currency"]
        and m["fill_bindings"][0]["decision_id"] == item["opening_decision"]
        and _stamp(item["close_at"]) <= time.time(),
        "PAPER_SOURCE_CHANGED",
    )
    _, bundle, _ = paper._evaluation(m)
    source = (session, item["episode"], root / "ledger", lane)

    def check(actual):
        require(actual == m, "PAPER_ARCHIVE_CHANGED")

    def handoff():
        args = dict(
            archive_root=session,
            episode_id=item["episode"],
            output_root=root / "ledger",
            expected_lane_id=lane,
            require_measurement=check,
        )
        result = paper.paper_episode_learning_handoff_v1(**args)
        require(
            paper.paper_episode_learning_handoff_v1(**args, verify=True) == result,
            "PAPER_READBACK_CHANGED",
        )
        return result

    return bundle["outcome"], m["outcome_digest"], source, handoff


@accounting_decimal_context_v1()
def _consume(run, slot, row, item, root, prepared, *, research=False, lease=None, candidate=None):
    require(candidate is None or research, "SHADOW_RESEARCH_REQUIRED")
    if research and lease is None:
        with ExitStack() as owner:
            owner.enter_context(exclusive_v1(root / ".lock"))
            return _consume(
                run,
                slot,
                row,
                item,
                root,
                prepared,
                research=True,
                lease=owner,
                candidate=candidate,
            )
    outcome, digest, source, handoff = prepared
    p = outcome["outcome_evidence_provenance"]
    ref = item["opening_decision"] if slot in (2, 5) else row["decision_ref"]
    require(
        p["lineage_digest"] == digest
        and p["instrument_id"] == row["instrument"]
        and p["venue_native_id"] == row["native"]
        and p["decision_event_ref"] == ref
        and p["evaluation_horizon"] == row["horizon"]
        and p["outcome_scalar_kind"] == (row["metric"] if slot in (2, 5) else "LOG_RETURN")
        and p["decision_timestamp_utc"] == item["decision_at"]
        and _stamp(p["evaluation_timestamp_utc"]) <= time.time(),
        "UNBOUND_LEARNING_MEASUREMENT",
    )
    case = gate._ScheduledCase(
        SURFACES[slot],
        source,
        p["provenance_digest"],
        ref,
        outcome["code_sha"],
        outcome["config_hash"],
    )
    binding = dict(
        run=run.identity(),
        slot=slot,
        surface=case.surface,
        session=run.session(slot),
        review_key=item["review_key"],
        source_digest=digest,
        decision=ref,
        provenance=case.provenance_digest,
        authority="NONE",
        instrument=row["instrument"],
        native=row["native"],
        initial_selection=row["initial_selection"],
        measurement={
            k: v
            for k, v in item.items()
            if k not in ("known_at", "job_state", "policy", "admitted", "status")
        },
        observed_at=p["evaluation_timestamp_utc"],
    )
    pin = root / "first-observed.json"
    known = (
        read_v1(pin)["known_at"]
        if pin.exists()
        else datetime.fromtimestamp(time.time(), timezone.utc).isoformat()
    )
    require(_stamp(binding["observed_at"]) <= _stamp(known) <= time.time(), "KNOWN_TIME_MISMATCH")
    binding["known_at"] = known
    publish_v1(pin, binding)
    token = gate._scheduled_case.set(case)
    try:
        gate.require_self_learning_provenance_eligibility_v1(outcome)
        result = handoff()
        evidence = result["learning_evidence"]
        require(
            evidence["outcome_evidence_provenance"] == p and evidence["decision_event_ref"] == ref,
            "LEARNING_EXPORT_CHANGED",
        )
        admission = dict(
            validate_canonical_optimization_universe_learning_input_v1(
                CanonicalOptimizationUniverseLearningInputRequestV1(learning_evidence=evidence)
            )
        )
        require(
            admission["status"] == STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
            and admission["learning_evidence_digest"] == evidence["content_hash"],
            "OPTIMIZATION_REJECTED",
        )
    finally:
        gate._scheduled_case.reset(token)
    packet = dict(
        schema="scheduled_offline_learning.v1",
        binding=binding,
        learning_evidence=evidence,
        optimization_admission=admission,
        authority="NONE",
    )
    if research:
        from scripts.ops.scheduled_learning_research_v1 import continue_admission

        with replay_point("admission_readback"):
            require(
                read_v1(review._regular(root / "admitted.json")) == packet,
                "RESEARCH_ADMISSION_CHANGED",
            )
        from src.backtest.mv2_research_wiring_v1 import _scheduled_research_binding

        token = gate._scheduled_case.set(case)
        selected = _scheduled_research_binding.set((p["instrument_id"], evidence["content_hash"]))
        try:
            with exclusive_v1(root / ".research.lock"):
                if candidate is not None:
                    return continue_admission(
                        run,
                        root,
                        packet,
                        result,
                        lease=lease,
                        shadow_event={"candidate": candidate},
                    )
                return continue_admission(run, root, packet, result, lease=lease)
        finally:
            _scheduled_research_binding.reset(selected)
            gate._scheduled_case.reset(token)
    publish_v1(root / "admitted.json", packet)
    with replay_point("admission_readback"):
        require(read_v1(root / "admitted.json") == packet, "ADMISSION_READBACK_CHANGED")
    if slot in (1, 4) and _research_copy.get() is not None:
        from src.experiments import scheduled_core_learning_v1 as core

        history = core._day_history.get()
        if history is not None:
            with exclusive_v1(root / ".research.lock"):
                history.protect(run, root, packet, case)
    return dict(
        status="ADMITTED_OFFLINE_ONLY",
        review_key=item["review_key"],
        known_at=known,
        evidence_digest=evidence["content_hash"],
    )


def _handoff_guard(ticket):
    base, store = _research_paths()
    from dataclasses import replace
    from src.learning import stunde_null_handoff_v1 as bridge

    def stop():
        for path in (base, store):
            if (
                path.resolve() != path
                or not path.is_dir()
                or path.is_relative_to(Path.home() / ".local/state/peak_trade")
                or (path / "PAUSE").exists()
                or (path / "PAUSE").is_symlink()
            ):
                return True
        return ticket["handoff"].veto()

    guarded = replace(ticket["handoff"], veto=stop)
    bridge._guard(guarded)
    return guarded


def _handoff_step(run, slot, row, item, root, prepared, lease, ticket):
    from src.learning import stunde_null_handoff_v1 as bridge

    handoff = _handoff_guard(ticket)
    binding = read_v1(review._regular(root / "admitted.json"))["binding"]
    require(
        binding["review_key"] == item["review_key"]
        and binding["slot"] == slot
        and binding["session"] == run.session(slot)
        and binding["native"] == row["native"]
        and binding["instrument"] == row["instrument"],
        "HANDOFF_CASE",
    )
    results = []

    def submit(event):
        bridge._guard(handoff)
        require(not results, "HANDOFF_DUPLICATE")
        result = _consume(
            run, slot, row, item, root, prepared, research=True, lease=lease, candidate=event
        )
        results.append(result)
        return result["research_decision"]["candidate_shadow"]

    state = bridge.scheduled(run, root, submit, **dict(ticket, handoff=handoff))
    bridge._guard(handoff)
    if not results:
        # No admission event is needed to wait or collect the second tape.
        return dict(status="OFFLINE_HANDOFF", research_decision=dict(candidate_handoff=state))
    results[0]["research_decision"]["candidate_handoff"] = state
    return results[0]


def drive_offline_candidate(run, slot, row, ticket, *, wait):
    """Drive exactly one prepared offline copy. No service or CLI entry point."""
    from src.learning import stunde_null_handoff_v1 as bridge

    handoff = _handoff_guard(ticket)
    require(slot in (1, 2, 4, 5), "HANDOFF_SLOT")
    (item,) = row["episodes"] if slot in (2, 5) else [row]
    while True:
        (result,) = _slot(run, slot, row, research=True, handoffs={item["review_key"]: ticket})
        state = result.get("research_decision", {}).get("candidate_handoff")
        if not state or not bridge._continue(handoff, state, wait):
            return result


def _slot(run, slot, row, *, research=False, handoffs=None, capture_only=False):
    base, store = _research_paths()
    if capture_only:
        require(
            _research_copy.get() is not None
            and not research
            and handoffs is None
            and slot in (1, 4)
            and row["status"] == "O4_DUE_UNVERIFIED",
            "OFFLINE_SHADOW_ONLY",
        )
    if handoffs is not None:
        require(research and len(handoffs) == 1 and slot in (1, 2, 4, 5), "HANDOFF_RESEARCH_ONLY")
        _handoff_guard(next(iter(handoffs.values())))
    if row["status"] not in ("O4_PENDING", "O4_DUE_UNVERIFIED", "CLOSED_EPISODES_FOR_REVIEW"):
        return [dict(status=row["status"], reason=row.get("reason"))]
    require(
        row["session"] == run.session(slot)
        and row["surface"] == SURFACES[slot]
        and row["job_state"] in ("RETURNED", "RECONCILED")
        and row["policy"] == gate.TEST_SOURCE_EXCLUDED,
        "SOURCE_SCOPE_CHANGED",
    )
    session = base / "receiver" / run.session(slot)
    results = []
    for item in row["episodes"] if slot in (2, 5) else [row]:
        try:
            if research:
                key = item["review_key"]
                require(handoffs is None or key in handoffs, "HANDOFF_KEY")
                require(re.fullmatch("[0-9a-f]{64}", key), "INVALID_MEASUREMENT")
                original = store / run.session(slot) / key
                require(original.resolve() == original, "UNBOUND_LEARNING_ROOT")
                if not (original / "admitted.json").exists():
                    results.append(dict(status="WAITING_FOR_ADMISSION"))
                    continue
                review._regular(original / "admitted.json")
                review._regular(original / "first-observed.json")
                require((original / "ledger").is_dir(), "MISSING_ADMITTED_LEDGER")
                if slot in (1, 4):
                    for name in ("binding.json", "window.json", "outcome.json"):
                        review._regular(original / name)
                    require((original / "o4").is_dir(), "MISSING_ADMITTED_MARKS")
            root = _case_path(run, slot, item)
            profile = session / "LANE_1/slot.json" if slot == 1 else session / "slot-gebunden.json"
            scope = ranked_shadow_observation_scope_v1(profile) if slot in (1, 4) else nullcontext()
            with ExitStack() as lease, scope as bound:
                lease.enter_context(exclusive_v1(root / ".lock"))
                if slot in (1, 4):
                    require(
                        bound
                        and bound.session == run.session(slot)
                        and bound.instrument.native_id == row["native"]
                        and bound.instrument.lane_id == f"LANE_{slot}",
                        "SHADOW_SCOPE_CHANGED",
                    )
                    publish_v1(
                        root / "window.json",
                        dict(
                            run=run.identity(),
                            slot=slot,
                            decision=row["decision_ref"],
                            manifest=row["manifest_digest"],
                            start=row["measurement_start"],
                            end=row["measurement_end"],
                        ),
                    )
                    if row["status"] == "O4_PENDING":
                        results.append(dict(status="O4_PENDING", due=row["measurement_end"]))
                        continue
                    prepared = _shadow(run, slot, row, session, root)
                    if capture_only:
                        # Keep the original in time. No ledger handoff or admission here.
                        results.append(dict(status="O4_ARCHIVED", receipt=prepared[1]))
                        continue
                else:
                    prepared = _paper(run, slot, row, item, session, root)
                if handoffs is not None:
                    results.append(
                        _handoff_step(run, slot, row, item, root, prepared, lease, handoffs[key])
                    )
                else:
                    results.append(
                        _consume(
                            run, slot, row, item, root, prepared, research=research, lease=lease
                        )
                    )
        except Exception as exc:
            if research:
                from src.experiments import scheduled_research_family_v1 as family

                if isinstance(exc, family.StudyIssue) and family._active.get() is not None:
                    raise
            results.append(dict(status="BLOCKED", reason=host.reason(exc)))
    return results


def _review_origin(work, run, sample):
    from scripts.ops.autonomy_control_v1.steuerung import verified_origin
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    origin = sample["scope"]["git_sha"]
    reader = verified_origin(BASE, run, origin)
    if reader == origin == run.sha:
        return True
    packet = read_v1(review._regular(work.parent / "admitted.json"))
    job = read_v1(review._regular(work / "jobs" / (sample["learning_digest"] + ".json")))
    require(
        job["code_sha"] == origin
        and job["authority"] == "NONE"
        and job["source"]["run"] == run.identity()
        and job["source"]["admission"] == digest_v1(packet)
        and job["core_observation"]["experiment_id"] == sample["experiment"],
        "RESEARCH_ORIGIN_CHANGED",
    )
    if reader != origin:
        resume = read_v1(review._regular(work / "resumptions" / (reader + ".json")))
        require(
            resume
            == dict(experiment=origin, executor=reader, job=digest_v1(job), authority="NONE"),
            "RESEARCH_RESUME_CHANGED",
        )
    return True


def _original_review(run, slot, item, result):
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
    from scripts.ops import scheduled_shadow_forecast_v1 as forecasts
    from src.experiments import scheduled_shadow_original_v1 as audit
    from src.experiments.scheduled_learning_continuation_v1 import _sample

    # A frozen dispatch still needs its original archive. Do not cache a
    # finished study if identity or archive verification fails before settlement.
    if item.get("forecast", {}).get("status") == "FROZEN":
        result["original_review_pending"] = True
    require(not (STORE / "PAUSE").exists() and not (STORE / "PAUSE").is_symlink(), "PAUSED")
    root = _case_path(run, slot, item)
    session = BASE / "receiver" / run.session(slot)
    profile = session / "LANE_1/slot.json" if slot == 1 else session / "slot-gebunden.json"
    with (
        exclusive_v1(root / ".research.lock"),
        ranked_shadow_observation_scope_v1(profile) as bound,
    ):
        work = root / "research"
        sample = _sample(work)
        require(
            bound
            and bound.session == run.session(slot)
            and bound.revision == run.sha
            and bound.instrument.native_id == item["native"] == sample["scope"]["native"]
            and bound.instrument.canonical_id == item["instrument"] == sample["scope"]["instrument"]
            and sample["scope"]["slot"] == slot
            and _review_origin(work, run, sample)
            and sample["learning_digest"] == result["learning_digest"]
            and result["mechanism"] == "MECHANISM_PASS",
            "ORIGINAL_PARENT",
        )
        evidence = shadow_evidence(session, slot, manifest_digest=item["manifest_digest"])
        result.pop("original_review_pending", None)
        try:
            result["original_cycles"] = audit.audit(work, evidence, item, run)
        except Exception as exc:
            result["original_cycles"] = dict(status="UNAVAILABLE", reason=host.reason(exc))
        if item.get("forecast", {}).get("status") == "FROZEN":
            if result["original_cycles"]["status"] == "ORIGINAL_CYCLES_VERIFIED":
                try:
                    from scripts.ops.scheduled_shadow_effect_v1 import supplement as effect

                    result["entry_effect"] = effect(
                        work, evidence, run, slot, item, result["original_cycles"]
                    )
                except Exception as exc:
                    result["entry_effect"] = dict(status="UNAVAILABLE", reason=host.reason(exc))
            result["prospective"] = forecasts.settle(work, run, slot, item)
            if result["original_cycles"]["status"] == "ORIGINAL_CYCLES_VERIFIED":
                try:
                    result["forecast_comparison"] = forecasts.compare(
                        work, result["original_cycles"]
                    )
                except Exception as exc:
                    result["forecast_comparison"] = dict(
                        status="UNAVAILABLE", reason=host.reason(exc)
                    )
        else:
            result["prospective"] = item.get("forecast", dict(status="NO_DISPATCH_FORECAST"))


def _shadow_reviews(run, slot, item, result):
    if "manifest_digest" in item:
        try:
            _original_review(run, slot, item, result)
        except Exception as exc:
            reason = host.reason(exc)
            result["prospective"] = dict(status="UNAVAILABLE", reason=reason)
            # Only an existing dispatch pin can be measured later. A missed freeze
            # or a conflicting horizon must never turn into a new forecast.
            unavailable = isinstance(exc, OSError) or reason in {
                "PAUSED",
                "MARKET_FORECAST_MUST_BE_FROZEN_FIRST",
                "ORIGINAL_MARKET_JOB_NOT_FOUND",
                "MODEL_ARTIFACT_NOT_FOUND",
            }
            if (unavailable or result.get("original_review_pending")) and item.get(
                "forecast", {}
            ).get("status") == "FROZEN":
                result["prospective"]["retry_pending"] = True
    # Independent optional paths. No change to a completed decision or to B.
    for name in ("safety", "market"):
        try:
            from src.experiments import scheduled_shadow_feedback_v1 as feedback
            from src.experiments.scheduled_learning_continuation_v1 import _sample

            require(not (STORE / "PAUSE").exists() and not (STORE / "PAUSE").is_symlink(), "PAUSED")
            root = _case_path(run, slot, item)
            with exclusive_v1(root / ".research.lock"):
                work = root / "research"
                sample = _sample(work)
                require(
                    sample["learning_digest"] == result["learning_digest"]
                    and sample["scope"]["slot"] == slot
                    and _review_origin(work, run, sample)
                    and result["mechanism"] == "MECHANISM_PASS"
                    and read_v1(root / "admitted.json")["binding"]["run"] == run.identity(),
                    "REVIEW_PARENT",
                )
                if (
                    name == "safety"
                    and "manifest_digest" in item
                    and result.get("original_cycles", {}).get("status")
                    != "ORIGINAL_CYCLES_VERIFIED"
                ):
                    result["safety_study"] = dict(
                        status="UNAVAILABLE", reason="ORIGINAL_UNVERIFIED"
                    )
                    continue
                if (
                    name == "market"
                    and "forecast" in item
                    and result.get("prospective", {}).get("status") != "OLS_MEASURED"
                ):
                    result["market_study"] = result.get(
                        "prospective", dict(status="NO_DISPATCH_FORECAST")
                    )
                    continue
                study = feedback.review(work, name, run.created)
                if (
                    name == "market"
                    and slot == 1
                    and study["status"] == "CHILD_VERIFIED"
                    and "forecast" in item
                ):
                    from scripts.ops.scheduled_shadow_forecast_v1 import _register, ols

                    base = STORE / "market-research-v1"
                    _register(
                        base,
                        ols.read_market_ols_model_v1(
                            model_store_root=base / "models", model_ref=study["child"]
                        ),
                    )
                result[name + "_study"] = study
        except Exception as exc:
            result[name + "_study"] = dict(status="UNAVAILABLE", reason=host.reason(exc))


def _shadow_due(work, slot):
    from src.experiments.scheduled_shadow_feedback_v1 import pending

    from scripts.ops.scheduled_shadow_effect_v1 import due

    require(work.resolve() == work, "REVIEW_REDIRECT")
    return due(work) or pending(work, slot)


def _finished(key, rows, *, research):
    """A verified research chain alone does not close its offline studies."""
    if not rows:
        return False
    for row in rows:
        status = row["status"]
        if row.get("rejection_feedback", {}).get("status") == "UNAVAILABLE":
            return False
        if row.get("market_delivery", {}).get("status") in ("UNAVAILABLE", "WAIT_FOR_CAPTURE"):
            return False
        if status == "NOT_REQUESTED":
            continue
        if key == "3":
            if row.get("prior_observation", {}).get("status") in (
                "UNAVAILABLE",
                "WAITING_FOR_ASSIGNMENT",
                "WAITING_FOR_OBSERVATION",
                "WAITING_FOR_KNOWLEDGE",
            ):
                return False
            if status not in ("TESTNET_DIAGNOSTIC", "EXPIRED"):
                return False
            continue
        if status in ("NO_FILL", "PAPER_BLOCKED", "OPEN_POSITION_ONLY"):
            continue
        if not research:
            if status != "ADMITTED_OFFLINE_ONLY":
                return False
            continue
        if (
            status != "RESEARCH_VERIFIED"
            or row.get("economics_study", {}).get("status") != "OFFLINE_VERIFIED"
        ):
            return False
        # A completed parent does not satisfy its prospective candidate duty.
        from src.experiments.scheduled_research_decision_v1 import AWAITING

        decision = row.get("research_decision", {})
        if "candidate_handoff" in decision:
            # The separate copy never qualifies as a scheduled-run cache entry.
            return False
        if any(t["status"] == AWAITING for t in decision.get("trials", ())):
            receipt = decision.get("candidate_shadow") or {}
            result = receipt.get("result") or {}
            if (
                receipt.get("status") != "VERIFIED"
                or not receipt.get("plan")
                or result.get("plan") != receipt["plan"]
                or not result.get("candidate_shadow_evidence")
                or result.get("experiment")
                not in {
                    t.get("experiment_id") for t in decision["trials"] if t["status"] == AWAITING
                }
                or not result.get("experiment")
            ):
                return False
        # Both the sibling cache and the completed-run cache use this gate.
        # Before calibration there may be no late-review marker to wake either.
        if key in ("1", "4") and row.get("prospective", {}).get("retry_pending"):
            return False
        # A finished validation can legitimately have no eligible earlier model.
        if key in ("2", "5"):
            terminal = ("DEVELOPMENT",) if key == "2" else ("SCORED", "NO_MATCH", "NO_FROZEN_PLAN")
            if row.get("double_play_study", {}).get("status") not in terminal:
                return False
    return True


def _verify_study(run, key, rows, receipts):
    if not rows or rows[0].get("economics_study", {}).get("status") != "OFFLINE_VERIFIED":
        return True
    try:
        from scripts.ops import scheduled_learning_economics_v1 as economics

        slot = int(key)
        economics._paths(BASE, STORE, APPROVAL)
        receipt = receipts[run.session(slot)]
        economics.verify_receipt(STORE, run, slot, receipt["digest"])
        economics.check_snapshot(receipt.get("economics"), "STUDY_RECEIPT_CHANGED")
    except Exception as exc:
        for row in rows:
            row["economics_study"] = dict(status="UNAVAILABLE", reason=host.reason(exc))
            row.pop("double_play_study", None)
        return False
    if slot in (2, 5) and rows[0].get("double_play_study", {}).get("status") != "UNAVAILABLE":
        try:
            economics.check_snapshot(receipt.get("paper"), "TURN_RECEIPT_CHANGED")
        except Exception as exc:
            for row in rows:
                row["double_play_study"] = dict(status="UNAVAILABLE", reason=host.reason(exc))
            return False
    return True


def _series(revision, run_id, *, research=False, progress=None):
    with replay_point("review"):
        run = checked_run(run_id, revision)
        report = review.prepare(BASE, revision, APPROVAL, run)
    # Resolve public Slot 3 evidence before the first A admission. The independent
    # Demo status below is never the source of a measurement or an execution.
    third = report["slots"].get("3")
    # A status-only report carries no public measurement mandate.
    if third and third.get("surface") == "TESTNET" and third.get("status") != "NOT_REQUESTED":
        from scripts.ops.slot3_prelearning_v1 import before_learning

        try:
            lane = [a for a in report.get("assignments", ()) if a.get("slot") == 3]
            require(
                len(lane) == 1
                and type(lane[0]["slot"]) is int
                and lane[0]["enabled"] is True
                and lane[0]["lane"] == "LANE_3"
                and lane[0]["surface"] == third["surface"]
                and lane[0]["session"] == third["session"] == run.session(3)
                and report["revision"] == run.sha
                and report["run_id"] == run.id,
                "SLOT3_ASSIGNMENT_REQUIRED",
            )
            prior = before_learning(BASE, STORE, run)
        except Exception as exc:
            prior = dict(status="UNAVAILABLE", reason=host.reason(exc))
        report["slots"]["3"] = dict(third, prior_observation=prior)
    slots = {}
    reused = set()
    # A study belongs to the session, even across scheduler retries. Its digest
    # must outlive rejected replays, unfinished rows and due Shadow reviews.
    receipts = progress.setdefault("receipts", {}) if research and progress is not None else {}
    for slot in (1, 4, 2, 5):
        try:
            key = str(slot)
            cached = progress.pop(key, None) if research and progress is not None else None
            item = report["slots"][key]
            if item.get("status") == "NOT_REQUESTED":
                continue
            # Always re-read the receiver. Reuse only finished siblings of this
            # exact attempt, plan and source review while another slot is pending.
            if cached is not None:
                binding, rows = cached
                if binding == (run, report.get("assignments"), item) and not (
                    slot in (1, 4)
                    and rows[0]["status"] == "RESEARCH_VERIFIED"
                    and _shadow_due(
                        STORE / run.session(slot) / item["review_key"] / "research", slot
                    )
                ):
                    slots[key] = rows
                    reused.add(key)
                    continue
            slots[key] = _slot(run, slot, item, research=research)
        except Exception as exc:
            slots[str(slot)] = [dict(status="BLOCKED", reason=host.reason(exc))]
    if research:
        for key, results in slots.items():
            # A hypothetical comparison has no admission or fill prerequisite.
            # Preserve the original slot status and all native handoff gates.
            if results and key not in reused:
                try:
                    from scripts.ops.scheduled_rejection_feedback_v1 import supplement as rejected

                    feedback = rejected(BASE, STORE, APPROVAL, run, int(key), report["slots"][key])
                except Exception as exc:
                    feedback = dict(status="UNAVAILABLE", reason=host.reason(exc))
                if feedback:
                    results[0]["rejection_feedback"] = feedback
            if not results or any(r["status"] != "RESEARCH_VERIFIED" for r in results):
                continue
            try:
                from scripts.ops.scheduled_learning_economics_v1 import supplement

                summary = supplement(
                    BASE,
                    STORE,
                    APPROVAL,
                    run,
                    int(key),
                    report["slots"][key],
                    results,
                    receipts.setdefault(run.session(int(key)), {}),
                )
            except Exception as exc:
                summary = dict(status="UNAVAILABLE", reason=host.reason(exc))
            for result in results:
                result["economics_study"] = summary
                # A cached Paper comparison depends on the freshly checked study.
                result.pop("double_play_study", None)
            if int(key) in (2, 5) and summary["status"] == "OFFLINE_VERIFIED":
                try:
                    from scripts.ops.scheduled_double_play_study_v1 import supplement as turns

                    comparison = turns(
                        BASE,
                        STORE,
                        APPROVAL,
                        run,
                        int(key),
                        receipts[run.session(int(key))]["digest"],
                        receipts[run.session(int(key))],
                    )
                except Exception as exc:
                    comparison = dict(status="UNAVAILABLE", reason=host.reason(exc))
                for result in results:
                    result["double_play_study"] = comparison
            elif int(key) in (1, 4) and key not in reused:
                _shadow_reviews(run, int(key), report["slots"][key], results[0])
        if "1" in reused and "4" not in reused:
            slots["1"][0].pop("rank_comparison", None)
        if not {"1", "4"} <= reused and all(
            slots.get(k)
            and slots[k][0].get("entry_effect", {}).get("status") in ("OBSERVED", "NO_ENTRY")
            for k in ("1", "4")
        ):
            try:
                from scripts.ops.scheduled_shadow_effect_v1 import paired

                paths = [
                    _case_path(run, n, report["slots"][str(n)]) / "research/core/shadow-net.json"
                    for n in (1, 4)
                ]
                require(all(p.resolve() == p for p in paths), "NET_REDIRECT")
                comparison = paired(*(read_v1(p) for p in paths))
                require(
                    not (STORE / "PAUSE").exists() and not (STORE / "PAUSE").is_symlink(), "PAUSED"
                )
                publish_v1(paths[0].with_name("rank-comparison.json"), comparison)
            except Exception as exc:
                comparison = dict(status="UNAVAILABLE", reason=host.reason(exc))
            slots["1"][0]["rank_comparison"] = comparison
    # Keep technical diagnostics separate even when there is no economic outcome.
    for slot in (2, 5):
        if str(slot) in reused or not slots.get(str(slot)):
            continue
        try:
            from scripts.ops.paper_clock_feedback_v1 import supplement as clock_feedback

            feedback = clock_feedback(BASE, STORE, APPROVAL, run, slot, research=research)
        except Exception as exc:
            feedback = dict(status="UNAVAILABLE", reason=host.reason(exc))
        if feedback:
            slots[str(slot)][0]["market_delivery"] = feedback
    if research:
        # A later sibling, Shadow review or clock diagnostic may outlive the receipt.
        for key, rows in slots.items():
            if not _verify_study(run, key, rows, receipts):
                continue
            if progress is not None and _finished(key, rows, research=True):
                binding = (run, report.get("assignments"), report["slots"][key])
                progress[key] = deepcopy((binding, rows))
    # Append only after every A/B consumer, including both optional comparisons.
    for key, entry in report["slots"].items():
        if key == "3" or entry.get("status") == "NOT_REQUESTED":
            slots[key] = [entry]
    return slots


def _require_current_source(revision):
    base, store = _research_paths()
    host.clean_revision(revision)
    require(
        base.resolve() == base
        and store.resolve() == store
        and not (base / "PAUSE").exists()
        and not (store / "PAUSE").exists()
        and github("branches/main")["commit"]["sha"] == revision,
        "SCHEDULED_LEARNING_PAUSED_OR_STALE",
    )
    return base


def _require_current_receiver(revision):
    base = _require_current_source(revision)
    status = review._read(base / "status.json")
    require(
        status["state"] == "POLL_OK"
        and status["revision"] == revision
        and 0 <= time.time() - _stamp(status["utc"]) <= 180,
        "RECEIVER_NOT_CURRENT",
    )


def _late_shadow_reviews(revision, run_id):
    """Only revisit completed Shadow cases when an optional source has arrived."""
    pending_slots = {}
    for slot in (1, 4):
        session = STORE / f"scheduled-{int(run_id)}-s{slot}"
        try:
            require(
                session.resolve() == session
                and not (STORE / "PAUSE").exists()
                and not (STORE / "PAUSE").is_symlink(),
                "PAUSED",
            )
            for chain in session.glob("*/research/chain.json"):
                require(chain.resolve() == chain, "REVIEW_REDIRECT")
                if read_v1(chain)["status"] == "MECHANISM_PASS" and _shadow_due(chain.parent, slot):
                    pending_slots[slot] = chain.parents[1].name
                    break
        except Exception as exc:
            yield str(slot), [dict(status="UNAVAILABLE", reason=host.reason(exc))]
    if not pending_slots:
        return
    with replay_point("review"):
        run = checked_run(run_id, revision)
        report = review.prepare(BASE, revision, APPROVAL, run)
    for slot, key in pending_slots.items():
        try:
            item = report["slots"][str(slot)]
            require(item["review_key"] == key, "REVIEW_PARENT")
            # Full admission and chain readback, no invocation of Paper or B.
            rows = _slot(run, slot, item, research=True)
            if len(rows) == 1 and rows[0]["status"] == "RESEARCH_VERIFIED":
                _shadow_reviews(run, slot, item, rows[0])
            yield str(slot), rows
        except Exception as exc:
            yield str(slot), [dict(status="UNAVAILABLE", reason=host.reason(exc))]


def _completion_files(slots, partial):
    # Use only the active sessions. A retry can still hold receipts for an
    # earlier selection. Shared history must have one identity across slots.
    files = {}
    for key, rows in slots.items():
        if rows[0].get("economics_study", {}).get("status") != "OFFLINE_VERIFIED":
            continue
        binding, _ = partial[key]
        receipt = partial["receipts"][binding[0].session(int(key))]
        for kind in ("economics", "paper") if key in ("2", "5") else ("economics",):
            for path, identity in receipt.get(kind, {}).items():
                require(files.setdefault(path, identity) == identity, "STUDY_RECEIPT_CONFLICT")
    return files


def _completion_directories(files):
    # Also detect unlinks and replacements behind the final file scan.
    stamps = {}
    feedback_dirs = {
        path.parent
        for path in files
        if path.name in ("admitted.json", "chain.json", "observation.json")
    }
    for parent in {path.parent for path in files}:
        try:
            info = parent.lstat()
        except FileNotFoundError:
            # The directory of an absent optional read can itself be absent.
            stamps[parent] = None
        else:
            # Shadow feedback publishes beside immutable core inputs. The
            # file watches and directory move watches still cover those inputs.
            stamp = None if parent in feedback_dirs else info.st_ctime_ns
            stamps[parent] = info.st_dev, info.st_ino, stamp
    return stamps, STORE.lstat(), STORE.parent.lstat()


def _check_completion_directories(files, before):
    # A store move changes both clocks. A new session changes only the
    # store clock, as in the publication check for a frozen prior rule.
    sessions, store, anchor = before
    current, root, parent = _completion_directories(files)
    require(
        current == sessions
        and os.path.samestat(store, root)
        and os.path.samestat(anchor, parent)
        and (store.st_ctime_ns == root.st_ctime_ns or anchor.st_ctime_ns == parent.st_ctime_ns),
        "RUN_RECEIPT_CHANGED",
    )


def _verify_slots(slots, partial):
    valid = True
    for key, rows in slots.items():
        if key in partial:
            binding, _ = partial[key]
            if not _verify_study(binding[0], key, rows, partial["receipts"]):
                partial.pop(key)
                valid = False
    return valid


# The caller owns a plain set of ids. Scope its evidence to that exact set's
# lifetime, independently of the optional unfinished-slot progress dictionary.
_completion_cache = {}


def _proofs(completed):
    import weakref

    key = id(completed)
    if key not in _completion_cache:
        weakref.finalize(completed, _completion_cache.pop, key, None)
        _completion_cache[key] = {}
    return _completion_cache[key]


@contextmanager
def _completion_guard(files, directories):
    from scripts.ops import scheduled_learning_economics_v1 as economics

    if not files:
        yield
        return
    from src.ops.bounded_peaktrade_system_composition_v1 import scheduled_turn_observer_v1 as turn

    with ExitStack() as stack:
        changed = turn.watch_files(files, stack, turn.source_directories(files, STORE))
        economics.check_snapshot(files, "RUN_RECEIPT_CHANGED")
        _check_completion_directories(files, directories)
        require(not changed(final=False), "RUN_RECEIPT_CHANGED")
        yield
        economics.check_snapshot(files, "RUN_RECEIPT_CHANGED")
        _check_completion_directories(files, directories)
        # This event read commits the provisional state. Later changes are
        # checked again before the next reuse, including late Shadow reviews.
        require(not changed(), "RUN_RECEIPT_CHANGED")


def _confirm_completion(completed, run_id, slots, partial, progress=None):
    files = _completion_files(slots, partial)
    directories = _completion_directories(files) if files else None
    proofs = _proofs(completed)
    confirmed = False
    try:
        completed.add(run_id)
        if not _verify_slots(slots, partial):
            return False
        try:
            with _completion_guard(files, directories):
                proofs[run_id] = (files, directories, deepcopy(partial)) if files else None
                if progress is not None:
                    progress.pop(run_id)
        except Exception:
            # Attribute persistent losses to their owners. A transient
            # mismatch also fails this poll, even if a reread now passes.
            if _verify_slots(slots, partial):
                raise
            return False
        confirmed = True
        return True
    finally:
        if not confirmed:
            completed.discard(run_id)
            proofs.pop(run_id, None)
            if progress is not None:
                progress[run_id] = partial


def _completed_reviews(revision, run_id, completed, progress):
    def late_reviews():
        try:
            return dict(_late_shadow_reviews(revision, run_id))
        except Exception as exc:
            return dict(status="UNAVAILABLE", reason=host.reason(exc))

    proof = _proofs(completed)[run_id]
    if proof is None:  # A verified terminal run with no studies.
        return late_reviews()
    files, directories, partial = proof
    try:
        # Validate before invoking a due review, and cover its whole duration.
        with _completion_guard(files, directories):
            return late_reviews()
    except Exception:
        completed.discard(run_id)
        # Re-attribute the loss without invoking a writer. Keep the original
        # receipts for retries even when the caller supplied no progress map.
        slots = {key: value[1] for key, value in partial.items() if key != "receipts"}
        if progress is not None:
            progress[run_id] = partial
        if _verify_slots(slots, partial):
            raise
        return slots


def poll(revision, *, completed=None, research=False, progress=None, supervised=False):
    from scripts.ops.autonomy_control_v1 import steuerung as control

    role = "research" if research else "learning"
    guard = control.work_section(BASE, role, revision) if supervised else nullcontext()
    with guard:
        tracked = supervised and BASE == control.receiver and control.directory.is_dir()
        with replay_point("preflight"):
            _require_current_receiver(revision)
            ids = review.prepare(BASE, revision, APPROVAL)["available_run_ids"]
            changed = set()
            quarantined = set()
            origins = (
                control.continuations(revision, changed=changed, quarantined=quarantined)
                if tracked
                else {}
            )
            if changed or quarantined:
                ids = [number for number in ids if str(number) not in changed | quarantined]
                # An approved isolation remains visible even as the sole row.
                require(ids or not changed, "CONTINUATION_CHANGED")
                changed.update(quarantined)
        report = _consume_runs(revision, ids, completed, research, progress, origins)
        for key in changed:
            report["runs"][int(key)] = dict(status="BLOCKED", reason="CONTINUATION_CHANGED")
        if tracked:
            try:
                control.record_poll(role, report)
            except Exception:
                # A failed durable handoff must be replayed, even in this process.
                if completed is not None:
                    completed.difference_update(report["runs"])
                raise
        return control.bind_publication(report) if tracked else report


def _consume_runs(revision, ids, completed, research, progress, origins=None):
    results = {}
    proofs = _proofs(completed) if research and completed is not None else {}
    for run_id in reversed(ids):
        source = (origins or {}).get(str(run_id), revision)
        try:
            if completed is not None and run_id in completed:
                if not research:
                    continue
                if run_id in proofs:
                    late = _completed_reviews(source, run_id, completed, progress)
                    if late:
                        results[run_id] = late
                    continue
                # A copied or preseeded id alone proves no research completion.
                completed.discard(run_id)
            partial = progress.setdefault(run_id, {}) if research and progress is not None else {}
            previous = proofs.get(run_id)
            if previous:
                partial.setdefault("receipts", previous[2]["receipts"])
            slots = _series(source, run_id, research=research, progress=partial)
            results[run_id] = slots
            # This cache is process-local. A cold start always verifies the original records again.
            if (
                completed is not None
                and slots
                and all(_finished(key, rows, research=research) for key, rows in slots.items())
            ):
                if not research:
                    completed.add(run_id)
                    continue
                if _verify_slots(slots, partial):
                    _confirm_completion(completed, run_id, slots, partial, progress)
        except Exception as exc:
            results[run_id] = dict(status="BLOCKED", reason=host.reason(exc))
    return dict(authority="NONE", revision=revision, runs=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument(
        "--research", action="store_true", help="Separate consumer for already admitted cases only"
    )
    args = parser.parse_args()
    os.umask(0o077)
    completed = set()
    progress = {}
    while True:
        try:
            report = poll(
                args.approved_sha,
                completed=completed,
                research=args.research,
                progress=progress,
                supervised=args.serve,
            )
        except Exception as exc:
            report = dict(status="BLOCKED", reason=host.reason(exc))
        print(json.dumps(report, allow_nan=False), flush=True)
        if not args.serve:
            return (
                2
                if any(
                    f'"{label}"' in json.dumps(report)
                    for label in ("BLOCKED", "SOURCE_REVIEW_BLOCKED", "PAPER_BLOCKED")
                )
                else 0
            )
        time.sleep(60)


if __name__ == "__main__":
    raise SystemExit(main())
