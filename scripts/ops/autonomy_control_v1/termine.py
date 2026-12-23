"""Prospective windows for daily GitHub signals or an explicitly bound study clock."""

from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require
from src.experiments import double_play_study_provenance_v3 as provenance
from src.experiments.double_play_study_control_v1 import effect
from src.experiments.double_play_study_frame_v4 import finish_reserve

from src.experiments import double_play_study_timing_v1 as timing

NS = 10**9
DAY = 86400 * NS
UTC = (16 * 3600 + 23 * 60) * NS


def local(ops):
    source = ops.get("signal", "github")
    require(source in ("github", "study_clock_v1"), "STUDY_SIGNAL")
    return source == "study_clock_v1"


def paper_bounds(program, block, window, duration, *, timeout=None):
    """Inclusive time range in ns for Paper preparation and original selection."""
    start, stop = window["start_ns"], window["end_ns"]
    due, end = effect.ns(block["funding_due"]), effect.ns(block["end"])
    require(start < due < end < stop, "STUDY_FUNDING")
    lower = max(start, end - duration)
    reserve = finish_reserve(program, 5, timeout)
    upper = min(stop - duration - reserve, due - 1)
    if provenance.active(program):
        # A V3 selection may be prepared early, but dispatch must wait for binding.
        registered = provenance.registered_start_ns(program, block)
        require(lower <= registered <= upper, "STUDY_FUNDING")
        timing.paper_limit(program, block, window, duration, reserve, registered)
        upper = registered
    return lower, upper


def calendar(program, ops, *, timeout=None):
    """First feasible signal per window, allowing late delivery and preparation."""
    delay, prep = ops["delivery_s"], ops["preparation_s"]
    require(
        all(type(s) is int and s > 0 for s in (delay, prep))
        and delay + prep < ops["max_age_s"] <= 86400,
        "STUDY_MARGIN",
    )
    # The independent receiver polls the real clock. Each future window
    # supplies an anchor, never evidence of delivery or of an observation.
    continuous = local(ops)
    budget = timing.contract(program)
    require(not budget or continuous, "STUDY_TIMING_SIGNAL")
    period = ops["max_age_s"] * NS if continuous else DAY
    r = program["request"]
    earliest = r["issued_ns"]
    gap = r["embargo_ns"]
    queue = []
    for i, (b, w) in enumerate(zip(program["calendar"], r["windows"], strict=True)):
        for slot, window in ((4, b["shadow"]), (5, w)):
            start, stop = window["start_ns"], window["end_ns"]
            require(earliest + gap < start < stop < r["expiry_ns"], "STUDY_ORDER")
            extra = {}
            if slot == 5:
                lower, upper = paper_bounds(program, b, w, DURATION * NS, timeout=timeout)
                if provenance.active(program):
                    # The host deadline is exclusive, including while awaiting binding.
                    margin = budget["dispatch"] if budget else 0
                    lower = max(lower, upper + margin - ops["max_age_s"] * NS + 1)
                    if budget:
                        extra["selection_by_ns"] = upper
                        extra["timing"] = timing.VERSION
                        extra["dispatch_ns"] = margin
                        limit = timing.paper_limit(
                            program,
                            b,
                            w,
                            DURATION * NS,
                            finish_reserve(program, slot, timeout),
                            upper,
                        )
            else:
                lower = start
                upper = stop - DURATION * NS - finish_reserve(program, slot, timeout)
                if budget:
                    extra.update(timing=timing.VERSION, dispatch_ns=budget["dispatch"])
                    limit = upper
                    upper -= budget["dispatch"]
            mark = UTC + ((lower - UTC + DAY - 1) // DAY) * DAY
            if continuous:
                mark = ((lower + NS - 1) // NS) * NS
            latest = upper - (delay + prep) * NS
            require(mark <= latest, "STUDY_NO_DELIVERY")
            queue.append(
                dict(
                    block=i,
                    slot=slot,
                    first_ns=mark,
                    last_ns=mark + ((latest - mark) // period) * period,
                    prepare_by_ns=upper - prep * NS,
                    start_by_ns=limit if budget else upper,
                    **extra,
                )
            )
            earliest = stop
    require(bool(queue), "STUDY_EMPTY")
    return queue


def check_run(c, task, run, now, deadline):
    ops = c.cfg["operations"]
    row = c.schedule[task["block"] * 2 + task["slot"] - 4]
    require(deadline == run.created + ops["max_age_s"], "STUDY_HOST_AGE")
    require(local(ops) == run.research, "STUDY_SIGNAL_SOURCE")
    # The registered selection and the later start both have to fit the same run.
    if "timing" in row:
        if (
            max(now + ops["preparation_s"] * NS, row.get("selection_by_ns", 0)) + row["dispatch_ns"]
            >= deadline * NS
        ):
            return False
    return (
        row["first_ns"] <= run.created * NS <= now <= row["prepare_by_ns"]
        and now + ops["preparation_s"] * NS < deadline * NS
    )


def select(offer, needed, ops, *, timeout=None, now_ns=None, parent_end_ns=0, parent_ids=()):
    """Choose disjoint signed pairs by earliest finish. Never synthesize observations."""
    from copy import deepcopy
    from src.experiments.double_play_study_coverage_v1 import before_start as effect_before
    from src.experiments.double_play_comparison_lock_v1 import pin, digest

    template = deepcopy(offer["template"])
    r = template["request"]
    require(
        type(needed) is int
        and 0 < needed <= r["design"]["capacity"]
        and not r.get("windows")
        and not template.get("calendar"),
        "STUDY_OFFER",
    )
    pairs = sorted(
        offer["pairs"],
        key=lambda p: (p["window"]["end_ns"], p["block"]["shadow"]["start_ns"], digest(p)),
    )
    now = r["issued_ns"] if now_ns is None else now_ns
    require(type(now) is int and now >= r["issued_ns"], "STUDY_OFFER_TIME")
    prior = max(now, parent_end_ns)
    ids = set(parent_ids)
    template["calendar"] = []
    r["windows"] = []
    for pair in pairs:
        block, w = pair["block"], pair["window"]
        shadow = block["shadow"]
        tags = [k for v in (shadow, w) for k in (v["data"], *v["groups"])]
        require(
            all(pin(k) for k in tags) and len(tags) == len(set(tags)) and ids.isdisjoint(tags),
            "STUDY_OFFER_REUSE",
        )
        ids.update(tags)
        require(
            all(type(v[k]) is int and v[k] > 0 for v in (w, shadow) for k in ("start_ns", "end_ns"))
            and shadow["start_ns"] < shadow["end_ns"]
            and shadow["end_ns"] + r["embargo_ns"] < w["start_ns"] < w["end_ns"] < r["expiry_ns"],
            "STUDY_ORDER",
        )
    for pair in pairs:
        block, w = pair["block"], pair["window"]
        shadow = block["shadow"]
        if not effect_before(prior, r["embargo_ns"], shadow["start_ns"]):
            continue
        only = dict(template, calendar=[block], request=dict(r, windows=[w]))
        try:
            if ops:
                calendar(only, ops, timeout=timeout)
            else:
                from scripts.ops.autonomy_control_v1.folge import feasible

                feasible(only, timeout=timeout)
        except ValueError as exc:
            if str(exc) not in (
                "STUDY_NO_DELIVERY",
                "STUDY_WINDOW_SHORT",
                "STUDY_FUNDING",
                "STUDY_TIMING_WINDOW",
                "STUDY_TIMING_FUNDING",
            ):
                raise
            continue
        template["calendar"].append(block)
        r["windows"].append(w)
        prior = w["end_ns"]
        if len(r["windows"]) == needed:
            return template
    return None
