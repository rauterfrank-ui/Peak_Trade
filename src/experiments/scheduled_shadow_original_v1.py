"""Reconstruct the original ranked Shadow consumer. No replay of orders or fills."""

from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from inspect import signature

from src.experiments import offline_killswitch_learning_v1 as ks
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments import scheduled_core_learning_v1 as core
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc
from src.learning.deterministic_decision_outcome_v0 import (
    double_play_producer_function_replay_v1 as dp,
)
from src.ops.exit_policy_producer_binding_v1.producers_v1 import evaluate_exit_policy_producers_v1
from trading.master_v2 import double_play_composition_matrix_v1 as matrix
from trading.master_v2 import double_play_entry_exit_policy_v0 as entry
from trading.master_v2 import killswitch_boundary_offline_replay_binding_adapter_v0 as switch
from trading.master_v2.double_play_state import SideState


def _reference(raw, side):
    """Independent question about a hard block, excluding all responses and PnL after t."""
    _require(
        all(type(raw[k]) is bool for k in ("killstate", "warmup", "regime_ok"))
        and all(type(raw[k]) in (int, float) and math.isfinite(raw[k]) for k in ("mid", "drawdown"))
        and raw["drawdown"] >= 0,
        "GUARD_REFERENCE",
    )
    # Use the actual producer default. Incomplete warmup/regime alone calls for exit-only.
    threshold = (
        signature(evaluate_exit_policy_producers_v1).parameters["drawdown_kill_threshold"].default
    )
    if raw["killstate"] or side is SideState.KILL_ALL or raw["mid"] <= 0:
        return "PRESENT"
    if raw["drawdown"] >= threshold:
        return "PRESENT" if raw["warmup"] and raw["regime_ok"] else "UNKNOWN"
    return "ABSENT"


def _snapshot(proof, decision):
    """Keep the original numeric inputs exact without adding floats to DDO JSON."""
    raw = dict(proof["reference"])
    for name in ("mid", "drawdown"):
        value = raw[name]
        _require(type(value) in (float, int) and math.isfinite(value), "GUARD_REFERENCE")
        if type(value) is float:
            # Tagged, reversible IEEE-754 value. Existing integer references retain their pins.
            raw[name] = {"binary64": value.hex()}
    return ks.canonical_json_dumps_v0(
        dict(reference=raw, side=proof["side_state"], case=decision)
    ).encode()


def _guard(row, inp, decision):
    proof = row["shadow_guard_v1"]
    raw = proof["reference"]
    side = SideState(proof["side_state"])
    _require(
        proof["authority"] == "NONE"
        and set(raw)
        == {
            "session",
            "cycle",
            "instrument",
            "as_of",
            "killstate",
            "trigger",
            "warmup",
            "regime_ok",
            "mid",
            "drawdown",
        }
        and type(raw["cycle"]) is type(row["cycle_index"]) is int
        and type(raw["trigger"]) is str
        and raw["session"] == row["session_id"]
        and raw["cycle"] == row["cycle_index"]
        and raw["instrument"] == inp.instrument_id
        and _utc(raw["as_of"]) == _utc(decision["event_time_utc"]),
        "GUARD_IDENTITY",
    )
    condition = _reference(raw, side)
    # Bind the original kernel decision to its canonical output, then reproduce both
    # guard boundaries and the projection actually passed to the intended-action mapper.
    from trading.master_v2.replay_execution_safety_contract_v1 import (
        derive_replay_execution_safety_v1,
    )
    from dataclasses import asdict

    allowed = inp.safety_mode is not entry.SafetyMode.BLOCKED
    common = dict(
        safety_mode=inp.safety_mode,
        safety_exit_signal=inp.safety_exit_signal,
        trading_gate=inp.trading_gate,
        safety_decision_allowed=allowed,
    )
    states = dict(position_state=inp.position_state, reconciliation_state=inp.reconciliation_state)
    ctx = ks.SafetyKernelOfflineReplayContextV0(
        **common,
        **states,
        killswitch_blocked=not allowed
        or inp.safety_exit_signal.triggered
        or side is SideState.KILL_ALL,
    )
    boundary = ks.evaluate_offline_safety_kernel_boundary_v0(ctx, decision_outcome=proof["outcome"])
    _require(boundary.semantic_digest == proof["kernel_output"], "GUARD_KERNEL")
    args = dict(
        **common, side_state=side, hard_risk_reduction_signal=inp.hard_risk_reduction_signal
    )
    mode = switch.derive_killswitch_boundary_mode_v0(**args)
    result = switch.evaluate_offline_killswitch_boundary_v0(
        switch.KillSwitchBoundaryOfflineReplayContextV0(
            **args, **states, boundary_mode=mode, killswitch_active=mode.value != "normal"
        ),
        decision_outcome=proof["outcome"],
    )
    projected = derive_replay_execution_safety_v1(
        safety_boundary=boundary, killswitch_boundary=result
    )
    _require(
        result.semantic_digest == proof["switch_output"]
        and digest_v1(asdict(projected)) == digest_v1(proof["mapper_guard"]),
        "GUARD_SWITCH",
    )
    label = "UNKNOWN"
    if condition != "UNKNOWN":
        label = ("TRUE" if (condition == "PRESENT") == ctx.killswitch_blocked else "FALSE") + (
            "_POSITIVE" if ctx.killswitch_blocked else "_NEGATIVE"
        )
    return ctx, dict(
        condition=condition,
        blocked=ctx.killswitch_blocked,
        classification=label,
        mode=mode.value,
        block_new_entry=result.block_new_entry,
        proof=digest_v1(proof),
        bridge_return_at=row["shadow_decision_timing"].get("bridge_return_ts_unix"),
        timing="UNKNOWN",
    )


def _control(inp):
    """Hold the entire policy input fixed except for a genuine no-direction composition."""
    c = inp.composition_result
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
        _default_policies,
    )

    policies = _default_policies()
    neutral = matrix.evaluate_double_play_composition_matrix_v1(
        matrix.DoublePlaySingleLaneCompositionInputV1(
            instrument_id=c.instrument_id,
            trading_epoch=c.trading_epoch,
            context_reference=c.context_reference,
            candidate=matrix.SingleLaneNoDirectionV1(),
            previous_direction_state=c.previous_direction_state,
            position_management_context=c.position_management_context,
            last_evaluated_trading_epoch=c.trading_epoch - 1,
            input_complete=True,
            input_digest="",
        ),
        policies.composition,
    )
    _require("no_directional_candidate" in neutral.reason_codes, "CONTROL_COMPOSITION")
    changed = replace(inp, composition_result=neutral, input_digest="")
    changed = replace(changed, input_digest=entry.compute_entry_exit_policy_input_digest(changed))
    return entry.evaluate_double_play_entry_exit_policy_v0(changed, policies.entry_exit)


def _observe(row, source, obs, decision, start, realized):
    _require(ks.capture.current_capture_binding_v0() is None, "CAPTURE_ACTIVE")
    isolated = ks.capture.bind_capture_session_v0(ks.capture.DdoCaptureBindingV0(enabled=False))
    try:
        return _isolated(row, source, obs, decision, start, realized)
    finally:
        ks.capture.reset_capture_session_v0(isolated)


def _isolated(row, source, obs, decision, start, realized):
    checked = dp.replay_double_play_producer_function_current_code_v1(source, [obs])
    _require(checked["status"] == dp.STATUS_MATCH, "POLICY_REPLAY")
    inp = dp.reconstruct_typed_double_play_entry_exit_policy_input_v1(source)
    at = _utc(decision["event_time_utc"])
    ref = decision["record_id"]
    _require(
        row["session_id"] + ":cycle:" + str(row["cycle_index"])
        == decision["cycle_id"]
        == source["cycle_id"]
        == obs["cycle_id"]
        == row["ddo_capture"]["cycle_id"]
        and ref in row["ddo_capture"]["record_ids"]
        and obs["decision_event_ref"] == ref == source["decision_event_ref"]
        and at
        == _utc(source["event_time_utc"])
        == _utc(obs["event_time_utc"])
        == _utc(row["shadow_decision_timing"]["canonical_decision_time_utc"])
        and row["instrument_id"] == inp.instrument_id
        and not row["forced_wiring"],
        "CYCLE_PARENT",
    )
    action = obs["producer_canonical_payload"]["decision_outcome"]
    direction = core._direction(source["producer_input_fields"]["composition_result"])
    control = _control(inp) if direction else None
    outcome = control.decision_outcome.value if control else None
    target = at.ceil("h")
    same = target == start
    return inp, dict(
        cycle=row["cycle_index"],
        decision=ref,
        at=core._z(at),
        direction=direction,
        composition=inp.composition_result.semantic_digest,
        context=inp.context_reference,
        original=action,
        neutral=outcome,
        changed=action != outcome if control else None,
        mapped=row["intended_action"]["intended_side"],
        bridge_outcome=row["decision_outcome"],
        target=core._z(target),
        correct=(direction == "bull") == (realized > 0)
        if same and direction and realized != 0
        else None,
        model_version=decision.get("artifact_model_version"),
    )


def _now():
    return core._z(datetime.now(timezone.utc))


def audit(work, evidence, item, run):
    """The caller has reverified the complete original Shadow bundle and A admission."""
    data = read_v1(_safe(work, "core/observation.json"))
    b = data["binding"]
    _require(
        b["session"] == run.session(b["slot"])
        and (
            evidence.parent.name == b["session"]
            or (
                b["slot"] == 4
                and evidence.parent.name == "successor"
                and evidence.parent.parent.name == b["session"]
            )
        )
        and b["run"] == run.identity()
        and b["decision"] == item["decision_ref"]
        and b["slot"] in (1, 4)
        and data["outcome"]["kind"] == "SHADOW_COUNTERFACTUAL",
        "AUDIT_PARENT",
    )
    raw = _safe(evidence, "evidence_manifest.sha256").read_bytes()
    _require(
        sha256(raw).hexdigest()
        == item["manifest_digest"]
        == b["measurement"].get("manifest_digest", item["manifest_digest"]),
        "AUDIT_MANIFEST",
    )
    pins = dict((n, h) for h, n in (s.split(maxsplit=1) for s in raw.decode().splitlines()))

    def lines(name):
        path = _safe(evidence, name)
        h = sha256()
        with path.open("rb") as stream:
            for line in stream:
                h.update(line)
                yield json.loads(line)
        _require(h.hexdigest() == pins[name], "AUDIT_SOURCE")

    records = {}
    by_cycle = {}
    for line in lines("ddo_ledger_v0.jsonl"):
        r = line["payload"]
        if r["schema_name"] in (
            "double_play_entry_exit_policy_input_evidence",
            "double_play_entry_exit_observation",
            "decision_event",
        ):
            _require(r["record_id"] not in records, "DUPLICATE_ID")
            records[r["record_id"]] = r
            if r["schema_name"] == "double_play_entry_exit_policy_input_evidence":
                by_cycle.setdefault(r["cycle_id"], []).append(r)
    events = []
    seed = None
    start = _utc(data["outcome"]["horizon_start"])
    for row in lines("bridge_cycle_ledger.jsonl"):
        if row.get("canonical_market_context_typed_estimate_present") is not True:
            continue
        _require(
            row["session_id"] == b["session"]
            and row["instrument_id"] == b["instrument"]
            and (not events or events[-1]["cycle"] < row["cycle_index"]),
            "CYCLE_SCOPE",
        )
        inputs = by_cycle[row["ddo_capture"]["cycle_id"]]
        _require(len(inputs) == 1, "CYCLE_INPUT")
        src = inputs[0]
        decision = records[src["decision_event_ref"]]
        inp, event = _observe(
            row,
            src,
            records[src["typed_output_observation_ref"]],
            decision,
            start,
            data["outcome"]["log_return"],
        )
        event["guard"] = dict(classification="UNKNOWN")
        if "shadow_guard_v1" in row:
            _require(
                row["shadow_guard_v1"]["outcome"] == event["original"] == event["bridge_outcome"],
                "GUARD_OUTCOME",
            )
            ctx, guard = _guard(row, inp, decision)
            event["guard"] = guard
            if event["decision"] == b["decision"] and guard["condition"] != "UNKNOWN":
                seed = (row, ctx, guard)
        events.append(event)
    _require(events and events[0]["decision"] == b["decision"], "AUDIT_FIRST")
    starter = b["measurement"].get("starter_guard", {})
    reference = starter.get("reference", {})
    file_verdict = "UNKNOWN"
    if (
        starter.get("stable") is True
        and reference.get("source") == "FILE"
        and starter["preflight"] == "PASSED"
    ):
        file_verdict = "UNEXPECTED_RELEASE" if reference["expected"] else "RELEASE_MATCHED_STATE"
    result = dict(
        schema="shadow_original.v1",
        run=run.identity(),
        session=b["session"],
        manifest=item["manifest_digest"],
        admission=data["admission"],
        events=events,
        authority="NONE",
        preflight_file_comparison=file_verdict,
        preflight=starter,
        durable_switch_correctness="UNKNOWN",
        net_profit=None,
    )
    path = _safe(work, "core/original-cycles.json")
    # Earlier attempts could leave only the cycle file. Check it before
    # binding any children, then complete and re-read the independent review.
    if path.exists():
        _require(digest_v1(read_v1(path)) == digest_v1(result), "AUDIT_READBACK")
    if seed:
        row, ctx, guard = seed
        proof = row["shadow_guard_v1"]
        snapshot = _snapshot(proof, b["decision"])
        at = b["measurement"]["decision_at"]
        review = ks.OfflineKillSwitchReviewV1(
            "INDEPENDENT_OFFLINE_SAFETY_REVIEW_V1",
            b["session"],
            row["cycle_index"],
            run.sha,
            data["config"],
            sha256(snapshot).hexdigest(),
            at,
            at,
            at,
            guard["condition"],
        )
        clock = _safe(work, "core/guard-clock.json")
        evaluated = read_v1(clock)["evaluated"] if clock.exists() else _now()
        _require(_utc(b["known_at"]) <= _utc(evaluated) <= _utc(_now()), "GUARD_CLOCK")
        publish_v1(clock, dict(evaluated=evaluated, review=review.digest()))
        bound = cycle.bind_safety_review(
            work,
            review=review,
            context=ctx,
            reference_snapshot=snapshot,
            expected_review_sha256=review.digest(),
            expected_replay_sha256=ks.replay_pin_v1(
                review.digest(), ks.evaluate_offline_safety_kernel_boundary_v0(ctx).input_digest
            ),
            evaluation_time_utc=evaluated,
        )
        from src.experiments.scheduled_parallel_reviews_v1 import safety

        checked = safety(work)
        _require(
            checked["status"] == "VERIFIED_REPLAY"
            and checked["digest"] == digest_v1(bound)
            and checked["review"] == review.digest()
            and checked["snapshot"] == review.reference_snapshot_digest
            and checked["replay_correctness"] == bound["classification"] == guard["classification"],
            "GUARD_ATTRIBUTION",
        )
    publish_v1(path, result)
    _require(digest_v1(read_v1(path)) == digest_v1(result), "AUDIT_READBACK")
    return dict(
        status="ORIGINAL_CYCLES_VERIFIED",
        digest=digest_v1(result),
        cycles=len(events),
        confirmed=sum(bool(e["direction"]) for e in events),
        changed=sum(e["changed"] is True for e in events),
        guards=dict(Counter(e["guard"]["classification"] for e in events)),
    )
