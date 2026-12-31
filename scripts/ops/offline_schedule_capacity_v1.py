"""Serial reservations for the complete 08c bootstrap. No clock, I/O or selection."""

from scripts.ops import offline_schedule_archive_v1 as archive
from scripts.ops import offline_schedule_qualification_v1 as q

s, p, check = q.s, q.prep, q.check
NS, MIN = q.ctx.NS, s.MIN
RATE = p.trace.public.public.okx.REQUESTS_PER_TWO_SECONDS
INTERVAL = (2 * NS + RATE - 1) // RATE


def after_history(known):
    return (known // MIN + 101) * MIN


def resources(occupied, overhead_ns, replay_ns):
    """External owner reserves all competing uses of this lane, including their margins."""
    check(
        type(occupied) is list and all(type(x) is int and x >= 0 for x in (overhead_ns, replay_ns)),
        "BOOT_RESOURCES",
    )
    intervals = []
    for pair in occupied:
        check(
            type(pair) is list
            and len(pair) == 2
            and all(s.stamp(x) for x in pair)
            and pair[0] < pair[1],
            "BOOT_OCCUPIED",
        )
    for start, end in sorted(occupied):
        # Shared public cadence applies across the edges of an external reservation.
        start, end = max(0, start - INTERVAL), end + INTERVAL
        if intervals and intervals[-1][1] >= start:
            intervals[-1][1] = max(intervals[-1][1], end)
        else:
            intervals.append([start, end])
    return dict(blocked=intervals, overhead_ns=overhead_ns, replay_ns=replay_ns)


def validate(limits):
    """Reject changed types, negative charges and non-canonical overlapping intervals."""
    check(
        set(limits)
        in (
            {"blocked", "overhead_ns", "replay_ns"},
            {"blocked", "overhead_ns", "replay_ns", "programme"},
        )
        and type(limits["blocked"]) is list
        and all(type(limits[k]) is int and limits[k] >= 0 for k in ("overhead_ns", "replay_ns"))
        and (
            "programme" not in limits
            or s.pin(limits["programme"])
            and min(limits["overhead_ns"], limits["replay_ns"]) > 0
        ),
        "BOOT_RESOURCES",
    )
    prior = -1
    for pair in limits["blocked"]:
        check(
            type(pair) is list
            and len(pair) == 2
            and all(type(x) is int for x in pair)
            and prior < pair[0] < pair[1],
            "BOOT_OCCUPIED",
        )
        prior = pair[1]


def span(policy):
    # The two seed requests also use the inner packet's limiter.
    return q.ready.study.observer.ticks.capture_span(policy) + 2 * INTERVAL


def _slot(at, budget, blocked, index, span_ns):
    while True:
        stop = at // NS * NS + budget
        if at + span_ns >= stop:
            at = (at // NS + 1) * NS
            continue
        if stop > (at // MIN + 1) * MIN:
            at = (at // MIN + 1) * MIN
            continue
        while index < len(blocked) and blocked[index][1] <= at:
            index += 1
        if index == len(blocked) or stop <= blocked[index][0]:
            return at, stop, index
        at = blocked[index][1]


def _waves(plan, series):
    """Reserve each unspent training retry and each outstanding disjoint group."""
    minimum = plan["minimum"]
    names = plan["universe"]
    training = series is None or series.stage == "train"
    # Bound loops by the available duration even for malformed huge counts.
    count = (plan["attempts"] + minimum) * len(names)
    check(
        count * (plan["budget_ns"] - NS) <= plan["before_ns"] - plan["issued_ns"], "BOOT_CAPACITY"
    )
    if training:
        # Retry reserves are additional slots, never replacement controls.
        extras = plan["attempts"] - minimum
        if extras:
            remaining = []
            for name in names:
                successes = len(series.samples[name]["train"]) if series else 0
                failed = series.tries[name] - successes if series else 0
                if successes < minimum:
                    remaining.append(max(0, extras - failed))
            for i in range(max(remaining, default=0)):
                yield "retry", sum(n > i for n in remaining), 0
    for stage in ("train", "control") if training else ("control",):
        for i in range(minimum):
            if series is None or stage != series.stage:
                yield stage, len(names), 0
                continue
            waiting = 0
            size = 0
            for name in names:
                done = len(series.samples[name][stage])
                if done <= i:
                    size += 1
                    if done == i:
                        waiting = max(waiting, series.ready[name])
            if size:
                yield stage, size, waiting


def first_history(plan):
    questions = plan.get("followup", {}).get("questions", {})
    return max([plan["issued_ns"], *(after_history(f["known_ns"]) for f in questions.values())])


def estimate(plan, now, *, series=None, count=0):
    """Price a serial envelope, including minute boundaries, full rereads and custody."""
    limits = plan["resources"] if "resources" in plan else resources([], 0, 0)
    span_ns = span(plan["design"])
    check(span_ns < plan["budget_ns"] <= MIN, "BOOT_BUDGET")
    overhead, replay = limits["overhead_ns"], limits["replay_ns"]
    budget = plan["budget_ns"]
    cursor = max(now, first_history(plan))
    first = freeze = control = previous = None
    compact = archive.compact(plan)
    attempts = index = rereads = 0
    for stage, size, ready in _waves(plan, series):
        if previous == "retry":
            cursor = (cursor // MIN + 1) * MIN
        elif previous:
            cursor = after_history(cursor)
        cursor = max(cursor, ready)
        for _ in range(size):
            # A continuous run confirms the new receipt once. Keep the legacy quote.
            k = count + attempts
            start, stop, index = _slot(cursor, budget, limits["blocked"], index, span_ns)
            if first is None:
                first = start
            if stage == "control" and control is None:
                control = start
            reads = 1 if compact else 2 * k + 1
            rereads += reads
            cursor = stop + INTERVAL + overhead + reads * replay
            attempts += 1
        if stage == "train":
            freeze = cursor
        previous = stage
    if compact and attempts:
        # Entry verification is already reflected in now. Reserve a cold final sweep
        # including every receipt retained from before a restart.
        rereads += count + attempts
        cursor += (count + attempts) * replay
    pages = 2 + sum(1 for _ in p._requests(plan["universe"][0], 0, plan["design"]["samples"]))
    return dict(
        instruments=len(plan["universe"]),
        packets=attempts,
        logical_pages=pages * attempts,
        rereads=rereads,
        first_ns=first,
        freeze_ns=freeze,
        control_ns=control,
        finish_ns=cursor,
        lead_ns=cursor - now,
        slack_ns=plan["before_ns"] - cursor,
        authority="NONE",
    )


def latest(plan, earliest):
    """Last feasible issue time for this reservation. Slot rounding is monotone."""
    low, high = earliest, plan["before_ns"]
    check(estimate(plan, low)["slack_ns"] >= 0, "BOOT_CAPACITY")
    while low + 1 < high:
        mid = (low + high) // 2
        if estimate(plan, mid)["slack_ns"] >= 0:
            low = mid
        else:
            high = mid
    return low
