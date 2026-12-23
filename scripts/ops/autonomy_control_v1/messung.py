"""Finite assessor turn. Only external sources, never answers from the producer inbox."""

from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_study_measurement_v1 as m
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_provenance_v3 as v
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from scripts.ops.scheduled_test_slots_v1.journal import require


def qualify(d, *, revision, timeout, shadow_bytes, packet_bytes, public, source, sign, spec=None):
    """Import the benchmark before mandate issuance from an independently signed log."""
    from src.experiments import double_play_study_timing_v1 as timing
    from src.experiments.double_play_study_frame_v4 import transport_ns

    draft = dict(originals=dict(measurement=dict(source_key=public), packet_bytes=packet_bytes))
    log = m.upstream(d, draft, source)
    require(
        digest(log) == source
        and log["revision"] == revision
        and log["trust"] == d.identity
        and log["timeout_ns"] == transport_ns(timeout)
        and log["shadow_bytes"] == shadow_bytes,
        "STUDY_LOAD_SCOPE",
    )
    if spec is not None or "refs" in log:
        require(
            spec
            and spec["schema"] == m.supplier.VERSION
            and spec["source_key"] == public
            and log["authority"] == "NONE"
            and log["schema"] == m.VERSION,
            "STUDY_LOAD_ORIGINALS",
        )
        m.verify_load(d, spec, packet_bytes, log, dict(log, known_ns=m.registration.time_ns()))
    return timing.publish(
        d,
        revision=revision,
        timeout=timeout,
        shadow_bytes=shadow_bytes,
        samples=log["samples"],
        source=source,
        sign=sign,
    )


def prepare(c, ack, kind, session, now):
    p, d, task = c.p, c.directory, ack["task"]
    if kind in ("start", "target"):
        return m.quote(d, p, task, session, kind, now)
    source = m.document(d, p, task, kind, session, now)
    data = source["data"]
    if kind == "basis":
        if task["slot"] == 4:
            row = v.precommit(
                data["order"], data["development"], data["model"], data["target_ns"], data["group"]
            )
        else:
            auth = study.originals.frames.authorization(
                p, data["order"], data["regime"], actions=data["actions"]
            )
            row = dict(
                order=data["order"],
                group=data["group"],
                regime=data["regime"],
                known_ns=now,
                protection=auth,
            )
            study.originals.frames.mandate(p, row)
        if task["slot"] == 4 and "qualification" in c.cfg.get("operations", {}):
            from . import abnahme

            abnahme.basis(c, task, row)
        v.registered(ack["context"], task, row)
    elif kind == "decision":
        row = dict(observation=sealed(data), known_ns=now)
    else:
        row = dict(decision=data["decision"], reference=data["reference"], known_ns=now)
    row["upstream"] = digest(source)
    m.verify_origin(d, p, task, session, kind, row)
    return row


def once(c, sign):
    """A missing source remains pending until the original window expires."""
    from . import quelle

    p, d = c.p, c.directory
    m.policy(p)
    require(digest(p) == c.key, "STUDY_PROGRAM")
    ack = c.snapshot()
    if (
        not ack
        or not ack["task"]
        or (not ack["task"]["due"] and ack["step"] not in ("SHADOW_BIND", "PAPER_BIND"))
    ):
        return "IDLE"
    task, ctx, head = ack["task"], ack["context"], ack["head"]
    now = study.registration.time_ns()
    step = task["step"]
    if step not in ("SHADOW_BIND", "PAPER_BIND", "SHADOW_COMMIT", "SHADOW_OUTCOME", "REVIEW"):
        return "IDLE"

    limit = task["end_ns"]
    last = now

    def check():
        nonlocal last
        t = study.registration.time_ns()
        require(
            last <= t
            and t + m.policy(p)["uncertainty_ns"] < limit
            and c.snapshot()["head"] == head,
            "STUDY_MEASUREMENT_STALE",
        )
        last = t
        rule = study.review.rule(p, d, t)
        require(rule["revision"] == c.cfg["revision"], "STUDY_REVISION")

    def guarded(body):
        check()
        packet = sign(body)
        check()
        return packet

    check()
    try:
        if step == "REVIEW":
            phase = d.get("phases", head, optional=True)
            if phase is not None:
                m.verify_phase(d, p, head, phase)
                return "WAIT"
            quelle.observed(c, ack, "phase", head, now)
            phase = m.phase_value(d, p, head, task["window"], ctx["regime"], now)
            packet = d.wrap("phases", head, phase, guarded)
            peer.publish(d.owner / "phases", head, packet)
            require(d.get("phases", head) == phase, "STUDY_PHASE_READBACK")
            return "phase"
        session = None if step.endswith("_BIND") else ctx["selection"]["body"]["session"]
        kinds = (
            ("basis",)
            if session is None
            else (("decision",) if step == "SHADOW_COMMIT" else ("start", "target", "protection"))
        )
        for kind in kinds:
            if (
                kind == "start"
                and now + m.policy(p)["uncertainty_ns"]
                >= ctx["commit"]["body"]["record"]["body"]["target_ns"]
            ):
                # Preserve a missing start. Never fill it from a later observation.
                continue
            key = v.locator(p, task, kind, session)
            if (
                d.get("measurements", key, optional=True, max_bytes=p["originals"]["packet_bytes"])
                is not None
            ):
                continue
            try:
                quelle.observed(c, ack, kind, session, now)
                value = prepare(c, ack, kind, session, now)
            except (FileNotFoundError, m.FundingOutsideWindow):
                continue
            if kind == "start":
                limit = min(limit, ctx["commit"]["body"]["record"]["body"]["target_ns"])
            elif kind == "decision":
                limit = min(limit, v.signal.ns(value["observation"]["body"]["case"]["fill_cutoff"]))
            elif kind == "basis":
                limit = min(limit, task["start_ns"])
            v.supply(d, p, task, kind, session, value, guarded)
            return kind
        return "WAIT"
    except m.LaterSource as exc:
        # Never move a historical cutoff or retry an unverified envelope.
        end = study.registration.time_ns()
        if not now < exc.known <= end:
            raise
        last = end
        check()
        return "WAIT"
    except FileNotFoundError:
        return "WAIT"


def confirm(c, sign):
    ack = c.snapshot()
    if not ack or ack["step"] != "SHADOW_OUTCOME" or not ack["task"]["due"]:
        return
    p, d, ctx, task = c.p, c.directory, ack["context"], ack["task"]
    session = ctx["selection"]["body"]["session"]
    try:
        first = v.fetch(d, p, task, "start", session)
    except FileNotFoundError:
        return
    target = ctx["commit"]["body"]["record"]["body"]["target_ns"]
    if study.registration.time_ns() + m.policy(p)["uncertainty_ns"] >= target:
        return
    token = d.get("witnesses", ack["head"], optional=True)
    if token is None:
        return
    require(
        token["head"] == ack["head"]
        and token["study"] == c.key
        and token["at_ns"] + m.policy(p)["uncertainty_ns"]
        < ctx["commit"]["body"]["record"]["body"]["cutoff_ns"],
        "STUDY_DECISION_WITNESS",
    )
    m.same_mark(d, p, task, session, "start", first)

    def guarded(body):
        require(c.snapshot()["head"] == ack["head"], "STUDY_MEASUREMENT_STALE")
        study.review.rule(p, d, study.registration.time_ns())
        packet = sign(body)
        study.review.rule(p, d, study.registration.time_ns())
        return packet

    m.receipt(d, p, task, ctx, first, study.registration.time_ns(), guarded)


def serve(c, sign, stop, interval):
    from scripts.ops.autonomy_control_v1.pruefung import Bridge

    from . import quelle

    bridge = Bridge(c)
    last = None
    with peer.mailbox_wait(c.directory.owner / "measurements", fallback=stop.wait) as wait:
        while not stop.is_set():
            head = bridge.head()
            if quelle.enabled(c):
                now = study.registration.time_ns()
                if last is None or last[0] != c.key or now - last[1] >= 60 * 10**9:
                    quelle.pulse(c, "assessor", sign)
                    last = (c.key, now)
            if head:
                with study.store.reader(c.root) as db:
                    state = study.store.latest(db, c.key)
                if state and state["step"] in (
                    "SHADOW_BIND",
                    "PAPER_BIND",
                    "SHADOW_COMMIT",
                    "SHADOW_OUTCOME",
                    "REVIEW",
                ):
                    try:
                        once(c, sign)
                    except study.originals.CapacityUnstable:
                        peer.check_time()
            if not stop.is_set():
                wait(interval)
