"""Prepare and reopen pre-mandate load records. No clocks, market values or signatures invented."""

from pathlib import Path
from scripts.ops.scheduled_test_slots_v1.journal import require, DURATION
from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp, encode
from src.experiments.double_play_study_frame_v4 import transport_ns
from src.experiments import double_play_study_timing_v1 as timing
from src.experiments import double_play_study_measurement_v1 as measurement
from src.ops.filegate_recovery_authority_v1 import _verify
from . import eignung, rollenplan

LIMITS = ("minimum_bytes", "shadow_bytes", "session_extra_bytes")


def protocol(directory, revision, spec, limits):
    rollenplan.assignments(directory, spec)
    require(
        set(limits) == {*LIMITS, "packet_bytes", "timeout", "guard_ns", "from_ns"}
        and all(stamp(limits[k]) for k in limits if k != "timeout")
        and limits["minimum_bytes"] <= limits["shadow_bytes"]
        and spec["uncertainty_ns"] <= limits["guard_ns"],
        "STUDY_TRIAL_LIMITS",
    )
    return dict(
        schema="study.load.plan.v1",
        revision=revision,
        authority="NONE",
        modes=list(eignung.MODES),
        boundaries={k: list(v) for k, v in timing.PHASES.items()},
        seconds=DURATION,
        environment=eignung.environment(directory.receiver),
        trust=directory.identity,
        measurement=digest(spec),
        limits=limits,
        timeout_ns=transport_ns(limits["timeout"]),
    )


def record(plan, mode, archive, observation, now):
    """Unsigned candidate for the independent benchmark owner. Each time is supplied explicitly."""
    extra = {"cold_reader", "prior_reads"} if mode == "cold" else {"parallel"}
    require(
        mode in plan["modes"]
        and set(observation) == {"id", "process_ns", "known_ns", "points", *extra}
        and pin(observation["id"])
        and stamp(observation["process_ns"])
        and stamp(observation["known_ns"])
        and stamp(now),
        "STUDY_TRIAL_FIELDS",
    )
    limits = plan["limits"]
    points = observation["points"]
    # The owner's two-mode function also validates the shape and order of each sample.
    require(set(points) == set(timing.PHASES), "STUDY_TRIAL_PHASES")
    events = []
    for phase, fields in timing.PHASES.items():
        row = points[phase]
        require(set(row) == set(fields), "STUDY_TRIAL_POINTS")
        for key in fields:
            t = row[key]
            require(
                stamp(t)
                and limits["from_ns"]
                <= observation["process_ns"]
                <= t
                <= observation["known_ns"]
                <= now,
                "STUDY_TRIAL_CLOCK",
            )
            events.append(dict(run=observation["id"], phase=phase, boundary=key, at_ns=t))
        times = [row[f] for f in fields]
        require(times == sorted(times) and times[-1] > times[0], "STUDY_TRIAL_ORDER")
    require(points["dispatch"]["started"] == points["capture"]["started"], "STUDY_TRIAL_JOIN")
    if mode == "cold":
        require(
            observation["cold_reader"] is True
            and type(observation["prior_reads"]) is int
            and observation["prior_reads"] == 0,
            "STUDY_TRIAL_COLD",
        )
    else:
        peer = observation["parallel"]
        require(
            set(peer) == {"id", "start_ns", "end_ns"}
            and pin(peer["id"])
            and peer["id"] != observation["id"]
            and stamp(peer["start_ns"])
            and stamp(peer["end_ns"])
            and peer["end_ns"] <= observation["known_ns"],
            "STUDY_TRIAL_PEER",
        )
    files = eignung.inventory(Path(archive), workload=True)
    data = dict(
        schema="study.load.events.v1",
        mode=mode,
        clock="UTC_NS",
        authority="NONE",
        events=events,
        archive=digest(files),
        bytes=files["bytes"],
        **{k: plan[k] for k in ("trust", "revision", "environment", "timeout_ns")},
        **{k: limits[k] for k in LIMITS},
        **{k: v for k, v in observation.items() if k != "points"},
    )
    trace = {k: dict(points=v) for k, v in points.items()}
    eignung.check_run(mode, dict(data, trace=trace), plan["environment"], files, limits)
    return data, files


def reopen(directory, spec, plan, refs, archives, now):
    """Read the actual signed rows already deposited by receive_load. No publication here."""
    limits = plan["limits"]
    require(
        protocol(directory, plan["revision"], spec, limits) == plan
        and set(archives) == set(eignung.MODES),
        "STUDY_TRIAL_BINDING",
    )
    runs, samples = measurement.supplier.load_runs(
        directory,
        spec,
        refs,
        plan["revision"],
        plan["timeout_ns"],
        limits["shadow_bytes"],
        limits["packet_bytes"],
        now,
    )
    files = {}
    for mode, key in refs.items():
        f = directory.owner / "measurements" / (key + ".json")
        raw = measurement.origin.bounded(f, limits["packet_bytes"])
        row = _verify(measurement.market.decode(raw), spec["partners"]["benchmark"])
        trial = {
            k: row[k]
            for k in ("process_ns", "known_ns", "id", "prior_reads", "cold_reader", "parallel")
            if k in row
        }
        data, files[mode] = record(
            plan, mode, archives[mode], dict(trial, points=samples[mode]), now
        )
        # Event order on the wire is independent of the order of the four phase columns.
        require(
            digest(row) == key
            and sorted(map(encode, data.pop("events"))) == sorted(map(encode, row.pop("events")))
            and encode(data) == encode(row),
            "STUDY_TRIAL_REPLAY",
        )
    require(
        len({runs["cold"]["id"], runs["concurrent"]["id"], runs["concurrent"]["parallel"]["id"]})
        == 3,
        "STUDY_TRIAL_ID",
    )
    require(files["cold"]["content"] != files["concurrent"]["content"], "STUDY_ARCHIVE_REUSED")
    spans = timing.spans(samples)
    intervals = []
    for sample in samples.values():
        times = [t for phase in sample.values() for t in phase.values()]
        intervals.append((min(times), max(times)))
    left, right = sorted(intervals)
    require(left[1] + 2 * spec["uncertainty_ns"] < right[0], "STUDY_LOAD_OVERLAP")
    budget = {k: t + limits["guard_ns"] for k, t in spans.items()}
    return dict(
        plan=digest(plan),
        archives=files,
        refs=refs,
        observed_ns=spans,
        minimum_ns=budget,
        first_capture_ns=budget["dispatch"] + budget["capture"],
        authority="NONE",
    )
