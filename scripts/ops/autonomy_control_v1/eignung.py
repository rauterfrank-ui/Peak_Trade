"""Operational admission above the historical measurement reader. Never grants authority."""

import hashlib
import os
from pathlib import Path
import platform

from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require
from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp
from src.experiments import double_play_study_measurement_v1 as measurement
from src.experiments import double_play_study_timing_v1 as timing
from src.experiments.double_play_study_frame_v4 import transport_ns

LEDGERS = ("ddo_ledger_v0.jsonl", "bridge_cycle_ledger.jsonl", "market_data_sequence.jsonl")
MODES = ("cold", "concurrent")


def environment(receiver):
    """Stable comparison with the intended receiver, independent of partner labels."""
    root = Path(receiver)
    require(root.resolve(strict=True) == root and root.is_dir(), "STUDY_TARGET_PATH")
    return digest(
        [platform.node(), platform.machine(), platform.system(), str(root), root.stat().st_dev]
    )


def inventory(root, *, workload=False):
    """Read a completed, dedicated benchmark archive including all three Shadow ledgers."""
    root = Path(root)
    require(root.resolve(strict=True) == root and root.is_dir(), "STUDY_ARCHIVE_PATH")

    def scan():
        rows = {}

        def fail(exc):
            raise exc

        for parent, folders, files in os.walk(root, onerror=fail):
            if workload and Path(parent) == root:
                # The closed bundle and its raw public inputs are disjoint trees.
                # Never credit unrelated siblings, caches or spare files toward load.
                folders[:] = [
                    f
                    for f in folders
                    if f in ("evidence", "swap-public-facts", "instrument-card-stream")
                ]
                files = []
            folder = Path(parent)
            require(not any((folder / name).is_symlink() for name in folders), "STUDY_ARCHIVE_PATH")
            for name in files:
                p = folder / name
                s = p.lstat()
                require(
                    p.is_file() and not p.is_symlink() and s.st_nlink == 1, "STUDY_ARCHIVE_PATH"
                )
                rows[p.relative_to(root).as_posix()] = (
                    s.st_dev,
                    s.st_ino,
                    s.st_size,
                    s.st_mtime_ns,
                    s.st_ctime_ns,
                )
        return rows

    prefix = "evidence/" if workload else ""
    before = scan()
    require(
        all(prefix + name in before and before[prefix + name][2] > 0 for name in LEDGERS),
        "STUDY_ARCHIVE_INCOMPLETE",
    )
    rows = {}
    for name in sorted(before):
        with (root / name).open("rb") as stream:
            h = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                h.update(chunk)
        rows[name] = [before[name][2], h.hexdigest()]
    require(scan() == before, "STUDY_ARCHIVE_CHANGED")
    partitions = {}
    if workload:
        partitions["evidence_bytes"] = sum(
            r[0] for name, r in rows.items() if name.startswith(prefix)
        )
    return dict(
        **partitions,
        content=digest(rows),
        bytes=sum(r[0] for r in rows.values()),
        largest=max(r[0] for r in rows.values()),
        ledgers={k: rows[prefix + k][0] for k in LEDGERS},
    )


def policy(cfg):
    value = cfg["operations"].get("qualification")
    require(
        isinstance(value, dict)
        and set(value)
        == {
            "environment",
            "archives",
            "minimum_bytes",
            "session_extra_bytes",
            "horizon_seconds",
            "minimum_pairs",
            "minimum_windows",
            "minimum_decisions",
            "reached_ppm",
            "delivery_ppm",
            "yield_ppm",
        }
        and pin(value["environment"])
        and isinstance(value["archives"], dict)
        and set(value["archives"]) == set(MODES)
        and all(
            stamp(value[k])
            for k in (
                "minimum_bytes",
                "session_extra_bytes",
                "horizon_seconds",
                "minimum_pairs",
                "minimum_windows",
                "minimum_decisions",
                "reached_ppm",
                "delivery_ppm",
                "yield_ppm",
            )
        )
        and max(value["reached_ppm"], value["delivery_ppm"], value["yield_ppm"]) <= 1_000_000,
        "STUDY_QUALIFICATION",
    )
    return value


def check_run(mode, run, expected, files, limits):
    require(
        mode in MODES and run["mode"] == mode and run["environment"] == expected and pin(expected),
        "STUDY_TARGET",
    )
    require(
        set(files) == {"content", "bytes", "largest", "ledgers", "evidence_bytes"}
        and run["archive"] == digest(files)
        and pin(files["content"])
        and stamp(files["bytes"])
        and stamp(files["largest"])
        and set(files["ledgers"]) == set(LEDGERS)
        and all(stamp(v) for v in files["ledgers"].values())
        and max(files["ledgers"].values()) <= files["largest"] <= limits["shadow_bytes"]
        and files["largest"] <= files["bytes"]
        and stamp(files["evidence_bytes"])
        and sum(files["ledgers"].values()) <= files["evidence_bytes"]
        and stamp(limits["minimum_bytes"])
        and stamp(limits["session_extra_bytes"])
        and limits["minimum_bytes"]
        <= files["evidence_bytes"]
        <= limits["shadow_bytes"]
        <= files["bytes"]
        == run["bytes"]
        and files["bytes"] - files["evidence_bytes"] <= limits["session_extra_bytes"],
        "STUDY_ARCHIVE_SIZE",
    )
    trace = {k: v["points"] for k, v in run["trace"].items()}
    finish = trace["shadow_finish"]
    start = trace["shadow_commit"]["started"]
    require(
        finish["scheduled_end"] - start == DURATION * 10**9
        and trace["dispatch"]["started"] == start
        and trace["shadow_commit"]["witness"] < finish["scheduled_end"]
        and trace["capture"]["observed"] <= finish["scheduled_end"],
        "STUDY_SESSION_DURATION",
    )
    if mode == "concurrent":
        peer = run["parallel"]
        require(
            peer["start_ns"] <= min(min(r.values()) for r in trace.values())
            and peer["end_ns"] >= max(max(r.values()) for r in trace.values()),
            "STUDY_FULL_OVERLAP",
        )


def assess_load(directory, cfg, program):
    """Verify signed originals before registration, including the actual successor."""
    spec = measurement.policy(program)
    signers = measurement.supplier.partners(directory, spec)
    plan = policy(cfg)
    o = program["originals"]
    windows = len(program["request"]["windows"])
    require(
        windows >= max(plan["minimum_windows"], plan["minimum_decisions"], plan["minimum_pairs"]),
        "STUDY_SAMPLE_PLAN",
    )
    target = environment(directory.receiver)
    require(target == plan["environment"], "STUDY_TARGET")
    bounds = timing.assessment(directory, program, cfg["revision"], transport_ns(cfg["timeout"]))
    packet = directory.get("measurements", o["timing"]["evidence"], max_bytes=o["packet_bytes"])
    source = measurement.upstream(directory, program, packet["source"])
    require(digest(source) == packet["source"], "STUDY_LOAD_CHANGED")
    from src.ops.filegate_recovery_authority_v1 import _verify

    runs = source["runs"]
    for mode in MODES:
        key = source["refs"][mode]
        raw = measurement.origin.bounded(
            directory.owner / "measurements" / (key + ".json"), o["packet_bytes"]
        )
        row = _verify(measurement.market.decode(raw), signers["benchmark"])
        require(
            digest(row) == key
            and row.get("shadow_bytes") == o["shadow_bytes"]
            and row.get("minimum_bytes") == plan["minimum_bytes"]
            and row.get("session_extra_bytes") == plan["session_extra_bytes"],
            "STUDY_LOAD_LIMITS",
        )
        check_run(
            mode,
            runs[mode],
            target,
            plan["archives"][mode],
            dict(
                o,
                minimum_bytes=plan["minimum_bytes"],
                session_extra_bytes=plan["session_extra_bytes"],
            ),
        )

    def interval(mode):
        stamps = [v for phase in runs[mode]["trace"].values() for v in phase["points"].values()]
        return min(stamps), max(stamps)

    left, right = sorted(interval(mode) for mode in MODES)
    require(left[1] + 2 * spec["uncertainty_ns"] < right[0], "STUDY_LOAD_OVERLAP")
    return bounds, digest([plan, o["timing"]["evidence"], packet["source"]])


def entered(attempt):
    return attempt["state"] in ("RETURNED", "RECONCILED") or any(
        e["state"] == "STARTING" for e in attempt["events"]
    )


def evaluate(plan, rows, slots, *, balance=None):
    """N planned, R reached, A authenticated decisions, L fully supplied Shadow inputs."""
    n = len(rows)
    require(n and len(slots) == 2 * n, "STUDY_DENOMINATOR")
    reached = decisions = delivered = 0
    for i, receipts in enumerate(rows):
        shadow = slots[2 * i]
        started = any(entered(v) for v in shadow["attempts"])
        reached += int(started)
        decisions += int(len(receipts) >= 2)
        delivered += int(len(receipts) >= 5)
        require(started or len(receipts) < 2, "STUDY_DECISION_WITHOUT_START")

    def ratio(a, b):
        return a * 1_000_000 // b if b else None

    extra = {}
    denominator = decisions
    if "minimum_pairs" in plan:
        require(
            balance is not None
            and len(balance["windows"]) == n
            and balance["opportunities"] == decisions + len(balance["unconfirmed"])
            and balance["pairs"] == sum(len(v) == 7 for v in rows),
            "STUDY_BALANCE",
        )
        denominator = balance["opportunities"]
        extra = dict(
            opportunities=denominator,
            unknown=balance["unknown"],
            pairs=balance["pairs"],
            confirmed_delivery_ppm=ratio(delivered, decisions),
            pair_yield_ppm=ratio(balance["pairs"], n),
            balance=digest(balance),
        )
    outcome = "INSUFFICIENT"
    if (
        n >= plan["minimum_windows"]
        and decisions >= plan["minimum_decisions"]
        and not extra.get("unknown")
    ):
        outcome = (
            "PASS"
            if (
                reached * 1_000_000 >= plan["reached_ppm"] * n
                and delivered * 1_000_000 >= plan["delivery_ppm"] * denominator
                and extra.get("pairs", 0) >= plan.get("minimum_pairs", 0)
                and delivered * 1_000_000 >= plan["yield_ppm"] * n
            )
            else "FAIL"
        )
    return dict(
        planned=n,
        reached=reached,
        decisions=decisions,
        delivered=delivered,
        reached_ppm=ratio(reached, n),
        decision_ppm=ratio(decisions, reached),
        delivery_ppm=ratio(delivered, denominator),
        **extra,
        yield_ppm=ratio(delivered, n),
        result=outcome,
        policy=digest(plan),
        authority="NONE",
    )
