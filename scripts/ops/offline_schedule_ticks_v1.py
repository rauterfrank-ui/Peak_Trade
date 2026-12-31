"""One fixed public snapshot, two private strategy histories. Research only."""

from decimal import Context, Decimal as D, ROUND_CEILING, ROUND_FLOOR, localcontext

import pandas as pd

from scripts.ops import offline_schedule_singles_v1 as single

s, ctx, prep, sync, NS, check = (
    single.s,
    single.ctx,
    single.prep,
    single.sync,
    single.NS,
    single.check,
)
VERSION = "s4.i13.observer.v1"
ORIGINS = {k: s.dg([VERSION, k]) for k in ("books", "first", "second", "statements", "failures")}


def capture_span(policy):
    """Lower bound from the actual page order, public limiter and book cadence."""
    # Work in ns times the rate to avoid rounding each fractional page interval.
    rate = prep.trace.public.public.okx.REQUESTS_PER_TWO_SECONDS
    sent = -2 * NS
    book = None
    for role, _, _ in prep._requests("BASE-QUOTE-SWAP", 0, policy["samples"]):
        sent += 2 * NS
        if role == "book":
            if book is not None:
                sent = max(sent, book + policy["spacing_ns"] * rate)
            book = sent
    return sent // rate


def capture_window(requested, at, span):
    """First contiguous UTC-minute segment with positive slack before the tick."""
    boundary = (requested // s.MIN + 1) * s.MIN
    start = requested if requested + span < boundary else boundary
    stop = min(at, (start // s.MIN + 1) * s.MIN)
    check(start + span < stop, "TICK_MINUTE")
    return start, stop


def bind(binding, spec):
    config = spec["observation"]
    check(
        "qualification" in binding
        and all(binding["channels"][k] == v for k, v in ORIGINS.items())
        and set(config) == {"schema", "lead_ns", "risk"}
        and config["schema"] == VERSION,
        "TICK_POLICY",
    )
    lead = config["lead_ns"]
    policy = binding["preparation"]
    risk = config["risk"]
    check(
        set(risk) == {"stop_ticks", "closing_ticks", "funding_bps"}
        and all(s.stamp(x) for x in risk.values())
        and risk["funding_bps"] < 10000
        and s.stamp(lead)
        and policy["spacing_ns"] * (policy["samples"] - 1) < lead <= policy["max_age_ns"],
        "TICK_RISK",
    )
    check(lead <= min(prep.fresh.age(policy, k) for k in ("book", "mark")), "TICK_AGE")
    span = capture_span(policy)
    for options in spec["qualification"]["days"].values():
        for rule in options.values():
            check(
                rule["profile"]["risk_policy"] == s.dg([VERSION, risk])
                and rule["stride"] * NS > lead + NS,
                "TICK_RULE",
            )
            for phase in rule["phases"]:
                start = phase["start"]
                check((start - phase["phase_known"]) * NS > lead + NS, "TICK_PHASE")
                for i in range(rule["count"]):
                    at = start + rule["stride"] * i
                    capture_window(at * NS - lead, at * NS, span)
                    previous = at - rule["stride"] if i else start
                    events = [v for v in rule["calendar"]["events"] if previous < v <= at]
                    # Settlement and its preceding closed mark must already be observable.
                    check(
                        not events
                        or (
                            len(events) == 1
                            and events[0] % 60 == 0
                            and lead < (at - events[0]) * NS <= 60 * s.MIN
                        ),
                        "TICK_CALENDAR",
                    )
    binding["observation"] = config


def sample(case, lock, rule, config, plan, i):
    at = plan["start"] + plan["stride"] * i
    return dict(
        case=s.dg(case),
        lock=lock["sha256"],
        session=plan["session"],
        plan=s.dg(plan),
        index=i,
        at=at,
        requested_ns=at * NS - config["lead_ns"],
        day=dict(case["day"], opening_ns=single.due(rule, at) * NS),
    )


def compare_history(raw, history):
    """Only on final replay. No retrospectively acquired values enter the decision."""
    for page in raw["pages"]:
        if page["role"] not in ("candles", "marks"):
            continue
        columns = (
            {4: "mark_price"}
            if page["role"] == "marks"
            else {1: "open", 2: "high", 3: "low", 4: "close"}
        )
        for bar in prep.strict_json_v1(page["body"].encode())["data"]:
            close = int(bar[0]) * prep.MS + s.MIN
            if close in history:
                check(
                    all(float(bar[i]) == history[close][col] for i, col in columns.items()),
                    "TICK_HISTORY",
                )


def market(scope, raw, policy, rule, previous):
    at = scope["at"]
    end = raw["pages"][-1]["received"]
    check(end <= at * NS <= prep.clock() and raw["start"] >= scope["requested_ns"], "TICK_TIME")
    data, frames, close, _ = prep._inputs(scope, policy, raw, end)
    native = scope["day"]["window"]["native"]
    c = sync._contracts(rule["profile"])[native]
    venue = data["venue"]
    single.check_units(c, venue["tickSz"], venue["minSz"], venue["lotSz"], "TICK_UNITS")
    check(
        D(venue["ctVal"]) * D(venue["ctMult"]) == c.contract_size,
        "TICK_UNITS",
    )
    frame = frames[-1]
    book_time = frame["book"]["event"]
    mark_time = frame["event"]
    expires = min(
        book_time + prep.fresh.age(policy, "book"), mark_time + prep.fresh.age(policy, "mark")
    )
    check(previous * NS < min(mark_time, book_time) and at * NS <= expires, "TICK_FRESH")
    page = [p for p in raw["pages"] if p["role"] == "book"][-1]
    [depth] = prep.strict_json_v1(page["body"].encode())["data"]
    book = {side: [r[:2] for r in depth[side]] for side in ("asks", "bids")}
    # Preserve the original millisecond timestamps through the I13 seconds interface.
    for event in (book_time, mark_time):
        check(sync.paper.ns(event / NS) == event, "TICK_PRECISION")
    settled = data["settled"]
    event = int(settled["fundingTime"]) * prep.MS
    expected = [t for t in rule["calendar"]["events"] if t <= at]
    check(expected and event == expected[-1] * NS, "TICK_PERIOD")
    following = [t for t in rule["calendar"]["events"] if t * NS > scope["day"]["opening_ns"]]
    if following:
        check(
            int(data["funding"]["nextFundingTime"]) * prep.MS == following[0] * NS, "TICK_CALENDAR"
        )
    funding = None
    if scope["index"] and event > previous * NS:
        check(event <= raw["start"], "TICK_SETTLEMENT")
        [preceding] = [
            row for row in data["marks"]["data"] if int(row[0]) * prep.MS + s.MIN == event
        ]
        rate = settled["realizedRate"]
        prep.regimes.number(rate, signed=True)
        funding = dict(
            event=event // NS,
            known=at,
            realized_rate=rate,
            preceding_mark=preceding[4],
            next=scope["day"]["opening_ns"] // NS,
        )
    quote = dict(
        at=at,
        known=at,
        symbol=native,
        mark=frame["mark"]["data"][0]["markPx"],
        mark_time=mark_time / NS,
        book_time=book_time / NS,
        expires=expires // NS,
        book=book,
        funding=funding,
        source=s.dg([scope, raw]),
    )
    return quote, data, frames, close, c


def instruction(rule, risk, contract, key, quote, old, signal, direction, final):
    """Fixed size. The Core checks entry direction, never supplies a simulated fill."""
    mark = D(quote["mark"])
    unit = contract.contract_size
    tick = contract.tick_size
    previous = D(old["target"]) if old else D(0)
    stopped = bool(previous and previous * (mark - D(old["stop"])) <= 0)
    agreement = signal == {"bull": 1, "bear": -1}[direction]
    side = signal if agreement and not stopped and not final else 0
    size = D(rule["members"][key]["quantity"])
    target = size * side if side else D(0)
    stop = None
    parts = dict(closing_fee="0", closing_slippage="0", funding="0")
    if side:
        if previous == target:
            stop = old["stop"]
        else:
            rounding = ROUND_FLOOR if side > 0 else ROUND_CEILING
            stop = str(
                ((mark / tick).to_integral_value(rounding=rounding) - side * risk["stop_ticks"])
                * tick
            )
        check(D(stop) > 0 and side * (mark - D(stop)) > 0, "TICK_STOP")
        slip = tick * risk["closing_ticks"]
        worst = max(mark, D(stop)) + slip
        fee = D(rule["profile"]["taker"][quote["symbol"]])
        parts = dict(
            closing_fee=str(size * unit * worst * fee),
            closing_slippage=str(size * unit * slip),
            funding=str(size * unit * worst * risk["funding_bps"] / 10000),
        )
    return dict(stop=stop, allowance=parts, target=str(target)), stopped


def decide(scope, raw, policy, rule, config, plan, prior, guard, saved=None):
    """Read only the current prefix and this member's own previous instruction."""
    with localcontext(Context()):
        previous = plan["issued"] if prior is None else prior["quote"]["at"]
        at = scope["at"]
        check(
            (prior is None) == (scope["index"] == 0)
            and (prior is None or previous + plan["stride"] == at),
            "TICK_PREFIX",
        )
        q, data, frames, close, c = market(scope, raw, policy, rule, previous)
        if prior:
            check(prior["sequence"] < frames[0]["book"]["seq"], "TICK_SEQUENCE")
        bars = pd.DataFrame(
            {"close": [float(row[4]) for row in reversed(data["candles"]["data"])]},
            index=pd.date_range(end=ctx._iso(close), periods=100, freq="min"),
        )
        decisions = {}
        orders = {}
        last = at * NS
        for key in rule["profile"]["priority"]:
            guard()
            old = None if prior is None else prior["orders"][key]
            identity = plan["identities"][key]["identity_digest"]
            member = dict(scope, member=key, experiment=identity, prior=s.dg(old))
            earlier = None if saved is None else saved["decisions"][key]
            forecast = prep._forecast(member, policy, data, frames, guard, earlier)
            strategy = single.variants(rule["members"][key])[1]
            signal = strategy.generate_signals(bars).iloc[-1]
            check(signal in (-1, 0, 1), "TICK_SIGNAL")
            answer, stopped = instruction(
                rule,
                config["risk"],
                c,
                key,
                q,
                old,
                int(signal),
                forecast["direction"],
                scope["index"] == plan["count"] - 1,
            )
            known = prep.clock() if saved is None else earlier["known_ns"]
            check(
                s.stamp(known)
                and last <= known < (at + 1) * NS
                and known <= prep.clock()
                and known
                <= min(
                    frames[-1]["event"] + prep.fresh.age(policy, "mark"),
                    frames[-1]["book"]["event"] + prep.fresh.age(policy, "book"),
                ),
                "TICK_DECISION",
            )
            last = known
            decisions[key] = dict(
                member=s.dg(member),
                market=q["source"],
                forecast=forecast,
                target_signal=int(signal),
                stopped=stopped,
                known_ns=known,
                answer=answer,
            )
            orders[key] = dict(
                **answer, known=at, decision=s.dg(decisions[key]), experiment=identity
            )
        return dict(
            quote=q,
            sequence=frames[-1]["book"]["seq"],
            decisions=decisions,
            orders=orders,
            known_ns=last,
        )
