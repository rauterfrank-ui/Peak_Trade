"""One independent Shadow observation: bounded search, then two hours from booking."""

from dataclasses import dataclass
from math import isfinite
import os
import re

SEARCH = 3600
MEASURE = 7200
MAXIMUM = SEARCH + MEASURE


def scope(session):
    return (
        isinstance(session, str)
        and re.fullmatch(r"pt-s[14]-[a-f0-9]{9}-[a-f0-9]{12}", session) is not None
    )


def requested(session):
    from src.ops.opening_funding_ws_v1 import independent_session

    return (
        scope(session)
        and independent_session(session)
        and os.environ.get("PT_INDEPENDENT_SHADOW_MODEL_SESSION") == session
    )


def planned(session):
    return MAXIMUM if requested(session) else MEASURE


@dataclass
class ShadowClock:
    session: str
    lane: str
    start: float
    mono: float
    booking: dict | None = None

    @property
    def deadline(self):
        return self.start + SEARCH if self.booking is None else self.booking["at"] + MEASURE

    def open(self, now, mono):
        at, origin, limit = (
            (self.start, self.mono, SEARCH)
            if self.booking is None
            else (self.booking["at"], self.booking["mono"], MEASURE)
        )
        return at <= now < at + limit and 0 <= mono - origin < limit and now < self.start + MAXIMUM

    def confirm(self, cycle, now, mono):
        if self.booking is not None:
            return
        purchase = cycle["ranked_shadow_first_purchase"]
        fill = cycle["fill"]
        measurement = purchase["measured_shadow"]
        if not (
            self.open(now, mono)
            and purchase["status"] == "FILLED"
            and purchase["session_id"] == self.session
            and purchase["lane_id"] == self.lane
            and purchase["fill_id"] == fill["fill_id"]
            and measurement["consumed"]
            and measurement["prediction"]["choice"] == "ENTER"
            and measurement["prediction"]["side"] == fill["side"]
        ):
            raise ValueError("SHADOW_FIRST_BOOKING_NOT_PROVEN")
        self.booking = dict(
            session=self.session,
            lane=self.lane,
            fill=fill["fill_id"],
            at=now,
            mono=mono,
            decision=measurement["consumed"],
            authority="NONE",
        )

    def finish(self, now, mono):
        if not all(map(isfinite, (now, mono))) or now < self.start or mono < self.mono:
            raise ValueError("SHADOW_MEASUREMENT_CLOCK")
        elapsed = (
            0
            if self.booking is None
            else min(now - self.booking["at"], mono - self.booking["mono"], MEASURE)
        )
        status = "INCOMPLETE"
        if self.booking is None and min(now - self.start, mono - self.mono) >= SEARCH:
            status = "SEARCH_ENDED_NO_FILL"
        elif self.booking is not None and elapsed >= MEASURE:
            status = "TWO_HOURS_FROM_FILL"
        return dict(
            session=self.session,
            lane=self.lane,
            search_started=self.start,
            deadline=self.deadline,
            first_booking=self.booking,
            elapsed=elapsed,
            status=status,
            authority="NONE",
        )
