"""An inert prior calendar. Only a separate protected rule may approve its digest."""

from scripts.ops import offline_schedule_funding_v2 as funding
from scripts.ops import offline_schedule_capacity_v1 as capacity
from scripts.ops import offline_schedule_storage_v1 as storage

s, check = storage.s, storage.check
VERSION = "s4.schedule.calendar.v1"
LIMITS = (
    "start_reserve_ns",
    "shutdown_ns",
    "stop_reserve_ns",
    "archive_reserve_ns",
    "calendar_end_ns",
)
COSTS = ("primary_bytes", "witness_bytes", "overhead_ns", "replay_ns")


def units(values, lower):
    check(
        set(values) == {"bytes", *COSTS}
        and set(values["bytes"]) == set(storage.BOUNDS)
        and all(
            type(v) is int and v >= lower
            for v in [*values["bytes"].values(), *(values[k] for k in COSTS)]
        ),
        "SUPPLIER_UNITS",
    )


def propose(
    *,
    cycle,
    generation,
    revision,
    known_ns,
    start_ns,
    days,
    occupied,
    limits,
    ceiling,
    reserve,
    volumes,
):
    """Prepare before custody exists. No paths, derived grant hash or issue rights."""
    body = dict(
        schema=VERSION,
        authority="NONE",
        cycle=cycle,
        generation=generation,
        revision=revision,
        known_ns=known_ns,
        start_ns=start_ns,
        days=days,
        occupied=occupied,
        limits=limits,
        ceiling=ceiling,
        reserve=reserve,
        volumes=volumes,
    )
    units(ceiling, 1)
    units(reserve, 0)
    check(
        all(reserve[k] < ceiling[k] for k in COSTS)
        and all(reserve["bytes"][k] < ceiling["bytes"][k] for k in storage.BOUNDS),
        "CALENDAR_RESERVE",
    )
    capacity.resources(occupied, ceiling["overhead_ns"], ceiling["replay_ns"])
    check(
        s.pin(cycle)
        and s.stamp(generation)
        and s.stamp(known_ns)
        and s.stamp(start_ns)
        and set(limits) == set(LIMITS)
        and all(s.stamp(x) for x in limits.values())
        and known_ns + limits["start_reserve_ns"] <= start_ns
        and limits["shutdown_ns"] + limits["stop_reserve_ns"] + limits["archive_reserve_ns"]
        <= limits["calendar_end_ns"]
        and volumes
        and all(k.isdecimal() and s.stamp(v) for k, v in volumes.items())
        and type(days) is list
        and len(days) >= 2,
        "CONTROL_CALENDAR",
    )
    previous = None
    for row in days:
        check(
            set(row)
            == {
                "open_ns",
                "start_ns",
                "development_ns",
                "first_close_ns",
                "second_close_ns",
                "observation_start_ns",
                "observation_end_ns",
                "search_ns",
                "slot",
                "universe",
                "journal_lead_ns",
            }
            and all(s.stamp(v) for k, v in row.items() if k != "universe")
            and s.pin(row["universe"])
            and row["slot"] <= 5,
            "CALENDAR_DAY",
        )
        opening, first, second, begin, end = (
            row[k]
            for k in (
                "open_ns",
                "first_close_ns",
                "second_close_ns",
                "observation_start_ns",
                "observation_end_ns",
            )
        )
        # The opening of the booking window is not the final preview deadline.
        latest = ((row["development_ns"] - 1) // funding.NS) * funding.NS - 1
        check(
            opening % s.DAY == 0
            and row["start_ns"] <= latest < row["development_ns"] < opening
            and start_ns < latest
            and begin % s.MIN == first % s.MIN == second % s.MIN == 0
            and end == begin + 959 * s.MIN
            and begin - s.MIN - row["journal_lead_ns"] > funding.role_floor(opening)[2]
            and end < first
            and opening + s.DAY + s.master.CRON * 10**9 < first - s.MIN
            and first + 360 * s.MIN < row["search_ns"] < second - s.MIN
            and second + 360 * s.MIN < limits["shutdown_ns"],
            "CALENDAR_WINDOW",
        )
        if previous:
            check(
                all(
                    row[k] == previous[k] + s.DAY for k in ("open_ns", "development_ns", "start_ns")
                )
                and previous["first_close_ns"] == begin
                and previous["second_close_ns"] + 359 * s.MIN <= end,
                "CALENDAR_SEQUENCE",
            )
        previous = row
    return s.sealed(body)


def confirm(grant, trusted):
    check(
        type(trusted) is str
        and s.pin(trusted)
        and grant.get("calendar", {}).get("sha256") == trusted,
        "CONTROL_CALENDAR",
    )
    body = s.read(grant["calendar"], trusted)
    check(
        body["cycle"] == grant["binding"]["cycle"]
        and body["revision"] == grant["revision"]
        and body["generation"] == grant["generation"]
        and body["known_ns"]
        < grant["known_ns"]
        <= body["start_ns"] - body["limits"]["start_reserve_ns"]
        and body["limits"]["calendar_end_ns"] == grant["until_ns"] - grant["timeout_ns"],
        "CONTROL_CALENDAR",
    )
    fields = {k: v for k, v in body.items() if k not in ("schema", "authority")}
    check(propose(**fields)["sha256"] == trusted, "CONTROL_CALENDAR")
    return body


def bound(grant):
    # The enclosing grant must already have been read against its external pin.
    return confirm(grant, grant.get("calendar", {}).get("sha256"))


def match(order, grant, at, limits=None):
    approved = bound(grant)
    plan = order["plan"]["body"]
    openings = [row["open_ns"] for row in approved["days"]]
    check(
        [row.get("open_ns") for row in order["calendar"]["days"]] == openings
        and len(order["entries"]) == len(openings)
        and set(order["terms"]) == {str(n) for n in openings},
        "CALENDAR_MISMATCH",
    )
    actual = []
    for row, item in zip(order["calendar"]["days"], order["entries"], strict=True):
        day = str(row["open_ns"])
        terms = order["terms"][day]
        check(row["original"] is True, "CALENDAR_ORIGINAL")
        actual.append(
            dict(
                {k: v for k, v in row.items() if k not in ("latest_preview_ns", "original")},
                journal_lead_ns=item["draft"]["journal"]["lead_ns"],
                universe=s.dg(sorted(item["universe"])),
                slot=terms["series"]["days"][0]["slot"],
                search_ns=at(terms["windows"][day]["search_at"]),
            )
        )
    check(
        order["revision"] == approved["revision"]
        and s.dg(actual) == s.dg(approved["days"])
        and all(s.dg(plan[k]) == s.dg(approved[k]) for k in ("occupied", "start_ns")),
        "CALENDAR_MISMATCH",
    )
    if limits is not None:
        check(s.dg({k: limits[k] for k in LIMITS}) == s.dg(approved["limits"]), "CALENDAR_LIMITS")
    ticket = s.read(plan["storage"], plan["storage"]["sha256"])
    profile = ticket["profile"]
    custody = profile["custody"]
    ceiling = approved["ceiling"]
    check(
        all(profile["bytes"][k] <= ceiling["bytes"][k] for k in storage.BOUNDS)
        and all((custody if k.endswith("_bytes") else plan)[k] <= ceiling[k] for k in COSTS),
        "CALENDAR_CAPACITY",
    )
    amounts = ticket["volumes"].copy()
    claim = custody["progress"]
    dev = str(claim["budget"][1])
    amounts[dev] = amounts.get(dev, 0) + claim["bytes"]
    check(
        set(amounts) == set(approved["volumes"])
        and all(n <= approved["volumes"][k] for k, n in amounts.items()),
        "CALENDAR_VOLUME",
    )
