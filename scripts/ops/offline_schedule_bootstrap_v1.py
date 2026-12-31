"""Finite 08c first observations. Explicit offline caller only. No service or approval."""

from copy import deepcopy
import os
from pathlib import Path

from scripts.ops import offline_schedule_failure_memory_v1 as memory
from scripts.ops.offline_schedule_failure_handoff_v1 import History as History
from scripts.ops import offline_schedule_storage_v1 as storage
from scripts.ops import offline_schedule_archive_v1 as archive
from scripts.ops import offline_schedule_capacity_v1 as capacity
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


def _windows(body):
    check("window_method" not in body or body["window_method"] == p.fresh.WINDOWS, "BOOT_WINDOWS")
    return "window_method" in body


def _validate(plan, *, historical=False):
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
    if policy["freshness"].get("xperp_source") == p.fresh.BOOK_FIRST:
        check(_windows(plan), "BOOT_WINDOWS")
    if _windows(plan):
        check(
            plan["minimum"] >= 2 and archive.compact(plan) and "resources" in plan, "BOOT_WINDOWS"
        )
    p.regimes.validate_design(policy, p.ORIGINS, plan["lead_ns"])
    check(
        max(plan["floor_ns"], plan["step_ns"]) <= min(policy["freshness"]["gap_ns"].values())
        and q.ready.study.observer.ticks.capture_span(policy) < plan["budget_ns"],
        "BOOT_BUDGET",
    )

    archive.compact(plan)
    if historical and "resources" not in plan:
        return
    if "resources" in plan:
        capacity.validate(plan["resources"])
    check(capacity.span(policy) < plan["budget_ns"], "BOOT_BUDGET")
    estimate = capacity.estimate(plan, plan["issued_ns"])
    check(estimate["slack_ns"] >= 0, "BOOT_CAPACITY")
    return estimate


def _plan(
    natives,
    design,
    issued,
    resources,
    *,
    minimum,
    attempts,
    budget_ns,
    before_ns,
    lead_ns,
    floor_ns,
    step_ns,
    windowed=False,
    followup=None,
):
    if windowed:
        check(
            s.stamp(minimum) and s.stamp(attempts) and attempts >= max(2, minimum), "BOOT_WINDOWS"
        )
        minimum = max(2, minimum)
    plan = dict(
        schema=VERSION,
        archive=archive.VERSION,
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
        issued_ns=issued,
        resources=deepcopy(resources),
    )
    if windowed:
        plan["window_method"] = p.fresh.WINDOWS
    if followup is not None:
        check(windowed, "MEMORY_WINDOWS")
        plan["followup"] = deepcopy(followup)
    return plan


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
    _followup=None,
    _before_create=None,
    _resources=None,
    guard,
):
    """Bind the entire candidate set and common research constraints. No market read."""
    guard()
    root = Path(root)
    q.ready.signals._layout(root)
    check(type(natives) is list and not os.path.lexists(root), "BOOT_ROOT")
    limits = capacity.resources([], 0, 0) if _resources is None else _resources
    # Standalone one-point diagnostics retain their historical contract.
    windowed = draft_pin is not None or (s.stamp(minimum) and minimum >= 2)
    if type(guard) is storage.Guard:
        windowed = _windows(guard.body)
    plan = _plan(
        natives,
        design,
        p.clock(),
        limits,
        minimum=minimum,
        attempts=attempts,
        budget_ns=budget_ns,
        before_ns=before_ns,
        lead_ns=lead_ns,
        floor_ns=floor_ns,
        step_ns=step_ns,
        windowed=windowed,
        followup=_followup,
    )
    if type(guard) is storage.Guard and not archive.compact(guard.body):
        del plan["archive"]
    plan.update(root=str(root), draft_pin=draft_pin)
    _validate(plan)
    guard()
    if _before_create is not None:
        _before_create()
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
    try:
        raw = p._capture(case, policy, guard, previous=prior, limiter=limiter)
    except p.fresh.Gap as exc:
        if exc.partial is not None:
            exc.partial.update(seed=seed, case=case)
        raise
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
    return capacity.after_history(known)


class _Series:
    def __init__(self, plan):
        _validate(plan, historical=True)
        self.plan = plan
        self.policy = plan["design"]
        self.samples = {n: dict(train=[], control=[]) for n in plan["universe"]}
        self.options = {}
        self.tries = {n: 0 for n in self.samples}
        self.ready = dict.fromkeys(self.samples, capacity.first_history(plan))
        self.last = plan["issued_ns"]
        self.stage = "train"
        self.failures = []
        self.gaps = {}
        self.baseline = None
        self.listings = {}
        self.observed = False
        self.fit = None
        self.fit_pin = None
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
        if "resources" in plan:
            limits = plan["resources"]
            check(
                (not self.observed or start >= self.last + capacity.INTERVAL)
                and start + capacity.span(self.policy) < stop
                and all(stop <= a or start >= b for a, b in limits["blocked"]),
                "BOOT_RESERVATION",
            )
        self.observed = True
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
            if "partial" in row:
                # Replay at the failing step, before retry deadlines or the frozen policy change.
                self.gaps[s.dg(row)] = memory.verify_gap(self, row)
            self.failures.append(row)
            if (
                self.stage == "control"
                or row["failure"] not in _TRANSIENT
                or self.tries[native] >= plan["attempts"]
                or (
                    "resources" in plan
                    and self.tries[native] + plan["minimum"] - len(self.samples[native]["train"])
                    > plan["attempts"]
                )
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
                windowed=_windows(plan),
            )
            if plan.get("followup", {}).get("questions"):
                self.baseline = memory.first_window(plan, trains, done)
            self.fit["frozen_ns"] = self._known(row, record)
            if self.baseline is not None:
                self.baseline["frozen_ns"] = self.fit["frozen_ns"]
                if record:
                    row["baseline_pin"] = s.dg(self.baseline)
                check(row["baseline_pin"] == s.dg(self.baseline), "MEMORY_BASELINE")
            self.fit_pin = s.dg(self.fit)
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
            method=plan.get("window_method", VERSION),
            bootstrap=s.dg(plan),
            samples=self.samples,
            minimum=plan["minimum"],
            frozen_ns=self.fit["frozen_ns"],
            gap_fit=self.fit,
            limits=self.policy["limits"],
            training_failures=self.failures,
        )
        comparison = None
        if "followup" in plan:
            comparison = memory.compare(plan, self.samples, self.fit, self.baseline)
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
        if comparison is not None:
            self.result["followup"] = comparison
        self.stage = "PROPOSAL_ONLY"


def _resolve(sources, names, cutoff, ancestors=(), cache=None):
    # A previous archive can also be the parent of another input. Replay it once
    # per independent verification, never reuse this cache across admissions.
    cache = {} if cache is None else cache

    def prior(root, head):
        check(root not in ancestors, "MEMORY_CYCLE")
        key = (root, head)
        if key not in cache:
            series, count = _read(root, head, ancestors=ancestors, cache=cache)
            if series.stage in ("PROPOSAL_ONLY", "BLOCKED"):
                # Retain only the names, terminal answer and failure evidence.
                series.samples = dict.fromkeys(series.samples)
                if series.result:
                    series.result = {
                        k: series.result[k]
                        for k in ("preparation", "followup")
                        if k in series.result
                    }
                cache[key] = series, count
            else:
                return series, count
        return cache[key]

    return memory.resolve(sources, names, min(cutoff, p.clock()), prior)


def _read(root, trusted, *, prefix=None, ancestors=(), cache=None):
    q.ready.signals._layout(root)
    read = prefix.read if prefix is not None else s.read_v1
    plan = read(root / "plan.json")
    check(plan["root"] == str(root) and plan["issued_ns"] <= p.clock(), "BOOT_LOCATION")
    if "followup" in plan:
        task = plan["followup"]
        check(
            _windows(plan)
            and task
            == _resolve(
                task["sources"], plan["universe"], plan["issued_ns"], (*ancestors, root), cache
            ),
            "MEMORY_CHANGED",
        )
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
            and (
                prefix is not None
                or {p.name for p in path.iterdir()} == {"claim.json", "receipt.json"}
            )
            and series.next() is not None,
            "BOOT_INTERRUPTED",
        )
        paths.remove(path)
        if prefix is not None:
            prefix.folder(path)
        claim = read(path / "claim.json")
        item = read(path / "receipt.json")
        row = item["row"]
        check(
            claim == dict(parent=head, index=count, native=row["native"], stage=row["stage"])
            and item["claim"] == s.dg(claim),
            "BOOT_CHAIN",
        )
        series.consume(row)
        head = s.dg(item)
        check(head == s.dg(archive.receipt(series, claim, row)), "BOOT_REPLAY")
        count += 1
    check(s.pin(trusted) and trusted == head, "BOOT_PIN")
    if prefix is not None:
        prefix.verify()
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
    if (
        series.stage == "PROPOSAL_ONLY"
        and series.policy["freshness"].get("xperp_source") == p.fresh.BOOK_FIRST
    ):
        state["archive"] = dict(root=series.plan["root"], head=head)
    if "followup" in series.plan:
        state["followup"] = deepcopy(series.plan["followup"])
    pending = series.next()
    if pending is None:
        if any("partial" in r for r in series.failures) or "followup" in series.plan:
            state["failure_memory"] = [dict(kind="archive", root=series.plan["root"], head=head)]
        return state
    earliest, _, native = pending
    now = p.clock()
    start = max(earliest, now)
    if "resources" in series.plan:
        if count:
            start = max(start, series.last + capacity.INTERVAL)
        remaining = capacity.estimate(series.plan, start, series=series, count=count)
        state["capacity"] = remaining
        if remaining["slack_ns"] < 0:
            return dict(state, status="EXPIRED")
        start = remaining["first_ns"]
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
    prefix = archive.Prefix(root)
    series, count = _read(root, trusted, prefix=prefix)
    status = _step(root, series, count, trusted, guard, prefix)
    if status["head"] != trusted and "wake_ns" not in status:
        head, before = status["head"], series.plan["before_ns"]
        del status, series, prefix
        return _completed(root, head, before, guard)
    return status


def _step(root, series, count, trusted, guard, prefix):
    status = _status(series, count, trusted)
    if "wake_ns" not in status:
        return status
    check("resources" in series.plan, "BOOT_LEGACY_READ_ONLY")
    if "programme" in series.plan["resources"]:
        check(
            type(guard) is storage.Guard
            and guard.programme == series.plan["resources"]["programme"]
            and any(row["archive"] == str(root) for row in guard.ticket["body"]["days"]),
            "STORAGE_GUARD",
        )
    if p.clock() < status["wake_ns"]:
        return status
    native = status["native"]
    guard()
    prefix.verify()
    path = root / str(count)
    q.ready.signals._layout(path)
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
    # Claim and guard may have crossed a minute or an external reservation.
    latest = capacity.estimate(series.plan, start, series=series, count=count)
    check(latest["first_ns"] == start and latest["slack_ns"] >= 0, "BOOT_CAPACITY")
    row = dict(native=native, stage=series.stage, start_ns=start, stop_ns=stop)

    def observe_guard():
        # A veto is independent of every retryable public-source error.
        try:
            guard()
        except Exception as exc:
            raise RuntimeError("S4_SCHEDULE_BOOT_VETO") from exc

        if p.clock() >= stop:
            raise TimeoutError

    try:
        row["sample"] = _capture(native, series.policy, start, stop, observe_guard)
    except p.fresh.Gap as exc:
        row["failure"] = str(exc)
        if exc.partial is not None:
            row["partial"] = exc.partial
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
    item = archive.receipt(series, claim, row)
    guard()
    check(series.result is None or p.clock() < series.plan["before_ns"], "BOOT_LATE")
    s.publish_v1(path / "receipt.json", item)
    return _status(series, count + 1, prefix.confirm(path, claim, item))


def provision(root, *, trusted, guard, wait_until, checkpoint, _draft_pin=None):
    """A fresh verifier on entry and an independent one at completion."""
    root = Path(root)
    guard()
    prefix = archive.Prefix(root)
    series, count = _read(root, trusted, prefix=prefix)
    if _draft_pin is not None:
        check(series.plan["draft_pin"] == _draft_pin, "BOOT_DRAFT")
    status = _status(series, count, trusted)
    if "wake_ns" not in status:
        return status
    while "wake_ns" in status:
        guard()
        if status["wake_ns"] > p.clock():
            wait_until(status["wake_ns"])
            check(p.clock() >= status["wake_ns"], "BOOT_EARLY")
        guard()
        status = _step(root, series, count, trusted, guard, prefix)
        if status["head"] != trusted:
            trusted = status["head"]
            count += 1
            checkpoint(trusted)
    guard()
    prefix.verify()
    before = series.plan["before_ns"]
    # No in-memory proposal can pass the completion gate. Drop the hot samples first.
    del series, status, prefix
    return _completed(root, trusted, before, guard)


def _completed(root, trusted, before, guard):
    result = readback(root, trusted=trusted)
    guard()
    check(result["result"] is None or p.clock() < before, "BOOT_LATE")
    return result


def _terms(study, constraints):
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
    check(options, "BOOT_UNIVERSE")
    for native, rule in options.items():
        product = p.products.slot(native)
        if "xperp" in rule:
            p.products.verify(
                product, rule["xperp"], ctx._at(period["start"]) - MIN, ctx._at(period["end"])
            )
    return options, lead, period


def provision_study(
    root,
    draft,
    *,
    constraints,
    trusted,
    guard,
    wait_until,
    checkpoint,
    _resources=None,
    failure_memory=None,
    history=None,
):
    """Supply one new day draft. Never change the caller's draft or a signed proposal."""
    study = deepcopy(draft)
    options, lead, period = _terms(study, constraints)
    guard()
    anchor = s.dg([study, constraints])
    claim = None
    if history is not None:
        check(_resources is None, "HANDOFF_NESTED")
        operation = s.dg(["day", str(root), anchor])
        marker, failure_memory = history.snapshot(
            [root], p.clock(), resume=operation, initial=failure_memory
        )
        anchor = s.dg([operation if "custody" in marker else anchor, marker])
    followup = _resolve(failure_memory, list(options), p.clock())

    def begin():
        nonlocal claim
        claim = history._begin(
            marker, operation, failure_memory, guard, restarting=trusted is not None, roots=[root]
        )

    def finish():
        if history is not None:
            history._finish(marker, claim, [status], guard, p.clock, ctx._at)

    if followup is not None:
        anchor = s.dg([anchor, followup])
    if _resources is not None:
        anchor = s.dg([anchor, _resources])
    if trusted is None:
        first = initialize(
            root,
            list(options),
            study["preparation"],
            guard=guard,
            lead_ns=lead,
            draft_pin=anchor,
            _followup=followup,
            _before_create=begin if history is not None else None,
            _resources=_resources,
            **constraints,
        )
        trusted = first["head"]
        checkpoint(trusted)
    elif history is not None:
        q.ready.signals._layout(Path(root))
        check(s.read_v1(Path(root) / "plan.json")["draft_pin"] == anchor, "BOOT_DRAFT")
        begin()
    status = provision(
        root,
        trusted=trusted,
        guard=guard,
        wait_until=wait_until,
        checkpoint=checkpoint,
        _draft_pin=anchor,
    )
    if status["status"] != "PROPOSAL_ONLY":
        finish()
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
    finish()
    return dict(status, study=study)


def plan_studies(
    entries,
    *,
    start_ns,
    occupied,
    overhead_ns,
    replay_ns,
    storage_profile=None,
    failure_memory=None,
    history=None,
    _resume=None,
    _legacy=False,
    _compact_v2=False,
):
    """Seal consecutive day inputs and price the entire serial lane before any request."""
    check(
        type(entries) is list
        and len(entries) >= 2
        and s.stamp(start_ns)
        and s.stamp(overhead_ns)
        and s.stamp(replay_ns),
        "BOOT_PROGRAMME",
    )
    windowed = not (_legacy or _compact_v2)
    if history is not None:
        check(windowed, "HANDOFF_WINDOWS")
        marker, failure_memory = history.snapshot(
            [entry["root"] for entry in entries],
            min(start_ns, p.clock()),
            resume=_resume,
            initial=failure_memory,
        )
    limits = capacity.resources(occupied, overhead_ns, replay_ns)
    days = []
    previous = None
    roots = []
    custody = history is not None and "custody" in marker
    verify_packets = 0
    for entry in entries:
        study, constraints = entry["draft"], entry["constraints"]
        options, lead, period = _terms(study, constraints)
        (key,) = study["windows"]
        check(type(key) is str and key.isdecimal(), "BOOT_SEQUENCE")
        date = int(key)
        root = Path(entry["root"])
        q.ready.signals._layout(root)
        check(
            str(root) == entry["root"]
            and root.parent.is_dir()
            and all(
                root != other and root not in other.parents and other not in root.parents
                for other in roots
            ),
            "BOOT_ROOT",
        )
        roots.append(root)
        check(
            s.stamp(date)
            and str(date) == key
            and date % s.DAY == 0
            and (previous is None or date == previous + s.DAY)
            and entry["universe"] == sorted(options),
            "BOOT_SEQUENCE",
        )
        previous = date
        opening = ctx._at(period["start"]) - MIN
        check(
            funding.role_floor(date)[2] < opening - lead
            and ctx._at(period["end"]) > opening + MIN
            and constraints["before_ns"] <= date,
            "BOOT_TIMING",
        )
        for native, rule in options.items():
            if "members" in rule:
                first = min(
                    block[0] for member in rule["members"].values() for block in member["blocks"]
                )
                check(constraints["before_ns"] <= (first - 6000) * NS, "BOOT_TRIAL")
            if rule.get("xperp") is not None:
                p.products.verify(
                    p.products.slot(native),
                    rule["xperp"],
                    start_ns // MIN * MIN - 100 * MIN,
                    ctx._at(period["end"]),
                )
        followup = _resolve(failure_memory, list(options), start_ns)
        plan = _plan(
            list(options),
            study["preparation"],
            start_ns,
            limits,
            lead_ns=lead,
            windowed=windowed,
            followup=followup,
            **constraints,
        )
        if _legacy:
            del plan["archive"]
        quote = _validate(plan)
        if custody:
            verify_packets += quote["packets"]
        days.append((key, plan))
    # Work backwards so an earlier draft cannot consume a successor's time.
    rows = []
    deadline = days[-1][1]["before_ns"]
    # Each independently saved checkpoint adds two durable transitions.
    checkpointed = custody and "checkpoints" in marker["custody"]
    opening_cost = (3 if checkpointed else 1) * overhead_ns if custody else 0
    closing_cost = opening_cost + verify_packets * replay_ns if custody else 0
    until = deadline - closing_cost
    for key, plan in reversed(days):
        plan["before_ns"] = min(plan["before_ns"], until)
        until = capacity.latest(plan, start_ns)
        rows.append(dict(day=key, before_ns=plan["before_ns"], latest_start_ns=until))
    rows.reverse()
    check(until >= start_ns + opening_cost, "BOOT_CAPACITY")
    cursor = start_ns + opening_cost
    for row, (_, plan) in zip(rows, days, strict=True):
        row["start_ns"] = cursor
        row["estimate"] = capacity.estimate(plan, cursor)
        check(row["estimate"]["slack_ns"] >= 0, "BOOT_CAPACITY")
        cursor = row["estimate"]["finish_ns"]
    timing = dict(
        status="PLAN_ONLY",
        archive=archive.VERSION,
        authority="NONE",
        inputs=s.dg(entries),
        start_ns=start_ns,
        latest_start_ns=until - opening_cost,
        finish_ns=cursor + closing_cost,
        occupied=deepcopy(occupied),
        overhead_ns=overhead_ns,
        replay_ns=replay_ns,
        days=rows,
    )
    if windowed:
        timing["window_method"] = p.fresh.WINDOWS
        for row, (_, plan) in zip(rows, days, strict=True):
            row["windows_per_group"] = plan["minimum"]
            row["retry_reserve"] = plan["attempts"] - plan["minimum"]
            if failure_memory is not None:
                row["followup"] = plan["followup"]
                timing["failure_memory"] = deepcopy(failure_memory)
    if history is not None:
        timing["handoff"] = marker
        if custody:
            timing["custody"] = dict(
                verify_packets=verify_packets,
                opening_ns=opening_cost,
                closing_ns=closing_cost,
                deadline_ns=deadline,
            )
    if _legacy:
        del timing["archive"]
    if storage_profile is not None:
        ticket = storage.project(entries, timing, deepcopy(storage_profile))
        storage._access(ticket, preview=True)
        timing["storage"] = ticket
    return s.sealed(timing)


def provision_studies(
    entries, packet, *, trusted, heads, guard, wait_until, checkpoint, history=None
):
    """Explicit offline consumer. Keep each head outside its archive, including on restart."""
    guard()
    entries = deepcopy(entries)
    body = s.read(packet, trusted)
    timing = {k: body[k] for k in ("start_ns", "occupied", "overhead_ns", "replay_ns")}
    check("storage" in body, "STORAGE_REQUIRED")
    ticket = body["storage"]
    timing["storage_profile"] = ticket["body"]["profile"]
    marker = body.get("handoff")
    check((marker is not None) == (history is not None), "HANDOFF_REQUIRED")
    if marker is not None:
        timing.update(history=history, _resume=trusted)
    if marker is None or marker["index"] == 0:
        timing["failure_memory"] = body.get("failure_memory")
    timing["_legacy"] = not archive.compact(body)
    timing["_compact_v2"] = archive.compact(body) and not _windows(body)
    check(plan_studies(entries, **timing)["sha256"] == trusted, "BOOT_PROGRAMME")
    limits = capacity.resources(body["occupied"], body["overhead_ns"], body["replay_ns"])
    limits["programme"] = trusted
    check(set(heads) == {r["day"] for r in body["days"]}, "BOOT_HEADS")
    results = []
    references = []
    # Validate all archived predecessors before any new claim. No missing middle day.
    pending = False
    work = []
    for row, entry in zip(body["days"], entries, strict=True):
        root = Path(entry["root"])
        key = row["day"]
        head = heads[key]
        constraints = dict(entry["constraints"], before_ns=row["before_ns"])
        if head is None:
            check(not os.path.lexists(root), "BOOT_ROOT")
            pending = True
        else:
            check(not pending, "BOOT_HEADS")
            series, _ = _read(root, head)
            anchor = s.dg([entry["draft"], constraints])
            if "followup" in row:
                check(series.plan.get("followup") == row["followup"], "MEMORY_CHANGED")
                anchor = s.dg([anchor, row["followup"]])
            check(
                series.plan["draft_pin"] == s.dg([anchor, limits]),
                "BOOT_DRAFT",
            )
            check(_windows(series.plan) == _windows(body), "BOOT_WINDOWS")
            if _windows(body):
                check(series.plan["minimum"] == row["windows_per_group"], "BOOT_WINDOWS")
            pending = series.stage != "PROPOSAL_ONLY"
            del series
        work.append((root, key, entry["draft"], constraints, head))
    guard()
    fresh = all(head is None for head in heads.values())
    if fresh:
        check(p.clock() <= body["latest_start_ns"], "BOOT_CAPACITY")
        check(
            not any(os.path.lexists(row["work"]) for row in ticket["body"]["days"]), "STORAGE_WORK"
        )
    if history is not None:
        claim = history._begin(
            marker,
            trusted,
            body.get("failure_memory"),
            guard,
            restarting=not fresh,
            roots=[r[0] for r in work],
        )
        guard()
    storage._access(ticket, create=fresh)
    guard = storage.Guard(guard, trusted, body)

    earliest = body["days"][0]["start_ns"]
    for root, key, draft, constraints, head in work:
        guard()
        if p.clock() < earliest:
            wait_until(earliest)
            check(p.clock() >= earliest, "BOOT_EARLY")
        result = provision_study(
            root,
            draft,
            constraints=constraints,
            trusted=head,
            guard=guard,
            wait_until=wait_until,
            checkpoint=lambda pin, day=key: checkpoint(day, pin),
            _resources=limits,
            failure_memory=body.get("failure_memory"),
        )
        guard()
        references.extend(result.get("failure_memory", []))
        if result["status"] != "PROPOSAL_ONLY":
            if history is not None:
                history._finish(marker, claim, [*results, result], guard, p.clock, ctx._at)
            return dict(
                authority="NONE",
                status=result["status"],
                day=key,
                **({"failure_memory": references} if references else {}),
                **({"followup": result["followup"]} if "followup" in result else {}),
            )
        result["study"]["storage"] = deepcopy(ticket)
        results.append(result)
        earliest = (
            ctx._at(result["result"]["preparation"]["calibration"]["end"]) + capacity.INTERVAL
        )
    if history is not None:
        history._finish(marker, claim, results, guard, p.clock, ctx._at)
        if "custody" in marker:
            check(p.clock() < body["custody"]["deadline_ns"], "CUSTODY_LATE")
    return dict(
        authority="NONE",
        status="PROPOSAL_ONLY",
        programme=trusted,
        days=results,
        **({"failure_memory": references} if references else {}),
    )
