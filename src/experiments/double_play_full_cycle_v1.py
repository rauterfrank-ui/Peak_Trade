"""Step 30. Bounded offline episodes. No runtime binding or execution authority."""

from decimal import Context, Decimal as D, localcontext

from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.experiments.double_play_shadow_signal_v1 import ns, number

SIDES = ("LONG", "SHORT")


def require(ok, reason):
    if not ok:
        raise ValueError("FULL_CYCLE_" + reason)


def review(event, account, previous, point):
    """Consume both new sizing and protection decisions, never the old target."""
    require(set(event["reviews"]) == set(SIDES), "BOTH_SIDES")
    choices = {}
    for side, sign in zip(SIDES, (1, -1), strict=True):
        check = event["reviews"][side]
        require(
            check["decision"] == point.decision
            and check["market"] == event["source"]
            and check["parent"] == previous
            and check["side"] == side
            and pin(check["evidence"])
            and ns(point.observed) <= ns(check["known"]) <= ns(point.stamp) <= ns(check["expires"])
            and type(check["allowed"]) is bool,
            "REVIEW",
        )
        if not check["allowed"]:
            require(isinstance(check["reason"], str) and check["reason"].strip(), "REFUSAL")
            choices[side] = None
            continue
        target = sign * number(check["contracts"])
        stop = number(check["stop"])
        reserve = number(check["reserve"])
        require(
            target * sign > 0
            and not target % account.contract.min_qty
            and stop > 0
            and not stop % account.contract.tick_size
            and sign * (point.mark - stop) > 0
            and reserve >= 0,
            "SIZE_OR_STOP",
        )
        # Net estimate is supplied by the review owner, in quote after costs.
        choices[side] = (number(check["net"]), target, stop, reserve)
    valid = [s for s in SIDES if choices[s] and choices[s][0] > 0]
    if not valid or (len(valid) == 2 and choices["LONG"][0] == choices["SHORT"][0]):
        return None
    return choices[max(valid, key=lambda s: choices[s][0])]


def market(e, terms, contract, previous):
    require(
        previous <= ns(e["book_time"]) <= ns(e["known"])
        and previous <= ns(e["mark_time"]) <= ns(e["known"])
        and ns(e["known"]) <= ns(e["at"]) <= ns(e["expires"])
        and number(e["mark"]) > 0,
        "MARKET",
    )
    return paper.Point(
        decision=e["decision"],
        episode=terms["session"],
        cycle=e["decision"],
        source=digest(e),
        observed=e["known"],
        book_time=e["book_time"],
        stamp=e["at"],
        deadline=terms["funding_due"],
        mark=number(e["mark"]),
        book=paper.PaperBookV1.from_okx_v1(
            e["book"], tick=contract.tick_size, lot=contract.min_qty
        ),
        unit=contract.contract_size,
        fee=number(terms["taker"]),
        distance=None,
        counter=None,
        old=number(e["position"]),
        target=None,
        switched=False,
    )


def replay(tape, *, trusted, contract, checkpoint=None, trusted_checkpoint=None):
    """Recover by reconstructing the exact prefix, never trusting a local flat flag."""
    with localcontext(Context()):
        data = read(tape, trusted)
        require((checkpoint is None) == (trusted_checkpoint is None), "CHECKPOINT")
        prefix = read(checkpoint, trusted_checkpoint) if checkpoint is not None else None
        return _run(data["terms"], data["events"], contract, prefix)


def _run(t, events, contract, prefix):
    start, end = ns(t["start"]), ns(t["end"])
    require(
        t["contract"] == digest(contract.to_dict())
        and pin(t["binding"])
        and t["session"]
        and t["instrument"] == contract.symbol
        and t["currency"] == contract.quote_currency
        and contract.contract_type == "linear"
        and number(t["capital"]) > 0
        and 0 <= number(t["taker"]) < 1
        and start < end <= ns(t["funding_due"])
        and events,
        "TERMS",
    )
    account = paper.paths.pc.ProductiveFuturesAccountingSessionV1(contract, number(t["capital"]))
    parent, previous = digest(t), start
    state, episode, stop, reserve = "INITIAL", None, None, D(0)
    prior_side = closed = until = None
    seen, rows = set(), []
    terminal = False
    if prefix is not None:
        require(prefix["terms"] == t and 0 < len(prefix["rows"]) <= len(events), "PREFIX")
    for e in events:
        at = ns(e["at"])
        old = paper.paths.signed(account)
        kind = e["kind"]
        require(
            not terminal
            and e["binding"] == t["binding"]
            and e["instrument"] == contract.symbol
            and e["parent"] == parent
            and e["episode"] == episode
            and number(e["position"]) == old
            and pin(e["source"])
            and isinstance(e["decision"], str)
            and e["decision"]
            and e["decision"] not in seen
            and previous <= at <= end
            and (at > previous or not rows or (rows[-1]["action"] == "CLOSE" and kind == "REVIEW")),
            "CONTINUITY",
        )
        seen.add(e["decision"])
        proof = None
        action = kind
        if at == end or (state == "BOUND_FLAT" and at >= until):
            require(kind == "END", "WINDOW")
            state = "OPEN_AT_END" if old else "EXPIRED"
            terminal = True
        elif kind == "ROTATE":
            require(state == "BOUND_FLAT" and pin(e["rotation_receipt"]), "ROTATION")
            state, terminal = "ROTATED", True
        else:
            point = market(e, t, contract, previous)
            require(account.mark_to_market(point.mark).ok, "MARK")
            if old:
                require(kind in ("HOLD", "CLOSE"), "OPEN_POSITION")
                require(
                    e["exit"]["decision"] == e["decision"]
                    and pin(e["exit"]["evidence"])
                    and ns(e["known"]) <= ns(e["exit"]["known"]) <= at <= ns(e["exit"]["expires"])
                    and e["exit"]["verdict"] in ("HOLD", "CLOSE", "MANDATORY"),
                    "EXIT",
                )
                require((kind == "HOLD") == (e["exit"]["verdict"] == "HOLD"), "EXIT_ACTION")
                if kind == "HOLD":
                    require(
                        (point.mark - stop) * old > 0
                        and account.portfolio_state().equity
                        > account.risk_state().maintenance_margin_required,
                        "PROTECTION",
                    )
                else:
                    status = e["confirmation"]
                    require(
                        status in ("FULL", "PARTIAL", "UNKNOWN", "UNRECONCILED"), "CONFIRMATION"
                    )
                    if status != "FULL":
                        state, action, terminal = "UNRESOLVED", status, True
                    else:
                        trial, proof = paper.execute(account, point, D(0))
                        if proof["status"] != "FILLED":
                            action = proof["status"]
                            state, terminal = "UNRESOLVED", True
                        else:
                            snap = paper.snapshot(trial)
                            require(
                                number(snap["margin"]) == 0
                                and snap["free"] == snap["equity"]
                                and not paper.paths.signed(trial)
                                and proof["fill"]["reduce_only"]
                                and trial.fill_order
                                == account.fill_order + [proof["fill"]["fill_id"]],
                                "RECONCILE",
                            )
                            until = ns(e["observe_until"])
                            require(at < until <= end, "OBSERVATION")
                            prior_side, closed = old, at
                            account, episode, stop, reserve, state = (
                                trial,
                                None,
                                None,
                                D(0),
                                "BOUND_FLAT",
                            )
            else:
                require(kind == "REVIEW" and state in ("INITIAL", "BOUND_FLAT"), "FLAT")
                choice = review(e, account, parent, point)
                action = "WAIT"
                if choice:
                    _, target, protection, allowance = choice
                    status = e["confirmation"]
                    require(
                        status in ("FULL", "PARTIAL", "UNKNOWN", "UNRECONCILED"), "CONFIRMATION"
                    )
                    if status == "FULL":
                        trial, proof = paper.execute(account, point, target)
                    else:
                        state, terminal = "UNRESOLVED", True
                        proof = dict(status=status)
                    action = proof["status"]
                    if action == "FILLED":
                        require(
                            not proof["fill"]["reduce_only"]
                            and trial.fill_order == account.fill_order + [proof["fill"]["fill_id"]]
                            and trial.risk_state().initial_margin_required > 0,
                            "OPEN_CONFIRMATION",
                        )
                        price = number(proof["fill"]["fill_price"])
                        available = number(paper.snapshot(trial)["free"])
                        if available < allowance or (price - protection) * target <= 0:
                            action, proof = (
                                "BLOCKED",
                                dict(status="BLOCKED", reason="RESERVE_OR_STOP"),
                            )
                        else:
                            action = "OPEN"
                            if prior_side is not None:
                                if prior_side * target > 0:
                                    require(at > closed, "SAME_INSTANT")
                                    action = "RETURN"
                                else:
                                    action = "TURN" if at == closed else "LATER_TURN"
                            account, stop, reserve = trial, protection, allowance
                            episode, state = proof["fill"]["fill_id"], "OPEN"
                            until = None
        row = dict(
            parent=parent,
            event=digest(e),
            at=e["at"],
            action=action,
            state=state,
            episode=episode,
            stop=str(stop) if stop is not None else None,
            reserve=str(reserve),
            until_ns=until,
            confirmation=proof,
            last_confirmed=paper.snapshot(account),
            decision=e["decision"],
        )
        rows.append(row)
        parent, previous = digest(row), at
        if prefix is not None and len(rows) == len(prefix["rows"]):
            require(prefix == _body(t, rows, parent, terminal), "READBACK")
    return sealed(_body(t, rows, parent, terminal))


def _body(terms, rows, parent, terminal):
    return dict(
        schema="double_play_full_cycle.v1",
        terms=terms,
        rows=rows,
        head=parent,
        terminal=terminal,
        authority="NONE",
        productive_apply_authorized=False,
    )
