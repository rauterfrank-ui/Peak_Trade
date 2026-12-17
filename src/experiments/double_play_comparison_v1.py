"""Step 13. Reproduce the archived Paper path before pricing individual alternatives."""

from bisect import bisect_left
from collections import Counter
from decimal import Decimal as D

from src.experiments import scheduled_double_play_v1 as owner
from src.experiments import slot_signal_horizon_v1 as horizon
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest


def require(condition, reason):
    if not condition:
        raise ValueError("COMPARISON_" + reason)


def leg(point, change):
    """Signed cash in session quote. Sum level turnover before applying one taker fee."""
    require(change.is_finite() and change != 0, "QUANTITY")
    side = "BUY" if change > 0 else "SELL"
    remaining = abs(change)
    turnover = D(0)
    levels = []
    for price, available in point.book.asks if change > 0 else point.book.bids:
        require(price > 0 and available > 0, "BOOK")
        take = min(remaining, available)
        turnover += take * price
        levels.append([str(price), str(take)])
        remaining -= take
        if not remaining:
            break
    if remaining:
        require(point.cash(change) is None, "DEPTH")
        return None
    amount = turnover * point.unit
    fee = amount * point.fee
    cash = (-amount if change > 0 else amount) - fee
    require(cash == point.cash(change), "CASH")
    return dict(
        decision=point.decision,
        side=side,
        change=str(change),
        levels=levels,
        turnover=str(amount),
        fee=str(fee),
        net=str(cash),
    )


def ledger(points, books, initial):
    """Rebuild the 09 checkpoints. Use stored VWAP for PnL and level sums for turnover."""
    turns = iter(p for p in points if p.switched)
    old = gross = fees = D(0)
    price = None
    seen = set()
    rows = []
    for n, b in enumerate(books):
        new = D(b["target"])
        delta = new - old
        mark = D(b["mark"])
        volume = D(b["notional"])
        fee = D(b["fee"])
        unit = points[0].unit
        require(
            b["n"] == n
            and b["fill"] not in seen
            and new
            and D(b["qty"]) == abs(delta)
            and volume > 0
            and mark > 0
            and D(b["funding"]) == 0
            and fee == volume * points[0].fee,
            "BOOKING",
        )
        seen.add(b["fill"])
        px = volume / (abs(delta) * unit)
        require(px == D(b["price"]), "VWAP")
        if n:
            p = next(turns, None)
            require(
                p is not None
                and p.decision == b["decision"]
                and p.old == old
                and p.target == new
                and p.mark == mark
                and p.stamp == b["time"]
                and p.booked == (-volume if delta > 0 else volume) - fee
                and p.booked == p.cash(delta),
                "BOOKING_LINK",
            )
            gross += old * unit * (px - price)
        price = px
        old = new
        fees += fee
        floating = new * unit * (mark - px)
        equity = initial + gross + floating - fees
        require(
            (gross, fees, floating, equity)
            == tuple(D(b[k]) for k in ("gross_total", "fees_total", "floating", "equity")),
            "ACCOUNT",
        )
        rows.append(dict(b, change=str(delta), net=str((-volume if delta > 0 else volume) - fee)))
    require(rows and next(turns, None) is None, "BOOKING_COUNT")
    return rows


def baseline(points, session, pair):
    """The source replay has already reconstructed the original L10 decisions and fills."""
    require(points and len(points) == len(session["points"]), "SIZE")
    bindings = pair["bindings"]
    contract = bindings["market_context_contract"]["contract"]
    require(
        session["currency"] == contract["quote_currency"] == bindings["portfolio"]["currency"]
        and contract["symbol"] == pair["split"]["instrument"]
        and contract["contract_type"] == "linear",
        "CONTRACT",
    )
    checkpoints = ledger(points, session["books"], D(bindings["portfolio"]["initial"]))
    decisions = []
    current = 0
    for p, r in zip(points, session["points"], strict=True):
        require(
            p.decision == r["decision"]
            and p.episode == r["episode"] == checkpoints[current]["episode_after"]
            and p.cycle == r["cycle"]
            and p.stamp == r["stamp"]
            and p.old == D(checkpoints[current]["target"])
            and p.fee == D(bindings["fee_model"]["rate"])
            and p.unit == D(contract["contract_size"])
            and p.switched == (p.counter >= p.distance) == (r["role"] == "EXIT")
            and (p.observed < p.stamp if p.switched else p.observed == p.stamp),
            "ORIGINAL",
        )
        if p.switched:
            current += 1
        decisions.append(
            dict(
                decision=p.decision,
                source=p.source,
                stamp=p.stamp,
                observed=p.observed,
                book=p.book_time,
                deadline=p.deadline,
                old=str(p.old),
                mark=str(p.mark),
                action="TURN" if p.switched else "HOLD",
                target=str(p.target) if p.target is not None else None,
                blocked=list(p.blocked),
                distance=str(p.distance),
                counter=str(p.counter),
                checkpoint=current,
            )
        )
    return dict(decisions=decisions, bookings=checkpoints)


def repeat(capture, session, pair):
    proof = []
    for _ in range(2):
        instrument, points = capture(session)
        require(instrument == pair["split"]["instrument"], "INSTRUMENT")
        path = baseline(points, session, pair)
        proof.append(digest(path))
        if len(proof) == 1:
            original = points
        else:
            require(proof[0] == proof[1] and original == points, "REPLAY")
    return points, path, proof


def window(points, times, i, seconds):
    """First qualifying book. Its own action belongs after settlement of all four paths."""
    start = points[i]
    goal = start.stamp + seconds
    j = bisect_left(times, goal)
    result = dict(target_time=goal, blocked=list(start.blocked))
    end = points[j] if j < len(points) else None
    if end is None:
        clock = "END"
    else:
        result.update(
            end=end.decision,
            book_time=end.book_time,
            lag_seconds=end.book_time - goal,
            receipt=end.observed,
            deadline=end.deadline,
        )
        clock = "ON_TIME"
        if end.book_time - goal > owner.MAX_LAG:
            clock = "LATE"
        elif end.observed >= start.deadline or end.deadline != start.deadline:
            clock = "FUNDING_UNRESOLVED"
    result["clock"] = clock
    if clock != "ON_TIME":
        return dict(result, status="BLOCKED" if start.blocked else clock, exit_status=clock)
    old, new = start.old, start.target
    legs = dict(close=leg(start, -old), hold=leg(end, -old), recorded_end=leg(end, -end.old))
    if new is not None:
        legs.update(turn=leg(start, new - old), turn_end=leg(end, -new))
    result["legs"] = legs
    result["depth_missing"] = [k for k, v in legs.items() if v is None]
    result["exit_status"] = "DEPTH"
    if legs["close"] and legs["hold"]:
        close = D(legs["close"]["net"])
        hold = D(legs["hold"]["net"])
        result.update(exit_status="BOOK_ONLY", exit_minus_hold=str(close - hold))
    if start.blocked:
        return dict(result, status="BLOCKED")
    if result["depth_missing"]:
        return dict(result, status="DEPTH")
    turn = D(legs["turn"]["net"]) + D(legs["turn_end"]["net"])
    fills = [p for p in points[i:j] if p.switched]
    recorded = sum((p.booked for p in fills), D(0)) + D(legs["recorded_end"]["net"])
    mark = old * start.mark * start.unit
    require((close - hold) + (turn - close) == turn - hold, "ADDITIVITY")
    prices = dict(H=hold, S=close, U=turn)
    best = [k for k, v in prices.items() if v == max(prices.values())]
    strict = None
    if not start.switched:
        strict = "NO_ADVANTAGE"
        if turn > max(hold, close, mark, recorded):
            strict = "LATER_TURN" if fills else "MISSED_IN_WINDOW"
    adverse = any(
        (p.mark - start.mark) * (1 if new > 0 else -1) <= -start.distance for p in points[i + 1 : j]
    )
    return dict(
        result,
        status="MEASURED",
        known_at=end.observed,
        flows={k: str(v) for k, v in dict(prices, G=recorded).items()},
        recorded_fills=[p.decision for p in fills],
        old_mark_value=str(mark),
        turn_minus_exit=str(turn - close),
        turn_minus_hold=str(turn - hold),
        turn_minus_recorded=str(turn - recorded),
        turn_net_from_mark=str(turn - mark),
        leader=best[0] if len(best) == 1 else "TIE",
        leaders=best,
        strict_hold=strict,
        protection_warning=adverse,
    )


def check_window(w, official, price_only, step09=None):
    """Check independent level accounting against the original owner and earlier evidence."""
    require(
        w["status"] == official["status"] and w["exit_status"] == price_only["status"], "WINDOW"
    )
    if w["exit_status"] == "BOOK_ONLY":
        require(
            w["end"] == price_only["end"]
            and w["receipt"] == price_only["known"]
            and D(w["exit_minus_hold"]) == D(price_only["exit_minus_hold"]),
            "EXIT_ONLY",
        )
    if step09 is not None:
        require(w["status"] == step09["status"], "STEP09_STATUS")
    if w["status"] != "MEASURED":
        return
    cash = ("exit_minus_hold", "turn_minus_exit", "turn_minus_hold")
    require(
        w["end"] == official["end"]
        and w["known_at"] == official["known_at"]
        and w["lag_seconds"] == official["lag_seconds"]
        and (w["strict_hold"] or "BOOKED_TURN") == official["label"]
        and w["protection_warning"] is official["crossed_protection_distance"]
        and all(
            D(w[k]) == D(official[k]) for k in (*cash, "turn_minus_recorded", "turn_net_from_mark")
        ),
        "OWNER",
    )
    if step09 is not None:
        require(
            w["end"] == step09["end"]
            and w["known_at"] == step09["known"]
            and w["lag_seconds"] == step09["lag"]
            and w["protection_warning"] is step09["protection_warning"]
            and all(D(w[k]) == D(step09[k]) for k in cash),
            "STEP09_CASH",
        )


def summarize(rows):
    by_horizon = {}
    for seconds in owner.HORIZONS:
        windows = [row["windows"][str(seconds)] for row in rows]
        measured = [w for w in windows if w["status"] == "MEASURED"]
        counts = Counter(w["status"] for w in windows)
        by_horizon[str(seconds)] = dict(
            total=len(windows),
            status={
                s: counts[s]
                for s in ("MEASURED", "BLOCKED", "DEPTH", "FUNDING_UNRESOLVED", "LATE", "END")
            },
            best=dict(Counter(w["leader"] for w in measured)),
            stricter_hold=dict(Counter(w["strict_hold"] for w in measured if w["strict_hold"])),
            exit_helped_entry_hurt=sum(
                D(w["exit_minus_hold"]) > 0 > D(w["turn_minus_exit"]) for w in measured
            ),
            entry_positive=sum(D(w["turn_minus_exit"]) > 0 for w in measured),
            blocked_exit_price_only=sum(
                w["status"] == "BLOCKED" and w["exit_status"] == "BOOK_ONLY" for w in windows
            ),
        )
    return by_horizon


def _selection(session, pair, selection, history):
    require(
        selection["session"] == session["session"] == pair["split"]["session"]
        and selection["review"] == pair["review_ref"]
        and selection["disposition"] == "DIAGNOSTIC_ONLY"
        and selection["development"] == pair["split"]["development"]
        and selection["excluded"] == pair["split"]["excluded"],
        "PLAN",
    )
    for role in ("baseline", "candidate"):
        eid = selection[role]
        arm = history["registrations"][eid]
        require(
            eid == pair["arms"][role]["experiment_id"] == arm["record"]["experiment_id"]
            and arm["role"] == role
            and arm["session"] == session["session"]
            and arm["review_ref"] == selection["review"]
            and arm["record"]["experiment_identity"] == pair["arms"][role]["identity"]
            and arm["status"] == "PLANNED_ONLY"
            and arm["record"]["comparison_status"] == "DEFERRED"
            and arm["prior"]["history_status"] == "CHECKED"
            and not arm["prior"]["failure"]["assessment"]["detected"],
            "REGISTRATION",
        )
    allowed = {x["decision"]: x for x in pair["split"]["decision_cutoffs"]}
    excluded = {x["decision"]: x["reason"] for x in selection["excluded"]}
    require(
        list(allowed) == selection["development"]
        and not set(allowed).intersection(excluded)
        and list(allowed) + list(excluded) == [r["decision"] for r in session["links"]],
        "COHORT",
    )
    return allowed, excluded


def compare(points, path, proof, hashes, session, legacy, pair, selection, *, history):
    allowed, excluded = _selection(session, pair, selection, history)
    horizon._validate(points, session)
    original = owner.measure(points)
    links = {r["decision"]: r for r in session["links"]}
    times = [p.book_time for p in points]
    rows = []
    targets = []
    for i, (p, step09, reference, measured, base) in enumerate(
        zip(points, session["points"], legacy["rows"], original, path["decisions"], strict=True)
    ):
        require(
            {**measured, "parent": step09["parent"], "book_time": p.book_time}
            == {k: v for k, v in reference.items() if k != "price_checks"},
            "REFERENCE_ROW",
        )
        role = step09["role"]
        if role == "HOLD_OPEN":
            require(step09["parent"] is None, "TAIL")
        else:
            case = history["cases"][step09["parent"]]
            require(
                case["episode"] == p.episode
                and case["entry"] == step09["entry"]
                and case["session"] == session["session"]
                and (not p.switched or case["closing_decision"] == p.decision),
                "EPISODE",
            )
        status = role
        if p.switched:
            status = excluded.get(p.decision, "COMMON_EXIT")
            if status == "COMMON_EXIT":
                cutoff = allowed[p.decision]
                require(cutoff["observed"] == p.observed and cutoff["fill"] == p.stamp, "CUTOFF")
        windows = {}
        for h in owner.HORIZONS:
            key = str(h)
            w = window(points, times, i, h)
            check_window(
                w,
                measured["windows"][key],
                reference["price_checks"][key],
                links[p.decision]["windows"][key] if p.switched else None,
            )
            windows[key] = w
            if status == "COMMON_EXIT":
                target = dict(
                    decision=p.decision,
                    horizon_seconds=h,
                    window_status=w["status"],
                    side="LONG" if p.target > 0 else "SHORT",
                    nominal=str(abs(p.target) * p.unit * p.mark),
                    observed=p.observed,
                    fill=p.stamp,
                )
                if w["status"] == "MEASURED":
                    target.update(
                        end=w["end"],
                        known_at=w["known_at"],
                        exit_minus_hold=w["exit_minus_hold"],
                        turn_minus_exit=w["turn_minus_exit"],
                    )
                targets.append(target)
        rows.append(
            dict(
                base,
                role=role,
                cohort=status,
                episode=p.episode,
                parent=step09["parent"],
                book_sha256=hashes[p.decision],
                windows=windows,
            )
        )
    groups = {
        k: summarize([r for r in rows if r["role"] == k or r["cohort"] == k])
        for k in ("EXIT", "COMMON_EXIT", "HOLD_CLOSED", "HOLD_OPEN")
    }
    return dict(
        session=session["session"],
        currency=session["currency"],
        revision=session["revision"],
        instrument=pair["split"]["instrument"],
        fee_rate=str(points[0].fee),
        unit=str(points[0].unit),
        registration=selection,
        replay_digests=proof,
        bookings=path["bookings"],
        rows=rows,
        targets=targets,
        summary=groups,
    )


def read_report(saved, expected, anchor):
    require(
        anchor == expected["sha256"] == digest(expected["body"])
        and digest(saved) == digest(expected),
        "READBACK",
    )
    return dict(
        sha256=anchor,
        status="COMPARISON_VERIFIED",
        authority="NONE",
        sessions=[
            dict(
                session=s["session"],
                points=len(s["rows"]),
                bookings=len(s["bookings"]),
                targets=len(s["targets"]),
                proof=s["replay_digests"],
            )
            for s in expected["body"]["sessions"]
        ],
    )
