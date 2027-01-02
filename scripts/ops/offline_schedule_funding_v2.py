"""Conditional 08c calendar. Dates are obligations, never evidence of a future settlement."""

from contextlib import closing
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import re
from urllib.parse import urlencode

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_requests_v1 as dispatch
from scripts.ops import offline_schedule_preparation_v1 as prep

s, ctx, trace, check = prep.s, prep.ctx, prep.trace, prep.check
NS, MIN, MS = ctx.NS, s.MIN, prep.MS
VERSION = "s4.schedule.funding.v2"
ROLES = ("author", "witness")


def anchors(period, terms):
    """Both grids label closes. OKX timestamps the beginning of each interval."""
    return dict(
        zip(
            ("08c", "A", "B"),
            (
                ctx._at(v) - MIN
                for v in (period["start"], terms["first_close"], terms["second_close"])
            ),
            strict=True,
        )
    )


def _choose(spec, key, search, policy):
    check(
        set(policy) == {"schema", "bounds", "lead_ns", "max_age_ns", "issuer", "reference", "known"}
        and policy["schema"] == VERSION
        and all(type(policy[k]) is str and policy[k].strip() for k in ("issuer", "reference"))
        and s.stamp(policy["lead_ns"])
        and s.stamp(policy["max_age_ns"])
        and ctx._at(policy["known"]) <= prep.clock()
        and set(policy["bounds"]) == {"A", "B"},
        "FUNDING_POLICY",
    )
    options = spec["qualification"]["days"][key]
    check(options and set(spec["journal"]["funding"][key]) == set(options), "FUNDING_UNIVERSE")
    grid = spec["windows"][key]
    opening = ctx._at(grid["start"]) - MIN
    ready = ctx._at(grid["end"]) + MIN + spec["journal"]["reserve_ns"]
    common = None
    for rule in options.values():
        events = rule["calendar"]["events"]
        check(
            type(events) is list
            and all(s.stamp(x) for x in events)
            and events == sorted(set(events)),
            "FUNDING_GRID",
        )
        times = {t * NS for t in events if not t % 60}
        common = times if common is None else common & times
    check(opening in common, "FUNDING_08C")
    check(all(spec["channels"][k] == v for k, v in trace.public.ORIGINS.items()), "FUNDING_SOURCES")

    def earliest(phase, valid):
        lo, hi = policy["bounds"][phase]
        check(s.stamp(lo) and s.stamp(hi) and lo <= hi, "FUNDING_BOUNDS")
        eligible = [t for t in common if lo <= t <= hi and valid(t)]
        check(eligible, "FUNDING_NO_COMMON_" + phase)
        return min(eligible)

    a = earliest("A", lambda t: ready < t - policy["lead_ns"] and t + 361 * MIN < search)
    b = earliest("B", lambda t: search < t - policy["lead_ns"])
    return {"08c": opening, "A": a, "B": b}


def declaration(native, events, policy, opening, pair, limits=None):
    """Conditional timetable only. None of these dates is a venue receipt."""
    check(events == _events(native, pair, policy, limits), "FUNDING_CANDIDATES")
    before = [t for t in events if t * NS < opening]
    after = [t for t in events if t * NS > opening]
    check(before and after, "FUNDING_PERIOD")
    base = dict(
        issuer=policy["issuer"],
        reference=policy["reference"],
        native=native,
        known=policy["known"],
        event=policy["known"],
        policy=policy,
    )
    return dict(
        calendar=dict(**base, events=events, pair=pair),
        funding=dict(
            **base,
            method="conditional_current_period",
            previous=before[-1],
            following=after[0],
            anchor=ctx._iso(opening),
        ),
    )


def _events(native, pair, policy, limits=None):
    """Produce search candidates only, with the current notice and its history kept intact."""
    check(set(pair) == {"current", "previous"}, "FUNDING_PAIR")
    cutoff = ctx._at(policy["known"])
    page = pair["current"]
    if limits:
        _verify_attempts(page, native, False, limits, cutoff, policy["max_age_ns"])
        _verify_attempts(
            pair["previous"],
            native,
            True,
            limits,
            cutoff,
            policy["max_age_ns"],
            expected=parse(native, page["raw"], history=False)["previous_ns"],
            start=page["received_ns"],
        )
    current = parse(native, page["raw"], history=False)
    previous = pair["previous"]
    prior = parse(native, previous["raw"], history=True)
    for k, item in pair.items():
        check(
            item["request"] == request(native, 0, k == "previous")
            and item["status"] == 200
            and s.stamp(item["sent_ns"])
            and s.stamp(item["received_ns"])
            and item["sent_ns"] <= item["received_ns"] <= cutoff,
            "FUNDING_SOURCE",
        )
    t, forecast = current["at_ns"], current["forecast_ns"]
    check(
        prior["at_ns"] == current["previous_ns"] <= page["sent_ns"]
        and page["received_ns"] <= previous["sent_ns"]
        and current["event_ns"] <= page["received_ns"] <= cutoff < t
        and s.stamp(policy["max_age_ns"])
        and cutoff - current["event_ns"] <= policy["max_age_ns"]
        and all(v % MIN == 0 for v in (prior["at_ns"], t, forecast)),
        "FUNDING_SNAPSHOT",
    )
    horizon = max(v for bounds in policy["bounds"].values() for v in bounds if s.stamp(v))
    step = forecast - t
    # This models a *conditional* grid. No value here proves the later period or rate.
    check(t < horizon and ctx._at(ctx._iso(horizon)) == horizon, "FUNDING_HORIZON")
    return [prior["at_ns"] // NS, *(v // NS for v in range(t, horizon + 1, step))]


def role_floor(date):
    """Same optimistic O4 boundary as the existing preview, before any public read."""
    due = date + s.DAY + s.master.CRON * NS
    earliest = trace.public.research.intake.review.shadow_o4_window_start_v1(ctx._iso(due))
    shadow = ctx._at(earliest.isoformat() + "Z") + 120 * MIN
    return due, shadow, max(shadow, due + s.journal.DURATION * NS)


def _preflight(value):
    plan, policy = value["plan"], value["policy"]
    series = plan["series"]
    date = series["first_open_ns"]
    key = str(date)
    spec = plan["study"]
    grid = spec["windows"][key]
    opening = ctx._at(grid["start"]) - MIN
    terms = plan["windows"][key]
    check(
        set(value) == {"plan", "policy"}
        and policy["schema"] == VERSION
        and plan["origins"] == "NEW_PUBLIC_N5"
        and len(series["days"]) == 1
        and set(series["days"][0]) == {"slot", "stress", "criteria"}
        and set(plan["windows"])
        == set(spec["windows"])
        == set(spec["qualification"]["days"])
        == set(spec["journal"]["funding"])
        == {key}
        and set(terms) == {"search_at", "extra_fast", "tolerance"}
        and s.stamp(policy["lead_ns"])
        and s.stamp(policy["max_age_ns"]),
        "FUNDING_TEMPLATE",
    )
    check(
        opening - spec["journal"]["lead_ns"] - policy["lead_ns"] > role_floor(date)[2],
        "FUNDING_TIMING_CONFLICT",
    )
    prep.fresh.validate(spec["preparation"])
    deadline = ctx._at(policy["known"])
    options = spec["qualification"]["days"][key]
    check(
        options
        and set(options) == set(spec["journal"]["funding"][key])
        and deadline < date - series["lead_ns"],
        "FUNDING_UNIVERSE",
    )
    for native, rule in options.items():
        check(
            rule["calendar"] is None and spec["journal"]["funding"][key][native] is None,
            "FUNDING_REBOOK",
        )
        first = min(block[0] for member in rule["members"].values() for block in member["blocks"])
        check(deadline < (first - 6000) * NS, "FUNDING_TRIAL_LATE")
        product = products.slot(native)
        products.verify(product, rule.get("xperp"), min(date, (first - 6000) * NS), opening)
    return deadline, options


def acquire(template, *, trusted, veto, limiter):
    """Bounded public reads for the entire roster. Caller supplies a shared rate budget."""
    value = s.read(template, trusted)
    deadline, options = _preflight(value)

    def guard():
        trace.h.attribution._offline()
        check(veto() is False and prep.clock() < deadline, "FUNDING_STOP")

    guard()
    limits = value["plan"]["study"]["preparation"].get("freshness")
    pages = _snapshot_pages(options, value["policy"], limits, guard, limiter)
    guard()
    return s.sealed(dict(template=trusted, pages=pages, authority="NONE"))


def _snapshot_pages(options, policy, limits, guard, limiter):
    """Retry pending pages in rounds against one fixed cut. Never replace a valid page."""
    deadline = ctx._at(policy["known"])
    # The transfer order does not change the eligible universe or its ranking.
    pending = (
        sorted(options, key=lambda n: (products.slot(n).instrument_type, n))
        if limits
        else sorted(options)
    )
    pages = {native: {} for native in pending}
    rejected = {native: [] for native in pending}
    while pending:
        deferred = []
        for native in pending:
            pair = pages[native]
            for name in ("current", "previous"):
                if name in pair:
                    continue
                history = name == "previous"
                query = request(native, 0, history)
                prior = rejected[native]
                if prior:
                    delay = _retry_ns(limits, history=history, snapshot=True)
                    prep.fresh.pause(prior[-1]["received_ns"] + delay, deadline, guard, prep.clock)
                guard()
                limiter.wait()
                guard()
                check(prep.clock() < deadline, "FUNDING_LATE")
                page = _capture(query, guard, prep.clock, deadline)
                check(page["received_ns"] < deadline, "FUNDING_LATE")
                if limits:
                    expected = (
                        parse(native, pair["current"]["raw"], history=False)["previous_ns"]
                        if history
                        else None
                    )
                    if _pending(page, native, history, deadline, policy["max_age_ns"], expected, 0):
                        prior.append(page)
                        check(len(prior) < limits["attempts"], "FUNDING_EXHAUSTED")
                        deferred.append(native)
                        break
                    page = dict(page, rejected=prior)
                    rejected[native] = []
                pair[name] = page
            else:
                _events(native, pair, policy, limits)
        pending = deferred
    return pages


def compile_day(template, snapshot, *, trusted, snapshot_pin):
    """Prepare a fresh proposal and separate duty material, before qualification or signing."""
    raw = deepcopy(s.read(template, trusted))
    plan, policy = raw["plan"], raw["policy"]
    key = str(plan["series"]["first_open_ns"])
    spec = plan["study"]
    _preflight(raw)
    material = s.read(snapshot, snapshot_pin)
    options = spec["qualification"]["days"][key]
    check(
        material["template"] == trusted
        and material["authority"] == "NONE"
        and set(material["pages"]) == set(options),
        "FUNDING_UNIVERSE",
    )
    return _compile_pages(raw, material["pages"])


def _compile_pages(raw, pages):
    """Compile a private, prevalidated template using its original wire pages."""
    plan, policy = raw["plan"], raw["policy"]
    key = str(plan["series"]["first_open_ns"])
    spec, terms = plan["study"], plan["windows"][key]
    options = spec["qualification"]["days"][key]
    for native, rule in options.items():
        check(rule["calendar"] is None, "FUNDING_REBOOK")
        pair = pages[native]
        rule["calendar"] = dict(
            events=_events(native, pair, policy, spec["preparation"].get("freshness")), pair=pair
        )
    chosen = _choose(spec, key, ctx._at(terms["search_at"]), policy)
    terms.update(first_close=ctx._iso(chosen["A"] + MIN), second_close=ctx._iso(chosen["B"] + MIN))
    duties = {}
    for native, rule in spec["qualification"]["days"][key].items():
        cal = rule["calendar"]
        check(
            set(cal) == {"events", "pair"} and spec["journal"]["funding"][key][native] is None,
            "FUNDING_REBOOK",
        )
        docs = declaration(
            native,
            cal["events"],
            policy,
            chosen["08c"],
            cal["pair"],
            spec["preparation"].get("freshness"),
        )
        duties[native] = docs
        cal.update(source=s.dg(docs["calendar"]), known=policy["known"], policy=policy)
        row = docs["funding"]
        spec["journal"]["funding"][key][native] = dict(
            **{k: row[k] for k in ("native", "known", "event", "anchor")}, source=s.dg(row)
        )
    return s.sealed(plan), duties


def preview(spec, key, terms, schedules, prefix, shadow):
    """Verify all options, never just the eventual winner."""
    options = spec["qualification"]["days"][key]
    dates = anchors(spec["windows"][key], terms)
    policies = [r["calendar"].get("policy") for r in options.values()]
    policy = policies[0]
    check(all(s.dg(p) == s.dg(policy) for p in policies), "FUNDING_MIXED")
    if policy is not None:
        check(_choose(spec, key, ctx._at(terms["search_at"]), policy) == dates, "FUNDING_REBOOK")
        check(
            prefix - policy["lead_ns"] > shadow
            and dates["A"] - policy["lead_ns"] > dates["08c"] + 2 * MIN
            and dates["B"] - policy["lead_ns"] > dates["A"] + 2 * MIN,
            "FUNDING_LEAD",
        )
    for native, rule in options.items():
        cal = rule["calendar"]
        missing = [k for k, t in dates.items() if t // NS not in cal["events"]]
        schedules[native]["funding"] = dict(
            anchors_ns=dates,
            missing=missing,
            basis="CONDITIONAL" if policy is not None else "DECLARED",
        )
        if policy is not None:
            docs = declaration(
                native,
                cal["events"],
                policy,
                dates["08c"],
                cal["pair"],
                spec["preparation"].get("freshness"),
            )
            journal = spec["journal"]["funding"][key][native]
            check(
                s.dg(docs["calendar"]) == cal["source"]
                and s.dg(docs["funding"]) == journal["source"]
                and cal["known"] == journal["known"] == policy["known"],
                "FUNDING_ORIGINAL",
            )


def _int(value):
    check(type(value) is str and re.fullmatch("[0-9]{13}", value), "FUNDING_MS")
    return int(value) * MS


def _rate(value):
    check(type(value) is str and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value), "FUNDING_RATE")
    return Decimal(value)


def parse(native, raw, *, history):
    """Wire units stay decimal strings. Time comparisons use integer UTC nanoseconds."""
    obj = prep.strict_json_v1(raw.encode("utf8"))
    check(
        obj["code"] == "0" and type(obj["data"]) is list and len(obj["data"]) == 1, "FUNDING_PAGE"
    )
    [r] = obj["data"]
    check(
        r["instId"] == native and r["instType"] == products.slot(native).instrument_type,
        "FUNDING_NATIVE",
    )
    t = _int(r["fundingTime"])
    rate = _rate(r["fundingRate"])
    if history:
        _rate(r["realizedRate"])
        return dict(at_ns=t, expected=r["fundingRate"], realized=r["realizedRate"])
    prev, following, event = (_int(r[k]) for k in ("prevFundingTime", "nextFundingTime", "ts"))
    check(
        r["method"] == "current_period"
        and prev <= event < t < following
        and _rate(r["minFundingRate"]) <= rate <= _rate(r["maxFundingRate"]),
        "FUNDING_PERIOD",
    )
    return dict(
        at_ns=t, previous_ns=prev, forecast_ns=following, event_ns=event, expected=r["fundingRate"]
    )


def request(native, at, history):
    products.slot(native)
    path = "/api/v5/public/funding-rate"
    query = dict(instId=native)
    if history:
        path += "-history"
        query.update(limit="1")
        if at:
            query.update(after=str(at // MS + 1))
    return dict(host=prep.regimes.HOST, method="GET", path=path, query=query)


def _capture(query, guard, now, deadline):
    guard()
    dispatch.wait(deadline, guard, now, channel="funding")
    sent = now()
    check(sent < deadline, "FUNDING_LATE")
    with closing(
        prep.HTTPSConnection(query["host"], timeout=min(15, (deadline - sent) / NS))
    ) as con:
        con.request("GET", query["path"] + "?" + urlencode(query["query"]))
        response = con.getresponse()
        check(response.status == 200, "FUNDING_HTTP")
        data = response.read(2_000_001)
        received = now()
        check(0 < len(data) <= 2_000_000, "FUNDING_BYTES")
    guard()
    return dict(
        request=query, sent_ns=sent, received_ns=received, status=200, raw=data.decode("utf8")
    )


def _pending(page, native, history, at, age, expected, earliest):
    if history:
        if not prep.fresh.rows(page["raw"]):
            return True
        row = parse(native, page["raw"], history=True)
        check(row["at_ns"] <= expected, "FUNDING_CHANGED")
        return row["at_ns"] < expected
    row = parse(native, page["raw"], history=False)
    check(row["event_ns"] <= page["received_ns"], "FUNDING_AGE")
    # Never discard a conflicting anchor to obtain a better announcement.
    if expected is not None:
        check(row["at_ns"] == expected, "FUNDING_CHANGED")
    else:
        check(at < row["at_ns"], "FUNDING_SNAPSHOT")
    return row["event_ns"] < earliest or at - row["event_ns"] > age


def _retry_ns(limits, *, history, snapshot):
    if snapshot:
        source = "calendar_previous" if history else "calendar_current"
    else:
        source = "anchor_settled" if history else "anchor_current"
    return prep.fresh.retry_intervals(limits)[source]


def _fresh_page(
    query, guard, now, stop, limits, age, history, expected, wait, *, snapshot=False, earliest=0
):
    delay = _retry_ns(limits, history=history, snapshot=snapshot)
    rejected = []
    while True:
        guard()
        wait()
        guard()
        check(now() < stop, "FUNDING_LATE")
        page = _capture(query, guard, now, stop)
        check(page["received_ns"] < stop, "FUNDING_LATE")
        at = stop if snapshot else page["received_ns"]
        try:
            pending = _pending(page, query["query"]["instId"], history, at, age, expected, earliest)
        except ValueError:
            if snapshot:
                raise
            # Keep the contrary first response for signed readback. Verification
            # below rejects it, even on restart. Never ask for a different answer.
            pending = False
        if not pending:
            return dict(page, rejected=rejected)
        rejected.append(page)
        check(len(rejected) < limits["attempts"], "FUNDING_EXHAUSTED")
        prep.fresh.pause(page["received_ns"] + delay, stop, guard, now)


def _verify_attempts(
    page, native, history, limits, stop, age, *, expected=None, start=0, earliest=0, anchor=False
):
    delay = _retry_ns(limits, history=history, snapshot=not anchor)
    skipped = page["rejected"]
    check(type(skipped) is list and len(skipped) < limits["attempts"], "FUNDING_ATTEMPTS")
    after = start
    for i, part in enumerate([*skipped, page]):
        final = i == len(skipped)
        check(
            set(part)
            == {"request", "status", "sent_ns", "received_ns", "raw"}
            | ({"rejected"} if final else set())
            and part["request"] == page["request"]
            and part["status"] == 200
            and s.stamp(part["sent_ns"])
            and s.stamp(part["received_ns"])
            and after <= part["sent_ns"] <= part["received_ns"] < stop,
            "FUNDING_ATTEMPT_CLOCK",
        )
        at = part["received_ns"] if anchor else stop
        check(
            _pending(part, native, history, at, age, expected, earliest) != final, "FUNDING_FIRST"
        )
        after = part["received_ns"] + delay


def _signed(host, name, case, role, key, parent, sign, guard, now, limits=None, prior=None):
    """No overwrites. Even a contrary first announcement remains in the audit trail."""
    start, stop = case["start_ns"], case["before_ns"]
    history = case["kind"] == "settled"
    query = request(case["native"], case["anchor_ns"], history)
    item = host._get(name, interval=(start, stop))
    if item is None:
        check(now() < stop, "FUNDING_MISSED")
        if sign is None:
            return None
        if limits:
            claim = name + "-capture"
            check(host._get(claim) is None, "FUNDING_INTERRUPTED")
            host._put(claim, dict(case=s.dg(case), parent=parent, started=now()), guard)
            limiter = prep.trace.public._Limiter(guard)
            page = _fresh_page(
                query,
                guard,
                now,
                stop,
                limits,
                case["max_age_ns"],
                history,
                case["anchor_ns"],
                limiter.wait,
                earliest=prior["event_ns"] if prior and not history else 0,
            )
        else:
            page = _capture(query, guard, now, stop)
        if history:
            # Publication may lag. A prior rate cannot satisfy this obligation.
            result = prep.strict_json_v1(page["raw"].encode())
            if result["code"] == "0" and (
                result["data"] == []
                or parse(case["native"], page["raw"], history=True)["at_ns"] < case["anchor_ns"]
            ):
                return None
        guard()
        at = now()
        check(start <= page["sent_ns"] <= page["received_ns"] <= at < stop, "FUNDING_LATE")
        content = s.dg([parent, page])
        sig = sign(key, trace.message(case, VERSION, role, content, at))
        proof = dict(at_ns=at, signature=sig)
        trace._verify(key, case, VERSION, role, content, proof, at, at)
        guard()
        check(at <= now() < stop, "FUNDING_LATE")
        host._put(name, dict(page=page, proof=proof), guard)
        item = host._get(name, interval=(start, stop))
    page, proof = item["page"], item["proof"]
    check(
        page["request"] == query
        and page["status"] == 200
        and s.stamp(page["sent_ns"])
        and s.stamp(page["received_ns"])
        and start <= page["sent_ns"] <= page["received_ns"] < stop,
        "FUNDING_RECEIPT",
    )
    trace._verify(
        key,
        case,
        VERSION,
        role,
        s.dg([parent, page]),
        proof,
        page["received_ns"],
        min(now(), stop - 1),
    )
    if limits:
        claim = host._get(name + "-capture")
        check(
            claim is not None
            and claim["case"] == s.dg(case)
            and claim["parent"] == parent
            and start <= claim["started"] <= page["sent_ns"],
            "FUNDING_CLAIM",
        )
        _verify_attempts(
            page,
            case["native"],
            history,
            limits,
            stop,
            case["max_age_ns"],
            expected=case["anchor_ns"],
            start=claim["started"],
            earliest=prior["event_ns"] if prior and not history else 0,
            anchor=True,
        )
    row = parse(case["native"], page["raw"], history=history)
    check(row["at_ns"] == case["anchor_ns"], "FUNDING_CHANGED")
    if not history:
        check(
            row["event_ns"] <= page["received_ns"]
            and proof["at_ns"] - row["event_ns"] <= case["max_age_ns"],
            "FUNDING_AGE",
        )
    return item, row


def advance(host, entry, manifest, role, sign, guard, now):
    """One bounded poll for the already chosen day. Reader never contacts the venue."""
    p = entry["preview"]["body"]
    key = str(p["open_ns"])
    spec = entry["proposal"]["body"]["study"]
    prep.fresh.validate(spec["preparation"])
    choice = manifest["first"][key]["choice"]
    native = choice["native"]
    rule = spec["qualification"]["days"][key][native]
    policy = rule["calendar"]["policy"]
    keys = spec["journal"]["keys"]["execution"]
    check(
        choice["instrument"] == products.slot(native).instrument_id
        and choice.get("xperp") == rule.get("xperp")
        and p["options"][native]["rule"] == s.dg(rule)
        and s.dg(manifest["proposal"]) == s.dg(entry["proposal"]),
        "FUNDING_CHOICE",
    )
    dates = p["options"][native]["funding"]["anchors_ns"]
    parent = s.dg([VERSION, host.trusted, entry["preview"]["sha256"], s.dg(manifest)])
    result = {}
    for phase in ("08c", "A", "B"):
        anchor = dates[phase]
        deadline = p["preparation_ns"] if phase == "08c" else anchor
        first = deadline - policy["lead_ns"]
        settled_before = anchor + 2 * MIN
        if phase == "08c":
            settled_before = min(settled_before, rule["phases"][0]["phase_known"] * NS)
        for kind, start, stop in (
            ("current", first, deadline),
            ("settled", anchor, settled_before),
        ):
            if now() < start:
                check(role != "reader", "FUNDING_INCOMPLETE")
                return dict(wake_ns=start)
            case = dict(
                schema=VERSION,
                phase=phase,
                kind=kind,
                native=native,
                anchor_ns=anchor,
                start_ns=start,
                before_ns=stop,
                max_age_ns=policy["max_age_ns"],
                day=key,
                choice=s.dg(choice),
                authority="NONE",
            )
            prior = None
            for actor in ROLES:
                guard()
                name = f"{key}/funding/{phase}/{kind}/{actor}"
                answer = _signed(
                    host,
                    name,
                    case,
                    actor,
                    keys[actor],
                    parent,
                    sign if role == actor else None,
                    guard,
                    now,
                    limits=spec["preparation"].get("freshness"),
                    prior=initial if prior is not None and kind == "current" else None,
                )
                if answer is None:
                    check(now() < stop, "FUNDING_MISSED")
                    check(role != "reader", "FUNDING_INCOMPLETE")
                    return dict(status="WAIT_FUNDING", phase=phase, kind=kind, wake_ns=stop)
                item, row = answer
                if prior is not None:
                    check(prior["proof"]["at_ns"] <= item["page"]["sent_ns"], "FUNDING_ORDER")
                    if kind == "settled":
                        check(row == result[phase], "FUNDING_REVISED")
                    else:
                        check(
                            row["previous_ns"] == initial["previous_ns"]
                            and row["event_ns"] >= initial["event_ns"]
                            and (
                                not spec["preparation"].get("freshness")
                                or row["event_ns"] != initial["event_ns"]
                                or row == initial
                            ),
                            "FUNDING_REVISION",
                        )
                if kind == "current":
                    if phase == "08c":
                        before = [v * NS for v in rule["calendar"]["events"] if v * NS < anchor]
                        check(before and row["previous_ns"] == before[-1], "FUNDING_PREVIOUS")
                    initial = row
                else:
                    result[phase] = row
                prior = item
                parent = s.dg([parent, case, actor, item])
    return dict(proof=parent, settlements=result)


def reconcile(binding, work, confirmed):
    """Require the very same historical settlement in both external reads and both tapes."""
    [window] = binding["days"].values()
    native = window["native"]
    raw, _ = trace.public._paths(window)
    for folder in binding["paths"]:
        capture = trace.public._read(Path(folder[0]), raw)
        pages = [p["body"] for p in capture["pages"] if p["role"] == "funding"]
        _compare(native, confirmed["08c"], pages)
    for phase, base in (("A", work), ("B", work / "stunde-null-handoff" / "successor")):
        close = confirmed[phase]["at_ns"] + MIN
        row = trace.public._read(base, f"candidate-shadow/observations/{close}.json")
        _compare(native, confirmed[phase], [row["responses"]["funding"]["body"]])


def _compare(native, expected, pages):
    rows = [
        r
        for raw in pages
        for r in prep.strict_json_v1(raw.encode())["data"]
        if _int(r["fundingTime"]) == expected["at_ns"]
    ]
    check(
        rows
        and all(
            r["instId"] == native
            and r["instType"] == products.slot(native).instrument_type
            and _rate(r["fundingRate"]) == _rate(expected["expected"])
            and _rate(r["realizedRate"]) == _rate(expected["realized"])
            for r in rows
        ),
        "FUNDING_RECONCILIATION",
    )


def conditional(manifest):
    q = manifest["proposal"]["body"].get("study", {}).get("qualification", {})
    return any(
        "policy" in rule["calendar"]
        for options in q.get("days", {}).values()
        for rule in options.values()
    )


def audit(programme, manifest, veto, *, final):
    """Reconstruct from the commissioned programme and retained receipts, never a caller verdict."""

    def guard():
        check(veto() is False, "FUNDING_STOP")

    guard()
    check(programme is not None, "FUNDING_PROGRAMME")
    [key] = manifest["first"]
    [entry] = [e for e in programme._plan()["days"] if str(e["preview"]["body"]["open_ns"]) == key]
    check(
        programme._get(key + "/manifest") == s.dg(manifest)
        and programme._get(key + "/claim") == entry["preview"]["sha256"],
        "FUNDING_BINDING",
    )
    result = advance(
        programme, entry, manifest, "reader" if final else "supervisor", None, guard, prep.clock
    )
    check("status" not in result and (not final or "proof" in result), "FUNDING_INCOMPLETE")
    guard()
    return result
