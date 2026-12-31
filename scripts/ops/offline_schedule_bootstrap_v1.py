"""Finite 08c first observations. Explicit offline caller only. No service or approval."""

from copy import deepcopy
import os
from pathlib import Path

from scripts.ops import offline_schedule_qualification_v1 as q

s, p, ctx, check = q.s, q.prep, q.ctx, q.check
funding = q.ready.funding
NS, MIN = ctx.NS, s.MIN
VERSION = "s4.schedule.bootstrap.v1"
# Only missing inputs can be sampled again in another announced training attempt.
_TRANSIENT = {
    "S4_SCHEDULE_FRESH_DEADLINE",
    "S4_SCHEDULE_FRESH_EXHAUSTED",
    "S4_SCHEDULE_FRESH_GAP",
    "S4_SCHEDULE_FUNDING_EXHAUSTED",
    "TIMEOUT",
}


def _validate(plan):
    policy = plan["design"]
    names = plan["universe"]
    check(
        plan["schema"] == VERSION
        and plan["authority"] == "NONE"
        and type(names) is list
        and names
        and names == sorted(set(names))
        and all(type(n) is str and p.products.slot(n).native_id == n for n in names)
        and all(
            s.stamp(plan[k])
            for k in (
                "minimum",
                "attempts",
                "budget_ns",
                "before_ns",
                "floor_ns",
                "step_ns",
                "issued_ns",
                "lead_ns",
            )
        )
        and plan["minimum"] <= plan["attempts"]
        and _after_history(plan["issued_ns"])
        + (2 * plan["minimum"] - 2) * 101 * MIN
        + plan["budget_ns"]
        <= plan["before_ns"]
        and plan["budget_ns"] <= MIN
        and plan["budget_ns"] % NS == 0
        and "freshness" in policy
        and "gap_fit" not in policy["freshness"]
        and policy["config"] == p.config.canonical_decision_config_digest_v1(),
        "BOOT_DESIGN",
    )
    p.regimes.validate_design(policy, p.ORIGINS, plan["lead_ns"])
    check(
        max(plan["floor_ns"], plan["step_ns"]) <= min(policy["freshness"]["gap_ns"].values())
        and q.ready.study.observer.ticks.capture_span(policy) < plan["budget_ns"],
        "BOOT_BUDGET",
    )


def initialize(
    root,
    natives,
    design,
    *,
    minimum,
    attempts,
    budget_ns,
    before_ns,
    lead_ns,
    floor_ns,
    step_ns,
    draft_pin=None,
    guard,
):
    """Bind the entire candidate set and common research constraints. No market read."""
    guard()
    root = Path(root)
    q.ready.signals._layout(root)
    check(type(natives) is list and not os.path.lexists(root), "BOOT_ROOT")
    plan = dict(
        schema=VERSION,
        authority="NONE",
        universe=sorted(natives),
        design=deepcopy(design),
        minimum=minimum,
        attempts=attempts,
        budget_ns=budget_ns,
        before_ns=before_ns,
        lead_ns=lead_ns,
        floor_ns=floor_ns,
        step_ns=step_ns,
        issued_ns=p.clock(),
        root=str(root),
        draft_pin=draft_pin,
    )
    _validate(plan)
    guard()
    root.mkdir(mode=0o700)
    s.publish_v1(root / "plan.json", plan)
    return readback(root, trusted=s.dg(plan))


class _HistoryPending(Exception):
    def __init__(self, venue):
        self.venue = venue


def _capture(native, policy, start, stop, guard):
    limiter = p.trace.public._Limiter(guard)
    limiter.wait()
    sent = p.clock()
    venue = p._page(next(p._requests(native, start // MIN * MIN, policy["samples"])), sent, stop)
    guard()
    terms = q.seed_venue(native, policy, venue, start, stop)
    if int(terms["listTime"]) * p.MS > start // MIN * MIN - 100 * MIN:
        raise _HistoryPending(venue)
    current = funding._fresh_page(
        funding.request(native, 0, False),
        guard,
        p.clock,
        stop,
        policy["freshness"],
        p.fresh.age(policy, "funding"),
        False,
        None,
        limiter.wait,
        snapshot=True,
    )
    seed = dict(start_ns=start, stop_ns=stop, venue=venue, current=current)
    case, prior = q.seed_case(native, policy, seed)
    guard()
    limiter.wait()
    raw = p._capture(case, policy, guard, previous=prior)
    known = p.clock()
    sample = dict(seed=seed, case=case, raw=raw, known_ns=known)
    q.verify_seed(sample, native, policy)
    data, frames, close, period = p._inputs(case, policy, raw, known)
    detail = p.regimes.classify(
        policy, data["marks"], close, [x["book"] for x in frames], data["funding"], period
    )
    sample.update(result=s.dg(detail), known_ns=p.clock())
    check(sample["known_ns"] < stop, "BOOT_LATE")
    return sample


def _after_history(known):
    # The whole 100-minute lookback must start strictly after the previous observation.
    return (known // MIN + 101) * MIN


class _Series:
    def __init__(self, plan):
        _validate(plan)
        self.plan = plan
        self.policy = plan["design"]
        self.samples = {n: dict(train=[], control=[]) for n in plan["universe"]}
        self.options = {}
        self.tries = {n: 0 for n in self.samples}
        self.ready = dict.fromkeys(self.samples, plan["issued_ns"])
        self.last = plan["issued_ns"]
        self.stage = "train"
        self.failures = []
        self.listings = {}
        self.fit = None
        self.result = None

    def next(self):
        if self.stage not in ("train", "control"):
            return None
        return min(
            (max(self.last, self.ready[n]), self.tries[n], n)
            for n, g in self.samples.items()
            if len(g[self.stage]) < self.plan["minimum"]
        )

    def _known(self, row, record):
        # The new artifact must already exist before we date it. Never re-date on replay.
        if record:
            row["derived_ns"] = p.clock()
        when = row["derived_ns"]
        check(
            s.stamp(when) and self.last <= when <= p.clock() and when < self.plan["before_ns"],
            "BOOT_DERIVED",
        )
        return when

    def consume(self, row, *, record=False):
        plan = self.plan
        wake, _, native = self.next()
        start, stop, done = row["start_ns"], row["stop_ns"], row["finished_ns"]
        check(
            row["native"] == native
            and row["stage"] == self.stage
            and all(s.stamp(t) for t in (start, stop, done))
            and wake <= start <= done <= p.clock()
            and stop == start // NS * NS + plan["budget_ns"]
            and stop <= min(plan["before_ns"], (start // MIN + 1) * MIN),
            "BOOT_ORDER",
        )
        self.last = done
        if "listing" in row:
            check(
                self.stage == "train"
                and native not in self.listings
                and not self.samples[native]["train"]
                and not {"sample", "failure"}.intersection(row),
                "BOOT_LISTING",
            )
            terms = q.seed_venue(native, self.policy, row["listing"], start, stop)
            listed = int(terms["listTime"]) * p.MS
            check(listed > start // MIN * MIN - 100 * MIN, "BOOT_LISTING")
            self.ready[native] = ((listed + MIN - 1) // MIN + 100) * MIN
            self.listings[native] = terms["listTime"]
            return
        self.tries[native] += 1
        if "failure" in row:
            check("sample" not in row and type(row["failure"]) is str, "BOOT_FAILURE")
            self.failures.append(row)
            if (
                self.stage == "control"
                or row["failure"] not in _TRANSIENT
                or self.tries[native] >= plan["attempts"]
            ):
                self.stage = "BLOCKED"
            else:
                self.ready[native] = (done // MIN + 1) * MIN
            return
        sample = row["sample"]
        check(
            sample["seed"]["start_ns"] == start
            and sample["seed"]["stop_ns"] == stop
            and sample["known_ns"] <= done < stop,
            "BOOT_RECEIPT",
        )
        q.verify_seed(sample, native, self.policy)
        if native in self.listings:
            [terms] = p.fresh.rows(sample["seed"]["venue"]["body"])
            check(terms["listTime"] == self.listings[native], "BOOT_LISTING")
        history = self.samples[native]["control"] or self.samples[native]["train"]
        q.seed_continuity(history[-1] if history else None, sample)
        q._sample(sample, native, self.policy, self.ready[native] // MIN * MIN - 100 * MIN, done)
        window = sample["case"]["day"]["window"]
        check(self.options.setdefault(native, window) == window, "BOOT_PRODUCT")
        self.samples[native][self.stage].append(sample)
        self.ready[native] = _after_history(done)
        if any(len(g[self.stage]) < plan["minimum"] for g in self.samples.values()):
            return
        if self.stage == "train":
            trains = {n: x["train"] for n, x in self.samples.items()}
            self.fit = q.propose_gaps(
                self.policy,
                self.options,
                trains,
                frozen_ns=done,
                minimum=plan["minimum"],
                floor_ns=plan["floor_ns"],
                step_ns=plan["step_ns"],
            )
            self.fit["frozen_ns"] = self._known(row, record)
            self.policy = dict(
                self.policy, freshness=dict(self.policy["freshness"], gap_fit=self.fit)
            )
            self.ready = dict.fromkeys(self.samples, _after_history(self.fit["frozen_ns"]))
            self.stage = "control"
        else:
            self.finish(row, record)

    def finish(self, row, record):
        plan = self.plan
        report = dict(
            method=VERSION,
            bootstrap=s.dg(plan),
            samples=self.samples,
            minimum=plan["minimum"],
            frozen_ns=self.fit["frozen_ns"],
            gap_fit=self.fit,
            limits=self.policy["limits"],
            training_failures=self.failures,
        )
        digest = s.dg(report)
        known = self._known(row, record)
        prior = dict(
            start=ctx._iso(plan["issued_ns"] // MIN * MIN - 100 * MIN),
            end=ctx._iso(self.last),
            known=ctx._iso(known),
            source=digest,
        )
        policy = dict(self.policy, calibration=prior)
        p.regimes.validate(policy, p.ORIGINS, plan["lead_ns"])
        q._calibration(dict(preparation=policy), report, self.options, known)
        self.result = dict(
            preparation=policy, calibration=report, options=self.options, authority="NONE"
        )
        self.stage = "PROPOSAL_ONLY"


def _read(root, trusted):
    q.ready.signals._layout(root)
    plan = s.read_v1(root / "plan.json")
    check(plan["root"] == str(root) and plan["issued_ns"] <= p.clock(), "BOOT_LOCATION")
    series = _Series(plan)
    head = s.dg(plan)
    count = 0
    paths = set(root.iterdir()) - {root / "plan.json"}
    while paths:
        path = root / str(count)
        check(
            path in paths
            and not path.is_symlink()
            and path.is_dir()
            and {p.name for p in path.iterdir()} == {"claim.json", "receipt.json"}
            and series.next() is not None,
            "BOOT_INTERRUPTED",
        )
        paths.remove(path)
        claim = s.read_v1(path / "claim.json")
        item = s.read_v1(path / "receipt.json")
        row = item["row"]
        check(
            claim == dict(parent=head, index=count, native=row["native"], stage=row["stage"])
            and item["claim"] == s.dg(claim),
            "BOOT_CHAIN",
        )
        series.consume(row)
        check(item["fit"] == series.fit and item["result"] == series.result, "BOOT_REPLAY")
        head = s.dg(item)
        count += 1
    check(s.pin(trusted) and trusted == head, "BOOT_PIN")
    return series, count


def _status(series, count, head):
    state = dict(
        authority="NONE",
        head=head,
        attempts=count,
        status=series.stage,
        failures=series.failures,
        fit=series.fit,
        result=series.result,
    )
    pending = series.next()
    if pending is None:
        return state
    earliest, _, native = pending
    now = p.clock()
    start = max(earliest, now)
    budget = series.plan["budget_ns"]
    if start // NS * NS + budget > (start // MIN + 1) * MIN:
        start = (start // MIN + 1) * MIN
    if start // NS * NS + budget > series.plan["before_ns"]:
        return dict(state, status="EXPIRED")
    return dict(state, native=native, wake_ns=start)


def readback(root, *, trusted):
    """Verify every archived observation without requesting or repairing anything."""
    return _status(*_read(Path(root), trusted), trusted)


def advance(root, *, trusted, guard):
    """Perform at most one due public observation and return the next durable pin."""
    root = Path(root)
    guard()
    series, count = _read(root, trusted)
    status = _status(series, count, trusted)
    if "wake_ns" not in status or p.clock() < status["wake_ns"]:
        return status
    native = status["native"]
    guard()
    path = root / str(count)
    # Exclusive durable claim. Even a process restart cannot request a second first answer.
    path.mkdir(mode=0o700)
    claim = dict(parent=trusted, index=count, native=native, stage=series.stage)
    s.publish_v1(path / "claim.json", claim)
    start = p.clock()
    stop = start // NS * NS + series.plan["budget_ns"]
    check(
        status["wake_ns"] <= start
        and stop <= min(series.plan["before_ns"], (start // MIN + 1) * MIN),
        "BOOT_SLOT",
    )
    row = dict(native=native, stage=series.stage, start_ns=start, stop_ns=stop)

    def observe_guard():
        # A veto is independent of every retryable public-source error.
        try:
            guard()
        except Exception as exc:
            raise RuntimeError("S4_SCHEDULE_BOOT_VETO") from exc

    try:
        row["sample"] = _capture(native, series.policy, start, stop, observe_guard)
    except _HistoryPending as exc:
        row["listing"] = exc.venue
    except TimeoutError:
        row["failure"] = "TIMEOUT"
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, OSError) as exc:
        reason = str(exc)
        row["failure"] = reason if reason.startswith(("SCHEDULE_", "S4_SCHEDULE_")) else "INVALID"
    guard()
    row["finished_ns"] = p.clock()
    series.consume(row, record=True)
    item = dict(claim=s.dg(claim), row=row, fit=series.fit, result=series.result)
    guard()
    check(series.result is None or p.clock() < series.plan["before_ns"], "BOOT_LATE")
    s.publish_v1(path / "receipt.json", item)
    return readback(root, trusted=s.dg(item))


def provision(root, *, trusted, guard, wait_until, checkpoint):
    """Optional finite caller loop. Its owner supplies the clock wait and external custody."""
    status = readback(root, trusted=trusted)
    while "wake_ns" in status:
        guard()
        if status["wake_ns"] > p.clock():
            wait_until(status["wake_ns"])
            check(p.clock() >= status["wake_ns"], "BOOT_EARLY")
        status = advance(root, trusted=trusted, guard=guard)
        if status["head"] != trusted:
            trusted = status["head"]
            checkpoint(trusted)
    return status


def provision_study(root, draft, *, constraints, trusted, guard, wait_until, checkpoint):
    """Supply one new day draft. Never change the caller's draft or a signed proposal."""
    study = deepcopy(draft)
    days = study["qualification"]["days"]
    check(
        len(days) == 1
        and set(days) == set(study["windows"]) == set(study["journal"]["funding"])
        and set(constraints)
        == {"minimum", "attempts", "budget_ns", "before_ns", "floor_ns", "step_ns"},
        "BOOT_DAY",
    )
    (day,) = days
    options = days[day]
    period = study["windows"][day]
    lead = study["journal"]["lead_ns"]
    check(
        set(options) == set(study["journal"]["funding"][day])
        and constraints["before_ns"] <= ctx._at(period["start"]) - MIN - lead,
        "BOOT_UNIVERSE",
    )
    anchor = s.dg([study, constraints])
    if trusted is None:
        first = initialize(
            root,
            list(options),
            study["preparation"],
            guard=guard,
            lead_ns=lead,
            draft_pin=anchor,
            **constraints,
        )
        trusted = first["head"]
        checkpoint(trusted)
    else:
        guard()
        series, _ = _read(Path(root), trusted)
        check(series.plan["draft_pin"] == anchor, "BOOT_DRAFT")
    status = provision(
        root, trusted=trusted, guard=guard, wait_until=wait_until, checkpoint=checkpoint
    )
    if status["status"] != "PROPOSAL_ONLY":
        return status
    result = status["result"]
    check(set(options) == set(result["options"]), "BOOT_UNIVERSE")
    for native, rule in options.items():
        terms = result["options"][native].get("xperp")
        check("xperp" not in rule or rule["xperp"] == terms, "BOOT_PRODUCT")
        if terms is not None:
            p.products.verify(
                p.products.slot(native), terms, ctx._at(period["start"]), ctx._at(period["end"])
            )
            rule["xperp"] = deepcopy(terms)
    study["preparation"] = deepcopy(result["preparation"])
    q._calibration(study, result["calibration"], options, p.clock())
    return dict(status, study=study)
