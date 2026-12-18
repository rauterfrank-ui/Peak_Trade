"""I35. Local withdrawal of the I34 label on a carried, diagnostic Paper path."""

from dataclasses import replace
from decimal import Context, Decimal as D, localcontext
from fractions import Fraction

from src.experiments import double_play_first_outcome_v1 as first
from src.experiments import double_play_forecast_loop_v1 as loop
from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import NS, ns, number

VERSION = "double_play_outcome_effect.i35.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("I35_" + reason)


def _seconds(value):
    # The forecast owner accepts seconds. Never round a receipt across a cutoff.
    t = value // NS if value % NS == 0 else float(D(value) / NS)
    require(ns(t) == value, "PRECISION")
    return t


def _sample(origin, point, old, target, limits, result):
    """Use the reopening target, never the chosen policy's gain against the baseline."""
    shaped = replace(
        point,
        old=old,
        target=target,
        switched=True,
        distance=number(limits["distance"]),
        counter=number(limits["counter"]),
    )
    features = shaped.inputs()
    nominal = abs(target) * point.unit * point.mark
    return dict(
        session=origin["session"],
        instrument=origin["instrument"],
        currency=origin["currency"],
        horizon_seconds=origin["horizon_seconds"],
        decision=point.decision,
        observed=point.observed,
        side="LONG" if target > 0 else "SHORT",
        nominal=str(nominal),
        features={k: features[k] for k in ("spread_bps", "cm_over_d")},
        known=_seconds(result["known_ns"]),
        net_fraction=number(result["measurement"]["turn_minus_close"]) / nominal,
    )


def _packet(origin, point, old, target, trigger, limits):
    # No forecast of the switched model, account outcome, follow-up book or receipt here.
    spread = (point.book.asks[0][0] - point.book.bids[0][0]) * 10000 / point.mark
    return dict(
        session=origin["session"],
        instrument=origin["instrument"],
        currency=origin["currency"],
        decision=point.decision,
        observed=point.observed,
        trigger=trigger,
        old=str(old),
        target=str(target),
        unit=str(point.unit),
        mark=str(point.mark),
        trigger_cm=limits["counter"],
        trigger_distance=limits["distance"],
        spread_bps=str(spread),
        book_time=point.book_time,
        book=point.source,
        fee_rate=str(point.fee),
        funding_deadline=point.deadline,
    )


def _read(case, history, seconds):
    # Rebuild a separate I09 state from the ordered prefix, including its empty root.
    version = loop._version([], None, None)
    for i in range(len(history)):
        version = loop._version(history[: i + 1], version["sha256"], None)
    key = version["sha256"]
    entry = loop.model.inputs(case["packet"])
    arm = loop._predict(entry, seconds, {key: version}, key)
    choice = loop.feedback.read_choice(case, arm["frozen"], "base")
    # Reconcile the numerical read independently of the direction threshold.
    # A changed amount can leave the action unchanged.
    model = arm["frozen"]["body"]["models"]["base"]
    require(
        choice["n"] == len(history)
        and arm["version"] == key
        and choice["freeze"] == arm["frozen"]["sha256"]
        and choice["action"] == model["fit"].get("choice"),
        "CONSUMPTION",
    )
    if history:
        expected = sum(s["net_fraction"] for s in history) / len(history) * number(entry["nominal"])
        require(
            model["fit"]["parents"] == [s["decision"] for s in history]
            and model["forecast"]["training_known_at"] == history[-1]["known"]
            and model["forecast"]["frozen_at"] == entry["observed"]
            and number(choice["estimate"]) == expected,
            "ESTIMATE",
        )
    else:
        require(
            choice["status"] == "NO_HISTORY" and choice["estimate"] is choice["action"] is None,
            "EMPTY",
        )
    return dict(state=version, choice=choice)


def _freeze(origin, packet, cutoff, samples):
    side = loop.model.inputs(packet)["side"]
    eligible = sorted(
        (s for s in samples if s["side"] == side and ns(s["known"]) < ns(packet["observed"])),
        key=lambda s: ns(s["known"]),
    )
    require(len({ns(s["known"]) for s in eligible}) == len(eligible), "AMBIGUOUS")
    remaining = [s for s in eligible if s["decision"] != origin["decision"]]
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=cutoff)
    included = _read(case, eligible, origin["horizon_seconds"])
    omitted = _read(case, remaining, origin["horizon_seconds"])
    return sealed(
        dict(
            case=case,
            side=side,
            used=len(eligible) > len(remaining),
            included=included,
            omitted=omitted,
        )
    )


def _vwap_difference(point, change, receipt):
    """Exact signed difference between the booked average and the level sum."""
    fill = receipt["fill"]
    leg = paper.paths.leg(point, change)
    units = abs(change) * point.unit
    price = number(fill["fill_price"])
    amount = number(fill["notional"])
    require(
        leg is not None
        and receipt["levels"] == leg["levels"]
        and fill["side"] == leg["side"]
        and number(fill["quantity"]) == abs(change)
        and number(fill["fee"]) == number(leg["fee"])
        and amount == number(leg["turnover"])
        and price == amount / units,
        "VWAP",
    )
    difference = Fraction(price) * Fraction(abs(change)) * Fraction(point.unit) - Fraction(amount)
    return difference if change < 0 else -difference


def _compare(frame, net=None, legs=None, account_minus_cash=D(0)):
    b = frame["body"]
    if not b["used"]:
        return None
    old = b["omitted"]["choice"]
    new = b["included"]["choice"]
    comparison = loop.feedback.compare(old, new, net)
    if comparison["paired"] and net is not None:
        included = legs[new["action"]]["terminal"]
        omitted = legs[old["action"]]["terminal"]
        weight = int(new["action"] == "TURN") - int(old["action"] == "TURN")
        require(
            number(included["equity"]) - number(omitted["equity"])
            == number(comparison["net_effect"]) + weight * account_minus_cash,
            "ACCOUNT_EFFECT",
        )
        comparison.update(with_equity=included["equity"], without_equity=omitted["equity"])
    return comparison


def _fork(account, point, target, step):
    """Fill both alternatives on copies of one carried account before opening the window."""
    shared = paper.snapshot(account)
    step["before"] = shared
    step["executions"] = {}
    branches = {}
    for action, qty in (("TURN", target), ("CLOSE", D(0))):
        branch, fill = paper.execute(account, point, qty)
        step["executions"][action] = fill
        if fill["status"] != "FILLED":
            return fill["status"], None
        require(paper.paths.signed(branch) == qty and paper.snapshot(account) == shared, "FORK")
        branches[action] = branch
    step["after"] = {k: paper.snapshot(v) for k, v in branches.items()}
    return "FILLED", branches


def _value(branches, point, end, path, step, completed):
    """Mark the carried Paper account. Only the valuation copy closes at the end."""
    require(path[-1][0] is end, "UNBOUND_TAIL")
    carried = branches["TURN"]
    for sample, _ in path:
        if not first._covered(carried, sample.mark):
            return "MAINTENANCE"
    valued = paper.paths.liquidate(
        carried, end, {"native": carried.contract.symbol}, end.observed, valuation=True
    )
    if valued is None:
        return "DEPTH"
    flat, proof = valued
    turn, close = paper.snapshot(flat), paper.snapshot(branches["CLOSE"])
    old = number(step["before"]["position"])
    target = number(step["after"]["TURN"]["position"])
    booked = number(turn["equity"]) - number(close["equity"])
    cash = point.cash(target - old) + end.cash(-target) - point.cash(-old)
    difference = booked - cash
    if difference:
        # Keep the actual Paper snapshots. Only a fully explained VWAP residual
        # can be separated from the label. Never use a monetary tolerance.
        fills = step["executions"]
        exact = (
            _vwap_difference(point, target - old, fills["TURN"])
            + _vwap_difference(end, -target, proof)
            - _vwap_difference(point, -old, fills["CLOSE"])
        )
        require(
            Fraction(turn["equity"]) - Fraction(close["equity"])
            == Fraction(turn["realized"])
            - Fraction(close["realized"])
            - Fraction(turn["fees"])
            + Fraction(close["fees"])
            == Fraction(booked)
            == Fraction(cash) + exact
            and Fraction(difference) == exact,
            "RECONCILIATION",
        )
    net = cash if difference else booked
    require(
        paper.paths.signed(carried) == target
        and booked
        == number(turn["realized"])
        - number(close["realized"])
        - (number(turn["fees"]) - number(close["fees"]))
        and all(
            number(t[k]) == 0
            for t in (turn, close)
            for k in ("position", "margin", "funding", "floating")
        ),
        "RECONCILIATION",
    )
    quote = step["frame"]["body"]["included"]["choice"]["estimate"]
    legs = dict(TURN=dict(terminal=turn, valuation=proof), CLOSE=dict(terminal=close))
    step["outcome"] = sealed(
        dict(
            end=end.source,
            book_ns=ns(end.book_time),
            received_ns=ns(end.observed),
            known_ns=completed,
            alternatives=legs,
            measurement=dict(
                turn_minus_close=str(net),
                **({"account_minus_cash": str(difference)} if difference else {}),
                absolute_error=str(abs(number(quote) - net)) if quote is not None else None,
            ),
        )
    )
    step["comparison"] = _compare(step["frame"], net, legs, difference)
    return "MEASURED"


def _carry(account, point, target, result, path):
    """Replay the selected fill, never carry forward a hypothetical end liquidation."""
    require(
        first._covered(account, point.mark) and paper.snapshot(account) == result["before"],
        "ACCOUNT",
    )
    branch = result["alternatives"][result["action"]]
    updated, execution = paper.execute(account, point, target)
    require(
        execution["status"] == "FILLED"
        and digest(execution) == digest(branch["execution"])
        and paper.snapshot(updated) == branch["after"],
        "FILL",
    )
    require(path and path[-1][0].source == result["end"], "UNBOUND_TAIL")
    for sample, interruption in path:
        require(interruption is None and first._covered(updated, sample.mark), "CARRY")
    return updated


def _start(origin, proof, state, x):
    contract = proof["contract"]
    p, opening, point, old, target = first._prefix(
        state, x, proof["source"], contract, proof["profile"], proof["costs"]
    )
    tape = read(proof["followup"], origin["tape"])
    path = first._path(tape, p, point, contract)
    account = paper.paths.pc.ProductiveFuturesAccountingSessionV1(
        contract, number(proof["profile"]["capital"])
    )
    account, opened = paper.execute(account, opening, old)
    require(digest(opened) == digest(origin["opening"]), "OPENING")
    account = _carry(account, point, target, origin, path)
    seed = _sample(origin, point, old, target, p, origin)
    seen = {p["opening"]["source"], p["exit"]["source"]}
    seen.update(e["market"]["source"] for e in tape["events"])
    return account, seed, path[-1][0], seen


def _exit(event, previous, account, seen, decisions, as_of):
    require(
        set(event)
        == {
            "decision",
            "exit",
            "at",
            "trigger",
            "old",
            "target",
            "distance",
            "counter",
            "guards",
            "events",
            "completed_ns",
        },
        "FIELDS",
    )
    raw = event["exit"]
    key = event["decision"]
    require(
        isinstance(key, str)
        and key.strip()
        and key not in decisions
        and raw["source"] not in seen
        and raw["sequence"] == int(previous.cycle) + 1
        and ns(previous.observed) < ns(raw["book_time"])
        and ns(previous.observed) < ns(event["trigger"]) <= ns(raw["known"])
        and ns(raw["known"]) < ns(event["at"]) <= as_of
        and stamp(event["completed_ns"])
        and ns(event["at"]) <= event["completed_ns"] <= as_of
        and type(event["events"]) is list,
        "ORDER",
    )
    point = first._market(
        raw, account.contract, previous.fee, previous.deadline, previous.episode, key, event["at"]
    )
    old, target = number(event["old"]), number(event["target"])
    require(
        old == paper.paths.signed(account)
        and old * target < 0
        and not target % account.contract.min_qty
        and number(event["counter"]) >= number(event["distance"]) > 0,
        "STATE",
    )
    decisions.add(key)
    seen.add(raw["source"])
    return point, old, target


def _allowed(event, point, old, target):
    guards = event["guards"]
    require(set(guards) == {"TURN", "CLOSE"}, "GUARDS")
    for action, qty in (("TURN", target), ("CLOSE", D(0))):
        g = guards[action]
        require(
            set(g) == {"decision", "position", "target", "source", "known", "expires", "allowed"}
            and ns(point.book_time) <= ns(g["known"]),
            "GUARD",
        )
        if not paper.permitted(
            dict(guards=guards, decision=point.decision, known=point.observed, at=point.stamp),
            action,
            old,
            qty,
        ):
            return False
    return True


def _replay(origin, proof, continuation, anchor):
    rows = first.journal.history(proof["root"], expected=proof["expected"])
    state, x, expiry, later = first._link(rows, origin["observation"], proof["original"])
    interrupted = first._interruption(later, proof.get("rollback"))
    expiry = min(expiry, x["load"]["body"]["expires_ns"])
    tape = read(continuation, anchor)
    identity = ("observation", "session", "instrument", "currency", "horizon_seconds", "input")
    require(
        set(tape) == set(identity) | {"steps", "first"}
        and tape["first"] == digest(origin)
        and digest({k: tape[k] for k in identity}) == digest({k: origin[k] for k in identity})
        and type(tape["steps"]) is list,
        "BINDING",
    )
    report = dict(
        schema=VERSION,
        first=tape["first"],
        learning_a=origin["learning_a"],
        continuation=anchor,
        observation=origin["observation"],
        source=origin["source"],
        scope="OFFLINE_LOCAL_WITHDRAWAL",
        session=origin["session"],
        instrument=origin["instrument"],
        currency=origin["currency"],
        horizon_seconds=origin["horizon_seconds"],
        authority="NONE",
        trainable=False,
        productive_apply_authorized=False,
        steps=[],
        first_use=None,
        first_pair=None,
        **first.journal.LIMITS,
    )

    def finish(status):
        return sealed(dict(report, status=status))

    if origin["status"] != "MEASURED":
        return finish("NO_MEASUREMENT")
    if origin["action"] == "CLOSE":
        return finish("PAUSED")
    require(
        origin["action"] == "TURN"
        and origin["trainable"] is False
        and origin["authority"] == "NONE",
        "ORIGIN",
    )
    account, seed, previous, seen = _start(origin, proof, state, x)
    report["sample"] = dict(seed, net_fraction=str(seed["net_fraction"]))
    samples = [seed]
    decisions = {origin["decision"]}
    opening = proof["source"]["body"]["exit"]
    # This separate diagnostic starts before its first primary estimate. The
    # original I33 forecast is not an I09 observation or an initial model.
    started = False
    for event in tape["steps"]:
        point, old, target = _exit(event, previous, account, seen, decisions, proof["as_of_ns"])
        fill = ns(point.stamp)
        if interrupted is not None and interrupted <= fill:
            return finish("INTERRUPTED")
        if fill >= expiry:
            return finish("EXPIRED")
        if fill >= ns(point.deadline):
            return finish("FUNDING_UNRESOLVED")
        if not _allowed(event, point, old, target):
            return finish("BLOCKED")
        if not first._covered(account, point.mark):
            return finish("MAINTENANCE")
        packet = _packet(origin, point, old, target, event["trigger"], event)
        frame = _freeze(origin, packet, point.stamp, samples)
        current = frame["body"]["included"]["choice"]
        policy, _, started = paper.paths.policy(
            "candidate", dict(candidate=current["action"]), started, None
        )
        step = dict(
            decision=point.decision, frame=frame, policy=policy, comparison=None, outcome=None
        )
        report["steps"].append(step)
        if policy == "NO_FORECAST":
            return finish(policy)
        require(policy in ("PREFIX", "TURN", "CLOSE"), "POLICY")
        action = "TURN" if policy == "PREFIX" else policy
        if frame["body"]["used"] and report["first_use"] is None:
            report["first_use"] = point.decision
        status, branches = _fork(account, point, target, step)
        if status != "FILLED":
            return finish(status)
        step["comparison"] = _compare(frame)
        if step["comparison"] and step["comparison"]["paired"] and report["first_pair"] is None:
            report["first_pair"] = point.decision
        # The forecast and both fills are fixed before the end book enters.
        path = first._path(
            event,
            dict(opening=opening, exit=event["exit"]),
            point,
            account.contract,
        )
        for e in event["events"]:
            source = e["market"]["source"]
            require(source not in seen, "REUSED_MARKET")
            seen.add(source)
        status, end = first._end(
            interrupted, event, event, point, path, fill + origin["horizon_seconds"] * NS
        )
        if status != "MEASURED":
            return finish(status)
        status = _value(branches, point, end, path, step, event["completed_ns"])
        if status != "MEASURED":
            return finish(status)
        if action == "CLOSE":
            return finish("PAUSED")
        account = branches[action]
        samples.append(_sample(origin, point, old, target, event, step["outcome"]["body"]))
        previous = end
        opening = event["exit"]
    return finish("REPLAYED" if report["steps"] else "NO_LATER_EXIT")


def replay(saved, *, trusted_first, proof, continuation, trusted_continuation):
    """Keep the original path fixed up to each local comparison. No journal or model writes."""
    with localcontext(Context()):
        origin = first.verify(saved, trusted=trusted_first, **proof)
        return _replay(origin, proof, continuation, trusted_continuation)


def verify(report, *, trusted, **inputs):
    result = read(report, trusted)
    require(replay(**inputs)["sha256"] == trusted, "READBACK")
    return result
