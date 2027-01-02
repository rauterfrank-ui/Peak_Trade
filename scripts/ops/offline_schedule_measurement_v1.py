"""Passive measurements over dedicated, independently identified offline specimens."""

from copy import deepcopy
import os
from pathlib import Path
import stat
import time

from scripts.ops import offline_schedule_admission_v1 as admission

s, check, storage = admission.s, admission.check, admission.storage
VERSION = "s4.schedule.measurement.v1"
SIZES = (*storage.BOUNDS, "primary_bytes", "witness_bytes")
TIMES = ("overhead_ns", "replay_ns")


def _inventory(roots, guard):
    check(set(roots) == set(SIZES), "METER_COVERAGE")
    seen = set()
    rows = {}

    def scan(path, dev):
        guard()
        before = path.lstat()
        identity = before.st_dev, before.st_ino
        check(
            identity not in seen
            and before.st_dev == dev
            and before.st_uid == os.getuid()
            and not stat.S_ISLNK(before.st_mode),
            "METER_ALIAS",
        )
        seen.add(identity)
        size = before.st_blocks * 512
        data = 0
        parts = []
        if stat.S_ISDIR(before.st_mode):
            for entry in sorted(path.iterdir()):
                child = scan(entry, dev)
                size += child["bytes"]
                data += child["data"]
                parts.append(child["identity"])
        else:
            check(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "METER_FILE")
            data = before.st_size
            size = max(data, size)
        check(path.lstat().st_ctime_ns == before.st_ctime_ns, "METER_CHANGED")
        return dict(
            bytes=size, data=data, identity=s.dg([str(path), identity, before.st_ctime_ns, parts])
        )

    for key in SIZES:
        name, dev, _ = roots[key]
        check(storage._identity(name) == roots[key], "METER_ROOT")
        rows[key] = scan(Path(name), dev)
        check(rows[key]["data"] > 0, "METER_EMPTY")
    return rows


def capture(*, scope, day, roots, expected, readers, veto):
    """One day of unit specimens plus both whole-commission archives. Never create a sample tree."""

    def guard():
        check(veto() is False, "METER_VETO")

    guard()
    check(
        s.pin(scope)
        and s.stamp(day)
        and day % s.DAY == 0
        and set(readers) == set(expected) == set(TIMES)
        and all(s.pin(x) for x in expected.values()),
        "METER_INPUT",
    )
    roots, expected, readers = deepcopy(roots), dict(expected), dict(readers)
    started = time.time_ns()
    rows = _inventory(roots, guard)
    durations = {}
    for key in TIMES:
        guard()
        begin = time.monotonic_ns()
        receipt = readers[key]()
        elapsed = time.monotonic_ns() - begin
        guard()
        check(s.stamp(elapsed) and s.dg(receipt) == expected[key], "METER_READBACK")
        durations[key] = elapsed
    check(_inventory(roots, guard) == rows, "METER_CHANGED")
    guard()
    known = time.time_ns()
    check(known >= started + sum(durations.values()), "METER_CLOCK")
    return s.sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            scope=scope,
            day=day,
            started_ns=started,
            known_ns=known,
            inventory=rows,
            readbacks=expected,
            durations=durations,
        )
    )


def observations(samples, approved, scope, cutoff, grant):
    """Reconstruct each sample from original registered receipts, never from supplied peaks."""
    return sample_rows(samples, approved["days"], scope, cutoff, grant["known_ns"])


def sample_rows(samples, calendar_days, scope, cutoff, opened_ns):
    """Read measurements after either a real grant or an isolated meter opening."""
    days = {r["open_ns"] for r in calendar_days}
    covered = set()
    previous = opened_ns
    result = []
    for packet in samples:
        check(type(packet) is dict and "sha256" in packet, "METER_RECEIPT")
        row = s.read(packet, packet["sha256"])
        check(
            set(row)
            == {
                "schema",
                "authority",
                "scope",
                "day",
                "started_ns",
                "known_ns",
                "inventory",
                "readbacks",
                "durations",
            }
            and row["schema"] == VERSION
            and row["authority"] == "NONE"
            and row["scope"] == scope
            and s.stamp(row["day"])
            and row["day"] in days
            and set(row["inventory"]) == set(SIZES)
            and set(row["readbacks"]) == set(row["durations"]) == set(TIMES)
            and all(s.pin(x) for x in row["readbacks"].values())
            and all(s.stamp(x) for x in row["durations"].values())
            and s.stamp(row["started_ns"])
            and s.stamp(row["known_ns"])
            and previous <= row["started_ns"] <= row["known_ns"] - sum(row["durations"].values())
            and row["known_ns"] <= cutoff,
            "METER_RECEIPT",
        )
        previous = row["known_ns"]
        covered.add(row["day"])
        values = {}
        identities = set()
        for key, item in row["inventory"].items():
            check(
                set(item) == {"data", "bytes", "identity"}
                and s.pin(item["identity"])
                and item["identity"] not in identities
                and s.stamp(item["data"])
                and s.stamp(item["bytes"])
                and item["data"] <= item["bytes"],
                "METER_UNITS",
            )
            identities.add(item["identity"])
            values[key] = item["bytes"]
        observed = dict(
            primary_bytes=values.pop("primary_bytes"),
            witness_bytes=values.pop("witness_bytes"),
            bytes=values,
            **row["durations"],
        )
        result.append(dict(known_ns=previous, scope=scope, observed=observed))
    check(covered == days, "METER_DAYS")
    return result
