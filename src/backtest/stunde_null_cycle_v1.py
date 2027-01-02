"""Non-authorizing ETH research cycle, from flat decision to simulated close.

The core owns sizing and exits. Full fills at the next causal mark, costs and
settlement are models. No venue, order port, account writes or learning.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from src.backtest import stunde_null_offline_v1 as entry
from src.backtest.cost_config_v0 import (
    resolve_economic_research_execution_cost_binding,
    resolve_effective_backtest_cost_config,
)
from src.backtest.okx_eth_perp_research_cost_grid_v1_constants import SOURCE_STEP29M_CONFIG
from src.execution.paper import futures_accounting as paper
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1, publish_v1
from src.ops import first_entry_mark_clock_v2 as host
from src.ops.exit_policy_producer_binding_v1.constants_v1 import FROZEN_PROFIT_PROTECTION_DISTANCE
from src.ops.exit_policy_producer_binding_v1.current_cursor_recovery_v1 import (
    require_current_cursor_continuity_v1,
)
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
    PositionEpisodeIdentityV1,
    PositionEpisodeScopeV1,
    open_position_episode_binding_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
    layer_c_derived_exit_policy_adverse_config_digest_v1,
)
from trading.master_v2.capital_risk_sizing_offline_replay_binding_adapter_v0 import (
    default_offline_replay_instrument_v0,
)


def _require(ok, reason):
    if not ok:
        raise ValueError("offline cycle: " + reason)


def _costs():
    cfg = json.loads((Path(__file__).resolve().parents[2] / SOURCE_STEP29M_CONFIG).read_bytes())
    spread = resolve_economic_research_execution_cost_binding(cfg)
    cost = resolve_effective_backtest_cost_config(cfg, research_execution_cost_binding=spread)
    _require(
        cost.taker_fee_bps > 0
        and cost.entry_slippage_bps > 0
        and cost.exit_slippage_bps > 0
        and spread.execution_price_observation_source == "MODELLED_NOT_OBSERVED"
        and cost.spread_application_policy == "RESEARCH_CONSERVATIVE_HALF_SPREAD_PER_LEG",
        "cost model",
    )
    return dict(
        config=cost.config_digest,
        spread_config=spread.config_digest,
        fee_bps=str(cost.taker_fee_bps),
        half_spread_bps=str(spread.conservative_half_spread_bps),
        entry_bps=str(cost.entry_slippage_bps),
        exit_bps=str(cost.exit_slippage_bps),
    )


def _event_ms(e):
    return int(e["mark_price_payload"]["data"][0]["ts"])


def _funding(archive, pin):
    # The forecast rate alone never proves a payment or absence of payments.
    attempt = read_v1(archive / "selected.json")["attempt"]
    _require(
        len(attempt) == 32 and all(ch in "0123456789abcdef" for ch in attempt), "funding attempt"
    )
    cap = read_v1(archive / "attempts" / attempt / "capture.json")
    _require(digest_v1(cap) == pin, "funding capture")
    raw = cap["context"]["funding"]
    data = json.loads(raw["raw"])["data"][0]
    if not data.get("fundingTime"):
        return None
    for field in ("fundingTime", "nextFundingTime"):
        if data.get(field):
            raw_time = data[field]
            _require(
                isinstance(raw_time, str) and raw_time.isascii() and raw_time.isdecimal(),
                "invalid settlement time",
            )
    t = int(data["fundingTime"])
    rate = D(data["fundingRate"])
    later = int(data["nextFundingTime"]) if data.get("nextFundingTime") else None
    _require(
        data["instId"] == "ETH-USDT-SWAP"
        and rate.is_finite()
        and t > entry.stamp(raw["received"]) * 1000
        and (later is None or later > t),
        "funding clock",
    )
    return dict(at_ms=t, rate=str(rate), next_ms=later)


def _open_episode(root, bound, revision, order, fill):
    identity = PositionEpisodeIdentityV1(
        entry.LANE_ID,
        bound.instrument_id,
        bound.venue_native_id,
        order.decision_id,
        order.side.lower(),
        PositionEpisodeScopeV1("stunde-null-offline", "INTERNAL_SIMULATED_EXECUTION"),
    )
    return open_position_episode_binding_v1(
        identity=identity,
        state_root=root / "exit",
        mode="create",
        repository_sha=revision,
        config_digest=layer_c_derived_exit_policy_adverse_config_digest_v1(
            profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
        ),
        writer_session_id=order.decision_id,
        entry_source_ref=digest_v1(fill),
        entry_price_basis="CONFIRMED_POSITION_ENTRY_PRICE",
        entry_price=float(fill["price"]),
        entry_event_time=fill["event_ms"] / 1000,
        entry_trading_epoch=int(order.trading_epoch),
    )


def _continuation(root, bound, admission, producer, e, episode, prior, safety, flat, entry_time):
    # Occupied scope marks are DECISION_CYCLE_ONLY. They advance the exit cursor
    # but must not overwrite the last admitted flat market sample (C1).
    # Verify both clocks before handing a confirmed zero position to MV2.
    lane = root / entry.ENTRY_MARK_STATE_DIRECTORY / entry.LANE_ID
    incoming = entry.load_current_productive_sidestate_confirmation_cursor_v1(lane)
    _require(incoming and digest_v1(incoming) == prior["cursor"], "cursor chain")
    require_current_cursor_continuity_v1(episode=episode, incoming=incoming, store_root=lane)
    old = entry.parse_current_productive_sidestate_confirmation_cursor_v1(incoming)
    accepted = (
        old.cap61_confirmation_state.observation_acceptance_state.last_accepted_observation_identity
    )
    frame = entry.read_current_core_entry_assessment_frame_v1(old)
    recorded = json.loads(old.entry_assessment_frame["market_context"]["canonical"])
    _require(
        accepted
        and accepted.venue_event_time == entry_time
        and frame["parent"]["decision_id"] == prior["decision_id"]
        and entry.stamp(recorded["market_event_time"]) == entry.stamp(prior["event_time"])
        and entry.stamp(prior["event_time"]) < _event_ms(e) / 1000,
        "continuation clocks",
    )
    cm = entry.build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
        mark_price_payload=e["mark_price_payload"],
        venue_native_id=bound.venue_native_id,
        index_from_index_tickers=e["index_tickers_payload"],
        mark_acquired_at_utc=e["mark_acquired_at_utc"],
        index_acquired_at_utc=e["index_acquired_at_utc"],
    )
    ts = cm.require_current_mark_clock_v1(observed_unix=e["observed_unix"])
    closes, c1 = host.extract_finalized_candle_closes_v1(e["candles_payload"])
    _require(c1 + 60 <= ts and ts == _event_ms(e) / 1000, "candle or mark clock")
    cyc = host.run_current_productive_master_v2_runtime_cycle_v1(
        bound_instrument=bound,
        cycle_id=e["cycle_id"],
        observed_unix=e["observed_unix"],
        mark_px=cm.mark_px,
        index_px=cm.index_px,
        bid_px=e["bid_px"],
        ask_px=e["ask_px"],
        volume=e["volume"],
        open_interest=e["open_interest"],
        funding_rate=e["funding_rate"],
        finalized_closes=closes,
        last_finalized_event_ts_unix=c1,
        accepted_c1_venue_event_time_unix=ts,
        venue_flat=flat,
        existing_position_side=host.ExistingPositionSide.NONE
        if flat
        else host.ExistingPositionSide(episode.identity.position_side),
        incoming_cursor=incoming,
        g17_typed_vol_producer=producer,
        canonical_price_provenance=cm,
        master_v2_reconciliation_admission=admission,
        position_episode_binding=None if flat else episode,
        position_episode_scope=None if flat else episode.identity.account_scope,
        occupied_scope_mark=not flat,
        simulated_entry_sizing=flat,
        explicit_killstate_active=safety,
        **host.productive_layered_core_bind_cycle_kwargs_v1(
            layered_core_store_root=lane, incoming_cursor=incoming
        ),
    )
    _require(
        cyc.replay_pass == "true" and cyc.cursor_restore_status == "restored",
        "occupied replay " + str(cyc.fail_reasons),
    )
    ev, i, _, policy = entry._checked_replay(cyc)
    host.persist_current_productive_sidestate_confirmation_cursor_v1(
        cyc.outgoing_cursor,
        store_root=lane,
        expected_prior_digest=host.current_productive_cursor_digest_v1(incoming),
    )
    saved = entry.load_current_productive_sidestate_confirmation_cursor_v1(lane)
    if not flat:
        require_current_cursor_continuity_v1(episode=episode, incoming=saved, store_root=lane)
    cursor = entry.parse_current_productive_sidestate_confirmation_cursor_v1(saved)
    last = cursor.cap61_confirmation_state.observation_acceptance_state.last_accepted_observation_identity
    _require(
        last
        and last.venue_event_time == (ts if flat else entry_time)
        and saved == cyc.outgoing_cursor.to_dict()
        and cursor.last_evaluated_trading_epoch == policy.trading_epoch == prior["epoch"] + 1
        and policy.instrument_id == cursor.instrument_id == bound.instrument_id
        and prior["after"] == i.state_switch.previous_side_state
        and cursor.side_state.value == i.state_switch.next_side_state
        and policy.position_state.value == ("flat_reconciled" if flat else "open_full")
        and policy.reconciliation_state.value == "reconciled"
        and policy.decision_outcome.value == ev.decision_outcome == cyc.decision_outcome
        and entry.stamp(i.market_context.decision_time) == e["observed_unix"]
        and entry.stamp(i.market_context.market_event_time) == ts,
        "occupied handoff",
    )
    return dict(
        event_time=i.market_context.market_event_time,
        c1_time=last.venue_event_time,
        decision_id=ev.decision_id,
        outcome=cyc.decision_outcome,
        epoch=policy.trading_epoch,
        decision_time=i.market_context.decision_time,
        exit_class=policy.exit_class.value,
        reasons=list(policy.reason_codes),
        reduce_only=policy.reduce_only,
        cursor=digest_v1(saved),
        previous_cursor=prior["cursor"],
        after=cursor.side_state.value,
        position_state=policy.position_state.value,
        observation_digest=digest_v1(e),
    ), i


def _fill(decision, e, position, order, unit, cost, *, lane=None):
    opening = position is None
    side = paper.FuturesSide(order.side.lower())
    buying = (side == paper.FuturesSide.LONG) == opening
    price = D(e["mark_price_payload"]["data"][0]["markPx"])
    qty = order.quantity if opening else position.qty
    if lane is not None:
        _require(
            int(e["book"]["ts"]) / 1000 > entry.stamp(decision["decision_time"]),
            "book not after decision",
        )
        qty = lane.qty if opening else position.qty
        executed, value, fx = lane.execution(e, buying, opening, qty)
        # The entire signed difference to mark is already in the depth price.
        displacement = (value - price * qty * unit) * (1 if buying else -1)
        extra = dict(fx=str(fx), turnover=str(value))
        spread = D(0)
    else:
        slip = D(cost["entry_bps" if opening else "exit_bps"]) / 10000
        half = D(cost["half_spread_bps"]) / 10000
        mark_value = paper.notional_value(mark_price=price, qty=qty, contract_size=unit)
        executed = price * (1 + (half + slip) * (1 if buying else -1))
        value = paper.notional_value(mark_price=executed, qty=qty, contract_size=unit)
        spread, displacement, extra = half * mark_value, slip * mark_value, {}
    fee = paper.apply_fee_on_notional(notional=value, fee_bps=D(cost["fee_bps"]))
    if opening:
        position = paper.FuturesPosition(
            order.instrument_id, side, qty, executed, price, -fee, D(0), fee
        )
    else:
        _require(
            decision["outcome"] == "exit"
            and decision["reduce_only"] is True
            and position.side == side
            and position.symbol == order.instrument_id,
            "full exit required",
        )
        position = paper.reduce_position(
            position, contract_size=unit, close_qty=qty, close_price=executed, fee_quote=fee
        )
    return position, dict(
        decision_id=decision["decision_id"],
        event_ms=_event_ms(e),
        received=e["mark_acquired_at_utc"],
        side="BUY" if buying else "SELL",
        mark=str(price),
        quantity=str(qty),
        price=str(executed),
        fee=str(fee),
        spread=str(spread),
        slippage=str(displacement),
        **extra,
        remaining=str(position.qty),
        source=digest_v1(e),
    )


def _summary(position, fills, unit, settlement, payment):
    first, last = fills
    _require(
        position.qty == 0
        and first["quantity"] == last["quantity"]
        and first["side"] != last["side"]
        and first["event_ms"] < last["event_ms"],
        "close reconciliation",
    )
    gross = paper.realize_pnl_on_close(
        side=position.side,
        entry_price=D(first["mark"]),
        close_price=D(last["mark"]),
        close_qty=D(first["quantity"]),
        contract_size=unit,
    )
    spread = sum(D(f["spread"]) for f in fills)
    slippage = sum(D(f["slippage"]) for f in fills)
    if "turnover" in first:
        # Use the sum of book levels for cash, including recurring VWAPs.
        executed = (D(last["turnover"]) - D(first["turnover"])) * (
            1 if first["side"] == "BUY" else -1
        )
        _require(gross - slippage == executed, "book turnover mismatch")
        average_pnl = paper.realize_pnl_on_close(
            side=position.side,
            entry_price=D(first["price"]),
            close_price=D(last["price"]),
            close_qty=D(first["quantity"]),
            contract_size=unit,
        )
        _require(
            position.realized_pnl == -D(first["fee"]) + (average_pnl - D(last["fee"])),
            "position accounting mismatch",
        )
        position = replace(position, realized_pnl=executed - position.fees_paid)
    _require(
        gross - spread - slippage - position.fees_paid == position.realized_pnl,
        "accounting mismatch",
    )
    covered = settlement and (
        last["event_ms"] < settlement["at_ms"]
        or (
            settlement["next_ms"]
            and last["event_ms"] < settlement["next_ms"]
            and (first["event_ms"] > settlement["at_ms"] or payment is not None)
        )
    )
    return dict(
        gross=str(gross),
        fees=str(position.fees_paid),
        spread=str(spread),
        slippage=str(slippage),
        before_funding=str(position.realized_pnl),
        funding=str(position.funding_pnl) if covered else None,
        model_net=str(position.realized_pnl + position.funding_pnl) if covered else None,
        funding_status="MODEL_BOUND" if covered else "INCOMPLETE",
    )


def _walk(
    root, packet, bound, admission, frames, settlement, safety_at, *, series=False, lane=None
):
    completed = []
    unit_spec = default_offline_replay_instrument_v0(bound.instrument_id)
    _require(
        lane is None or (series and lane.c.instrument_id == bound.instrument_id), "lane identity"
    )
    unit = unit_spec.contract_multiplier if lane is None else lane.c.contract_size
    costs = _costs() if lane is None else lane.costs
    fills = []
    steps = []
    position = None
    episode = None
    order = None
    prior = None
    pending = None
    payment = None
    net = None
    status = "END_FLAT"
    reason = None
    rejection = None
    last = None
    producer = None
    window = None
    for number, (e, quoted, received) in enumerate(frames, 1):
        instant = _event_ms(e)
        if last is not None:
            _require(0 < instant - last[0] <= 2000 and e["observed_unix"] >= last[1], "clock gap")
        last = (instant, e["observed_unix"])
        reason = entry._rejection(e, bound.venue_native_id, quoted, received)
        if reason:
            rejection = dict(ordinal=number, event_ms=instant, source=digest_v1(e))
            if status != "CLOSED_FLAT_CONFIRMED":
                status = "INPUT_REJECTED"
            break
        history = digest_v1(e["mark_candles_payload"])
        if window != history:
            producer = entry._history(root / str(number), bound, e)
            window = history
        row = dict(
            ordinal=number,
            event_ms=instant,
            source=digest_v1(e),
            observed=e["observed_unix"],
            mark=e["mark_price_payload"]["data"][0]["markPx"],
            quote_event=quoted,
            quote_received=received,
            position=str(position.qty) if position else "0",
        )
        steps.append(row)
        if position and position.qty and settlement and settlement["at_ms"] == instant:
            # At a fill/settlement tie, the archive cannot establish ordering.
            if pending is None or instant / 1000 <= entry.stamp(pending["decision_time"]):
                value = paper.notional_value(
                    mark_price=D(e["mark_price_payload"]["data"][0]["markPx"]),
                    qty=position.qty,
                    contract_size=unit,
                )
                position = paper.apply_funding_payment(
                    position, notional=value, funding_rate=D(settlement["rate"])
                )
                payment = dict(
                    event_ms=instant, notional=str(value), amount=str(position.funding_pnl)
                )
                row["payment"] = payment
        if pending:
            if instant / 1000 <= entry.stamp(pending["decision_time"]):
                row["wait"] = "EVENT_NOT_AFTER_DECISION"
                continue
            position, fill = _fill(pending, e, position, order, unit, costs, lane=lane)
            file = root / f"fill-{len(fills)}.json"
            publish_v1(file, fill)
            _require(read_v1(file) == fill, "fill readback")
            fills.append(fill)
            row["fill"] = len(fills)
            pending = None
            if not position.qty:
                net = _summary(position, fills[-2:], unit, settlement, payment)
                if lane is not None:
                    lane.settle(net, fills[-2:])
                status = "CLOSED"
                row["position"] = "0"
                continue
            entry_time = entry.stamp(prior["event_time"])
            episode_root = root / f"position-{len(completed) + 1}" if series else root
            episode = _open_episode(episode_root, bound, packet["repository_sha"], order, fill)
        if position is not None and status != "CLOSED_FLAT_CONFIRMED":
            step, i = _continuation(
                root,
                bound,
                admission,
                producer,
                e,
                episode,
                prior,
                number == safety_at,
                not position.qty,
                entry_time,
            )
            row["position"] = str(position.qty)
            row["decision"] = prior = step
            if net is None:
                if step["outcome"] == "exit":
                    _require(step["reduce_only"] is True, "exit must reduce")
                    pending = step
                    status = "EXIT_PENDING"
                elif step["outcome"] == "hold":
                    status = "OPEN"
                else:
                    status = "UNRESOLVED_MANAGEMENT"
                    break
                continue
            if not series:
                status = "CLOSED_FLAT_CONFIRMED"
                if step["outcome"] != "observe":
                    break
                continue
            # This same flat decision can already contain the next intent. Retain
            # the cursor and the bar history, retire only this position's state.
            completed.append(
                dict(first_fill=len(fills) - 1, confirmed_at=number, result=net, payment=payment)
            )
            position = episode = order = payment = net = None
            status = "END_FLAT"
            entering = step["outcome"] in ("enter_long", "enter_short")
            _require(entering == (i.canonical_order_intent is not None), "flat intent")
        else:
            result = entry._flat_step(root, bound, admission, producer, e)
            step = entry._decision(root, result, e, prior)
            row["position"] = "0"
            row["decision"] = prior = step
            i = result.cycle.replay.intermediate
            _require(
                i.entry_exit_decision.position_state.value == "flat_reconciled", "flat not consumed"
            )
            if net is not None:
                # Observe eligibility only, never issue or fill another position.
                if step["outcome"] == "observe":
                    continue
                break
            entering = result.status == "ENTRY_DECIDED"
        if entering:
            order = i.canonical_order_intent
            _require(
                order
                and order.decision_id == step["decision_id"]
                and order.instrument_id == bound.instrument_id
                and order.intent_action == step["outcome"].upper()
                and order.side == step["outcome"].split("_")[1].upper()
                and int(order.trading_epoch) == step["epoch"]
                and order.quantity_unit == "CONTRACTS"
                and order.quantity.is_finite()
                and order.quantity >= unit_spec.minimum_quantity
                and order.quantity % unit_spec.lot_size == 0
                and order.instrument_metadata_ref == "backtest_state_file_futures_metadata_v0"
                and not order.reduce_only
                and order.position_effect == "OPEN_OR_INCREASE",
                "entry size or side",
            )
            if lane is not None:
                # The generic replay quantity is diagnostic only in a native lane.
                if "simulated_quantity" in step:
                    step["upstream_reference_contracts"] = step.pop("simulated_quantity")
                step["native_sizing"] = lane.size(e, order, i)
            status = "ENTRY_PENDING"
            pending = step
        elif step["outcome"] not in ("observe", "no_action"):
            status = "UNRESOLVED_ENTRY"
            break
    follow_up = None
    if series:
        _require(
            len(fills)
            == 2 * len(completed) + (2 if net is not None else int(position is not None)),
            "episode count",
        )
    elif len(fills) == 2:
        _require(net is not None and not position.qty and not pending, "unreconciled close")
    if net is not None and status == "CLOSED_FLAT_CONFIRMED":
        follow_up = dict(
            outcome=prior["outcome"], decision_id=prior["decision_id"], execution="NONE"
        )
    body = dict(
        follow_up=follow_up,
        schema="stunde_null_offline_cycle.v1",
        source_revision=packet["repository_sha"],
        capture_sha256=packet["source_anchor"]["capture"],
        evaluated_input_sha256=digest_v1(
            [[s["source"], s["quote_event"], s["quote_received"]] for s in steps]
        ),
        instrument=bound.instrument_id,
        config=entry.canonical_decision_config_digest_v1(),
        costs=costs,
        simulation="NEXT_MARK_FULL_FILL",
        contract_multiplier=str(unit),
        contract_basis="SIMULATED_CRS",
        currency="USDT",
        scope="MODEL_ONLY",
        economic_evidence=False,
        runtime_authorization_effect="NONE",
        submission_effect="NONE",
        safety_scenario_at=safety_at,
        steps=steps,
        fills=fills,
        status=status,
        rejected=reason,
        first_rejection=rejection,
        position_side=position.side.value if position and position.qty else "flat",
        pending=pending["decision_id"] if pending else None,
        remaining=str(position.qty) if position else "0",
        funding_schedule=settlement,
        payment=payment,
        result=net,
    )
    if series:
        body.update(schema="stunde_null_offline_series.v1", completed=completed)
    if lane is not None:
        body.update(
            schema="stunde_null_ranked.v1",
            simulation="NEXT_EVENT_DEPTH_VWAP",
            contract_basis="ARCHIVED_NATIVE",
            currency=lane.c.quote,
            selection=lane.pick,
            initial_usdc=str(lane.cap),
            settled_usdc=str(lane.cash),
        )
    return dict(body=body, sha256=digest_v1(body))


def run_stunde_null_cycle_v1(archive: Path, *, capture_sha256: str) -> dict:
    """One cycle only. An optional next flat evaluation is never filled."""
    packet, q, r, bound, admission = entry._prepare(archive, capture_sha256)
    with (
        TemporaryDirectory(prefix="stunde-null-cycle-") as directory,
        accounting_decimal_context_v1(),
    ):
        return _walk(
            Path(directory),
            packet,
            bound,
            admission,
            ((e, q, r) for e in packet["events"]),
            _funding(archive, capture_sha256),
            None,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--capture-sha256", required=True)
    args = parser.parse_args()
    try:
        report = entry._isolated(
            run_stunde_null_cycle_v1, args.archive, capture_sha256=args.capture_sha256
        )
    except (ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
        parser.exit(1, f"invalid offline cycle: {exc}\n")
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    body = report["body"]
    return (
        0
        if (body["status"] == "CLOSED_FLAT_CONFIRMED" and body["result"]["model_net"] is not None)
        else 2
    )


if __name__ == "__main__":
    raise SystemExit(main())
