"""Versioned research original chain, independent of the producer's request directory."""

from hashlib import sha256
import os
import re
import stat
from pathlib import Path
from time import monotonic

from src.experiments.double_play_comparison_lock_v1 import digest, encode, read, stamp, pin
from src.experiments import double_play_study_market_v2 as market
from src.experiments import double_play_study_sources_v1 as sources
from src.experiments import double_play_study_store_v1 as store
from src.experiments import double_play_study_provenance_v3 as provenance
from src.ops import ranked_slot_run_source_v1 as ranked

from . import double_play_study_frame_v4 as frames
from . import double_play_study_timing_v1 as timing

VERSION = "study.originals.v2"


def check(ok, code):
    if not ok:
        raise ValueError("STUDY_ORIGINAL_" + code)


def limits(p):
    policy = p.get("originals")
    paper = {"paper"} if frames.active(p) else set()
    if isinstance(policy, dict) and "timing" in policy:
        timing.contract(p)
        paper.add("timing")
    if isinstance(policy, dict) and "measurement" in policy:
        from . import double_play_study_measurement_v1 as measurement

        measurement.policy(p)
        paper.add("measurement")
    extra = {"shadow_bytes", "finish_ns"} if provenance.active(p) else set()
    check(
        isinstance(policy, dict)
        and set(policy)
        == {"schema", "market", "events", "captures", "capture_bytes", "packet_bytes"}
        | extra
        | paper
        and policy["schema"] in (VERSION, provenance.VERSION, frames.VERSION)
        and policy["market"] == market.VERSION,
        "VERSION",
    )
    check(
        all(
            type(policy[k]) is int and policy[k] > 0
            for k in ("events", "captures", "capture_bytes", "packet_bytes", *extra)
        )
        and policy["events"] <= policy["captures"],
        "LIMITS",
    )
    if paper:
        check(
            isinstance(policy["paper"], dict)
            and len(encode(policy["paper"])) <= policy["packet_bytes"],
            "MODEL_SIZE",
        )
    return policy


def successor(old, new):
    if "originals" in old:
        limits(new)
        check(
            "measurement" not in old["originals"] or "measurement" in new["originals"], "DOWNGRADE"
        )
        from . import double_play_study_supplier_v1 as supplier

        if old["originals"].get("measurement", {}).get("schema") == supplier.VERSION:
            check(new["originals"]["measurement"]["schema"] == supplier.VERSION, "DOWNGRADE")
        check("timing" not in old["originals"] or "timing" in new["originals"], "DOWNGRADE")
        check(not frames.active(old) or frames.active(new), "DOWNGRADE")
        check(not provenance.active(old) or provenance.active(new), "DOWNGRADE")


def address(key, head, kind):
    return digest([VERSION, key, head, kind])


def scope(p, task, identity):
    limits(p)
    return _scope(p, task, identity)


def _scope(p, task, identity):
    return digest(
        [
            p["originals"]["schema"],
            p["rule"],
            identity,
            task["block"],
            task["slot"],
            task["step"],
            task["window"],
            task["start_ns"],
            task["end_ns"],
        ]
    )


def assignment(config, session, slot, revision, selected):
    """The original writer supplies the N5 inputs separately from the request."""
    check(
        config
        and config["session_id"] == session
        and config["lane"] == f"LANE_{slot}"
        and config["n5_source"]["repository_sha"] == revision,
        "ASSIGNMENT",
    )
    if slot == 5:
        initial, _ = ranked.read_ranked_paper_slot_v1(config)
        entry = ranked.read_paper_entry_admission_v1(config, initial)
    else:
        initial = ranked.read_ranked_run_slot_v1(config)
        entry = ranked.read_shadow_entry_admission_v1(config, initial)
    # The host also checks the admission in wall seconds. At study precision
    # converting a contemporary UNIX timestamp to float loses the outer ns.
    check(
        stamp(selected)
        and sources._utc(entry.selection.valid_from)
        <= selected
        <= sources._utc(entry.selection.valid_until),
        "OUTSIDE_SELECTION_WINDOW",
    )
    return digest([initial.reference(), entry.reference()])


def outcome_time(data, known):
    x = read(data["outcome"], data["outcome"]["sha256"])
    check(
        stamp(x["target_ns"])
        and stamp(x["known_ns"])
        and stamp(x["completed_ns"])
        and x["target_ns"] <= x["known_ns"] <= x["completed_ns"] <= known,
        "OUTCOME_TIME",
    )


def require_market(snap, ref, selection):
    check(
        ref.get("schema") == market.VERSION
        and pin(ref.get("observation"))
        and snap.get("selection") == selection
        and pin(selection),
        "MARKET",
    )


def row_for(directory, key, head, kind, program, *, optional=False):
    return _row(directory, key, head, kind, limits(program), optional=optional)


def _row(directory, key, head, kind, budget, *, optional=False):
    locator = address(key, head, kind)
    row = directory.get("originals", locator, optional=optional, max_bytes=budget["packet_bytes"])
    if row is None and optional:
        return None
    check(row["study"] == key and row["head"] == head and row["kind"] == kind, "IDENTITY")
    return row


def verify(p, d, task, ctx, body, now):
    """Rebuild the signed ingress before the reviewer or controller accepts it."""
    return _verify(p, d, task, ctx, body, now, {})


def _verify(p, d, task, ctx, body, now, starts, *, replay=None, source=None):
    from src.experiments import double_play_study_paper_v1 as paper
    from scripts.ops.autonomy_control_v1.originale import reconstruct

    key = body["study"]
    head = body["parent"]
    check(
        key == (digest(p) if replay is None else replay.study(p))
        and body["producer"] == p["producer"]
        and body["rule"] == p["rule"],
        "PROGRAM",
    )
    step = task["step"]
    kind = (
        "selection" if step.endswith("_BIND") else ("frame" if step == "PAPER_EVENT" else "shadow")
    )
    budget = limits(p) if replay is None else p["originals"]
    row = _row(d, key, head, kind, budget) if source is None else source
    check(row["kind"] == kind, "SOURCE_KIND")
    rule = read(d.get("rules", p["rule"]), p["rule"]) if replay is None else replay.rule(d, p)
    known = row["known_ns"]
    sent = body["known_ns"]
    check(
        row["scope"] == _scope(p, task, d.identity)
        and row["revision"] == rule["revision"]
        and stamp(known)
        and stamp(sent)
        and task["start_ns"] <= known <= sent <= now < task["end_ns"],
        "SCOPE",
    )
    data = row["data"]
    bodies = None
    extra = {}
    if kind != "frame" and provenance.active(p):
        provenance.compare(d, p, task, ctx, row)
    if kind == "selection":
        sel = read(data["selection"], data["selection"]["sha256"])
        check(
            sel["slot"] == task["slot"]
            and sel["session"] == row["session"]
            and sel["selected_ns"] <= known,
            "SELECTION",
        )
        config = row["assignment"]
        check(config["native_instrument_id"] == p["request"]["instrument"], "INSTRUMENT")
        selected = assignment(
            config, row["session"], task["slot"], row["revision"], sel["selected_ns"]
        )
    else:
        check(ctx["selection"]["body"]["session"] == row["session"], "SESSION")
        selected = ctx["original_selection"]
        if kind == "frame":
            # A single audit reads the shared start and counts the session
            # tree once. Never carry cached evidence to another audit.
            ref = data["ref"]
            check(ref["session"] == row["session"], "SESSION")
            group = (task["block"], row["session"], selected, row["revision"])
            if group not in starts:
                start = (
                    provenance.paper_start(d, p, task, row, selected)
                    if provenance.active(p)
                    else None
                )
                check_capacity(d.receiver / row["session"], p)
                starts[group] = (known, start)
            first, start = starts[group]
            check(first <= known, "START_TIME")
            if provenance.active(p):
                extra["start"] = start
            frame = data["model"]
            snap = (replay or sources).capture(d.receiver, ref)
            require_market(snap, ref, selected)
            if frames.active(p):
                extra["frame"] = frames.compare(d, p, task, ctx, row, snapshot=snap, replay=replay)
                model = data["model"]
                request = dict(
                    study=key,
                    head=head,
                    ref=ref,
                    selection=ctx["selection"]["sha256"],
                    kind=model["kind"],
                    decision=model["decision"],
                    target=model["target"],
                )
                answer = d.get("frames", digest(request), max_bytes=budget["packet_bytes"])
                check(
                    encode(answer) == encode(dict(request=request, model=model)), "FRAME_RESPONSE"
                )
            check(
                len(ctx.get("prefix", [])) < budget["events"]
                and ref["session"] == row["session"]
                and snap["revision"] == row["revision"]
                and frame["source"] == digest([ref, snap["hashes"]])
                and snap["known_ns"] <= paper.ns(frame["known"]) <= known,
                "FRAME",
            )
            check(frame["kind"] == "END" or known < paper.ns(frame["at"]), "LATE")
            bodies = snap["hashes"]
            data = reconstruct(p, dict(task=task, context=ctx), ref, snap, frame, body, known, sent)
        else:
            check(step in ("SHADOW_COMMIT", "SHADOW_OUTCOME"), "STAGE")
            if step == "SHADOW_OUTCOME":
                outcome_time(data, known)
    check(encode(data) == encode(body["data"]) and (kind == "frame" or known == sent), "CONTENT")
    return dict(
        address=address(key, head, kind),
        kind=kind,
        original=digest(row),
        entry=digest(body),
        selection=selected,
        session=row["session"],
        bodies=bodies,
        **extra,
    )


def audit(db, p, d):
    """Reopen signed roots in journal order, including compacted deltas and closed blocks."""
    if "originals" not in p:
        return None
    budget = limits(p)
    replay = frames.Replay(p, d) if frames.active(p) else None
    key = replay.study(p) if replay is not None else digest(p)
    chain = digest([p["originals"]["schema"], key, d.identity])
    previous = None
    parent = None
    closed = None
    histories = {}
    witnessed = set()
    starts = {}
    for _, raw, head in store.journal_rows(db, key):
        from src.experiments.double_play_study_peer_v1 import check_time

        check_time()
        row = market.decode(raw)
        record = row["record"]
        if "peer" in record:
            from src.experiments.double_play_study_paper_v1 import reconcile

            verdict = record["record"]
            if "measurement" in budget:
                from . import double_play_study_measurement_v1 as measurement

                phase = d.get("phases", verdict["head"])
                check(digest(phase) == verdict["phase_record"], "PHASE")
                measurement.verify_phase(d, p, verdict["head"], phase)
            check(
                closed is not None
                and d.get("reviews", verdict["report"]) == verdict
                and verdict["chain"] == chain
                and verdict["bookings"] == reconcile(d.receiver, closed, program=p),
                "CLOSED",
            )
            closed = None
        if "body" in record:
            body = read(record, record["sha256"])
            proof = record["origin"]
            check(
                body["parent"] == parent
                and body["study"] == key
                and proof["entry"] == digest(body),
                "JOURNAL",
            )
            src = _row(d, key, parent, proof["kind"], budget)
            if frames.active(p) and proof["kind"] == "frame":
                from src.experiments.double_play_study_control_v1 import _next

                task = _next(p, {"body": {"request": p["request"]}}, previous, src["known_ns"])
                check(
                    task
                    and task["due"]
                    and task["step"] == "PAPER_EVENT"
                    and _verify(
                        p,
                        d,
                        task,
                        previous["context"],
                        body,
                        body["known_ns"],
                        starts,
                        replay=replay,
                        source=src,
                    )
                    == proof,
                    "COLD_FRAME",
                )
            if provenance.active(p) and proof["kind"] != "frame":
                from src.experiments.double_play_study_control_v1 import _next

                task = _next(p, {"body": {"request": p["request"]}}, previous, src["known_ns"])
                check(
                    task
                    and task["due"]
                    and src["scope"] == _scope(p, task, d.identity)
                    and src["known_ns"] == body["known_ns"]
                    and encode(src["data"]) == encode(body["data"]),
                    "COLD_SCOPE",
                )
                provenance.compare(d, p, task, previous["context"], src, replay=replay)
            receipt = d.get("events", parent)
            check(
                proof["address"] == address(key, parent, proof["kind"])
                and digest(src) == proof["original"]
                and receipt["origin"] == proof
                and receipt["digest"] == proof["entry"]
                and receipt["reviewer"] == p["reviewer"],
                "CHANGED",
            )
            if proof["kind"] == "selection":
                sel = src["data"]["selection"]["body"]
                verify_assignment = replay.assignment if replay else assignment
                check(
                    verify_assignment(
                        src["assignment"],
                        src["session"],
                        sel["slot"],
                        src["revision"],
                        sel["selected_ns"],
                    )
                    == proof["selection"],
                    "ASSIGNMENT",
                )
            elif proof["kind"] == "shadow" and "outcome" in src["data"]:
                outcome_time(src["data"], src["known_ns"])
            elif proof["kind"] == "frame":
                ref = src["data"]["ref"]
                if provenance.active(p) and not frames.active(p):
                    i = previous["block"]
                    window = p["request"]["windows"][i]
                    task = dict(
                        block=i,
                        slot=5,
                        window=window,
                        start_ns=window["start_ns"],
                        end_ns=window["end_ns"],
                    )
                    check(
                        provenance.paper_start(d, p, task, src, proof["selection"])
                        == proof["start"],
                        "PAPER_START",
                    )
                check(src["data"]["model"]["source"] == digest([ref, proof["bodies"]]), "FRAME")
                refs, expected = histories.setdefault(ref["session"], ([], sha256()))
                refs.append(ref)
                for name in sources.routes(ref):
                    expected.update(bytes.fromhex(proof["bodies"][name]))
            chain = digest([chain, parent, proof])
            check(row["state"]["original_chain"] == chain, "CHAIN")
        tokens = (
            [row["delta"]["witness"]]
            if "delta" in row
            else row["state"].get("context", {}).get("witnesses", [])
        )
        for token in tokens:
            target = token["head"]
            if target not in witnessed:
                check(target == parent and d.get("witnesses", target) == token, "WITNESS")
                witnessed.add(target)
        if row["state"]["step"] == "REVIEW":
            closed = row["state"]["context"]
        parent = head
        if frames.active(p) and "delta" in row:
            # Deltas omit the context. Rebuild the exact historical prefix
            # before verifying the next event, including after compaction.
            ctx = previous["context"]
            ctx.update(row["state"]["context"])
            data = row["record"]["body"]["data"]
            for field, value in (
                ("prefix", data["append"]),
                ("archive", data["ref"]),
                ("witnesses", row["delta"]["witness"]),
            ):
                ctx[field].append(value)
                check(len(ctx[field]) == row["delta"]["count"], "COLD_PREFIX")
            row["state"]["context"] = ctx
        previous = row["state"]
    for session, (refs, expected) in histories.items():
        check(sources._originals(d.receiver, session, refs).digest() == expected.digest(), "BYTES")
    if replay is not None:
        # A long prefix must not hide a changed or missing rule at return.
        check(read(d.get("rules", p["rule"]), p["rule"]) == replay.rule(d, p), "RULE")
        check(digest(p) == key, "PROGRAM")
    return chain


_CAPACITY_PASSES = 4
_CAPACITY_RETRY_SECONDS = 0.1


class CapacityUnstable(ValueError):
    """No stable count for this turn. Never authorizes a receipt or a write."""

    def __init__(self):
        super().__init__("STUDY_ORIGINAL_STORAGE_UNSTABLE")


def _folder_stamp(path):
    info = os.stat(path, follow_symlinks=False)
    check(stat.S_ISDIR(info.st_mode), "STORAGE")
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def _public_stamp(public):
    try:
        return _folder_stamp(public)
    except FileNotFoundError:
        return None


def _entry_stat(entry, device, publications, *, refresh=False):
    """Only a later, singly linked JSON file in this directory can settle a publication."""
    try:
        # DirEntry.stat caches its first answer. Read the path again for the final check.
        if refresh:
            info = os.stat(entry.path, follow_symlinks=False)
        else:
            info = entry.stat(follow_symlinks=False)
    except FileNotFoundError:
        # publish_once links then unlinks a NamedTemporaryFile. durable_bytes_v1
        # renames a mkstemp file. Both must reappear as the same inode on recount.
        linked_temp = entry.name.startswith("tmp") and "." not in entry.name
        if not linked_temp and not re.fullmatch(r"\.publish-[a-z0-9_]{8}", entry.name):
            raise
        publications.add((os.path.dirname(entry.path), device, entry.inode()))
        return None
    if stat.S_ISDIR(info.st_mode):
        return info
    check(stat.S_ISREG(info.st_mode), "STORAGE")
    if info.st_nlink == 2:
        publications.add((os.path.dirname(entry.path), info.st_dev, info.st_ino))
        return None
    check(info.st_nlink == 1, "STORAGE")
    return info


def _capacity_pass(root, policy, publications, check_time):
    """Discard the entire count on a publication. Never discount staging bytes."""
    paths = [root.with_name(root.name + "-inputs")]
    public = root / "public"
    stamps = {}
    before = _public_stamp(public)
    if before is not None:
        check(public.resolve(strict=True) == public, "STORAGE")
        for path in public.iterdir():
            paths.append(path)
            check(len(paths) <= policy["captures"], "CAPTURES")
    measured = []
    missing = publications.copy()
    for path in paths:
        check_time()
        check(path.resolve(strict=True) == path, "STORAGE")
        total = 0
        pending = [path]
        while pending:
            folder = pending.pop()
            stamps[folder] = _folder_stamp(folder)
            device = stamps[folder][0]
            with os.scandir(folder) as entries:
                for entry in entries:
                    check_time()
                    info = _entry_stat(entry, device, publications)
                    if info is None:
                        return False
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                        continue
                    if missing and entry.name.endswith(".json"):
                        missing.discard((os.fspath(folder), info.st_dev, info.st_ino))
                    total += max(info.st_blocks * 512, info.st_size)
                    check(total <= policy["capture_bytes"], "CAPTURE_BYTES")
                    measured.append((entry, info))
    # A partial write can grow without changing the enclosing directory.
    for entry, old in measured:
        check_time()
        current = _entry_stat(entry, old.st_dev, publications, refresh=True)
        if (
            current is None
            or current.st_dev != old.st_dev
            or current.st_ino != old.st_ino
            or current.st_size != old.st_size
            or current.st_blocks != old.st_blocks
        ):
            return False
    # Include additions to already visited captures, nested directories and
    # the first public capture created while scanning the opening inputs.
    if any(_folder_stamp(folder) != stamp for folder, stamp in stamps.items()):
        return False
    if _public_stamp(public) != before:
        return False
    check(not missing, "STORAGE_PUBLICATION")
    return True


def check_capacity(folder, selection):
    """Count complete and partial attempts against the approved per-block budget."""
    from src.experiments.double_play_study_peer_v1 import check_time

    root = Path(folder)
    policy = limits(selection)
    publications = set()
    retry_stop = None

    def cutoff():
        check_time()
        if retry_stop is not None and monotonic() >= retry_stop:
            raise CapacityUnstable()

    for _ in range(_CAPACITY_PASSES):
        cutoff()
        if _capacity_pass(root, policy, publications, cutoff):
            cutoff()
            store.require_capacity(root, planned=policy["capture_bytes"])
            cutoff()
            return
        if retry_stop is None:
            retry_stop = monotonic() + _CAPACITY_RETRY_SECONDS
    raise CapacityUnstable()
