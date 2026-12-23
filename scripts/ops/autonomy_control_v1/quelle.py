"""Finite supplier and independent delivery monitoring for prospective V4 studies."""

from pathlib import Path
import os

from src.experiments import double_play_study_measurement_v1 as m
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_control_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, encode, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from scripts.ops.scheduled_test_slots_v1.journal import require
from . import steuerung as ctl


def enabled(c):
    return (
        getattr(c, "p", {}).get("originals", {}).get("measurement", {}).get("schema")
        == m.supplier.VERSION
    )


def points(ack):
    if not ack or not ack["task"]:
        return
    step = ack["step"]
    task = ack["task"]
    if step in ("PAPER_BIND", "SHADOW_BIND"):
        yield "basis", None, task["start_ns"]
    elif task["due"]:
        if step == "REVIEW":
            yield "phase", ack["head"], task["end_ns"]
        elif step in ("SHADOW_COMMIT", "SHADOW_OUTCOME"):
            session = ack["context"]["selection"]["body"]["session"]
            if step == "SHADOW_COMMIT":
                yield "decision", session, task["end_ns"]
            else:
                yield (
                    "start",
                    session,
                    ack["context"]["commit"]["body"]["record"]["body"]["target_ns"],
                )
                yield "target", session, task["end_ns"]
                yield "protection", session, task["end_ns"]


def pulse(c, role, sign):
    require(role in ("supplier", "assessor") and enabled(c), "STUDY_SOURCE_ROLE")
    body = dict(
        schema="study.role.v2",
        study=c.key,
        trust=c.directory.identity,
        role=role,
        revision=c.cfg["revision"],
        at_ns=m.registration.time_ns(),
        authority="NONE",
    )
    if role == "supplier":
        packet = sign(body)
        require(_verify(packet, m.policy(c.p)["source_key"]) == body, "STUDY_SOURCE_KEY")
    else:
        packet = c.directory.wrap("measurements", digest([role, c.key]), body, sign)
    path = Path(c.cfg["requests"]) / (role + "_health.json")
    require_nonlive_write_paths_v1(path)
    study.store.require_capacity(path.parent, planned=len(encode(packet)))
    ctl.dump(path, packet)
    require(m.market.decode(ctl.private(path)) == packet, "STUDY_ROLE_READBACK")


def alerts(c, now):
    if not enabled(c):
        return set()
    issues = set()
    for role in ("supplier", "assessor"):
        try:
            path = Path(c.cfg["requests"]) / (role + "_health.json")
            packet = m.market.decode(m.origin.bounded(path, c.p["originals"]["packet_bytes"]))
            if role == "supplier":
                value = _verify(packet, m.policy(c.p)["source_key"])
            else:
                value = c.directory.unwrap("measurements", digest([role, c.key]), packet)
            at = value["at_ns"]
            require(
                stamp(at)
                and 0 <= now - at <= 180 * 10**9
                and value
                == dict(
                    schema="study.role.v2",
                    study=c.key,
                    trust=c.directory.identity,
                    role=role,
                    revision=c.cfg["revision"],
                    at_ns=at,
                    authority="NONE",
                ),
                "STUDY_SOURCE_HEALTH",
            )
        except (OSError, ValueError, TypeError, LookupError):
            issues.add("STUDY_" + role.upper() + "_UNVERIFIED")
    return issues


def progress(c, ack, now):
    issues = set()
    if not enabled(c):
        return issues
    for kind, session, _ in points(ack):
        task = ack["task"]
        try:
            try:
                observed(c, ack, kind, session, now)
            except FileNotFoundError:
                issues.add("STUDY_SOURCE_MISSING_" + kind.upper())
                continue
            try:
                if kind == "phase":
                    value = c.directory.get("phases", session)
                    m.verify_phase(c.directory, c.p, session, value)
                else:
                    value = m.origin.fetch(c.directory, c.p, task, kind, session)
                    if kind in ("start", "target"):
                        m.same_mark(c.directory, c.p, task, session, kind, value)
                    else:
                        m.verify_origin(c.directory, c.p, task, session, kind, value)
            except FileNotFoundError:
                issues.add("STUDY_ASSESSMENT_PENDING_" + kind.upper())
                continue
            if kind == "start":
                try:
                    m.receipt(c.directory, c.p, task, ack["context"], value, now)
                except FileNotFoundError:
                    issues.add("STUDY_START_RECEIPT_PENDING")
        except (ValueError, LookupError, OSError, ArithmeticError, TypeError):
            issues.add("STUDY_SOURCE_UNVERIFIED_" + kind.upper())
    return issues


def record(c, ack, kind, session, limit, status, source, sign):
    key = m.address(c.p, ack["task"], kind, session)
    folder = Path(c.cfg["requests"])
    target = digest(["study.delivery.v2", key, status])
    path = folder / (target + ".json")
    scope = dict(
        schema="study.delivery.v2",
        study=c.key,
        trust=c.directory.identity,
        head=ack["head"],
        address=key,
        kind=kind,
        session=session,
        status=status,
        limit_ns=limit,
        source=source,
        authority="NONE",
    )
    if sign is not None and not os.path.lexists(path):
        body = dict(scope, at_ns=m.registration.time_ns())
        packet = sign(body)
        require(_verify(packet, m.policy(c.p)["source_key"]) == body, "STUDY_SOURCE_KEY")
        peer.publish(folder, target, packet)
    raw = m.origin.bounded(path, c.p["originals"]["packet_bytes"])
    envelope = m.market.decode(raw)
    require(encode(envelope) == raw, "STUDY_DELIVERY_ENCODING")
    row = _verify(envelope, m.policy(c.p)["source_key"])
    require(
        row == dict(scope, at_ns=row["at_ns"])
        and stamp(row["at_ns"])
        and row["at_ns"] <= m.registration.time_ns(),
        "STUDY_DELIVERY_READBACK",
    )
    return row


def observed(c, ack, kind, session, now):
    if not enabled(c):
        return
    limit = next(deadline for name, _, deadline in points(ack) if name == kind)
    if kind == "decision":
        basis = m.origin.fetch(c.directory, c.p, ack["task"], "basis")
        limit = min(
            limit,
            basis["prediction"]["body"]["target_ns"]
            - basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * 10**9,
        )
    body = m.document(c.directory, c.p, ack["task"], kind, session, now)
    row = record(c, ack, kind, session, limit, "OBSERVED", digest(body), None)
    require(
        body["known_ns"] <= row["at_ns"] and row["at_ns"] + m.policy(c.p)["uncertainty_ns"] < limit,
        "STUDY_DELIVERY_LATE",
    )
    if row["at_ns"] > now:
        raise m.LaterSource(row["at_ns"])
    return row


def receipts(c, head, windows):
    """Rebuild only consumed supplier inputs from the authenticated journal, including archives."""
    if not enabled(c):
        return None
    require(digest(c.p) == c.key, "STUDY_SOURCE_PROGRAM")
    plan = {"body": {"request": c.p["request"]}}
    rows = [[] for _ in windows]
    previous = parent = None
    with study.store.reader(c.root) as db:
        for _, raw, current in study.store.journal_rows(db, c.key):
            entry = m.market.decode(raw)
            record, state = entry["record"], entry["state"]
            if (
                previous
                and ("body" in record or "peer" in record)
                and previous["step"]
                in ("SHADOW_BIND", "SHADOW_COMMIT", "SHADOW_OUTCOME", "PAPER_BIND", "REVIEW")
            ):
                at = state["at_ns"]
                task = study._next(c.p, plan, previous, at)
                require(task["due"], "STUDY_DELIVERY_STEP")
                ack = dict(previous, head=parent, task=task)
                for kind, session, _ in points(ack):
                    try:
                        row = observed(c, ack, kind, session, at)
                    except (OSError, ValueError, LookupError, TypeError, ArithmeticError) as exc:
                        raise ValueError("STUDY_DELIVERY_UNVERIFIED") from exc
                    require(previous["at_ns"] <= row["at_ns"] <= at, "STUDY_DELIVERY_TIME")
                    rows[task["block"]].append(
                        dict(
                            slot=task["slot"],
                            kind=kind,
                            address=row["address"],
                            receipt=digest(row),
                        )
                    )
            previous, parent = state, current
    require(parent == head and previous and previous["step"] in study.CLOSED, "STUDY_DELIVERY_HEAD")
    expected = [
        (4, "basis"),
        (4, "decision"),
        (4, "start"),
        (4, "target"),
        (4, "protection"),
        (5, "basis"),
        (None, "phase"),
    ]
    for window, items in zip(windows, rows, strict=True):
        actual = [(item["slot"], item["kind"]) for item in items]
        require(
            actual == expected[: len(actual)]
            and (actual == expected) == (window["status"] == "REVIEWED"),
            "STUDY_DELIVERY_INCOMPLETE",
        )
    return rows


def once(c, sign):
    require(enabled(c) and digest(c.p) == c.key, "STUDY_SOURCE_PROGRAM")
    from .pruefung import Bridge

    # Audit originals once per attempt. No signature can use this snapshot after
    # a head change. Reopen the cursor and permission on both sides of signing.
    ack = c.snapshot()
    cursor = Bridge(c)
    d, p = c.directory, c.p
    result = "IDLE"
    for kind, session, deadline in points(ack):
        task = ack["task"]
        key = m.address(p, task, kind, session)
        now = m.registration.time_ns()
        margin = m.policy(p)["uncertainty_ns"]
        if kind == "decision":
            basis = m.origin.fetch(d, p, task, "basis")
            deadline = min(
                deadline,
                basis["prediction"]["body"]["target_ns"]
                - basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * 10**9,
            )

        def check():
            t = m.registration.time_ns()
            require(
                now <= t
                and t + margin < deadline
                and c.key == digest(p)
                and cursor._journal_head() == ack["head"]
                and study.review.rule(p, d, t)["revision"] == c.cfg["revision"]
                and t <= m.registration.time_ns() < deadline - margin,
                "STUDY_SOURCE_STALE",
            )

        def guarded(body):
            check()
            packet = sign(body)
            check()
            return packet

        exists = os.path.lexists(d.owner / "measurements" / (key + ".json"))
        if not exists:
            if now + margin >= deadline:
                continue
            check()
            try:
                data, _ = m.supplier.reconstruct(d, p, task, kind, session, key, now)
            except m.LaterSource as exc:
                if not now < exc.known <= m.registration.time_ns():
                    raise
                check()
                return "WAIT_ORIGINAL"
            except FileNotFoundError as exc:
                status = "NO_EXACT_TICK" if isinstance(exc, m.NoExactTick) else "WAIT_ORIGINAL"
                record(c, ack, kind, session, deadline, status, None, guarded)
                result = status
                continue
            m.publish_input(d, p, task, kind, session, data, guarded)
        current = m.registration.time_ns()
        body = m.document(d, p, task, kind, session, current)
        require(body["known_ns"] + margin < deadline, "STUDY_SOURCE_LATE")
        # A recovered receipt records observation time, never an earlier publication time.
        if current + margin >= deadline:
            continue
        record(c, ack, kind, session, deadline, "OBSERVED", digest(body), guarded)
        result = kind
    return result


def serve(c, sign, stop, interval):
    require(enabled(c) and 0 < interval <= 1, "STUDY_SOURCE_CONFIG")
    last = None
    with peer.mailbox_wait(c.directory.owner / "measurements", fallback=stop.wait) as wait:
        while not stop.is_set():
            if c.cfg.get("followups"):
                from .folge import restore

                restore(c)
            now = m.registration.time_ns()
            if last is None or last[0] != c.key or now - last[1] >= 60 * 10**9:
                pulse(c, "supplier", sign)
                last = (c.key, now)
            try:
                with peer.budget(peer.monotonic() + c.cfg["timeout"]):
                    once(c, sign)
            except study.originals.CapacityUnstable:
                peer.check_time()
            if not stop.is_set():
                wait(interval)


def benchmark(d, spec, refs, *, revision, timeout, shadow_bytes, packet_bytes, sign):
    """Supplier boundary before mandate issuance. The assessor separately calls qualify."""
    from src.experiments.double_play_study_frame_v4 import transport_ns

    ns = transport_ns(timeout)
    runs, samples = m.supplier.load_runs(
        d, spec, refs, revision, ns, shadow_bytes, packet_bytes, m.registration.time_ns()
    )
    log = dict(
        schema=m.VERSION,
        authority="NONE",
        trust=d.identity,
        timeout_ns=ns,
        shadow_bytes=shadow_bytes,
        revision=revision,
        runs=runs,
        samples=samples,
        refs=refs,
    )
    key = digest(log)
    packet = sign(log)
    require(
        spec["source_key"] not in d.keys.values()
        and _verify(packet, spec["source_key"]) == log
        and len(encode(packet)) <= packet_bytes,
        "STUDY_SOURCE_KEY",
    )
    peer.publish(d.owner / "measurements", key, packet)
    draft = dict(originals=dict(measurement=spec, packet_bytes=packet_bytes))
    require(m.upstream(d, draft, key) == log, "STUDY_LOAD_READBACK")
    return key
