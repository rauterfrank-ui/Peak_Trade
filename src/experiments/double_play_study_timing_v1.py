"""Signed prospective timing. All endpoints are integer wall ns, elapsed budgets are spans."""

from .double_play_comparison_lock_v1 import digest, pin, stamp

VERSION = "study.timing.v1"
NS = 10**9
# End-to-end spans, including parallel work only once. No timing inferred from a pulse.
PHASES = {
    "dispatch": ("selection", "receipt", "recheck", "started"),
    "capture": ("started", "observed"),
    "shadow_commit": ("started", "decision", "receipt", "journal", "witness"),
    "shadow_finish": ("scheduled_end", "archived", "received", "reopened", "reviewed"),
}


def require(ok, code):
    if not ok:
        raise ValueError("STUDY_TIMING_" + code)


def contract(program):
    policy = program.get("originals", {})
    if "timing" not in policy:
        return None
    t = policy["timing"]
    require(
        policy["schema"] == "study.originals.v4"
        and isinstance(t, dict)
        and set(t) == {"schema", "evidence", "guard_ns", "first_capture_ns", *PHASES}
        and t["schema"] == VERSION
        and pin(t["evidence"])
        and all(stamp(t[key]) for key in (*PHASES, "guard_ns", "first_capture_ns"))
        and t["dispatch"] + t["capture"] <= t["first_capture_ns"]
        and t["shadow_finish"] <= policy["finish_ns"],
        "CONTRACT",
    )
    return t


def spans(samples):
    """Cold and concurrent trials must each cover every boundary, including the final reader."""
    require(isinstance(samples, dict) and set(samples) == {"cold", "concurrent"}, "SAMPLES")
    observed = dict.fromkeys(PHASES, 0)
    for trial in samples.values():
        require(isinstance(trial, dict) and set(trial) == set(PHASES), "PHASES")
        for kind, keys in PHASES.items():
            row = trial[kind]
            require(isinstance(row, dict) and set(row) == set(keys), "BOUNDARIES")
            stamps = [row[k] for k in keys]
            require(
                all(map(stamp, stamps)) and stamps == sorted(stamps) and stamps[-1] > stamps[0],
                "ORDER",
            )
            observed[kind] = max(observed[kind], stamps[-1] - stamps[0])
        require(trial["dispatch"]["started"] == trial["capture"]["started"], "JOIN")
    return observed


def assessment(directory, program, revision, timeout_ns):
    """Read the assessor's original measurements bound by the signed mandate."""
    t = contract(program)
    require(t is not None, "REQUIRED")
    packet = directory.get(
        "measurements", t["evidence"], max_bytes=program["originals"]["packet_bytes"]
    )
    require(
        isinstance(packet, dict)
        and digest(packet) == t["evidence"]
        and packet
        == dict(
            schema=VERSION,
            revision=revision,
            trust=directory.identity,
            timeout_ns=timeout_ns,
            shadow_bytes=program["originals"]["shadow_bytes"],
            samples=packet.get("samples"),
            source=packet.get("source"),
            known_ns=packet.get("known_ns"),
            authority="NONE",
        )
        and pin(packet["source"])
        and stamp(packet["known_ns"])
        and packet["known_ns"] <= program["request"]["issued_ns"],
        "EVIDENCE",
    )
    observed = spans(packet["samples"])
    if "measurement" in program["originals"]:
        from .double_play_study_measurement_v1 import load_evidence

        load_evidence(directory, program, packet)
    require(
        all(
            max(row.values()) <= packet["known_ns"]
            for trial in packet["samples"].values()
            for row in trial.values()
        ),
        "FUTURE",
    )
    require(all(observed[k] + t["guard_ns"] <= t[k] for k in PHASES), "BUDGET")
    return observed


def paper_limit(program, block, window, duration_ns, reserve_ns, start_ns):
    """Last actual Paper start. A pre-existing program never acquires an extension."""
    from .double_play_independent_effect_v1 import ns

    t = contract(program)
    if t is None:
        return start_ns
    due = ns(block["funding_due"])
    first = start_ns + t["first_capture_ns"]
    require(first < due, "FUNDING")
    end = min(window["end_ns"] - duration_ns - reserve_ns, due - 1, first - t["capture"])
    require(start_ns + t["dispatch"] <= end, "WINDOW")
    return end


def shadow_limit(program, basis):
    t = contract(program)
    if t is None:
        return None
    from .double_play_comparison_lock_v1 import read

    prediction = read(basis["prediction"], basis["prediction"]["sha256"])
    order = read(basis["order"], basis["order"]["sha256"])
    horizon = order["pair"]["compatibility"]["horizon_seconds"]
    margin = program["originals"].get("measurement", {}).get("uncertainty_ns", 0)
    return prediction["target_ns"] - horizon * NS - t["shadow_commit"] - margin - 1


def publish(directory, *, revision, timeout, shadow_bytes, samples, source, sign):
    """External assessor only. Measured end-to-end trials must predate the study order."""
    from . import double_play_preregistration_v1 as registration
    from . import double_play_study_peer_v1 as peer
    from .double_play_study_frame_v4 import transport_ns

    spans(samples)
    known = registration.time_ns()
    require(
        stamp(known)
        and stamp(shadow_bytes)
        and pin(source)
        and all(max(row.values()) <= known for trial in samples.values() for row in trial.values()),
        "EVIDENCE",
    )
    body = dict(
        schema=VERSION,
        revision=revision,
        trust=directory.identity,
        timeout_ns=transport_ns(timeout),
        shadow_bytes=shadow_bytes,
        samples=samples,
        source=source,
        known_ns=known,
        authority="NONE",
    )
    key = digest(body)
    packet = directory.wrap("measurements", key, body, sign)
    peer.publish(directory.owner / "measurements", key, packet)
    require(directory.get("measurements", key) == body, "PUBLICATION")
    return key
