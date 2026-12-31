"""08c protocol publication and offline replay of independently signed earlier studies."""

from decimal import Context, localcontext
import os

from scripts.ops import offline_schedule_singles_v1 as single

s, ctx, prep, check = single.s, single.ctx, single.prep, single.check
sync, trace, NS = single.sync, single.trace, single.NS
ORIGIN = single.ORIGIN
bind = single.bind


def _scope(binding, day):
    return dict(schema=single.VERSION, binding=s.dg(binding), day=day, authority="NONE")


def _name(scope, topic):
    return f"singles/{s.dg(scope)}/{s.dg(topic)}.json"


def _event(scope, rule, point):
    case = single.sample_case(scope, rule, point)
    return case, ["point", s.dg(case)]


def last_funding(binding, day, source):
    rule = binding["qualification"]["days"][day["day"]]
    scope = _scope(binding, day)
    _, topic = _event(scope, rule, list(single.schedule(rule))[-1])
    return prep.fresh.prior_funding(prep.read(source, _name(scope, topic))["body"]["raw"])


class Studies:
    def __init__(self, binding, day, guard, role=None, sign=None):
        self.scope = _scope(binding, day)
        self.rule = binding["qualification"]["days"][day["day"]]
        self.policy = binding["preparation"]
        self.guard, self.role, self.sign = guard, role, sign
        self.keys = binding["journal"]["policy"]["keys"]["protocol"]
        self.source, self.counter, self.exists, self.save = prep._storage(binding, role, guard)

    def signed(self, topic, build, earliest, until, *, write=False):
        """One immutable author result and an independently recomputed countersignature."""
        self.guard()
        name = _name(self.scope, topic)
        author = self.exists(self.source, name)
        witness = self.exists(self.counter, name)
        check(author or not witness, "SINGLE_LOST")
        if not author and not (write and self.role == "author"):
            raise trace.Pending
        if author:
            row = prep.read(self.source, name)
            check(set(row) == {"body", "author"}, "SINGLE_RECORD")
            body = build(row["body"])
            check(s.dg(body) == s.dg(row["body"]), "SINGLE_REPLAY")
        else:
            body = build(None)
            row = dict(body=body, author=self._sign(topic, s.dg(body)))
        check(s.stamp(body["known_ns"]) and earliest <= body["known_ns"], "SINGLE_CLOCK")
        at = trace._verify(
            self.keys["author"],
            self.scope,
            topic,
            "author",
            s.dg(body),
            row["author"],
            body["known_ns"],
            min(prep.clock(), until - 1),
        )
        if not author:
            self.save(name, row)
        if witness:
            proof = prep.read(self.counter, name)
        elif write and self.role == "witness":
            proof = self._sign(topic, s.dg(row))
        else:
            raise trace.Pending
        confirmed = trace._verify(
            self.keys["witness"],
            self.scope,
            topic,
            "witness",
            s.dg(row),
            proof,
            at,
            min(prep.clock(), until - 1),
        )
        if not witness:
            self.save(name, proof)
        self.guard()
        return dict(body=body, confirmed_ns=confirmed, pin=s.dg([row, proof]))

    def _sign(self, topic, content):
        self.guard()
        at = prep.clock()
        message = trace.message(self.scope, topic, self.role, content, at)
        return dict(at_ns=at, signature=self.sign("protocol", message))

    def point(self, point, *, write=False):
        case, topic = _event(self.scope, self.rule, point)
        start = case["requested_ns"]
        previous = None
        if "freshness" in self.policy:
            points = list(single.schedule(self.rule))
            index = points.index(point)
            if index:
                _, prior = _event(self.scope, self.rule, points[index - 1])
                original = prep.read(self.source, _name(self.scope, prior))
                previous = prep.fresh.prior_funding(original["body"]["raw"])

        def compute(saved):
            if saved is None:
                claim = _name(self.scope, ["start", topic])
                check(not self.exists(self.source, claim), "SINGLE_INTERRUPTED")
                self.save(claim, dict(case=s.dg(case), started=prep.clock()))
                raw = (
                    prep._capture(case, self.policy, self.guard, previous=previous)
                    if "freshness" in self.policy
                    else prep._capture(case, self.policy, self.guard)
                )
                # A known timestamp is sampled after the actual local computation.
                single.observe(case, self.rule, self.policy, raw, prep.clock())
                known = prep.clock()
            else:
                raw, known = saved["raw"], saved["known_ns"]
            if "freshness" in self.policy:
                check(raw["previous"] == previous, "SINGLE_PREVIOUS")
            value = single.observe(case, self.rule, self.policy, raw, known)
            return dict(case=s.dg(case), raw=raw, value=value, known_ns=known)

        return self.signed(topic, compute, start, start + s.MIN, write=write)

    def result(self, key, *, write=False):
        rows = {}
        pins = []
        for point in single.schedule(self.rule):
            if point[0] != key:
                continue
            row = self.point(point)
            rows[point[-1]] = row["body"]["value"]
            pins.append(row["pin"])
        day = self.scope["day"]

        def compute(saved):
            study = single.evaluate(day, self.rule, key, rows)
            return dict(
                study=study,
                points=pins,
                known_ns=prep.clock() if saved is None else saved["known_ns"],
            )

        return self.signed(
            ["result", key], compute, row["confirmed_ns"], day["preparation_ns"], write=write
        )

    def poll(self):
        for point in single.schedule(self.rule):
            at = point[-1] * NS
            _, topic = _event(self.scope, self.rule, point)
            name = _name(self.scope, topic)
            if prep.clock() < at:
                return dict(status="WAIT_POINT", wake_ns=at)
            if prep.clock() >= at + s.MIN:
                check(
                    self.exists(self.source, name) and self.exists(self.counter, name),
                    "SINGLE_MISSED",
                )
                continue
            try:
                self.point(point, write=True)
            except trace.Pending:
                return dict(status="WAIT_CONFIRMATION", until_ns=at + s.MIN)
            return dict(status="OBSERVED", wake_ns=at + s.MIN)
        passed = True
        for key in self.rule["profile"]["priority"]:
            try:
                row = self.result(key, write=True)
            except trace.Pending:
                return dict(status="WAIT_RESULT")
            passed &= row["body"]["study"]["qualified"]
        return dict(status="QUALIFIED" if passed else "REJECTED")


def _prior(root, manifest, trusted, veto, role, sign):
    from scripts.ops import offline_schedule_study_v1 as study

    binding = manifest["study"]
    check("qualification" in binding, "SINGLE_REQUIRED")
    answers = {}
    for day in binding["journal"]["calendar"].values():
        key = day["day"]
        if prep.clock() >= day["preparation_ns"]:
            continue

        def guard():
            prep.h.attribution._offline()
            check(
                veto() is False
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1"
                and not any(os.path.lexists(root / p / "PAUSE") for p in ("", "source", "witness"))
                and study._roots(root, *(p[0] for p in binding["paths"])) == binding["paths"]
                and manifest["first"][key]["known_ns"] <= prep.clock() < day["preparation_ns"]
                and s.dg(manifest["first"][key]) == day["choice"]
                and day["selection"] == manifest["first"][key]["choice"]
                and day["series"] == manifest["series"]["sha256"]
                and s.dg(prep.read(root, "source/manifest.json")) == trusted,
                "SINGLE_STOP",
            )

        guard()
        study.custody.handoff.intake.host.clean_revision(day["selection"]["revision"])
        answers[key] = Studies(binding, day, guard, role, sign).poll()
    return answers


def _spec(case, rule, results, issued):
    p = rule["profile"]
    day = case["day"]
    native = day["window"]["native"]
    check(
        s.stamp(issued) and case["requested_ns"] // NS <= issued < day["opening_ns"] // NS,
        "SINGLE_ISSUE",
    )
    parameters = {}
    bounds = {}
    for key, m in rule["members"].items():
        axis = single.AXES[m["strategy"]]
        value = m["params"][axis]
        field = key + "." + axis
        parameters[field] = str(value)
        bounds[field] = [str(value - 1), str(value + 1)]
    common = dict(
        profile=sync.digest(p),
        hypothesis=rule["hypothesis"],
        stride=rule["stride"],
        count=rule["count"],
        parameters=parameters,
        pool=p["pool"],
        allocation=p["allocation"],
        loss_limit=p["loss_limit"],
        currency=p["currency"],
    )
    singles = {}
    for key in p["priority"]:
        report = results[key]
        item = report["body"]["study"]
        identity = item["identity"]
        known = report["confirmed_ns"] // NS
        check(
            item["qualified"] is True
            and item["member"] == key
            and item["profile"] == common["profile"]
            and 0 < known < issued,
            "SINGLE_NOT_ADMITTED",
        )
        prior = dict(
            component=key,
            known=known,
            profile=item["profile"],
            strategy=identity["strategy_identity"],
            parameters=identity["strategy_params_digest"],
            core=identity["trading_decision_core_digest"],
            observation=item["observation"],
            study=report["pin"],
        )
        singles[key] = dict(prior, source=sync.digest(prior))
    plans = {}
    for phase in rule["phases"]:
        name = phase["name"]
        start = phase["start"]
        with localcontext(Context()):
            initial = str(sum(map(sync.number, p["allocation"].values())))
        trial = dict(
            **common,
            issued=issued,
            trial=name,
            session=s.dg([single.VERSION, s.dg(case), name]),
            phase=name,
            initial=initial,
            start=start,
            phase_known=phase["phase_known"],
            rule="FIXED_CASH_NET_V1",
            funding_due={native: single.due(rule, start)},
        )
        trial["data"] = trace.dataset(case, trial)
        trial["identities"] = {
            k: single.identity(day, rule, k, trial["data"]) for k in p["priority"]
        }
        plans[name] = trial
    registration = dict(
        **common,
        authority="NONE",
        issued=issued,
        attempts=len(plans),
        phases=list(plans),
        single_receipts=singles,
        bounds=bounds,
        plans={k: sync.digest(v) for k, v in plans.items()},
    )
    spec = dict(profile=p, protocol=registration, plans=plans)
    trace.plans(case, spec)
    return spec


def _record(binding, case, guard, saved=None):
    reader = Studies(binding, case["day"], guard)
    results = {k: reader.result(k) for k in reader.rule["profile"]["priority"]}
    issued = prep.clock() // NS if saved is None else saved["value"]["protocol"]["issued"]
    spec = _spec(case, reader.rule, results, issued)
    known = ctx._iso(prep.clock()) if saved is None else saved["known"]
    check(
        issued <= ctx._at(known) // NS and case["requested_ns"] <= ctx._at(known) <= prep.clock(),
        "SINGLE_CLOCK",
    )
    return dict(
        window=case["day"]["window"], channel="protocol", origin=ORIGIN, known=known, value=spec
    ), s.dg(results)


def verify(feeds, record):
    case = feeds.journal.case
    try:
        expected, pin = _record(feeds.binding, case, feeds.check, record)
    except trace.Pending as exc:
        raise ValueError("S4_SCHEDULE_SINGLE_MISSED") from exc
    check(s.dg(expected) == s.dg(record), "SINGLE_PROTOCOL")
    source, *_ = prep._storage(feeds.binding, None, feeds.check)
    prefix = prep.read(source, prep._paths(case)[0])
    rule = feeds.binding["qualification"]["days"][case["day"]["day"]]
    single.check_calendar(rule, prefix, case["day"]["opening_ns"])
    return pin


def _deliver(binding, case, role, sign, guard):
    path = f"protocol/{s.dg(case['day']['window'])}.json"
    source, counter, exists, _ = prep._storage(binding, role, guard)
    if not exists(source, path):
        check(not exists(counter, path), "SINGLE_LOST")
        if role == "witness":
            return "WAIT_SOURCE"
        saved = None
    else:
        saved = prep.read(source, path)
    try:
        record, pin = _record(binding, case, guard, saved)
    except trace.Pending as exc:
        raise ValueError("S4_SCHEDULE_SINGLE_MISSED") from exc
    check(saved is None or s.dg(record) == s.dg(saved), "SINGLE_PROTOCOL")
    return prep._publish(
        binding,
        case,
        role,
        sign,
        guard,
        {"protocol": path},
        {"protocol": record},
        ctx._at(record["known"]),
        "studies",
        pin,
    )


def requested(root, *, trusted, veto, role, sign):
    """External prior-study clock and protocol poll, never called by the learner."""
    return prep._requested(root, trusted, veto, role, sign, _deliver, _prior)
