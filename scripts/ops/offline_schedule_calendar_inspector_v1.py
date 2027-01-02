"""One-shot, read-only cross-check of a dormant five-day calendar on macOS.

Run with scripts/pt -I -S -B and a single JSON document on stdin. The planning
reference is root-owned. The supplied snapshot is a comparison, never a grant,
an independently registered roster, or evidence of exclusive use of a lane.
No imports from the planner, no daemon, no output usable as a calendar pin.
"""

import ctypes
from datetime import datetime, timedelta
import hashlib
import json
import os
import re
import stat
import sys
import time

MINUTE = 60_000_000_000
DAY = 1440 * MINUTE
MAX_AGE = 387_000_000_000
RULE = "/Library/Application Support/PeakTrade/assignments-v1/policy-v1.json"
PLANS = "/Library/Application Support/PeakTrade-Planungsnachweise"
LIMIT = 40 * 2**20


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _mapping(pairs):
    result = dict(pairs)
    _check(len(result) == len(pairs), "DUPLICATE")
    return result


def _parse(raw):
    _check(len(raw) <= LIMIT, "SIZE")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_mapping)


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _body(record):
    _check(type(record) is dict and set(record) == {"body", "sha256"}, "PACKET")
    _check(type(record["body"]) is dict and _digest(record["body"]) == record["sha256"], "DIGEST")
    return record["body"]


def _stamp(value):
    return type(value) is int and 0 < value < 2**63


def _read(path):
    before = os.lstat(path)
    _check(
        stat.S_ISREG(before.st_mode)
        and before.st_uid == before.st_gid == 0
        and before.st_nlink == 1
        and stat.S_IMODE(before.st_mode) == 0o444,
        "PROTECTION",
    )
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        _check(os.path.samestat(before, os.fstat(stream.fileno())), "REPLACED")
        raw = stream.read(LIMIT + 1)
        after = os.lstat(path)
        _check(
            os.path.samestat(before, after)
            and before.st_ctime_ns == after.st_ctime_ns
            and len(raw) == before.st_size <= LIMIT,
            "CHANGED",
        )
    return raw


def _reference(pin):
    _check(re.fullmatch("[0-9a-f]{64}", pin), "REFERENCE")
    for folder in (PLANS, os.path.dirname(RULE), os.path.dirname(os.path.dirname(RULE))):
        st = os.lstat(folder)
        _check(
            stat.S_ISDIR(st.st_mode)
            and st.st_uid == st.st_gid == 0
            and stat.S_IMODE(st.st_mode) == 0o711,
            "DIRECTORY",
        )
    rules = _read(RULE)
    policy = _body(_parse(rules))
    generation = policy["generation"]
    revision = policy["revision"]
    _check(_stamp(generation) and re.fullmatch("[0-9a-f]{40}", revision), "BINDING")
    path = f"{PLANS}/Generation-{generation}-{revision[:9]}-{pin[:12]}.json"
    raw = _read(path)
    _check(hashlib.sha256(raw).hexdigest() == pin, "REFERENCE")
    plan = _parse(raw)
    _check(
        plan["rule_file_sha256"] == hashlib.sha256(rules).hexdigest()
        and plan["assignment_sha256"] == policy["assignment_file_sha256"]
        and all(
            _digest(plan[k]) == _digest(policy[k])
            for k in ("generation", "cycle", "revision", "tree")
        )
        and policy["state"] == plan["state"] == "DORMANT"
        and policy["authority"] == plan["authority"] == plan["trigger"] == "NONE"
        and policy["live"] is policy["issuance"] is False
        and policy.get("calendar_pin") is None
        and len(policy["signing"]["routes"]) == 11
        and all(route["enabled"] is False for route in policy["signing"]["routes"].values())
        and plan["kind"] == "S4_OFFLINE_PLANNING_LIMITS"
        and plan["reference_only"] is True
        and all(
            plan[k] is False
            for k in ("activation", "issuance", "live", "calendar_confirmed", "measured")
        ),
        "BINDING",
    )
    return plan


def _days(plan, start, universe):
    """Reconstruct the five locked windows from the independent planning offsets."""
    _check(plan["days"] == 5 and plan["alignment"] == "UTC_MIDNIGHT", "PROFILE")
    first = start + plan["opening_after_ns"]
    observation = start + plan["observation_after_ns"]
    booking = first - plan["development_lead_ns"] - plan["booking_advance_ns"]
    _check(
        booking == start + plan["plan_after_ns"]
        and start < booking < first
        and observation == first + 2 * DAY,
        "ANCHOR",
    )
    result = []
    for offset in range(0, 5 * DAY, DAY):
        begin = observation + offset
        result.append(
            dict(
                open_ns=first + offset,
                start_ns=booking + offset,
                development_ns=first + offset - plan["development_lead_ns"],
                journal_lead_ns=2 * MINUTE,
                observation_start_ns=begin + MINUTE,
                observation_end_ns=begin + 960 * MINUTE,
                first_close_ns=begin + DAY + MINUTE,
                second_close_ns=begin + DAY + 481 * MINUTE,
                search_ns=begin + DAY + 420 * MINUTE,
                slot=3,
                universe=universe,
            )
        )
    last = result[-1]["second_close_ns"] + 359 * MINUTE
    _check(
        last + MINUTE == start + plan["last_exclusive_after_ns"]
        and last + MINUTE + plan["after_last_ns"] == start + plan["shutdown_after_ns"]
        and plan["shutdown_after_ns"] + plan["stop_reserve_ns"] + plan["archive_reserve_ns"]
        == plan["calendar_end_after_ns"],
        "END",
    )
    return result


def _capacity(plan):
    factors = plan["coefficients"]

    def units(key):
        row = dict(plan[key])
        sizes = row.pop("bytes")
        _check(not row.keys() & sizes.keys(), "UNITS")
        return {**sizes, **row}

    caps, reserves = units("ceiling"), units("reserve")
    _check(
        len(factors) == 40
        and set(caps) == set(reserves) == {*factors, "replay_ns", "overhead_ns"}
        and all(_stamp(f) for f in factors.values())
        and all(
            _stamp(caps[k]) and type(reserves[k]) is int and 0 <= reserves[k] < caps[k]
            for k in caps
        ),
        "UNITS",
    )
    gross = sum(factors[k] * caps[k] for k in factors)
    _check(
        len(plan["volumes"]) == 1
        and gross + plan["register_bytes"] + plan["unallocated_bytes"]
        == sum(plan["volumes"].values()),
        "VOLUME",
    )
    return gross


def _event(native, pair, known):
    def page(kind):
        item = pair[kind]
        wire = _parse(item["raw"].encode())
        _check(
            item["status"] == 200
            and wire["code"] == "0"
            and type(wire["data"]) is list
            and len(wire["data"]) == 1
            and wire["data"][0]["instId"] == native,
            "FUNDING_SOURCE",
        )
        _check(
            _stamp(item["sent_ns"])
            and _stamp(item["received_ns"])
            and item["sent_ns"] <= item["received_ns"] <= known,
            "FUNDING_CLOCK",
        )
        return wire["data"][0]

    current, previous = page("current"), page("previous")

    def ns(row, key):
        value = row[key]
        _check(re.fullmatch("[0-9]{13}", value), "FUNDING_UNIT")
        return int(value) * 1_000_000

    prior, at, event = ns(previous, "fundingTime"), ns(current, "fundingTime"), ns(current, "ts")
    _check(
        previous["instType"] == current["instType"]
        and current["method"] == "current_period"
        and prior == ns(current, "prevFundingTime")
        and prior <= event <= pair["current"]["received_ns"] <= pair["previous"]["sent_ns"]
        and prior <= pair["current"]["sent_ns"]
        and known < at < ns(current, "nextFundingTime"),
        "FUNDING_PAIR",
    )
    _check(0 <= known - event <= MAX_AGE, "FUNDING_AGE")
    return event


def _iso(ns):
    _check(ns % 1_000_000_000 == 0, "ALIGNMENT")
    return (datetime(1970, 1, 1) + timedelta(seconds=ns // 1_000_000_000)).isoformat() + "Z"


def _rosters(message, plan, days):
    request = message["request"]
    _check(_digest(request) == message["source"], "SOURCE")
    terms = request["terms"]
    cal = message["offer"]["body"]["calendar"]["body"]
    _check(
        _digest(terms)
        == _digest({k: v for k, v in cal.items() if k not in ("authority", "schema", "days")}),
        "TERMS",
    )
    schedule = request["calendar"]
    _check(
        schedule["lead_ns"] == plan["development_lead_ns"]
        and schedule["advance_ns"] == plan["booking_advance_ns"]
        and len(schedule["openings"]) == len(days),
        "SCHEDULE",
    )
    candidates = request["candidates"]
    _check(set(candidates) == {str(d["open_ns"]) for d in days}, "DAYS")
    for row, opening in zip(days, schedule["openings"], strict=True):
        _check(
            opening["open_ns"] == row["open_ns"]
            and opening["slot"] == row["slot"]
            and opening["draft"]["journal"]["lead_ns"] == row["journal_lead_ns"],
            "SLOT",
        )
        window = opening["draft"]["windows"][str(row["open_ns"])]
        _check(
            window["start"] == _iso(row["observation_start_ns"])
            and window["end"] == _iso(row["observation_end_ns"])
            and opening["window"]["first_close"] == _iso(row["first_close_ns"])
            and opening["window"]["second_close"] == _iso(row["second_close_ns"])
            and opening["window"]["search_at"] == _iso(row["search_ns"]),
            "WINDOW",
        )
        roster = candidates[str(row["open_ns"])]
        names = sorted(roster["eligible"])
        _check(
            len(names) == len(set(names)) == plan["options_per_day"]
            and _digest(names) == plan["reference_universe"],
            "UNIVERSE",
        )
        records = roster["contracts"]
        _check(sorted(item["native"] for item in records) == names, "CONTRACTS")
        events = {}
        for item in records:
            name = item["native"]
            calendar = item["option"]["calendar"]
            _check(
                calendar["native"] == name
                and calendar["policy"]["max_age_ns"] == MAX_AGE
                and calendar["known"] == calendar["policy"]["known"] == _iso(message["known_ns"]),
                "POLICY",
            )
            events[name] = _event(name, calendar["pair"], message["known_ns"])
        yield events


def _frozen(message, plan):
    # Compare exact source bytes with an entry in the protected evidence list.
    # A new calendar cannot enrol itself by computing a replacement digest.
    raw = message["frozen"].encode()
    _check(hashlib.sha256(raw).hexdigest() in plan["evidence"].values(), "NOT_ANCHORED")
    _check(_digest(_parse(raw)) == _digest(message["offer"]), "OFFER_CHANGED")


def inspect_model(message, plan, now, *, preflight=False):
    """Check internal consistency. A model can never provide its own missing originals."""
    _check(
        set(message)
        == {
            "offer",
            "source",
            "reference",
            "start_ns",
            "known_ns",
            "request",
            "frozen",
            "occupied",
        },
        "INPUT",
    )
    offer = _body(message["offer"])
    _check(
        set(offer) == {"schema", "authority", "status", "source", "calendar"}
        and offer["schema"] == "s4.schedule.operations.v1"
        and offer["status"] == "AWAITING_INDEPENDENT_CALENDAR"
        and offer["authority"] == "NONE"
        and re.fullmatch("[0-9a-f]{64}", message["source"])
        and offer["source"] == message["source"],
        "OFFER",
    )
    cal = _body(offer["calendar"])
    start, known = message["start_ns"], message["known_ns"]
    _check(
        _stamp(start)
        and start % DAY == 0
        and _stamp(known)
        and _stamp(now)
        and known <= now < start - plan["start_reserve_ns"],
        "TIME",
    )
    blocked = message["occupied"]
    _check(
        type(blocked) is list
        and all(
            type(pair) is list
            and len(pair) == 2
            and all(_stamp(x) for x in pair)
            and pair[0] < pair[1]
            for pair in blocked
        ),
        "OCCUPIED",
    )
    days = _days(plan, start, plan["reference_universe"])
    limits = {k: plan[k] for k in ("start_reserve_ns", "stop_reserve_ns", "archive_reserve_ns")}
    limits.update(
        shutdown_ns=start + plan["shutdown_after_ns"],
        calendar_end_ns=start + plan["calendar_end_after_ns"],
    )
    expected = {
        k: plan[k] for k in ("cycle", "generation", "revision", "volumes", "ceiling", "reserve")
    }
    expected.update(
        schema="s4.schedule.calendar.v1",
        authority="NONE",
        days=days,
        start_ns=start,
        known_ns=known,
        limits=limits,
        occupied=blocked,
    )
    _check(_digest(expected) == _digest(cal), "RECONSTRUCTION")
    if preflight:
        # Protected evidence specifies the calendar geometry and modeled occupancy.
        # Only the knowledge time and the separately bound public inputs may change.
        raw = message["frozen"].encode()
        _check(hashlib.sha256(raw).hexdigest() in plan["evidence"].values(), "NOT_ANCHORED")
        prior = _body(_parse(raw))
        _check(
            prior["authority"] == "NONE" and prior["status"] == "AWAITING_INDEPENDENT_CALENDAR",
            "PRIOR_OFFER",
        )
        frozen = _body(prior["calendar"])
        _check(
            frozen["known_ns"] < known and _digest(dict(frozen, known_ns=known)) == _digest(cal),
            "GRID_CHANGED",
        )
    else:
        _frozen(message, plan)
    snapshots = list(_rosters(message, plan, days))
    distinct = len({_digest(events) for events in snapshots})
    stale = max(sum(now - t > MAX_AGE for t in events.values()) for events in snapshots)
    missing = ["DAILY_ORIGINALS", "OCCUPANCY_ORIGINAL", "INDEPENDENT_RULE", "RESERVED_MEASUREMENT"]
    if distinct < len(days):
        missing.append("REUSED_SNAPSHOT")
    if stale:
        missing.append("STALE_SNAPSHOT")
    return dict(
        schema="s4.schedule.calendar.inspection.v1",
        authority="NONE",
        status="BLOCKED",
        model_consistent=True,
        missing=missing,
        days=len(days),
        instruments=plan["options_per_day"],
        snapshots=distinct,
        stale=stale,
        occupied_intervals=len(blocked),
        forecast_bytes=_capacity(plan),
        checked_ns=now,
        revision=plan["revision"],
    )


def offline_check(document, plan, now):
    """Certify only arithmetic and source age at cut. No admission or pin."""
    _check(
        set(document)
        == {"input", "catalogues", "batch", "observation", "scope", "templates", "captured"}
        and document["scope"] == "s4.preflight.v1",
        "SCOPE",
    )
    message = document["input"]
    _check(
        all(
            type(x) is str and re.fullmatch("[0-9a-f]{64}", x)
            for x in (document["batch"], document["observation"])
        ),
        "BINDING",
    )
    batch = document["templates"]
    captured = document["captured"]
    _check(
        _digest(batch) == document["batch"]
        and batch["catalogues"] == [_digest(x) for x in document["catalogues"]]
        and batch["schema"] == captured["schema"] == document["scope"]
        and captured["authority"] == batch["authority"] == "NONE"
        and captured["batch"] == document["batch"]
        and captured["reference"] == message["reference"]
        and batch["start_ns"] == message["start_ns"]
        and len(batch["templates"]) == 5
        and _stamp(captured["started_ns"])
        and _stamp(captured["finished_ns"])
        and captured["started_ns"] <= captured["finished_ns"] < message["known_ns"],
        "PRE_ORIGIN",
    )
    result = inspect_model(message, plan, now, preflight=True)
    days = message["offer"]["body"]["calendar"]["body"]["days"]
    rows = message["request"]["candidates"]
    cuts = []
    previous = 0
    _check(type(document["catalogues"]) is list and len(document["catalogues"]) == 5, "CATALOGUES")
    for template, day, catalogues in zip(
        batch["templates"], days, document["catalogues"], strict=True
    ):
        _check(type(catalogues) is list and len(catalogues) == 2, "CATALOGUES")
        instruments = {}
        for kind, c in zip(("SWAP", "FUTURES"), catalogues, strict=True):
            raw = c["raw"].encode()
            _check(
                c["url"] == "instruments?instType=" + kind
                and hashlib.sha256(raw).hexdigest() == c["sha256"]
                and _stamp(c["sent"])
                and _stamp(c["received"])
                and previous < c["sent"] <= c["received"] <= message["known_ns"],
                "CATALOGUE_TIME",
            )
            previous = c["received"]
            wire = _parse(raw)
            _check(wire["code"] == "0", "CATALOGUE")
            for item in wire["data"]:
                _check(item["instType"] == kind, "KIND")
                if (
                    item["state"] != "live"
                    or item["ctType"] != "linear"
                    or (kind == "FUTURES" and item["ruleType"] != "xperp")
                ):
                    continue
                name = item["instId"]
                _check(
                    name not in instruments
                    and (
                        kind == "SWAP"
                        or int(item["listTime"]) * 1_000_000 <= c["received"]
                        and int(item["expTime"]) * 1_000_000
                        > message["start_ns"] + plan["calendar_end_after_ns"]
                    ),
                    "CONTRACT",
                )
                instruments[name] = kind
        _check(_digest(sorted(instruments)) == day["universe"], "CATALOGUE_ROSTER")
        key = str(day["open_ns"])
        row = rows[key]
        _check(
            template["plan"]["series"]["first_open_ns"] == day["open_ns"]
            and template["policy"]["known"] == _iso(message["known_ns"])
            and template["policy"]["max_age_ns"] == MAX_AGE
            and previous < captured["started_ns"],
            "TEMPLATE",
        )
        pages = {}
        for record in row["contracts"]:
            name = record["native"]
            pair = record["option"]["calendar"]["pair"]
            pages[name] = pair
            option = template["plan"]["study"]["qualification"]["days"][key][name]
            _check(
                option["calendar"] is None
                and _digest(dict(record["option"], calendar=None)) == _digest(option)
                and _digest(record["option"]["calendar"]["policy"]) == _digest(template["policy"]),
                "OPTION",
            )
            _check(
                record["funding"]["native"] == name
                and record["funding"]["known"] == _iso(message["known_ns"])
                and _parse(pair["current"]["raw"].encode())["data"][0]["instType"]
                == instruments[name],
                "PRODUCT",
            )
            for k, history in (("current", False), ("previous", True)):
                page = pair[k]
                query = dict(instId=name)
                if history:
                    query["limit"] = "1"
                url = "/api/v5/public/funding-rate" + ("-history" if history else "")
                req = dict(method="GET", host="eea.okx.com", path=url, query=query)
                _check(
                    len(page["rejected"]) < plan["attempts"]
                    and all(
                        p["request"] == req
                        and captured["started_ns"]
                        <= p["sent_ns"]
                        <= p["received_ns"]
                        <= captured["finished_ns"]
                        for p in [*page["rejected"], page]
                    ),
                    "WIRE",
                )
        _check(_digest(dict(captured, pages=pages)) == document["observation"], "OBSERVATION")
        cuts.append(_digest([key, row, catalogues]))
    # One common observation can verify the conditional grid, never five actual market days.
    _check(result["snapshots"] == 1 and len(set(cuts)) == 5, "COMMON_CUT")
    result.update(
        schema="s4.preflight.check.v1",
        scope="ARITHMETIC_ONLY",
        input_sha256=_digest(document),
        day_checks=cuts,
        cut_ns=message["known_ns"],
        calendar_sha256=message["offer"]["body"]["calendar"]["sha256"],
    )
    return result


def _isolate():
    # Confine this process before it reads any input. No network, child process,
    # writable paths, project modules, account data or access to service keys.
    _check(
        sys.platform == "darwin"
        and sys.flags.isolated
        and sys.flags.no_site
        and sys.dont_write_bytecode
        and os.geteuid() != 0,
        "ISOLATION",
    )
    profile = f'(version 1)(deny default)(allow sysctl-read)(allow file-read* (literal "{RULE}") (subpath "{PLANS}"))'
    profile += '(allow file-read-metadata (literal "/Library/Application Support/PeakTrade") (literal "/Library/Application Support/PeakTrade/assignments-v1"))'
    lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
    error = ctypes.c_char_p()
    _check(lib.sandbox_init(profile.encode(), 0, ctypes.byref(error)) == 0, "ISOLATION")


def main():
    try:
        _isolate()
        message = _parse(sys.stdin.buffer.read(LIMIT + 1))
        document = message
        batch = document.get("scope") == "s4.preflight.v1"
        if batch:
            message = document["input"]
        plan = _reference(message["reference"])
        result = (
            offline_check(document, plan, time.time_ns())
            if batch
            else inspect_model(message, plan, time.time_ns())
        )
        _check(_reference(message["reference"]) == plan, "CHANGED")
        _check(
            result["checked_ns"] <= time.time_ns() < message["start_ns"] - plan["start_reserve_ns"],
            "TIME",
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RecursionError,
        OverflowError,
        AttributeError,
    ) as exc:
        reason = (
            str(exc)
            if type(exc) is ValueError and re.fullmatch("[A-Z_]{1,32}", str(exc))
            else "INPUT"
        )
        print(json.dumps(dict(authority="NONE", status="REJECTED", reason=reason)))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
