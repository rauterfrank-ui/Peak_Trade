"""I34. Settle the first isolated Paper choice against its original control, read-only."""

from decimal import Context, Decimal as D, localcontext
from hashlib import sha256
from pathlib import Path
from sys import modules

from src.execution.paper import futures_accounting as kernel
from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments import double_play_test_recovery_v1 as journal
from src.experiments import scheduled_double_play_v1 as windows
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import NS, ns, number

VERSION = "double_play_first_outcome.i34.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("I34_" + reason)


def plan(pair, switch, data):
    """Registration.plan for a fresh slot 2 order, before selection and first use."""
    require(all(pin(x) for x in (pair, switch, data)), "PLAN")
    return digest(
        dict(
            schema=VERSION,
            pair=pair,
            switch=switch,
            data=data,
            target=paper.lock.owner._hypothesis()["target"],
            lag_seconds=windows.MAX_LAG,
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
            accounting={
                m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
                for m in (
                    paper,
                    paper.paths,
                    kernel,
                    windows,
                    modules[paper.paths.leg.__module__],
                    modules[paper.paths.pc.ProductiveFuturesAccountingSessionV1.__module__],
                    modules[paper.PaperBookV1.__module__],
                )
            },
        )
    )


def guard_source(
    case, load, *, guards, opening, opened_at, exit_book, old, target, distance, counter
):
    """Build the evidence referenced by the guard before READ. Does not grant permission."""
    require(pin(load), "LOAD")
    return sealed(
        dict(
            case=digest(case),
            load=load,
            guards=guards,
            opening=opening,
            opened_at=opened_at,
            exit=exit_book,
            old=old,
            target=target,
            distance=distance,
            counter=counter,
        )
    )


def _link(rows, observation, original):
    matches = [i for i, row in enumerate(rows) if row["sha256"] == observation]
    require(len(matches) == 1 and matches[0] > 0, "OBSERVATION")
    i = matches[0]
    state = rows[i]["body"]
    require(state["stage"] == "OBSERVED" and state["result"]["kind"] == "READ", "FIRST")
    decision = state["result"]["decision"]
    src = decision["candidate_source"]
    first = decision["first"]
    learning = state["result"]["learning_a"]
    a = read(learning, learning["sha256"])
    x = read(original, first["input"])
    gate = state["result"]["gate"]
    require(
        gate["allowed"] is True
        and digest(
            dict(kind="READ", head=state["previous"], input=original, guard=gate["evidence"])
        )
        == state["request"]
        == a["source"]
        and a["key"] == digest([state["instance"], state["version"], state["request"]])
        and a["recipient"] == "LEARNING_A"
        and a["authority"] == "NONE"
        and a["trainable"] is False
        and a["quality"] == "UNRESOLVED"
        and digest(x["forecast"]) == src["forecast"]
        and x["forecast"]["expected_net_quote"] == first["value"]
        and first["action"] in ("TURN", "CLOSE")
        and decision["original_action"] == "TURN"
        and decision["changed"] is (first["action"] == "CLOSE"),
        "CONSUMPTION",
    )
    r = x["order"]["body"]["registration"]
    require(r["plan"] == plan(state["pair"]["sha256"], src["switch"], first["data"]), "PLAN")
    return state, x, rows[i - 1]["body"]["history"][-1]["body"]["expires_ns"], rows[i + 1 :]


def _market(raw, contract, fee, deadline, session, decision, stamp_at):
    require(
        set(raw) == {"book", "mark", "book_time", "known", "source", "sequence"}
        and pin(raw["source"])
        and stamp(raw["sequence"])
        and ns(raw["book_time"]) <= ns(raw["known"]) <= ns(stamp_at)
        and number(raw["mark"]) > 0,
        "MARKET",
    )
    book = paper.PaperBookV1.from_okx_v1(raw["book"], tick=contract.tick_size, lot=contract.min_qty)
    return windows.Point(
        decision=decision,
        episode=session,
        cycle=str(raw["sequence"]),
        source=digest([session, decision, raw]),
        observed=raw["known"],
        book_time=raw["book_time"],
        stamp=stamp_at,
        deadline=deadline,
        mark=number(raw["mark"]),
        book=book,
        unit=contract.contract_size,
        fee=fee,
        distance=None,
        counter=None,
        old=None,
        target=None,
        switched=False,
    )


def _prefix(state, x, source, contract, profile, costs):
    # The source of the case-specific guard already commits both alternatives.
    # This is separate from the outer safety report for the flat sandbox.
    p = read(source, x["guard"]["source"])
    c = state["pair"]["body"]["compatibility"]
    case = x["case"]
    packet = case["packet"]
    src = state["result"]["decision"]["candidate_source"]
    require(
        digest(contract.to_dict()) == c["spec"]
        and contract.symbol == c["instrument"]
        and contract.quote_currency == c["currency"]
        and contract.contract_type == "linear"
        and digest(profile) == c["profile"]
        and digest(costs) == c["costs"]
        and number(profile["capital"]) > 0
        and 0 <= number(costs["taker"]) < 1
        and c["horizon_seconds"] in windows.HORIZONS,
        "CONTRACT",
    )
    require(
        set(p)
        == {
            "case",
            "load",
            "guards",
            "opening",
            "opened_at",
            "exit",
            "old",
            "target",
            "distance",
            "counter",
        }
        and p["case"] == digest(case)
        and p["load"] == x["load"]["sha256"]
        and set(p["guards"]) == {"OPEN", "TURN", "CLOSE"}
        and x["guard"]["answer"] == "ALLOW"
        and src["loaded_ns"]
        <= ns(p["opening"]["book_time"])
        <= ns(p["opening"]["known"])
        < ns(p["opened_at"])
        <= ns(p["exit"]["book_time"])
        <= ns(p["exit"]["known"])
        == x["guard"]["known"]
        == src["observed_ns"]
        and p["exit"]["sequence"] == p["opening"]["sequence"] + 1
        and p["opening"]["source"] != p["exit"]["source"]
        and number(p["counter"]) >= number(p["distance"]) > 0,
        "PREFIX",
    )
    old, target = number(p["old"]), number(p["target"])
    require(
        old * target < 0 and not old % contract.min_qty and not target % contract.min_qty,
        "QUANTITY",
    )
    deadline = packet["funding_deadline"]
    fee = number(costs["taker"])
    session = packet["session"]
    opening = _market(p["opening"], contract, fee, deadline, session, "OPEN", p["opened_at"])
    exit_point = _market(
        p["exit"], contract, fee, deadline, session, packet["decision"], case["fill_cutoff"]
    )
    return p, opening, exit_point, old, target


def _allowed(p, opening, point, old, target):
    # The per-case ALLOW is no substitute for permissions for each quantity.
    for role, at, before, after in (
        ("OPEN", opening, D(0), old),
        ("TURN", point, old, target),
        ("CLOSE", point, old, D(0)),
    ):
        guard = p["guards"][role]
        require(
            set(guard)
            == {"decision", "position", "target", "source", "known", "expires", "allowed"}
            and ns(at.book_time) <= ns(guard["known"]),
            "GUARD",
        )
        event = dict(decision=at.decision, known=at.observed, at=at.stamp, guards=p["guards"])
        if not paper.permitted(event, role, before, after):
            return False
    return True


def _path(tape, p, point, contract):
    path = []
    sequence = p["exit"]["sequence"]
    sources = {p[k]["source"] for k in ("opening", "exit")}
    last = book = ns(point.stamp)
    for event in tape["events"]:
        require(
            set(event) == {"market", "interruption"}
            and event["interruption"] in (None, "PROTECTION", "TURN", "GAP"),
            "EVENT",
        )
        raw = event["market"]
        end = _market(raw, contract, point.fee, point.deadline, point.episode, "END", raw["known"])
        require(
            raw["sequence"] == sequence + 1
            and raw["source"] not in sources
            and book < ns(end.book_time)
            and last < ns(end.observed) <= tape["completed_ns"],
            "SEQUENCE",
        )
        sequence += 1
        sources.add(raw["source"])
        last = ns(end.observed)
        book = ns(end.book_time)
        path.append((end, event["interruption"]))
    return path


def _interruption(later, rollback):
    if not later:
        require(rollback is None, "UNLINKED_ROLLBACK")
        return None
    next_state = later[0]["body"]
    if next_state["result"].get("kind") != "ROLLBACK":
        require(rollback is None, "UNLINKED_ROLLBACK")
        return next_state["at"]
    # A late journal write can report a danger known before the end book.
    # Without the original command there is no evidence for a later onset.
    if rollback is None:
        return 0
    command = read(rollback, next_state["request"])
    incident = command["incident"]
    require(
        command["kind"] == "ROLLBACK"
        and command["head"] == next_state["previous"]
        and digest(incident) == next_state["incident"],
        "ROLLBACK",
    )
    return incident["known_ns"]


def _end(interrupted_ns, tape, p, point, path, goal):
    """Value before the first eligible book's own action. No later substitution."""
    for end, interruption in path:
        last, book = ns(end.observed), ns(end.book_time)
        if interrupted_ns is not None and interrupted_ns <= last:
            return "INTERRUPTED", None
        if interruption:
            return interruption, None
        if last >= ns(point.deadline):
            return "FUNDING_UNRESOLVED", None
        if book >= goal:
            if book > goal + windows.MAX_LAG * NS:
                return "LATE", None
            return "MEASURED", end
        if (end.mark - point.mark) * (1 if number(p["target"]) > 0 else -1) <= -number(
            p["distance"]
        ):
            return "PROTECTION", None
    if interrupted_ns is not None and interrupted_ns <= tape["completed_ns"]:
        return "INTERRUPTED", None
    if tape["completed_ns"] >= ns(point.deadline):
        return "FUNDING_UNRESOLVED", None
    return ("END" if tape["completed_ns"] >= goal + windows.MAX_LAG * NS else "WAIT"), None


def _covered(account, mark):
    # The kernel refuses a negative wallet before producing a risk snapshot.
    # Preview the same linear contract with its own unrealized PnL function.
    position = account.position
    state = account.portfolio_state()
    floating = kernel.unrealized_pnl(
        side=position.side,
        entry_price=position.entry_price,
        mark_price=mark,
        qty=position.qty,
        contract_size=account.contract.contract_size,
    )
    if state.equity - state.unrealized_pnl + floating < 0:
        return False
    result = account.mark_to_market(mark)
    return (
        result.ok and result.portfolio_state.equity >= result.risk_state.maintenance_margin_required
    )


def _settle(output, point, end, account, old, target, path):
    # Execute both hypotheses from the identical account. Neither mutates the opening.
    if not _covered(account, point.mark):
        return "MAINTENANCE"
    shared = paper.snapshot(account)
    output["before"] = shared
    legs = {}
    output["alternatives"] = legs
    for action, qty in (("TURN", target), ("CLOSE", D(0))):
        branch, fill = paper.execute(account, point, qty)
        legs[action] = dict(execution=fill)
        if fill["status"] != "FILLED":
            return fill["status"]
        require(paper.snapshot(account) == shared and paper.paths.signed(branch) == qty, "POSITION")
        legs[action]["after"] = paper.snapshot(branch)
        if qty:
            for sample, _ in path:
                if not _covered(branch, sample.mark):
                    return "MAINTENANCE"
                if sample is end:
                    break
            value = paper.paths.liquidate(
                branch, end, {"native": account.contract.symbol}, end.observed, valuation=True
            )
            if value is None:
                return "DEPTH"
            branch, legs[action]["valuation"] = value
        legs[action]["terminal"] = paper.snapshot(branch)
    turn, close = (legs[k]["terminal"] for k in ("TURN", "CLOSE"))
    delta = number(turn["equity"]) - number(close["equity"])
    cash = point.cash(target - old) + end.cash(-target) - point.cash(-old)
    fees = number(turn["fees"]) - number(close["fees"])
    require(
        delta == cash == number(turn["realized"]) - number(close["realized"]) - fees
        and all(
            number(t[k]) == 0
            for t in (turn, close)
            for k in ("position", "funding", "margin", "floating")
        ),
        "RECONCILIATION",
    )
    chosen = output["action"]
    output.update(
        book_ns=ns(end.book_time),
        received_ns=ns(end.observed),
        known_ns=output["completed_ns"],
        end=end.source,
        measurement=dict(
            turn_minus_close=str(delta),
            fee_difference=str(fees),
            absolute_error=str(abs(number(output["forecast"]) - delta)),
            candidate_minus_baseline=str(
                number(legs[chosen]["terminal"]["equity"]) - number(turn["equity"])
            ),
            candidate_terminal=legs[chosen]["terminal"]["equity"],
            baseline_terminal=turn["equity"],
        ),
    )
    return "MEASURED"


def measure(
    root,
    *,
    expected,
    observation,
    original,
    source,
    contract,
    profile,
    costs,
    followup,
    trusted_followup,
    as_of_ns,
    rollback=None,
):
    """Derive a diagnostic from an authenticated journal and an independently pinned tape."""
    with localcontext(Context()):
        rows = journal.history(root, expected=expected)
        state, x, permit_expiry, later = _link(rows, observation, original)
        decision = state["result"]["decision"]
        first = decision["first"]
        src = decision["candidate_source"]
        p, opening, point, old, target = _prefix(state, x, source, contract, profile, costs)
        tape = read(followup, trusted_followup)
        horizon = x["forecast"]["horizon_seconds"]
        goal = src["cutoff_ns"] + horizon * NS
        require(
            set(tape)
            == {
                "observation",
                "input",
                "session",
                "instrument",
                "currency",
                "decision",
                "events",
                "completed_ns",
            }
            and tape["observation"] == observation
            and tape["input"] == first["input"]
            and tape["session"] == first["session"]
            and tape["decision"] == first["decision"]
            and tape["instrument"] == contract.symbol
            and tape["currency"] == contract.quote_currency
            and type(tape["events"]) is list
            and stamp(tape["completed_ns"])
            and stamp(as_of_ns)
            and src["cutoff_ns"] <= tape["completed_ns"] <= as_of_ns <= paper.lock.time_ns()
            and rows[-1]["body"]["at"] <= as_of_ns,
            "TAPE",
        )
        result = dict(
            schema=VERSION,
            observation=observation,
            learning_a=state["result"]["learning_a"]["sha256"],
            source=src,
            pre_fill=source["sha256"],
            input=first["input"],
            tape=trusted_followup,
            completed_ns=tape["completed_ns"],
            session=first["session"],
            decision=first["decision"],
            instrument=contract.symbol,
            currency=contract.quote_currency,
            forecast=first["value"],
            action=first["action"],
            baseline=decision["original_action"],
            fill_ns=src["cutoff_ns"],
            target_ns=goal,
            horizon_seconds=horizon,
            known_ns=None,
            measurement=None,
            authority="NONE",
            productive_apply_authorized=False,
            trainable=False,
            quality="UNRESOLVED",
            **journal.LIMITS,
        )
        path = _path(tape, p, point, contract)
        status, end = _end(_interruption(later, rollback), tape, p, point, path, goal)
        if (
            x["guard"]["expires"] < src["cutoff_ns"]
            or state["result"]["gate"]["expires_ns"] < src["cutoff_ns"]
            or permit_expiry <= src["cutoff_ns"]
        ):
            status = "EXPIRED"
        elif not _allowed(p, opening, point, old, target):
            status = "BLOCKED"
        if status == "MEASURED":
            account = paper.paths.pc.ProductiveFuturesAccountingSessionV1(
                contract, number(profile["capital"])
            )
            account, opened = paper.execute(account, opening, old)
            result["opening"] = opened
            status = (
                _settle(result, point, end, account, old, target, path)
                if opened["status"] == "FILLED"
                else opened["status"]
            )
        return sealed(dict(result, status=status))


def verify(saved, *, trusted, **inputs):
    result = read(saved, trusted)
    require(measure(**inputs)["sha256"] == trusted, "READBACK")
    return result
