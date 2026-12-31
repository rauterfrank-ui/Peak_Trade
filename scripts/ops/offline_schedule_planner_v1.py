"""Bounded UTC planning for a private copy. No service, signal lookup or role dispatch."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_receiver_v1 as service

flow, cycle, s, h = service.flow, service.cycle, service.s, service.h
_check = s._check


def _windows(plan):
    """Only the dates are derived. All choices, policy and lead times come from the owner."""
    _check(
        set(plan) == {"first_open_ns", "lead_ns", "advance_ns", "baseline", "revision", "days"}
        and all(s.stamp(plan[k]) for k in ("first_open_ns", "lead_ns", "advance_ns"))
        and plan["first_open_ns"] % s.DAY == 0
        and s.pin(plan["baseline"])
        and isinstance(plan["days"], list)
        and plan["days"],
        "SERIES",
    )
    for index, choice in enumerate(plan["days"]):
        _check(
            set(choice)
            == {"instrument", "native", "slot", "stress", "criteria"}
            | (
                {"xperp"} if products.slot(choice["native"]).instrument_type == "FUTURES" else set()
            ),
            "CHOICE",
        )
        opening = plan["first_open_ns"] + index * s.DAY
        development = opening - plan["lead_ns"]
        start = development - plan["advance_ns"]
        terms = dict(choice, open_ns=opening, development_ns=development, revision=plan["revision"])
        # Validate even future choices before writing the first obligation.
        s._terms(start, **terms)
        yield start, terms


def _selected(plan, opening):
    # A supervisor isolates work, never the trusted series or its calendar.
    windows = list(_windows(plan))
    if opening is None:
        return windows
    matches = [(a, d) for a, d in windows if d["open_ns"] == opening]
    _check(s.stamp(opening) and len(matches) == 1, "UNKNOWN_OPENING")
    return matches


@dataclass(frozen=True)
class DailyPlanner:
    """attest(design) requests confirmation. lookup(open_ns) reads the independent original.

    Both owners use idempotent requests. Absence is None. A lookup error must propagate.
    The returned pins are inputs for CopyReceiver.resume, never permission to start it.
    """

    worker: service.CopyReceiver
    attest: Callable
    lookup: Callable

    def _confirm(self, design, baseline, readers, booking, closed):
        w = self.worker
        d = design["body"]
        _check(
            set(booking) == {"calendar", "calendar_pin", "design_pin", "baseline", "term"}
            and booking["baseline"] == baseline
            and booking["design_pin"] == design["sha256"]
            and s.pin(booking["term"]),
            "FOREIGN_CONFIRMATION",
        )
        pins = {k: booking[k] for k in ("term", "calendar_pin", "design_pin", "baseline")}
        path = h._safe(w.receiver, f"s4-calendar/{pins['term']}.json")
        if not path.exists():
            _check(not closed, "BOOKING_LOST")
            if h._now().value >= d["development_ns"]:
                return None
            cycle._publish_booking(w.receiver, design, booking, readers)
        saved = flow.read_booking(w.receiver, readers=readers, **pins)
        _check(s.dg(saved) == s.dg(dict(design=design, **booking)), "FOREIGN_APPOINTMENT")
        booked = s.read_v1(path)["public_booked_ns"]
        cycle._validate_booking(design, booking, booked)
        return dict(pins=pins, booked_ns=booked)

    def _day(self, start, terms, baseline, readers):
        w = self.worker
        opening, deadline = terms["open_ns"], terms["development_ns"]
        root = f"s4-planning/{opening}"
        draft = h._safe(w.receiver, root + "/design.json")
        result = h._safe(w.receiver, root + "/result.json")
        previous = s.read_v1(result) if result.exists() else None
        now = h._now().value
        if previous is not None and previous["status"] == "MISSED":
            _check(now >= deadline, "CLOCK")
            pin = s.read_v1(draft)["sha256"] if draft.exists() else None
            expected = cycle._result(
                "MISSED", open_ns=opening, deadline_ns=deadline, design_pin=pin
            )
            _check(previous == expected, "RESULT")
            return expected
        booking = deepcopy(self.lookup(opening))
        w._guard(terms["revision"])
        if not draft.exists():
            _check(booking is None and previous is None, "DESIGN_LOST")
            if h._now().value < deadline:
                frozen = s.freeze(**terms)
                s._guard(w._veto)
                s.publish_v1(draft, frozen)
        design = s.read_v1(draft) if draft.exists() else None
        confirmed = None
        if design is not None:
            d = s._read(design, design["sha256"])
            _check(
                start <= d["frozen_ns"] <= h._now().value
                and s.dg(d) == s.dg(s._terms(d["frozen_ns"], **terms)),
                "FOREIGN_DESIGN",
            )
            if booking is None:
                _check(previous is None, "CONFIRMATION_LOST")
                if h._now().value < deadline:
                    s._guard(w._veto)
                    reply = deepcopy(self.attest(deepcopy(design)))
                    w._guard(terms["revision"])
                    booking = deepcopy(self.lookup(opening))
                    w._guard(terms["revision"])
                    if reply is not None:
                        _check(booking is not None and s.dg(reply) == s.dg(booking), "ATTESTATION")
            _check(s.read_v1(draft) == design, "DESIGN_CHANGED")
            if booking is not None:
                confirmed = self._confirm(design, baseline, readers, booking, previous is not None)
        w._guard(terms["revision"])
        if confirmed is not None:
            outcome = cycle._result("BOOKED", open_ns=opening, due=d["due"], **confirmed)
        elif h._now().value >= deadline:
            outcome = cycle._result(
                "MISSED",
                open_ns=opening,
                deadline_ns=deadline,
                design_pin=design["sha256"] if design else None,
            )
        else:
            return cycle._result(
                "WAIT_CALENDAR", open_ns=opening, wake_ns=deadline, design_pin=design["sha256"]
            )
        s.publish_v1(result, outcome)
        _check(s.read_v1(result) == outcome, "RESULT")
        return outcome

    def plan(self, series, *, trusted, opening=None):
        """One locked pass over the bounded series. Never derive new days from a prior result."""
        w = self.worker
        _check(type(w.readers.episode) is cycle.ScheduledPublic, "PUBLIC_READER")
        plan = s.read(series, trusted)
        windows = _selected(plan, opening)
        readers = replace(w.readers, veto=w._veto)
        with s.offline_copy(w.receiver, w.learning):
            w._guard(plan["revision"])
            lock = h._safe(w.receiver, "s4-planning.lock")
            with service.intake.exclusive_v1(lock):
                index = h._safe(w.receiver, "s4-planning/series.json")
                binding = dict(series=trusted, receiver=str(w.receiver), learning=str(w.learning))
                s.publish_v1(index, binding)
                _check(s.read_v1(index) == binding, "SERIES_CHANGED")
                days, wakes = [], []
                for start, terms in windows:
                    if h._now().value < start:
                        wakes.append(start)
                        break
                    w._guard(plan["revision"])
                    row = self._day(start, terms, plan["baseline"], readers)
                    days.append(row)
                    if "wake_ns" in row:
                        wakes.append(row["wake_ns"])
                w._guard(plan["revision"])
                return cycle._result(
                    "PLANNING" if wakes else "PLANNING_ENDED",
                    days=days,
                    wake_ns=min(wakes, default=None),
                    series=trusted,
                )

    def drive(self, series, *, trusted, event):
        """Wait outside the planner lease. A notification never substitutes for confirmation."""
        while True:
            event.clear()
            state = self.plan(series, trusted=trusted)
            if state["wake_ns"] is None:
                return state
            before = h._now().value
            wake = min(state["wake_ns"], before + s.MIN)
            if wake <= before:
                continue
            _check(self.worker._veto() is False, "VETO")
            notified = event.wait((wake - before) / cycle.NS)
            _check(self.worker._veto() is False, "VETO")
            after = h._now().value
            _check(after > before, "NONADVANCING_CLOCK")
            _check(notified is True or (notified is False and after >= wake), "EARLY_WAKE")
