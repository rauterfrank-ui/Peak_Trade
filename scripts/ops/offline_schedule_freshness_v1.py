"""One precommitted 08c capture. Validate rejected public pages again on cold read."""

from decimal import Decimal
import time

from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    strict_json_v1,
)
from src.experiments.double_play_comparison_lock_v1 import pin, stamp
from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)

MS = 1_000_000
PRICE_NS = PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS * 1_000_000_000
MIN = 60_000 * MS
STREAM = "books-index-v1"
INDEPENDENT_STREAM = "books-index-v2"
BOOK_FIRST = "books-index-v3"
SPLIT_STREAMS = (INDEPENDENT_STREAM, BOOK_FIRST)
WINDOWS = "s4.schedule.gaps.windows.v1"
SERIES = {"book", "index", "mark"}
CURRENT = SERIES | {"ticker", "oi", "funding"}
# Source names describe the requested observation, never a field of an answer.
# Venue identity is a hard prerequisite and cannot be retried for freshness.
RETRY_SOURCES = frozenset(
    CURRENT
    | {"settled", "marks", "candles"}
    | {"window_ohlcv", "window_mark", "window_index", "window_funding"}
    | {"calendar_current", "calendar_previous", "anchor_current", "anchor_settled"}
)


def require(ok, reason):
    if not ok:
        raise ValueError("S4_SCHEDULE_FRESH_" + reason)


def retry_intervals(rule):
    """Expand legacy scalar only in memory. Never complete a partial table."""
    require(type(rule) is dict and "retry_ns" in rule, "RETRY")
    value = rule["retry_ns"]
    if type(value) is dict:
        require(value.keys() == RETRY_SOURCES, "RETRY_SOURCES")
        require(all(stamp(v) and v < MIN for v in value.values()), "RETRY")
        return value.copy()
    require(stamp(value) and value < MIN, "RETRY")
    return dict.fromkeys(RETRY_SOURCES, value)


def validate(policy):
    if "freshness" not in policy:
        return
    rule = policy["freshness"]
    require(
        type(rule) is dict
        and set(rule) - {"xperp_source", "gap_fit"} == {"age_ns", "gap_ns", "retry_ns", "attempts"}
        and rule.get("xperp_source", STREAM) in (STREAM, *SPLIT_STREAMS)
        and type(rule["age_ns"]) is dict
        and set(rule["age_ns"]) == CURRENT
        and type(rule["gap_ns"]) is dict
        and set(rule["gap_ns"]) == SERIES
        and stamp(rule["attempts"])
        and rule["attempts"] > 1,
        "POLICY",
    )
    intervals = retry_intervals(rule)
    for k, age in rule["age_ns"].items():
        require(stamp(age) and (k == "funding" or age <= policy["max_age_ns"]), "AGE")
    for k, gap in rule["gap_ns"].items():
        require(
            stamp(gap)
            and gap <= min(policy["max_gap_ns"], rule["age_ns"][k])
            and policy["spacing_ns"] * (policy["samples"] - 1) < rule["age_ns"][k],
            "GAP",
        )
    require(policy["spacing_ns"] < rule["gap_ns"]["book"], "BOOK")
    if "gap_fit" in rule:
        fit = rule["gap_fit"]
        require(
            type(fit) is dict
            and set(fit) - {"windows"}
            == {"floor_ns", "step_ns", "by_native", "frozen_ns", "training"}
            and stamp(fit["frozen_ns"])
            and pin(fit["training"])
            and stamp(fit["floor_ns"])
            and stamp(fit["step_ns"])
            and fit["step_ns"] <= min(rule["gap_ns"].values())
            and type(fit["by_native"]) is dict
            and fit["by_native"],
            "FIT",
        )
        if "windows" in fit:
            windows = fit["windows"]
            require(
                type(windows) is dict
                and set(windows) == {"method", "count", "evidence"}
                and windows["method"] == WINDOWS
                and stamp(windows["count"])
                and windows["count"] >= 2
                and pin(windows["evidence"]),
                "FIT_WINDOWS",
            )
        for native, values in fit["by_native"].items():
            require(
                type(native) is str
                and native
                and native.strip() == native
                and type(values) is dict
                and values.keys() == SERIES
                and all(
                    stamp(v) and fit["floor_ns"] <= v <= rule["gap_ns"][k]
                    for k, v in values.items()
                )
                and policy["spacing_ns"] < values["book"],
                "FIT",
            )
    return intervals


def age(policy, role):
    return policy["freshness"]["age_ns"][role] if "freshness" in policy else policy["max_age_ns"]


def gap(policy, role, native=None):
    if "freshness" not in policy:
        return policy["max_gap_ns"]
    rule = policy["freshness"]
    if "gap_fit" not in rule:
        return rule["gap_ns"][role]
    table = rule["gap_fit"]["by_native"]
    require(type(native) is str and native in table, "FIT_NATIVE")
    return table[native][role]


def pause(until, stop, guard, clock):
    guard()
    now = clock()
    require(max(until, now) < stop, "DEADLINE")
    if now < until:
        time.sleep((until - now) / 1_000_000_000)
    guard()
    require(until <= clock() < stop, "DEADLINE")


def rows(body):
    doc = strict_json_v1(body.encode("utf8"))
    require(doc["code"] == "0" and type(doc["data"]) is list, "BODY")
    return doc["data"]


def candle_pending(data, close, count, width):
    """Only the newest requested bar may still be missing or unfinished."""
    require(0 < len(data) <= count, "LENGTH")
    latest = close // MS - 60_000
    missing = data[0][0] == str(latest - 60_000)
    for i, row in enumerate(data):
        require(
            type(row) is list
            and len(row) == width
            and row[0] == str(latest - (i + missing) * 60_000)
            and (row[-1] == "1" or (i == 0 and not missing and row[-1] == "0")),
            "GRID",
        )
    return missing or data[0][-1] == "0"


def funding_point(page):
    [row] = rows(page["body"])
    return [int(row["ts"]) * MS, row]


def prior_funding(raw):
    [page] = [p for p in raw["pages"] if p["role"] == "funding"]
    return funding_point(page)


def _identity(row, native, kind):
    require(row["instId"] == native and row["instType"] == kind, "IDENTITY")


def _stamp(value):
    require(
        type(value) is str and len(value) == 13 and value.isascii() and value.isdecimal(), "TIME"
    )
    return int(value) * MS


class Gap(ValueError):
    """Preserve the first disqualifying public page without accepting it."""

    def __init__(self, reason, page, distance, limit):
        super().__init__("S4_SCHEDULE_FRESH_" + reason)
        self.page = page
        self.distance = distance
        self.limit = limit
        self.partial = None


def page_fields(policy, role, query):
    fields = {"role", "path", "query", "sent", "received", "body"}
    if (
        role == "index"
        and query.get("channel") == "index-tickers"
        and policy.get("freshness", {}).get("xperp_source") in SPLIT_STREAMS
    ):
        fields.add("wire_ns")
    return fields


class Capture:
    """Same first-usable-page rule at acquisition and replay. No sample restarts."""

    def __init__(self, case, policy, start, previous=None):
        self.intervals = validate(policy)
        self.policy = policy
        self.rule = policy["freshness"]
        native = case["day"].get("window", {}).get("native")
        self.gaps = {key: gap(policy, key, native) for key in SERIES}
        self.close = start // MIN * MIN
        self.due = case["day"]["opening_ns"]
        self.stop = min(self.close + MIN, self.due)
        if "at" in case:
            self.stop = min(self.stop, case["at"] * 1_000_000_000)
        if "point" in case:
            self.stop = min(self.stop, case["requested_ns"] + MIN)
        require(case["requested_ns"] <= start < self.stop, "START")
        self.last = start
        self.previous = previous
        self.events = {}
        self.sequence = None
        self.book_sent = None
        self.last_mark = None
        self.count = 0

    @property
    def independent_stream(self):
        return self.rule.get("xperp_source") in SPLIT_STREAMS

    def deadline(self, role):
        stop = self.stop
        if self.last_mark is not None:
            stop = min(stop, self.last_mark + self.gaps["mark"] + 1)
        if role == "mark":
            stop = min(stop, self.events["index"] + PRICE_NS + 1)
        return stop

    def earliest(self, role):
        t = self.last + (self.intervals[role] if self.count else 0)
        if role == "book" and self.book_sent is not None:
            t = max(t, self.book_sent + self.policy["spacing_ns"])
        return t

    def inspect(self, page, request):
        role, path, query = request
        sent, received = page["sent"], page["received"]
        fields = page_fields(self.policy, role, query)
        require(
            set(page) == fields
            and (page["role"], page["path"], page["query"]) == request
            and stamp(sent)
            and stamp(received)
            and self.earliest(role) <= sent <= received < self.deadline(role),
            "PAGE",
        )
        self.last = received
        self.count += 1
        data = rows(page["body"])
        pending = False
        if role in ("candles", "marks"):
            pending = candle_pending(
                data, self.close, int(query["limit"]), 9 if role == "candles" else 6
            )
        elif role == "venue":
            [row] = data
            _identity(row, query["instId"], query["instType"])
            self.kind = row["instType"]
        elif role == "settled" and not data:
            pending = True
        elif role == "settled":
            [row] = data
            _identity(row, query["instId"], self.kind)
            self.settled = _stamp(row["fundingTime"])
            require(self.settled <= received, "SETTLED")
            if self.previous is not None:
                _, old = self.previous
                _identity(old, query["instId"], self.kind)
                old_due = _stamp(old["fundingTime"])
                require(old_due <= self.due, "ROLLBACK")
                if old_due == self.due:
                    expected = _stamp(old["prevFundingTime"])
                    require(self.settled <= expected, "REVISION")
                    pending = self.settled < expected
                else:
                    pending = self.settled < old_due
        else:
            [row] = data
            if role == "book":
                require(
                    row.get("instId", query["instId"]) == query["instId"] and stamp(row["seqId"]),
                    "BOOK",
                )
                self.book_sent = sent
                if self.sequence is not None:
                    require(row["seqId"] >= self.sequence, "SEQUENCE")
                    pending = row["seqId"] == self.sequence
            elif role == "index":
                require(row["instId"] == query["instId"], "INDEX")
            else:
                _identity(row, query["instId"], self.kind)
            event = _stamp(row["ts"])
            require(event <= received, "FUTURE")
            if "wire_ns" in fields:
                known = page["wire_ns"]
                require(
                    stamp(known) and event <= known <= received == max(sent, known), "INDEX_WIRE"
                )
            if role in ("index", "mark"):
                pending |= received - event > PRICE_NS
            if role == "funding":
                require(
                    row["method"] == "current_period"
                    and _stamp(row["prevFundingTime"]) == self.settled <= event < self.due
                    and _stamp(row["fundingTime"]) == self.due < _stamp(row["nextFundingTime"])
                    and Decimal(row["minFundingRate"])
                    <= Decimal(row["fundingRate"])
                    <= Decimal(row["maxFundingRate"]),
                    "FUNDING",
                )
                if self.previous is not None:
                    when, old = self.previous
                    _identity(old, query["instId"], self.kind)
                    require(when != event or old == row, "REVISION")
                    pending = event < when
            prior = self.events.get(role)
            if prior is not None:
                if event > prior + self.gaps[role]:
                    raise Gap("GAP", page, event - prior, self.gaps[role])
                pending |= event <= prior
            if role == "mark":
                pending |= event < self.close
                if self.last_mark is not None:
                    if received - self.last_mark > self.gaps[role]:
                        raise Gap("MARK_GAP", page, received - self.last_mark, self.gaps[role])
            pending |= received - event > age(self.policy, role)
            if not pending:
                self.events[role] = event
                self.stop = min(self.stop, event + age(self.policy, role) + 1)
                if role == "book":
                    self.sequence = row["seqId"]
                if role == "mark":
                    self.last_mark = received
        if pending:
            require(self.count < self.rule["attempts"], "EXHAUSTED")
            require(self.earliest(role) < self.deadline(role), "DEADLINE")
        else:
            self.count = 0
        return not pending


def replay(case, policy, raw, requests, previous=None, *, stream=None):
    state = Capture(case, policy, raw["start"], previous)
    rejected = raw["rejected"]
    require(type(rejected) is list, "TRACE")
    i = 0
    for pos, (page, request) in enumerate(zip(raw["pages"], requests, strict=True)):
        while i < len(rejected) and rejected[i]["position"] == pos:
            entry = rejected[i]
            if stream is not None:
                stream.verify(entry["page"], request, state.deadline(request[0]), state)
            require(
                set(entry) == {"position", "page"}
                and type(entry["position"]) is int
                and not state.inspect(entry["page"], request),
                "FIRST",
            )
            i += 1
        if stream is not None:
            stream.verify(page, request, state.deadline(request[0]), state)
        require(state.inspect(page, request), "PENDING")
    require(i == len(rejected) and (stream is None or not stream.tape), "TRACE")
