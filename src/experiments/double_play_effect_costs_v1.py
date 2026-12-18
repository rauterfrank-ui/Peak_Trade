"""I36. Re-evaluate the diagnostic Paper windows from their evidence, without applying a model."""

from dataclasses import replace
from decimal import Context, Decimal as D, localcontext

from src.experiments import double_play_outcome_effect_v1 as effect
from src.experiments import double_play_robustness_v1 as stress
from src.experiments.double_play_comparison_lock_v1 import digest, encode, read, sealed
from src.experiments.double_play_shadow_signal_v1 import ns, number

VERSION = "double_play_effect_costs.i36.v1"
AXES = ("fee", "slippage", "spread", "liquidity")


def require(ok, reason):
    if not ok:
        raise ValueError("I36_" + reason)


def _leg(point, change, receipt, contract):
    # Re-walk native levels. Neither average fill prices nor adverse-only slippage
    # suffice to reconstruct signed cash, particularly for a reversal.
    leg = effect.paper.paths.leg(point, change)
    fill = receipt["fill"]
    require(
        leg is not None
        and leg["levels"] == receipt["levels"]
        and leg["side"] == fill["side"]
        and number(fill["quantity"]) == abs(change)
        and fill["instrument_id"] == contract.symbol
        and ns(fill["event_time_unix"]) == ns(point.stamp)
        and number(fill["notional"]) == number(leg["turnover"])
        and number(fill["fee"]) == number(leg["fee"])
        and number(fill["mark_price"]) == point.mark,
        "FILL",
    )
    cash, fee = number(leg["net"]), number(leg["fee"])
    execution = cash + fee + change * point.unit * point.mark
    require(number(fill["slippage_cost"]) == max(D(0), -execution), "SLIPPAGE")
    # Step 16 requires a positive bid even after widening. No extrapolation
    # through the price floor, including at a deeper occupied level.
    tick = contract.tick_size
    if point.book.bids[0][0] <= tick:
        deltas = dict(
            fee=-fee, slippage=-abs(change) * point.unit * tick, spread=None, liquidity=None
        )
        thin = replace(point.book, bids=point.book.bids[1:], asks=point.book.asks[1:])
        recost = stress.reprice(thin, fill["side"], abs(change), point.unit, point.fee)
        if recost is not None:
            deltas["liquidity"] = recost - cash
    else:
        test = stress.execution(fill, point.book, None, tick, point.unit, point.fee, point.mark)
        require(number(test["cash"]) == cash, "CASH")
        deltas = {
            key: None if test[key + "_delta"] is None else number(test[key + "_delta"])
            for key in AXES
        }
        if change < 0 and number(leg["levels"][-1][0]) <= tick:
            deltas["spread"] = None
    return dict(fill=fill["fill_id"], cash=cash, execution=execution, fee=fee, deltas=deltas)


def _quote(parts, weight):
    if weight is None:
        return None
    return {k: str(v * weight) for k, v in parts.items()}


def _costs(step, event, contract):
    frame = step["frame"]["body"]
    packet = frame["case"]["packet"]
    outcome = step["outcome"]["body"]
    last = event["events"][-1]["market"]
    rate = number(packet["fee_rate"])
    args = (contract, rate, packet["funding_deadline"], packet["session"])
    start = effect.first._market(event["exit"], *args, step["decision"], event["at"])
    end = effect.first._market(last, *args, "END", last["known"])
    old, target = number(packet["old"]), number(packet["target"])
    require(
        start.source == packet["book"]
        and end.source == outcome["end"]
        and start.unit == number(packet["unit"])
        and old == number(step["before"]["position"])
        and target == number(step["after"]["TURN"]["position"])
        and ns(end.observed) == outcome["received_ns"] < ns(end.deadline)
        and outcome["known_ns"] == event["completed_ns"],
        "WINDOW",
    )
    accounts = outcome["alternatives"]
    turn = _leg(start, target - old, step["executions"]["TURN"], contract)
    close = _leg(start, -old, step["executions"]["CLOSE"], contract)
    exit_leg = _leg(end, -target, accounts["TURN"]["valuation"], contract)
    a, b = (accounts[name]["terminal"] for name in ("TURN", "CLOSE"))
    parts = dict(
        mark=target * start.unit * (end.mark - start.mark),
        entry_execution=turn["execution"] - close["execution"],
        end_execution=exit_leg["execution"],
        fees=close["fee"] - turn["fee"] - exit_leg["fee"],
        funding=D(0),
    )
    net = sum(parts.values())
    residual = number(outcome["measurement"].get("account_minus_cash", "0"))
    require(
        net
        == turn["cash"] + exit_leg["cash"] - close["cash"]
        == number(outcome["measurement"]["turn_minus_close"])
        and net + residual == number(a["equity"]) - number(b["equity"])
        and parts["fees"] == number(b["fees"]) - number(a["fees"])
        and number(a["funding"]) == number(b["funding"]) == 0,
        "RECONCILE",
    )
    pair = step["comparison"]
    weight = None
    if pair and pair["paired"]:
        new, old_choice = (frame[k]["choice"]["action"] for k in ("included", "omitted"))
        weight = int(new == "TURN") - int(old_choice == "TURN")
        require(
            weight * net == number(pair["net_effect"])
            and weight * (net + residual)
            == number(pair["with_equity"]) - number(pair["without_equity"]),
            "EFFECT",
        )
    scenarios = {}
    legs = dict(turn=turn, end=exit_leg, close=close)
    for axis in AXES:
        delta = {name: leg["deltas"][axis] for name, leg in legs.items()}
        missing = [k for k, v in delta.items() if v is None]
        if missing:
            scenarios[axis] = dict(unavailable=missing, turn_minus_close=None, effect=None)
        else:
            value = net + delta["turn"] + delta["end"] - delta["close"]
            scenarios[axis] = dict(
                unavailable=[],
                turn_minus_close=str(value),
                effect=None if weight is None else str(weight * value),
            )
    return dict(
        known_ns=outcome["known_ns"],
        end=end.source,
        account_minus_cash=str(residual),
        fills={k: v["fill"] for k, v in legs.items()},
        components=_quote(parts, 1),
        turn_minus_close=str(net),
        weight=weight,
        effect_components=_quote(parts, weight),
        effect=None if weight is None else str(weight * net),
        scenarios=scenarios,
    )


def evaluate(*, saved, trusted_first, proof, continuation, trusted_continuation):
    """Strict single snapshot. Reproduce the journal, fills, choices and valuations."""
    with localcontext(Context()):
        tape = read(continuation, trusted_continuation)
        original = effect.replay(
            saved,
            trusted_first=trusted_first,
            proof=proof,
            continuation=sealed(tape),
            trusted_continuation=trusted_continuation,
        )
        source = original["body"]
        rows = []
        for i, step in enumerate(source["steps"]):
            event = tape["steps"][i]
            require(step["decision"] == event["decision"], "DECISION")
            frame = step["frame"]["body"]
            pair = step["comparison"]
            result = None if step["outcome"] is None else _costs(step, event, proof["contract"])
            rows.append(
                dict(
                    decision=step["decision"],
                    frame=step["frame"]["sha256"],
                    used=frame["used"],
                    paired=bool(pair and pair["paired"]),
                    included=frame["included"]["choice"]["action"],
                    omitted=frame["omitted"]["choice"]["action"],
                    result=result,
                )
            )
        if source["status"] == "WAIT":
            require(len(rows) == len(tape["steps"]), "WAIT_TAIL")
        measured = [r["result"] for r in rows if r["result"] is not None]
        comparisons = [r for r in measured if r["effect"] is not None]
        policy = stress.protocol()
        return sealed(
            dict(
                schema=VERSION,
                source=original["sha256"],
                first=trusted_first,
                continuation=trusted_continuation,
                session=source["session"],
                instrument=source["instrument"],
                currency=source["currency"],
                horizon_seconds=source["horizon_seconds"],
                status=source["status"],
                protocol={k: policy[k] for k in ("execution", *AXES)},
                rows=rows,
                counts=dict(
                    supplied=len(tape["steps"]),
                    frames=len(rows),
                    measured=len(measured),
                    paired=sum(r["paired"] for r in rows),
                    valued_pairs=len(comparisons),
                    changed=sum(r["weight"] != 0 for r in comparisons),
                    available_pairs={
                        k: sum(r["scenarios"][k]["effect"] is not None for r in comparisons)
                        for k in AXES
                    },
                ),
                authority="NONE",
                trainable=False,
                productive_apply_authorized=False,
                **effect.first.journal.LIMITS,
            )
        )


def verify(report, *, trusted, **inputs):
    result = read(report, trusted)
    require(evaluate(**inputs)["sha256"] == trusted, "READBACK")
    return result


def _advance(previous, current, status):
    require(type(current) is list, "STEPS")
    if digest(previous) == digest(current):
        return
    require(status in ("NO_LATER_EXIT", "REPLAYED", "WAIT"), "STOPPED")
    fixed = len(previous) - int(status == "WAIT")
    require(
        len(current) >= len(previous) and digest(previous[:fixed]) == digest(current[:fixed]),
        "HISTORY",
    )
    if status == "WAIT":
        pending, update = previous[-1], current[fixed]

        def frozen(row):
            return {k: v for k, v in row.items() if k not in ("events", "completed_ns")}

        n = len(pending["events"])
        require(
            digest(frozen(pending)) == digest(frozen(update))
            and digest(pending["events"]) == digest(update["events"][:n])
            and pending["completed_ns"] <= update["completed_ns"]
            and all(
                ns(event["market"]["known"]) > pending["completed_ns"]
                for event in update["events"][n:]
            ),
            "PENDING",
        )


def follow(updates):
    """Consume consecutive snapshots of one offline trial. Yield replacements, never P&L increments.

    Only the derived I34 copy can be rebuilt. Its separate anchor, the source
    journal and the market evidence remain mandatory even after a restart.
    """
    previous = None
    for inputs in updates:
        proof = inputs["proof"]
        anchor = inputs["trusted_first"]
        tape = read(inputs["continuation"], inputs["trusted_continuation"])
        if previous is not None:
            require(anchor == first and proof["as_of_ns"] >= as_of, "STREAM")
        rebuilt = effect.first.measure(**proof)
        require(rebuilt["sha256"] == anchor, "ORIGIN")
        cached = inputs.get("saved")
        try:
            intact = encode(cached) == encode(rebuilt)
        except (TypeError, ValueError, OverflowError, RecursionError):
            intact = False
        current = evaluate(**dict(inputs, saved=rebuilt))
        if previous is not None:
            with localcontext(Context()):
                _advance(previous, tape["steps"], status)
        previous = tape["steps"]
        first, as_of, status = anchor, proof["as_of_ns"], current["body"]["status"]
        yield dict(
            report=current,
            saved=rebuilt,
            recovery="VERIFIED" if intact else ("MISSING" if cached is None else "CORRUPT"),
        )
