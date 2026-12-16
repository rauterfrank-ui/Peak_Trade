"""Step 15. Isolated Paper accounts, no execution outside the accounting kernel."""

from decimal import Decimal as D

from src.experiments import double_play_forecast_v1 as study
from src.experiments.double_play_comparison_v1 import leg
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_continuation_v1 as pc

ROLES = ("original", "baseline", "candidate", "hold", "pause", "random")


def require(ok, reason):
    if not ok:
        raise ValueError("PATH_" + reason)


def rules():
    return dict(
        schema="double_play_paths.v1",
        roles=list(ROLES),
        primary="base",
        start="ORIGINAL_OPENING_SHARED_PREFIX_UNTIL_FIRST_AVAILABLE_PRIMARY",
        missing_after_start="UNRESOLVED_NO_REPLACEMENT",
        turn="REPRICE_ORIGINAL_ONLY_WHILE_SAME_STATE_AND_ADMITTED_EXIT",
        close="FULL_REDUCE_AT_SAME_BOOK_THEN_NO_REENTRY_UNTIL_END",
        hold="ONLY_WHILE_PERMITTED_STOP_BEFORE_MANDATORY_EXIT",
        pause="CLOSE_FIRST_ELIGIBLE_EXIT_THEN_FLAT",
        veto="UNRESOLVED_PENDING_REVIEW_NO_ARCHIVED_SUCCESSOR",
        control="SEPARATE_SHA256_LOW_BIT_OF_SEED_SESSION_AND_PACKET_ZERO_CLOSE_ONE_TURN",
        match="EXACT_ACTIVITY_MARKET_SECONDS_AND_MARGIN_SECONDS_NO_RETRY",
        effect="PAIRED_MARKED_EQUITY_AT_EACH_FILL_AND_LAST_BOOK_AFTER_COSTS",
        sensitivity="REMOVE_LARGEST_ABSOLUTE_INCREMENT_FIRST_ON_TIE",
        terminal="LAST_PACKET_BEFORE_ACTION_FULL_DEPTH_CLOSE_VALUATION_ONLY",
        independent_test_allowed=False,
        authority="NONE",
        productive_apply_authorized=False,
    )


def signed(account):
    p = account.position
    if not p or not p.qty:
        return D(0)
    return p.qty if p.side.value.upper() == "LONG" else -p.qty


def state(account, held, stop, reserve):
    portfolio = account.portfolio_state()
    risk = account.risk_state()
    pos = signed(account)
    equity = portfolio.equity
    require(
        held >= 0
        and reserve >= 0
        and (bool(pos) == (held > 0) == (stop is not None))
        and (pos or reserve == 0)
        and portfolio.funding_pnl == 0,
        "POSITION",
    )
    return dict(
        position=str(pos),
        entry=str(account.position.entry_price) if pos else None,
        equity=str(equity),
        realized=str(portfolio.realized_pnl),
        floating=str(portfolio.unrealized_pnl),
        fees=str(portfolio.cumulative_fees),
        funding=str(portfolio.funding_pnl),
        notional=str(risk.notional),
        booked_margin=str(held),
        free=str(equity - held),
        current_margin=str(risk.initial_margin_required),
        maintenance=str(risk.maintenance_margin_required),
        liquidation=risk.liquidation_proximity,
        stop=str(stop) if stop is not None else None,
        stop_crossed=bool(pos and (account.last_mark - stop) * (1 if pos > 0 else -1) <= 0),
        exit_and_funding_allowance=str(reserve),
        fills=portfolio.fill_count,
    )


def protection(fill, costs, unit, turn=None):
    if turn is None:
        reserved = sum(
            D(costs[k])
            for k in ("closing_fee_allowance", "closing_slippage_allowance", "funding_allowance")
        )
        distance = (D(costs["loss_with_costs"]) - fill.fee - fill.slippage_cost - reserved) / (
            fill.quantity * unit
        )
    else:
        reserved = sum(
            D(costs[k])
            for k in ("exit_fee_allowance", "exit_slippage_allowance", "funding_allowance")
        )
        distance = D(turn["distance"])
    stop = pc.derive_protective_stop_price_from_adverse_exit_v0(
        selected_side="long" if fill.side == "BUY" else "short",
        reference_price=fill.mark_price,
        adverse_exit_distance=distance,
    )
    require(
        stop is not None and distance > 0 and (turn is None or stop == D(turn["stop"])),
        "PROTECTION",
    )
    return stop, reserved


def checkpoint(account, result, booking, capital, binding, prior):
    p = account.portfolio_state()
    held = account.risk_state().initial_margin_required
    require(
        result.ok
        and result.accounting_output_digest == booking["accounting"] == capital["accounting_digest"]
        and account.fill_order[-1] == capital["fill"] == booking["fill"]
        and capital["selection"] == binding
        and D(capital["before"]) == prior
        and D(capital["after"]) == held
        and D(capital["free_at_fill"]) == p.equity - held
        and D(capital["equity"]) == D(booking["equity"]) == p.equity
        and D(booking["fees_total"]) == p.cumulative_fees
        and D(booking["target"]) == signed(account)
        and held <= p.equity
        and p.funding_pnl == 0,
        "CHECKPOINT",
    )
    return held


def reduction(point, old, binding, stamp):
    """Only the current book and own quantity. No inherited reverse fill or VWAP."""
    proof = leg(point, -old)
    if proof is None:
        return None
    qty = abs(old)
    amount = D(proof["turnover"])
    ref = qty * point.unit * point.mark
    slip = max(D(0), ref - amount if old > 0 else amount - ref)
    return pc.SimulatedFillInputV1(
        fill_id="step15:"
        + digest(dict(binding=binding, source=point.source, terms=proof, at=stamp)),
        instrument_id=binding["native"],
        quantity=qty,
        side=proof["side"],
        mark_price=point.mark,
        fill_price=amount / (qty * point.unit),
        notional=amount,
        fee=D(proof["fee"]),
        slippage_cost=slip,
        reduce_only=True,
        event_time_unix=stamp,
    )


def liquidate(account, point, binding, stamp, *, valuation=False):
    old = signed(account)
    require(old and point.book_time <= point.observed <= stamp < point.deadline, "CLOSE_TIME")
    fill = reduction(point, old, binding, stamp)
    if fill is None:
        return None
    owner = pc.ProductiveFuturesAccountingSessionV1
    trial = owner.from_durable_dict(account.to_durable_dict())
    result = trial.apply_fill(fill)
    # A valuation is made on a copy. Neither a hypothetical nor an unconfirmed
    # reduction can release any external slot reservation.
    require(
        result.ok
        and not signed(trial)
        and trial.fill_order == account.fill_order + [fill.fill_id]
        and trial.risk_state().initial_margin_required == 0
        and trial.cumulative_fees == account.cumulative_fees + fill.fee,
        "CLOSE_CONFIRMATION",
    )
    proof = dict(
        kind="END_VALUATION" if valuation else "SIMULATED_REDUCE_CONFIRMED",
        levels=leg(point, -old)["levels"],
        fill=fill.to_dict(),
        accounting=result.accounting_output_digest,
        equity=str(trial.portfolio_state().equity),
    )
    return trial, proof


def reverse(account, point, execution, ctx):
    t, market = execution
    old = signed(account)
    require(
        old == point.old
        and market.mark == point.mark
        and market.book == point.book
        and market.observed_unix == point.observed
        and market.trade_deadline == point.deadline,
        "MARKET",
    )
    planner = pc.PaperReversalPlannerV1(account, ctx["budget"], ctx["bound"], point.deadline)
    proposal = planner.prepare(
        market,
        lambda: point.stamp,
        "long" if old > 0 else "short",
        point.distance,
        decision_id=point.decision,
        assessment_digest=t["frame"],
    )
    require("fill_terms" in proposal, "SIZING")
    priced = pc.price_slot2_reversal_v1(proposal, market, account, ctx["budget"])
    require(
        "fill_terms" in priced
        and priced["costs"] == t["costs"]
        and priced["protective_stop"] == t["stop"],
        "COST",
    )
    target = D(priced["target_contracts"])
    fill = pc.SimulatedFillInputV1(fill_id=t["fill"]["fill_id"], **priced["fill_terms"])
    require(
        target == point.target
        and fill == pc._fill(t["fill"])
        and fill.quantity == abs(target - old)
        and fill.fee == point.fee * fill.notional,
        "REPRICE",
    )
    return account.apply_simulated_net_reversal_v1(
        fill, current_contracts=old, target_contracts=target
    ), fill


def policy(role, signal, started, seed):
    if role == "original":
        return "TURN", None, started
    if signal is None:
        return "VETO_PENDING", None, started
    if role == "hold":
        return "MANDATORY_EXIT", None, started
    if role == "pause":
        return "CLOSE", None, started
    if signal["candidate"] is None:
        if started and role == "candidate":
            return "NO_FORECAST", None, started
        return "TURN" if started else "PREFIX", None, started
    if role == "random":
        draw = digest(dict(seed=seed, session=signal["session"], packet=signal["packet"]))
        return ("TURN" if int(draw, 16) % 2 else "CLOSE"), draw, True
    return signal["candidate"] if role == "candidate" else "TURN", None, True


def run(ctx, role):
    """Once flat only the market clock, mark and independent cursor advance."""
    require(role in ROLES, "ROLE")
    opening = ctx["opening"]
    fill = pc._fill(opening["fill"])
    account = pc.ProductiveFuturesAccountingSessionV1(ctx["contract"], ctx["initial"])
    binding = ctx["binding"]
    result = account.apply_fill(fill)
    held = checkpoint(account, result, ctx["books"][0], ctx["capital"], binding["selection"], D(0))
    stop, reserve = protection(fill, opening["costs"], account.contract.contract_size)
    episode = opening["episode_id"]
    cursor = opening["c1_publication"]["cursor_digest"]
    exposure = margin_time = D(0)
    stamp = D(str(fill.event_time_unix))
    deadline = opening["costs"]["next_funding_unix"]
    known = stamp
    started = False
    status = "COMPLETE"
    events = []
    reduction_id = None
    parent = digest(dict(path=ctx["identity"], role=role, binding=binding, opening=fill.fill_id))
    initial = state(account, held, stop, reserve)
    terminal = None
    for i, point in enumerate(ctx["points"]):
        now = D(str(point.observed))
        require(known < now and point.book_time <= point.observed, "CLOCK")
        old = signed(account)
        before = held
        market_id = ctx["markets"][i]
        waiting = []
        if old and point.switched:
            for attempt in ctx["turns"][point.decision][0]["attempts"][:-1]:
                at = D(str(attempt["stamp"]))
                require(
                    known < at < now
                    and attempt["status"] == "REVERSAL_BLOCKED"
                    and attempt["reasons"],
                    "PENDING",
                )
                account.mark_to_market(D(attempt["mark"]))
                snapshot = state(account, held, stop, reserve)
                require(
                    D(snapshot["equity"]) > D(snapshot["maintenance"]) and at < D(str(deadline)),
                    "PENDING_RISK",
                )
                waiting.append(
                    dict(
                        at=str(at),
                        mark=attempt["mark"],
                        reasons=attempt["reasons"],
                        source=digest(attempt),
                        account=snapshot,
                    )
                )
                known = at
        account.mark_to_market(point.mark)
        pre = state(account, held, stop, reserve)
        event = dict(
            index=i,
            market=market_id,
            observed=point.observed,
            parent=parent,
            waiting=waiting,
            mark=str(point.mark),
            prior_margin=str(held),
            pre_equity=pre["equity"],
            prior_stop_crossed=pre["stop_crossed"],
        )
        effective = known = now
        if not old:
            require(episode is None and cursor is None and not held and reduction_id, "FLAT")
            action = "PAUSED"
        elif deadline != point.deadline or point.observed >= deadline:
            action = status = "FUNDING_UNRESOLVED"
        elif D(pre["equity"]) <= D(pre["maintenance"]):
            action = status = "MARGIN_REVIEW"
        elif i == len(ctx["points"]) - 1:
            action = "VALUE_BEFORE_ACTION"
            price = liquidate(account, point, binding, point.observed, valuation=True)
            if price is None:
                status = "END_DEPTH"
            else:
                terminal = price[1]
        else:
            cycle = ctx["cycles"][i]
            require(
                point.old == old and point.episode == episode and cursor == cycle["old_cursor"],
                "CONTINUITY",
            )
            cursor = cycle["new_cursor"]
            event.update(
                decision=point.decision,
                cycle=point.cycle,
                epoch=cycle["epoch"],
                scope=cycle["scope"],
                counter=str(point.counter),
                distance=str(point.distance),
            )
            action = "HOLD"
            if point.switched:
                signal = ctx["signals"].get(point.decision) if role != "original" else None
                action, draw, started = policy(role, signal, started, ctx["seed"])
                if role in ("candidate", "random"):
                    event.update(signal=signal, draw=draw)
                if action in ("VETO_PENDING", "NO_FORECAST", "MANDATORY_EXIT"):
                    status = action
                elif action == "CLOSE":
                    value = liquidate(account, point, binding, point.stamp)
                    if value is None:
                        status = action = "CLOSE_DEPTH"
                    else:
                        account, proof = value
                        effective = known = D(str(point.stamp))
                        reduction_id = point.decision
                        event.update(confirmation=proof, closed_episode=episode, exit_cursor=cursor)
                        held = reserve = D(0)
                        stop = episode = cursor = None
                else:
                    execution = ctx["turns"][point.decision]
                    turn = execution[0]
                    applied, fill = reverse(account, point, execution, ctx)
                    effective = D(str(point.stamp))
                    known = D(turn["confirmation"]["confirmed_ns"]) / 10**9
                    require(effective <= known < D(str(deadline)), "FILL_TIME")
                    held = checkpoint(
                        account,
                        applied,
                        ctx["books"][len(account.fill_order) - 1],
                        turn["capital"],
                        binding["selection"],
                        held,
                    )
                    stop, reserve = protection(fill, turn["costs"], point.unit, turn)
                    episode = turn["after"]
                    event.update(
                        fill=fill.to_dict(),
                        confirmation=turn["confirmation"],
                        accounting=applied.accounting_output_digest,
                    )
        if old:
            exposure += effective - stamp
            margin_time += (effective - stamp) * before
        stamp = effective
        event.update(
            action=action,
            obligation=status
            if status != "COMPLETE"
            else ("OPEN_POSITION" if signed(account) else "NONE"),
            deadline=deadline if signed(account) else None,
            effective=str(effective),
            known=str(known),
            episode=episode,
            trading_cursor=cursor,
            account=state(account, held, stop, reserve),
        )
        parent = digest(event)
        events.append(dict(**event, cursor=parent))
        if status != "COMPLETE":
            break
    if status == "COMPLETE" and not signed(account):
        terminal = dict(kind="FLAT_CASH", equity=str(account.portfolio_state().equity))
    require(status != "COMPLETE" or terminal is not None, "TERMINAL")
    return dict(
        role=role,
        status=status,
        opening=initial,
        events=events,
        terminal=terminal,
        terminal_observed=events[-1]["observed"] if terminal else None,
        closed_at=reduction_id,
        activity=dict(
            fills=len(account.fill_order),
            market_seconds=str(exposure),
            margin_seconds=str(margin_time),
        ),
        net=str(D(terminal["equity"]) - ctx["initial"]) if terminal else None,
    )


def effect(base, variant):
    if not base["terminal"] or not variant["terminal"]:
        return dict(
            status="UNPAIRED", reasons=[p["status"] for p in (base, variant) if not p["terminal"]]
        )
    require(
        base["terminal_observed"] == variant["terminal_observed"]
        and base["opening"] == variant["opening"],
        "DIFFERENT_START_OR_END",
    )
    diff = D(0)
    increments = []
    # Attribute to complete intervals between booked changes, not overlapping labels.
    for a, b in zip(base["events"], variant["events"], strict=True):
        require(a["market"] == b["market"] and a["observed"] == b["observed"], "PAIR")
        if "fill" in a or "fill" in b or a["action"] == "CLOSE" or b["action"] == "CLOSE":
            current = D(b["account"]["equity"]) - D(a["account"]["equity"])
            increments.append(dict(end=a["index"], delta=str(current - diff)))
            diff = current
    delta = D(variant["terminal"]["equity"]) - D(base["terminal"]["equity"])
    increments.append(dict(end="END_BOOK", delta=str(delta - diff)))
    largest = max(increments, key=lambda x: abs(D(x["delta"])))
    require(
        sum(D(r["delta"]) for r in increments) == delta == D(variant["net"]) - D(base["net"]),
        "ADDITIVITY",
    )
    return dict(
        status="DIAGNOSTIC_ONLY",
        delta=str(delta),
        increments=increments,
        largest=largest,
        without_largest_positive=str(delta - max(D(0), max(D(x["delta"]) for x in increments))),
        without_largest=str(delta - D(largest["delta"])),
    )


def compare(ctx):
    paths = {name: run(ctx, name) for name in ROLES}
    base = paths["baseline"]
    candidate = paths["candidate"]
    random = paths["random"]
    original = paths["original"]
    require(
        original["events"][-1]["index"] == len(ctx["points"]) - 1
        and original["activity"]["fills"] == len(ctx["books"]),
        "ORIGINAL",
    )
    matches = {k: D(random["activity"][k]) == D(v) for k, v in candidate["activity"].items()}
    # A single irreversible close leaves only one exact exposure match.
    random_status = "UNMATCHED"
    if all(matches.values()) and random["terminal"] and candidate["terminal"]:
        random_status = (
            "IDENTICAL_PATH" if random["closed_at"] == candidate["closed_at"] else "MATCHED"
        )
    # Exact random-control stratum. Each independent binary choice has two
    # equally weighted alternatives. A different first close changes time at risk.
    choices = sum(e["action"] in ("TURN", "CLOSE") for e in candidate["events"])
    conditioned = None
    if candidate["terminal"] and candidate["closed_at"]:
        conditioned = dict(
            status="UNIQUE_STOP_NO_INDEPENDENT_CONTRAST",
            close=candidate["closed_at"],
            weight=str(D(1) / 2**choices),
            activity=candidate["activity"],
        )
    return dict(
        binding=ctx["binding"],
        paths=paths,
        comparison=effect(base, candidate),
        controls=dict(
            baseline_vs_original=effect(original, base),
            pause_vs_candidate=effect(candidate, paths["pause"]),
            random_vs_candidate=dict(
                match=matches,
                status=random_status,
                conditional=conditioned,
                comparison=effect(candidate, random) if random_status == "MATCHED" else None,
            ),
        ),
        authority="NONE",
        disposition="INSUFFICIENT_EVIDENCE",
    )
