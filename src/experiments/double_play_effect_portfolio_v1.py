"""I38. Attribute a reached Paper choice to a fixed two-member research pool."""

from decimal import Context, Decimal as D, localcontext
from itertools import tee

from src.experiments import double_play_effect_risk_v1 as risk
from src.experiments import double_play_outcome_effect_v1 as effect
from src.experiments import double_play_synchronized_portfolio_v1 as sync
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import NS, ns, number
from src.ops.single_selected_future_policy_v1.policy_v1 import policy_descriptor_v1

VERSION = "double_play_effect_portfolio.i38.v1"
ZERO = dict(closing_fee="0", closing_slippage="0", funding="0")


def require(ok, reason):
    if not ok:
        raise ValueError("I38_" + reason)


def _profile(portfolio, origin, state, proof):
    # Recover the actual portfolio gate of this model generation, not a caller-selected pool.
    proposal = read(state["proposal"], origin["source"]["proposal"])
    anchor = proposal["portfolio"]
    prior = read(portfolio, anchor)
    replay = sync.evaluate(
        **prior["inputs"],
        trusted_spec=prior["protocol"],
        trusted_observations=prior["observations"],
        trusted_statements=prior["statements"],
        known=prior["known"],
    )
    require(
        replay["sha256"] == anchor
        and prior["status"] == "DIAGNOSTIC_ONLY"
        and prior["known"] * NS <= origin["source"]["observed_ns"],
        "PORTFOLIO",
    )
    profile = prior["inputs"]["spec"]["profile"]
    primary, peer = profile["priority"]
    symbol = origin["instrument"]
    require(
        profile["instruments"] == {primary: symbol, peer: symbol}
        and profile["currency"] == origin["currency"]
        and profile["contracts"][symbol] == proof["contract"].to_dict()
        and number(profile["taker"][symbol]) == number(proof["costs"]["taker"])
        and number(profile["allocation"][primary]) == number(proof["profile"]["capital"]),
        "COMPATIBILITY",
    )
    costs = proof["costs"]
    require(
        costs["fee_model"] == digest(profile["taker"])
        and costs["slippage_model"] == profile["slippage_model"]
        and costs["funding_model"] == profile["funding_model"],
        "COST_MODEL",
    )
    return anchor, profile


def _plan(inputs, portfolio, plan, trusted_plan):
    proof = inputs["proof"]
    origin = read(inputs["saved"], inputs["trusted_first"])
    rows = effect.first.journal.history(proof["root"], expected=proof["expected"])
    state, x, _, _ = effect.first._link(rows, origin["observation"], proof["original"])
    anchor, profile = _profile(portfolio, origin, state, proof)
    p = read(plan, trusted_plan)
    expected = dict(
        first=inputs["trusted_first"],
        portfolio=anchor,
        pool=profile["pool"],
        session=origin["session"],
        instrument=origin["instrument"],
        currency=origin["currency"],
        priority=profile["priority"],
        rule="FIRST_PAIR",
        authority="NONE",
    )
    require(
        set(p) == set(expected) | {"issued", "peer_target", "limits"}
        and digest({k: p[k] for k in expected}) == digest(expected)
        and stamp(p["issued"])
        and origin["status"] == "MEASURED"
        and origin["known_ns"] <= ns(p["issued"]) <= proof["as_of_ns"],
        "PLAN",
    )
    c = proof["contract"]
    qty = number(p["peer_target"])
    require(qty and not qty % c.min_qty and set(p["limits"]) == set(p["priority"]), "PEER")
    for rule in p["limits"].values():
        require(
            set(rule) == {"distance", "allowance"}
            and number(rule["distance"]) > 0
            and not number(rule["distance"]) % c.tick_size
            and set(rule["allowance"]) == set(ZERO)
            and all(number(v) >= 0 for v in rule["allowance"].values()),
            "LIMITS",
        )
    return p, profile, origin, state, x


def _carried(origin, proof, state, x, events, steps, index):
    """Advance the actual candidate, never the temporary terminal valuation."""
    account, _, prior, _ = effect._start(origin, proof, state, x)
    last = origin["alternatives"]["TURN"]["execution"]
    for i in range(index + 1):
        event, step = events[i], steps[i]
        point = effect.first._market(
            event["exit"],
            account.contract,
            prior.fee,
            prior.deadline,
            prior.episode,
            event["decision"],
            event["at"],
        )
        require(
            effect.first._covered(account, point.mark)
            and effect.paper.snapshot(account) == step["before"],
            "CARRY",
        )
        if i == index:
            return account, prior, last
        require(step["policy"] in ("PREFIX", "TURN") and step["outcome"] is not None, "PREFIX")
        account, last = effect.paper.execute(account, point, number(event["target"]))
        require(
            digest(last) == digest(step["executions"]["TURN"])
            and effect.paper.snapshot(account) == step["after"]["TURN"],
            "FILL",
        )
        for sample in event["events"]:
            raw = sample["market"]
            prior = effect.first._market(
                raw, account.contract, point.fee, point.deadline, point.episode, "END", raw["known"]
            )
            require(
                sample["interruption"] is None and effect.first._covered(account, prior.mark),
                "PATH",
            )
        require(prior.source == step["outcome"]["body"]["end"], "END")


def _schedule(event, prior):
    # I13 requires whole seconds on one uniform grid. Do not interpolate, resample
    # or discard intermediate observations to manufacture a pair.
    quotes = []
    previous = ns(prior.observed)
    for i, raw in enumerate([event["exit"], *(e["market"] for e in event["events"])]):
        at = event["at"] if i == 0 else raw["known"]
        require(
            stamp(at)
            and previous < ns(raw["book_time"]) <= ns(raw["known"]) <= ns(at) < ns(prior.deadline),
            "CLOCK",
        )
        quotes.append(
            dict(
                at=at,
                known=raw["known"],
                mark=raw["mark"],
                book=raw["book"],
                mark_time=raw["book_time"],
                book_time=raw["book_time"],
                expires=at,
                source=raw["source"],
                funding=None,
            )
        )
        previous = ns(at)
    stride = quotes[1]["at"] - quotes[0]["at"]
    require(all(q["at"] == quotes[0]["at"] + i * stride for i, q in enumerate(quotes)), "GRID")
    return quotes, stride


def _instruction(key, plan, p, quote, entry, position, final):
    target = D(0) if final else position
    limits = p["limits"][key]
    stop = None
    if position:
        level = entry - number(limits["distance"]) * (1 if position > 0 else -1)
        require(level > 0 and (number(quote["mark"]) - level) * position > 0, "STOP")
        if not final:
            stop = level
    return dict(
        decision=digest([plan["hypothesis"], key, quote, str(target)]),
        target=str(target),
        known=quote["at"],
        experiment=plan["identities"][key]["identity_digest"],
        allowance=limits["allowance"] if target else ZERO,
        stop=str(stop) if target else None,
    )


def _joint(plan, profile, p, quotes, positions, account, prior):
    """Replay both members and both omissions with the I13 accounting and depth owner."""
    primary, peer = p["priority"]
    c = account.contract
    owner = type(account)
    terms = dict(
        session=plan["session"], taker=profile["taker"][c.symbol], funding_due=prior.deadline
    )
    wallets = {}
    for arm in ("all", primary, peer):
        wallets[arm] = {}
        if arm != primary:
            wallets[arm][primary] = owner.from_durable_dict(account.to_durable_dict())
        if arm != peer:
            wallets[arm][peer] = owner(c, number(plan["allocation"][peer]))
    frames = []
    previous = ns(prior.observed)
    for i, q in enumerate(quotes):
        at = q["at"]
        book = effect.paper.PaperBookV1.from_okx_v1(q["book"], tick=c.tick_size, lot=c.min_qty)
        depth = {
            c.symbol + "/" + side: str(sum(qty for _, qty in levels))
            for side, levels in (("BUY", book.asks), ("SELL", book.bids))
        }
        market = digest([c.symbol, q])
        orders = {
            key: _instruction(
                key, plan, p, q, number(quotes[0]["mark"]), target, i == len(quotes) - 1
            )
            for key, target in positions.items()
        }
        arms = {}
        for arm, accounts in wallets.items():
            path = [plan["session"], at, market, arm]
            members = {}
            remaining = book
            for key, wallet in accounts.items():
                booked = (
                    number(frames[-1]["arms"][arm]["members"][key]["booked_margin"]) if i else D(0)
                )
                accounts[key], remaining, members[key] = sync._member(
                    wallet,
                    key,
                    plan,
                    path,
                    q,
                    orders[key],
                    remaining,
                    terms,
                    previous,
                    i == len(quotes) - 1,
                    booked,
                )

            def total(field):
                return sum(number(m[field]) for m in members.values())

            equity = number(plan["initial"]) + total("cumulative_net")
            held = total("held")
            path_body = dict(
                members=members,
                market=market,
                removed=None if arm == "all" else arm,
                equity=str(equity),
                reserved=str(held),
                free=str(equity - held),
                loss=str(total("loss")),
            )
            arms[arm] = dict(path_body, receipt=digest([path, path_body]))
        frames.append(
            dict(
                time=at,
                market=market,
                pool=p["pool"],
                currency=p["currency"],
                depth=depth,
                arms=arms,
            )
        )
        previous = ns(at)
    return dict(
        plan=digest(plan),
        profile=plan["profile"],
        authority="NONE",
        session=plan["session"],
        closed_at=at,
        complete=True,
        frames=frames,
    )


def _match(member, expected, execution):
    # The joint receipt has a different experiment and fill identity.
    require(member["account"] == expected, "PRIMARY_ACCOUNT")
    actual = member["execution"]
    if execution is None:
        require(actual is None, "UNEXPECTED_FILL")
        return

    def economic(fill):
        return {k: v for k, v in fill.items() if k != "fill_id"}

    require(
        actual is not None
        and actual["status"] == "FILLED"
        and actual["levels"] == execution["levels"]
        and economic(actual["fill"]) == economic(execution["fill"]),
        "PRIMARY_FILL",
    )


def _trial(p, profile, account, prior, quotes, stride, step, action):
    primary, peer = p["priority"]
    positions = {primary: number(step["after"][action]["position"]), peer: number(p["peer_target"])}
    # Rebase only at the local withdrawal. Past P&L stays in the primary wallet.
    allocation = {primary: step["before"]["equity"], peer: profile["allocation"][peer]}
    plan = dict(
        profile=digest(profile),
        hypothesis=digest(p),
        pool=p["pool"],
        currency=p["currency"],
        start=quotes[0]["at"],
        count=len(quotes),
        stride=stride,
        issued=p["issued"],
        phase_known=p["issued"],
        trial=action,
        phase="LOCAL_WITHDRAWAL",
        rule="FIXED_CASH_NET_V1",
        data=digest(quotes),
        session=digest([p["session"], step["decision"], action]),
        allocation=allocation,
        initial=str(sum(number(v) for v in allocation.values())),
        loss_limit=profile["loss_limit"],
        identities={key: dict(identity_digest=digest([digest(p), key])) for key in p["priority"]},
    )
    ledger = _joint(plan, profile, p, quotes, positions, account, prior)
    branch = step["outcome"]["body"]["alternatives"][action]
    frames = ledger["frames"]
    for arm in ("all", peer):
        _match(
            frames[0]["arms"][arm]["members"][primary],
            step["after"][action],
            step["executions"][action],
        )
        _match(
            frames[-1]["arms"][arm]["members"][primary], branch["terminal"], branch.get("valuation")
        )
    return plan, ledger


def _measurement(plan, ledger, receipt):
    bound = dict(ledger, independent_receipt=receipt)
    result = sync.effect.paired_trial(
        plan, bound, trusted_plan=digest(plan), trusted_ledger=digest(bound)
    )
    return dict(result, ledger=digest(bound))


def _difference(results, row, primary, peer):
    included = results[row["with_branch"]]
    omitted = results[row["without_branch"]]

    def delta(arm):
        return number(included["arms"][arm]["net"]) - number(omitted["arms"][arm]["net"])

    local = delta(peer)
    combined = delta("all")
    require(local == number(row["effect"]) and delta(primary) == 0, "ATTRIBUTION")
    feasible = all(r["feasible"] for r in results.values())

    def initial(branch):
        return branch["paired"]["body"]["series"][0]["arms"]["all"]

    impact = {
        k: str(number(initial(included)[k]) - number(initial(omitted)[k]))
        for k in ("equity", "free", "risk_left")
    }
    impact["reserved"] = str(number(impact["equity"]) - number(impact["free"]))
    return dict(
        primary=str(local),
        peer_alone=str(delta(primary)),
        interaction=str(combined - local),
        shared=str(combined),
        entry_delta=impact,
        research_feasible=feasible,
        research_effect=str(combined) if feasible else None,
    )


def _report(inputs, risk_report, portfolio, plan, trusted_plan, statement, trusted_statement):
    require((statement is None) == (trusted_statement is None), "STATEMENT_PIN")
    r = risk_report["body"]
    source = effect.replay(**inputs)
    require(source["sha256"] == r["source"], "SOURCE")
    p, profile, origin, state, x = _plan(inputs, portfolio, plan, trusted_plan)
    primary, peer = p["priority"]
    events = read(inputs["continuation"], inputs["trusted_continuation"])["steps"]
    if r["rows"]:
        require(ns(p["issued"]) < ns(events[0]["exit"]["known"]), "LATE_PLAN")
    policy = policy_descriptor_v1()
    report = dict(
        schema=VERSION,
        risk=risk_report["sha256"],
        portfolio=p["portfolio"],
        plan=trusted_plan,
        pool=p["pool"],
        currency=p["currency"],
        session=p["session"],
        instrument=p["instrument"],
        upstream_status=r["status"],
        decision=None,
        projection=None,
        statement=None,
        results=None,
        difference=None,
        position_limit=policy["max_positions"],
        reservation_released=False,
        order_effect="NONE",
        trainable=False,
        **sync.LIMITS,
    )

    def pending(status):
        require(statement is None, "ORPHAN")
        return sealed(dict(report, status=status))

    first = source["body"]["first_pair"]
    if first is None:
        return pending("NO_PAIR")
    index = next(i for i, row in enumerate(r["rows"]) if row["decision"] == first)
    row = r["rows"][index]
    report["decision"] = first
    if not row["context"]["consistent_prefix"]:
        return pending("UNCONFIRMED_SWITCH")
    if row["effect"] is None:
        return pending("UNVALUED")
    steps = source["body"]["steps"]
    step = steps[index]
    account, prior, last = _carried(origin, inputs["proof"], state, x, events, steps, index)
    quotes, stride = _schedule(events[index], prior)
    booked = (
        abs(number(step["before"]["position"]))
        * account.contract.contract_size
        * number(last["fill"]["mark_price"])
        * account.contract.initial_margin_rate
    )
    before = dict(
        account=step["before"],
        previous_fill=last["fill"]["fill_id"],
        booked_margin=str(booked),
        idle_peer=profile["allocation"][peer],
    )
    trials = {
        action: _trial(p, profile, account, prior, quotes, stride, step, action)
        for action in dict.fromkeys((row["with_branch"], row["without_branch"]))
    }
    projections = {key: sync.statement(*trial) for key, trial in trials.items()}
    report.update(
        projection=dict(
            plan=trusted_plan,
            decision=first,
            frame=row["frame"],
            before=before,
            with_branch=row["with_branch"],
            without_branch=row["without_branch"],
            paths=projections,
        ),
        exceeds_position_limit={
            key: (1 + int(key == "TURN")) > policy["max_positions"] for key in trials
        },
    )
    if statement is None:
        return pending("WAIT_SHARED_STATEMENT")
    s = read(statement, trusted_statement)
    used = {
        p["portfolio"],
        trusted_plan,
        origin["input"],
        p["first"],
        risk_report["sha256"],
        inputs["trusted_continuation"],
        inputs["proof"]["trusted_followup"],
        inputs["proof"]["source"]["sha256"],
        origin["observation"],
    }
    used.update(q["source"] for q in quotes)
    used.update(row["guard_sources"].values())
    used.update(v["source"] for v in portfolio["body"]["inputs"]["statements"].values())
    require(
        set(s) == {"source", "known_ns", "reconciled", "projection"}
        and s["reconciled"] is True
        and pin(s["source"])
        and s["source"] not in used
        and stamp(s["known_ns"])
        and events[index]["completed_ns"] <= s["known_ns"] <= inputs["proof"]["as_of_ns"]
        and digest(s["projection"]) == digest(report["projection"]),
        "STATEMENT",
    )
    results = {key: _measurement(*trial, trusted_statement) for key, trial in trials.items()}
    difference = _difference(results, row, primary, peer)
    return sealed(
        dict(
            report,
            status="DIAGNOSTIC_ONLY" if difference["research_feasible"] else "BLOCKED",
            statement=trusted_statement,
            results=results,
            difference=difference,
        )
    )


def evaluate(*, portfolio, plan, trusted_plan, statement=None, trusted_statement=None, **inputs):
    """Strict snapshot. Without an attested statement only expose the expected projection."""
    with localcontext(Context()):
        return _report(
            inputs,
            risk.evaluate(**inputs),
            portfolio,
            plan,
            trusted_plan,
            statement,
            trusted_statement,
        )


def follow(updates, *, portfolio, plan, trusted_plan):
    """One fixed policy across the I37 replacement stream. Each update pairs inputs and optional evidence."""
    stream, original = tee(updates)
    for result, (inputs, receipt) in zip(risk.follow(a for a, _ in stream), original, strict=True):
        statement, anchor = receipt if receipt is not None else (None, None)
        with localcontext(Context()):
            out = _report(
                dict(inputs, saved=result["saved"]),
                result["report"],
                portfolio,
                plan,
                trusted_plan,
                statement,
                anchor,
            )
        yield dict(result, risk=result["report"], report=out)


def verify(report, *, trusted, **inputs):
    result = read(report, trusted)
    require(evaluate(**inputs)["sha256"] == trusted, "READBACK")
    return result
