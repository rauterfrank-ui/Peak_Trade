"""One standalone Paper session. A verified opening anchors its two-hour clock."""

import math
import re

SEARCH = 3600
MEASURE = 7200
MAXIMUM = SEARCH + MEASURE
KEY = "independent_booking_clock_v1"


def check(ok):
    if not ok:
        raise ValueError("PAPER_BOOKING_CLOCK_BINDING")


def binding(name, revision, lane):
    check(
        lane in ("LANE_2", "LANE_5")
        and re.fullmatch(r"[a-f0-9]{40}", revision)
        and re.fullmatch(r"pt-s" + lane[-1] + "-" + revision[:9] + r"-[a-f0-9]{12}", name)
    )
    return dict(session=name, revision=revision, lane=lane, search=SEARCH, authority="NONE")


def limit(window, name, revision, lane, opening=None):
    """Callers must authenticate the receipt before extending past search."""
    start = window["started_at"]
    check(
        type(start) in (float, int)
        and math.isfinite(start)
        and start > 0
        and type(window["duration_seconds"]) is int
        and window["duration_seconds"] == MEASURE
        and window[KEY] == binding(name, revision, lane)
    )
    if opening is None:
        return start + SEARCH
    at = opening["fill"]["event_time_unix"]
    check(
        opening["status"] == "FIRST_FILL_BOOKED"
        and opening["lane_id"] == lane
        and opening["authority"] == "NONE"
        and opening["orders_sent"] == opening["permits_created"] == 0
        and type(at) in (float, int)
        and start <= at < start + SEARCH
    )
    return at + MEASURE


def check_end(window, session, revision, lane, close, start, end, opening):
    hard = limit(window, session, revision, lane, opening)
    check(
        close["status"]
        == ("WINDOW_ENDED_OCCUPIED" if opening else "WINDOW_ENDED_BEFORE_FIRST_FILL")
    )
    if opening is None:
        check(start is None and end is None and close["last_booking"] is None)
    else:
        check(
            start["started_at"] == opening["fill"]["event_time_unix"]
            and end["hard_end"] == hard
            and end["ended_at"] >= hard
            and end["status"] == "DATA_AUDIT_REQUIRED"
            and 0 < end["elapsed"] <= MEASURE
            and end["authority"] == "NONE"
        )
    return hard
