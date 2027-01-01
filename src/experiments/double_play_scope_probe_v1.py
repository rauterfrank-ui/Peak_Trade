"""Step 31. One local intervention at a time on a frozen Paper prefix."""

from dataclasses import is_dataclass, replace
from datetime import datetime
from decimal import Decimal as D
from enum import Enum
from functools import lru_cache
from math import isfinite, nextafter, inf
from pathlib import Path
from types import UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

from src.experiments.double_play_comparison_lock_v1 import digest
from src.ops.instrument_card_stream_v1 import plain
from src.ops.exit_policy_producer_binding_v1 import producers_v1 as exits
from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_numeric_entry_admission_v1 as admission,
)
from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as rp
from trading.master_v2 import double_play_entry_exit_policy_v0 as ee
from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1
from trading.master_v2.canonical_volatility_estimate_typed_consumption_contract_v1 import (
    CanonicalVolatilityEstimateV1,
)
from trading.master_v2.capital_risk_sizing_boundary_backtest_state_file_binding_adapter_v0 import (
    CapitalRiskSizingBacktestStateFileRecordV0,
)


def require(ok, reason):
    if not ok:
        raise ValueError("SCOPE_PROBE_" + reason)


# Step 06 card format. Reconstruct only fields declared by the local replay types.
@lru_cache(None)
def hints(t):
    return get_type_hints(
        t, localns={"CanonicalVolatilityEstimateV1": CanonicalVolatilityEstimateV1}
    )


def revive(t, v):
    if v is None or t is Any:
        return v
    o, args = get_origin(t), get_args(t)
    if o in (Union, UnionType):
        choices = [a for a in args if a is not type(None)]
        if len(choices) == 1:
            return revive(choices[0], v)
        for a in choices:
            if is_dataclass(a) and isinstance(v, dict) and set(v) == set(hints(a)):
                return revive(a, v)
        return v
    if o in (tuple, list):
        return o(revive(args[0 if args[-1] is ... else i], x) for i, x in enumerate(v))
    if t is datetime:
        return datetime.fromisoformat(v)
    if t in (D, Path) or (isinstance(t, type) and issubclass(t, Enum)):
        return t(v)
    if is_dataclass(t):
        names = hints(t)
        return t(**{k: revive(names[k], x) for k, x in v.items()})
    return v


def restore(raw):
    require(raw["regime_bull_bear_switch_evidence_path"] is None, "PATH")
    obj = revive(rp.IntegratedOfflineReplayInputV1, raw)
    boundary = revive(
        CapitalRiskSizingBacktestStateFileRecordV0,
        obj.current_instrument_capital_risk_sizing_boundary_state_file,
    )
    obj = replace(obj, current_instrument_capital_risk_sizing_boundary_state_file=boundary)
    require(plain(obj) == raw, "ROUNDTRIP")
    return obj


def change(obj, field, value):
    updated = replace(obj, **{field: value})
    require(
        [k for k in vars(obj) if getattr(obj, k) != getattr(updated, k)] == [field], "SINGLE_CHANGE"
    )
    return updated


def policy_input(i, m):
    return ee.DoublePlayEntryExitPolicyInputV0(
        i.instrument_id,
        i.trading_epoch,
        i.context_reference,
        m.composition_result,
        rp._side_state_to_entry_exit_direction(m.state_switch.next_side_state),
        i.position_state,
        i.reconciliation_state,
        i.trading_gate,
        i.safety_mode,
        m.market_context.data_integrity_status,
        m.market_context.clock_trust_status,
        m.market_context.clock_trust_status.value == "trusted",
        i.cooldown_pass,
        i.existing_position_side,
        i.venue_flat,
        i.scope_adverse_exit_signal,
        i.profit_protection_signal,
        i.time_exit_signal,
        i.strategy_invalidation_signal,
        i.hard_risk_reduction_signal,
        i.safety_exit_signal,
        True,
        "",
        policy_version=i.policies.entry_exit.policy_version,
    )


def decide(data, policy):
    data = replace(data, input_digest=ee.compute_entry_exit_policy_input_digest(data))
    result = ee.evaluate_double_play_entry_exit_policy_v0(data, policy)
    require(
        result.input_digest == data.input_digest and not result.position_flip_allowed, "EXIT_READER"
    )
    return result


def economic(i, m, data, probe):
    """Replay one archived boundary through survival, strategy, composition and policy."""
    from trading.master_v2 import double_play_composition_matrix_v1 as co
    from trading.master_v2 import suitability_binding_v1 as st
    from trading.master_v2 import survival_assessment_v1 as su

    a = m.bear_assessment
    field, v = probe["field"], probe["value"]
    si = rp._survival_input_for_assessment(i, a)
    registry = i.strategy_registry
    if field == "expected_gross_edge":
        si = replace(si, cost_inputs=change(si.cost_inputs, field, v))
    elif field in vars(si.metric_inputs):
        si = replace(si, metric_inputs=change(si.metric_inputs, field, v))
    elif field in ("disabled", "confidence_score"):
        (item,) = registry.entries
        i = replace(i, strategy_registry=replace(registry, entries=(change(item, field, v),)))
    else:
        require(
            field
            in (
                "direction_state",
                "trading_gate",
                "data_integrity_state",
                "clock_trust_valid",
                "cooldown_pass",
            ),
            "FIELD",
        )
        data = change(data, field, type(getattr(data, field))(v))
    s = rp.evaluate_survival_assessment_v1(si, i.policies.survival)
    u = rp.evaluate_suitability_binding_v1(
        rp._suitability_input_for_assessment(i, a, s), i.policies.suitability
    )
    candidate = rp.build_single_lane_composition_candidate_v1(
        long_assessment=None,
        long_survival=None,
        long_suitability=None,
        short_assessment=a,
        short_survival=s,
        short_suitability=u,
    )
    ci = co.DoublePlaySingleLaneCompositionInputV1(
        a.instrument_id,
        a.trading_epoch,
        i.context_reference,
        candidate,
        i.previous_composition_direction_state,
        i.position_management_context,
        i.last_evaluated_trading_epoch,
        True,
        "",
        policy_version=i.policies.composition.policy_version,
    )
    ci = replace(ci, input_digest=rp.compute_composition_input_digest(ci))
    c = rp.evaluate_double_play_composition_matrix_v1(ci, i.policies.composition)
    e = decide(replace(data, composition_result=c), i.policies.entry_exit)
    actual = dict(
        field=field,
        value=v,
        survival=s.status.value,
        net=s.net_expected_edge,
        survival_reasons=list(s.reason_codes),
        blocked=list(s.blocked_reasons),
        failed=list(s.hard_fail_reasons),
        suitability=u.status.value,
        strategy_reasons=list(u.reason_codes),
        composition=c.composition_status.value,
        decision=e.decision_outcome.value,
        entry_reasons=list(e.reason_codes),
    )
    serializers = dict(
        bear_survival=su.serialize_survival_result_canonical,
        bear_suitability=st.serialize_suitability_result_canonical,
        composition=co.serialize_composition_result_canonical,
        entry=ee.serialize_entry_exit_policy_decision_canonical,
    )
    actual["matched"] = {
        k: fn(before) == fn(after)
        for (k, fn), before, after in zip(
            serializers.items(),
            (m.bear_survival, m.bear_suitability, m.composition_result, m.entry_exit_decision),
            (s, u, c, e),
            strict=True,
        )
    }
    require(actual == probe, "LEGACY_" + field)
    return dict(**actual, consumer=e.input_digest)


def replay(i):
    r = rp.run_integrated_offline_trading_logic_replay_v1(i)
    require(r.replay_pass, "REPLAY")
    return r.intermediate


def assess(m):
    a = m.bear_assessment or m.bull_assessment
    return dict(
        side=a.side.value if a else None,
        reasons=a.reason_codes if a else (),
        strength=a.signal_strength if a else None,
        confidence=a.confidence if a else None,
        assessment=a.status.value if a else None,
        progress=digest(plain(m.directional_confirmation_progress_after)),
        direction=rp._side_state_to_entry_exit_direction(m.state_switch.next_side_state).value,
        composition=m.composition_result.composition_status.value,
        decision=m.entry_exit_decision.decision_outcome.value,
        consumer=m.entry_exit_decision.input_digest,
    )


def opening(i, row, case):
    require(
        i.venue_flat
        and i.trading_epoch == row["epoch"]
        and i.input_digest == row["prepared_input_digest"]
        and i.canonical_market_context.input_digest == row["market_context_digest"],
        "OPENING",
    )
    m = replay(i)
    base = assess(m)
    require(
        base["decision"] == row["outcome"] and base["composition"] == row["composition"],
        "OPEN_RESULT",
    )
    policy = i.policies.directional
    progress = plain(m.directional_confirmation_progress_after)["bear_confirmation_state"]
    require(
        progress["distinct_confirmation_observation_count"] == row["count"]
        and progress["assessment_state"] == row["after"],
        "PROGRESS",
    )
    probes = {}
    for field in (
        "observe_signal_threshold",
        "candidate_signal_threshold",
        "confirmation_signal_threshold",
        "confirmation_epochs",
    ):
        old = getattr(policy, field)
        new = old + 1 if field == "confirmation_epochs" else nextafter(old, inf)
        if (
            field == "confirmation_signal_threshold"
            and base["strength"] is not None
            and base["strength"] >= old
        ):
            new = nextafter(base["strength"], inf)
        edited = replace(
            i, policies=replace(i.policies, directional=change(policy, field, new)), input_digest=""
        )
        probes[field] = dict(before=old, after=new, result=assess(replay(edited)))
    scope = change(i, "confirmation_epochs", i.confirmation_epochs + 1)
    probes["scope_epochs"] = dict(
        before=i.confirmation_epochs,
        after=scope.confirmation_epochs,
        result=assess(replay(replace(scope, input_digest=""))),
    )
    result = dict(
        epoch=row["epoch"],
        card=row["card"],
        input=i.input_digest,
        known=i.canonical_market_context.decision_time,
        elementary=direction(i),
        sealed_scope=i.layered_core_authority_seal is not None,
        observation=row["distinct"],
        count=row["count"],
        base=base,
        probes=probes,
    )
    require(result["elementary"]["observed"]["lane"] == base["side"], "LANE")
    if base["composition"] == "short_selected":
        data = policy_input(i, m)
        require(decide(data, i.policies.entry_exit) == m.entry_exit_decision, "ENTRY_POLICY")
        for side in (
            ee.EntryExitDirectionState.LONG_ARMED,
            ee.EntryExitDirectionState.SHORT_ARMED,
            ee.EntryExitDirectionState.NEUTRAL,
        ):
            if side == data.direction_state:
                continue
            direct = decide(change(data, "direction_state", side), i.policies.entry_exit)
            result.setdefault("direction", {})[side.value] = dict(
                outcome=direct.decision_outcome.value, consumer=direct.input_digest
            )
        if base["decision"] == "enter_short":
            result["economic"] = [economic(i, m, data, v) for v in case["variants"]]
            si = rp._survival_input_for_assessment(i, m.bear_assessment)
            require(
                plain(si.cost_inputs) == case["original"]["costs"]
                and plain(si.metric_inputs) == case["original"]["metrics"],
                "COSTS",
            )
            restricted, reasons = admission.restrict_slot_scenario_entry_v1(i)
            current, preview, extra = admission.prepare_current_productive_numeric_entry_v1(
                restricted, replay_runner=rp.run_integrated_offline_trading_logic_replay_v1
            )
            outcome = preview or rp.run_integrated_offline_trading_logic_replay_v1(current)
            require(
                not extra
                and reasons
                and outcome.replay_pass
                and outcome.evidence.decision_outcome == "blocked",
                "CURRENT",
            )
            result.update(
                current_reasons=reasons,
                current=outcome.evidence.decision_outcome,
                historical_fill=case["paper"]["fill"],
                costs=plain(si.cost_inputs),
                metrics=plain(si.metric_inputs),
            )
    return result


def replay_extreme(regime: NakedRegimeV1, reference: float, mark: float) -> float:
    """Historical mark-only extreme for the Step 31 and I37 comparisons."""
    require(isfinite(reference) and reference > 0 and isfinite(mark) and mark > 0, "GEOMETRY")
    return max(reference, mark) if regime is NakedRegimeV1.BULL else min(reference, mark)


def mechanical(instrument, regime, reference, mark, distance):
    require(
        all(type(v) in (float, int) and isfinite(v) and v > 0 for v in (reference, mark, distance)),
        "GEOMETRY",
    )
    # Frozen Step 31 counterfactual only. Producers must never invoke decision
    # layers. The original observation is checked by occupied() before varying D.
    regime = NakedRegimeV1(regime)
    bull = regime is NakedRegimeV1.BULL
    anchor, price = float(reference), float(mark)
    extreme = replay_extreme(regime, anchor, price)
    counter = max(0.0, extreme - price if bull else price - extreme)
    turn = counter >= float(distance)
    opposite = NakedRegimeV1.BEAR if bull else NakedRegimeV1.BULL
    return dict(
        extreme=extreme,
        counter=counter,
        distance=distance,
        switch=turn,
        after=(opposite if turn else regime).value,
        persisted=price if turn else extreme,
    )


def retry(r, t, book):
    """The original trigger is frozen. A blocked packet cannot count as a fill."""
    attempts = t["attempts"]
    require(
        attempts
        and t["decision"] == r["decision"] == book["decision"]
        and t["trigger_mark"] == r["mark"]
        and t["counter"] == r["L9_counter"]
        and float(t["distance"]) == r["distance"]
        and t["current"] == r["contracts"],
        "TRIGGER",
    )
    trace = []
    prior = 0
    for n, a in enumerate(attempts):
        final = n == len(attempts) - 1
        require(
            prior < a["stamp"]
            and a["event"]
            <= datetime.fromisoformat(a["received"].replace("Z", "+00:00")).timestamp()
            <= a["stamp"]
            and a["status"] == ("NET_REVERSAL_BOOKED" if final else "REVERSAL_BLOCKED")
            and (final or a["reasons"]),
            "ATTEMPT",
        )
        prior = a["stamp"]
        check = a["review"]
        confirmed = True
        if n:
            require(
                check
                and check["event"] == a["event"] > t["trigger_time"]
                and check["mark_sha256"] == a["inputs"]["mark"]
                and check["reference"] == t["reference"],
                "RETRY",
            )
            fresh = mechanical(
                r["exit_inputs"]["instrument_id"],
                r["regime_pre"],
                check["reference"],
                float(a["mark"]),
                check["distance"],
            )
            confirmed = fresh["switch"]
            require(
                fresh["counter"] == check["counter_move"] and confirmed is check["confirmed"],
                "REVIEW",
            )
        else:
            require(
                check is None and a["event"] == t["trigger_time"] and float(a["mark"]) == r["mark"],
                "INITIAL",
            )
        liq = a["liquidity"]
        trace.append(
            dict(
                event=a["event"],
                received=a["received"],
                stamp=a["stamp"],
                source=a["receipt"],
                book=a["inputs"]["book"],
                mark=a["mark"],
                spread_bps=liq and liq["spread_bps"],
                reasons=a["reasons"],
                original=a["status"],
                original_impulse=True,
                current_impulse=confirmed,
                review=check,
                comparison=("SAME_BLOCK" if not final else "SAME_FILL" if confirmed else "VETO"),
            )
        )
    f = t["fill"]
    ack = t["confirmation"]
    require(
        f["event_time_unix"] == prior == book["stamp"]
        and trace[-1]["book"] == book["book_sha256"]
        and f["fill_id"] == ack["fill_id"]
        and ack["decision_id"] == r["decision"]
        and D(f["quantity"]) == abs(D(t["target"]) - D(t["current"]))
        and D(f["fee"]) == D(f["notional"]) * D(t["fee_rate"])
        and D(f["fee"]) == D(t["costs"]["net_fee"])
        and D(f["slippage_cost"]) == D(t["costs"]["net_slippage"]),
        "FILL",
    )
    return dict(
        attempts=trace,
        fill=f,
        confirmation=ack["binding_digest"],
        comparison=trace[-1]["comparison"],
        first_signal_difference=next(
            (k for k, a in enumerate(trace) if not a["current_impulse"]), None
        ),
    )


def protect(r, distance):
    require(isfinite(distance) and distance > 0, "PROTECTION")
    return exits.evaluate_profit_protection_producer_v1(
        has_open_position=True,
        existing_position_side=r["side"],
        entry_price=float(r["entry_price"]),
        mark_price=r["mark"],
        profit_protection_distance=distance,
    )


def outcome(data, policy):
    e = decide(data, policy)
    return dict(decision=e.decision_outcome.value, reasons=e.reason_codes, consumer=e.input_digest)


def occupied(i, r, book, tick):
    import json

    m = replay(i)
    data = policy_input(i, m)
    require(
        not i.venue_flat
        and i.input_digest == r["input_digest"]
        and i.current_price == r["mark"]
        and r["decision"] == book["decision"]
        and r["episode"] == book["episode"]
        and r["contracts"] == book["old"]
        and r["side"] == i.existing_position_side.value
        and (D(r["contracts"]) > 0) == (r["side"] == "long") == (r["regime_pre"] == "bull")
        and r["mark"] * r["L6_sigma"] == r["distance"] == i.layered_core_authority_seal.d_t
        and i.canonical_market_context.volatility_estimate == r["L6_sigma"]
        and m.bear_assessment is None
        and m.bull_assessment is None
        and digest(plain(m.directional_confirmation_progress_after))
        == r["confirmation_out"]
        == r["confirmation_in"]
        and json.loads(ee.serialize_entry_exit_policy_input_canonical(data)) == r["exit_inputs"]
        and decide(data, i.policies.entry_exit) == m.entry_exit_decision
        and m.entry_exit_decision.input_digest == r["exit_input_digest"]
        and m.entry_exit_decision.decision_outcome.value == r["outcome"],
        "OCCUPIED",
    )
    d = r["distance"]

    def step(distance):
        return mechanical(
            i.instrument_id, r["regime_pre"], r["L8_reference_before"], r["mark"], distance
        )

    base = step(d)
    require(
        base
        == dict(
            extreme=r["L8_reference_after"],
            counter=r["L9_counter"],
            distance=d,
            switch=r["L10_reset"],
            after=r["regime_post"],
            persisted=r["reference_persisted"],
        )
        and base["switch"]
        == data.strategy_invalidation_signal.triggered
        == (r["outcome"] == "exit"),
        "STEP",
    )
    pol = i.policies.entry_exit
    variants = {}
    for name, value in (
        ("wide", d * 1.10),
        ("below", nextafter(d, 0)),
        ("above", nextafter(d, inf)),
    ):
        test = step(value)
        edited = data
        if test["switch"] != base["switch"]:
            edited = change(
                data,
                "strategy_invalidation_signal",
                ee.PolicySignalV0(test["switch"], "scope_probe"),
            )
        variants[name] = dict(distance=value, switch=test["switch"], **outcome(edited, pol))
    entry = float(r["entry_price"])
    frozen = exits.FROZEN_PROFIT_PROTECTION_DISTANCE
    profit = protect(r, frozen)
    require(profit.triggered == data.profit_protection_signal.triggered and tick > 0, "PROFIT")
    for name, value in (("one_tick", tick), ("one_bp", entry / 10000), ("one_d", d)):
        signal = protect(r, value)
        edited = replace(
            data, profit_protection_signal=ee.PolicySignalV0(signal.triggered, signal.reason_code)
        )
        variants[name] = dict(
            distance=value,
            triggered=signal.triggered,
            producer=signal.inputs_digest,
            **outcome(edited, pol),
        )
    return dict(
        decision=r["decision"],
        episode=r["episode"],
        epoch=r["epoch"],
        side=r["side"],
        input=i.input_digest,
        known=r["decision_time"],
        mark=r["mark"],
        entry=r["entry_price"],
        sigma=r["L6_sigma"],
        before=r["L8_reference_before"],
        base=base,
        original=outcome(data, pol),
        variants=variants,
        cohort=book["cohort"],
        protection=dict(
            frozen=frozen,
            ticks=frozen / tick,
            bps=frozen / entry * 10000,
            units_d=frozen / d,
            triggered=profit.triggered,
            favorable=(r["mark"] - entry) * (1 if r["side"] == "long" else -1),
        ),
        windows={
            h: {
                k: w[k]
                for k in (
                    "status",
                    "exit_status",
                    "known_at",
                    "end",
                    "receipt",
                    "exit_minus_hold",
                    "turn_minus_exit",
                    "turn_minus_hold",
                    "protection_warning",
                )
                if k in w
            }
            for h, w in book["windows"].items()
        },
    )


def close_quote(book, position, unit, entry, fee):
    """Average-entry Paper convention. No successor quantity and no second slip charge."""
    require(position and unit > 0 and entry > 0 and 0 <= fee < 1, "QUOTE")
    side = "SELL" if position > 0 else "BUY"
    quote = book.execution_v1(side, abs(position))
    if quote is None:
        return dict(status="DEPTH")
    amount = quote[1] * unit
    initial = abs(position) * unit * entry
    gross = (amount - initial) * (1 if position > 0 else -1)
    fees = (initial + amount) * fee
    return dict(
        status="BOOK_ONLY",
        side=side,
        turnover=str(amount),
        gross=str(gross),
        fees=str(fees),
        net=str(gross - fees),
    )


def mandatory(data, policy):
    results = {}
    for field, want in (
        ("safety_exit_signal", "exit"),
        ("hard_risk_reduction_signal", "reduce"),
        ("time_exit_signal", "exit"),
        ("scope_adverse_exit_signal", "reduce"),
        ("strategy_invalidation_signal", "exit"),
        ("profit_protection_signal", "exit"),
    ):
        injected = change(data, field, ee.PolicySignalV0(True, "control"))
        result = outcome(injected, policy)
        require(result["decision"] == want, "MANDATORY")
        results[field] = result
    return results


def direction(i):
    """C1 input versus an equal-mark control at the direction reader only."""
    from trading.market_state.elementary_direction_v1 import evaluate_elementary_direction_v1

    carrier, a, session, venue, instrument = rp._resolve_c3_confirmation_binding_v1(i)
    current = a.observation_identity.mark_price if a.observation_identity else i.current_price
    actual = rp.evaluate_elementary_direction_from_observation_acceptance_v1(
        a, bound_instrument_key=a.state_before.bound_instrument_key, current_mark=current
    )

    def consume(value):
        life = rp.apply_single_lane_confirmation_lifecycle_v1(
            prior_carrier=carrier,
            elementary=value,
            observation_acceptance_result=a,
            session_id=session,
            venue=venue,
            instrument=instrument,
        )
        return dict(
            elementary=plain(value),
            lane=life.presence.selected_side.value if life.presence.is_active else None,
        )

    control = None
    if actual.previous_mark is not None and actual.current_mark != actual.previous_mark:
        control = consume(
            evaluate_elementary_direction_v1(
                previous_mark=actual.previous_mark, current_mark=actual.previous_mark
            )
        )
    return dict(observed=consume(actual), equal_mark_control=control)


def first_hits(rows):
    """Only the first change in each original episode is a possible early exit."""
    result = {}
    for name in ("one_tick", "one_bp", "one_d"):
        first = {}
        for row in rows:
            if name in row["changed"]:
                first.setdefault(row["episode"], row)
        summary = dict(
            episodes=len(first),
            positive=0,
            nonpositive=0,
            depth_missing=0,
            decisions=[r["decision"] for r in first.values()],
            versus_hold={},
        )
        for row in first.values():
            q = row["quote"]
            if q["status"] == "DEPTH":
                summary["depth_missing"] += 1
            else:
                summary["positive" if D(q["net"]) > 0 else "nonpositive"] += 1
        for h in ("30", "60", "180"):
            counts = dict(better=0, worse=0, tie=0, unknown=0)
            for row in first.values():
                w = row["windows"][h]
                if w["exit_status"] != "BOOK_ONLY":
                    counts["unknown"] += 1
                else:
                    diff = D(w["exit_minus_hold"])
                    counts["better" if diff > 0 else "worse" if diff < 0 else "tie"] += 1
            summary["versus_hold"][h] = counts
        result[name] = summary
    return result
