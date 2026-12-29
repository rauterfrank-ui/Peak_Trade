"""One event-driven offline day. No daemon, automatic permission, CLI or slot start."""

from copy import deepcopy

from src.learning import stunde_null_schedule_cycle_v1 as cycle

schedule = cycle.schedule


def _pending(result):
    if result["status"] == "NO_RETURN":
        return result["job"] in {"QUEUED", "PREPARING", "STARTING"}
    return result["status"] in {
        "WAIT_SIGNAL",
        "WAIT_PUBLIC",
        "WAIT_EPISODE",
        "WAIT_ROLES",
        "WAIT_JOURNAL",
        "O4_PENDING",
        "WAITING_FOR_EVALUATION",
        "WAIT_READBACK",
        "WAIT_REVIEW",
    }


def _follow(receiver, learning, appointment, readers, await_change, result):
    """Retry only on new evidence. Ignore no veto, halt, expiry or missing minute."""
    term = appointment["term"]
    schedule._check(schedule.pin(term), "TERM")
    while result is None or _pending(result):
        with schedule.offline_copy(receiver, learning):
            schedule._guard(readers.veto)
            path = cycle.h._safe(receiver, f"s4-calendar/{term}.json")
            schedule._check(cycle._appointment(path, readers) == appointment, "APPOINTMENT_CHANGED")
            if result is not None:
                # The event consumer wakes on a real update. No guessed timer or polling.
                before = cycle.h._now()
                changed = await_change(term, deepcopy(result))
                schedule._guard(readers.veto)
                if changed is not True:
                    return result
                schedule._check(cycle.h._now() > before, "NONADVANCING_CLOCK")
                schedule._check(
                    cycle._appointment(path, readers) == appointment, "APPOINTMENT_CHANGED"
                )
        previous = result
        result = cycle.run_cycle(receiver, learning, **appointment, readers=readers)
        if previous == result:
            return result
    return result


def follow_day(receiver, learning, *, terms, attest, await_signal, readers, await_change):
    """Open one calendar obligation, then consume return and review notifications."""
    appointment = {}

    def book(design):
        booking = deepcopy(attest(deepcopy(design)))
        if booking is not None:
            appointment.update(design=design, **booking)
        return booking

    result = cycle.run_day(
        receiver, learning, terms=terms, attest=book, await_signal=await_signal, readers=readers
    )
    return (
        _follow(receiver, learning, appointment, readers, await_change, result)
        if _pending(result)
        else result
    )


def resume_day(
    receiver, learning, *, term, design_pin, calendar_pin, baseline, readers, await_change
):
    """Reacquire independent pins. A directory cannot authorize its own replay."""
    with schedule.offline_copy(receiver, learning):
        appointment = read_booking(receiver, term, design_pin, calendar_pin, baseline, readers)
    return _follow(receiver, learning, appointment, readers, await_change, None)


def read_booking(receiver, term, design_pin, calendar_pin, baseline, readers):
    """Reopen an independently pinned appointment in the current copy."""
    schedule._check(schedule.pin(term), "TERM")
    intake = schedule._guard(readers.veto)
    schedule._check(intake._research_paths()[0] == receiver, "COPY_SCOPE")
    path = cycle.h._safe(receiver, f"s4-calendar/{term}.json")
    appointment = cycle._appointment(path, readers)
    keys = {
        "term": term,
        "design_pin": design_pin,
        "calendar_pin": calendar_pin,
        "baseline": baseline,
    }
    schedule._check(
        set(appointment) == {*keys, "calendar", "design"}
        and all(appointment[key] == value for key, value in keys.items()),
        "FOREIGN_APPOINTMENT",
    )
    schedule._read(appointment["design"], design_pin)
    schedule.read(appointment["calendar"], calendar_pin)
    return appointment
