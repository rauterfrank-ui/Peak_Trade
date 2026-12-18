"""Step 22. Explicit isolated replay only. Never polled by a slot or a scheduler."""

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4

from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target
from src.experiments import canonical_automated_offline_research_loop_v1 as owner
from src.experiments.double_play_feedback_v1 import digest, sealed

VERSION = "double_play_offline_cycle.v1"
REQUIRED = tuple(f"SL{i:02}" for i in range(10)) + ("STEP21",)
ROOT = Path("/tmp").resolve()
PREFIX = "peaktrade-sl10-replay-"


def require(condition, reason):
    if not condition:
        raise ValueError("SL10_" + reason)


def plain(value):
    if is_dataclass(value):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


def error(estimate, measured):
    for amount in (estimate, measured):
        require(isinstance(amount, str) and Decimal(amount).is_finite(), "AMOUNT")
    return str(abs(Decimal(estimate) - Decimal(measured)))


@dataclass(frozen=True)
class Source:
    session: str
    closed_ns: int
    due_ns: int
    dataset: str
    forecasts: tuple
    request: owner.CanonicalAutomatedOfflineResearchLoopRequestV1


def fingerprint(source):
    return digest(dict(version=VERSION, source=plain(source)))


def _validate(source):
    req = source.request
    require(
        type(req) is owner.CanonicalAutomatedOfflineResearchLoopRequestV1
        and req.experiment_memory_store
        is req.failure_memory_store
        is req.reality_gap_store
        is None,
        "STORE",
    )
    require(
        isinstance(source.session, str)
        and source.session.strip()
        and type(source.closed_ns) is type(source.due_ns) is int
        and 0 < source.closed_ns <= source.due_ns,
        "CLOSURE",
    )
    stamp_text = owner._utc_key(req.created_at)
    stamp = datetime.fromisoformat(stamp_text[:19] + "+00:00")
    delta = stamp - datetime(1970, 1, 1, tzinfo=timezone.utc)
    created_ns = (delta.days * 86400 + delta.seconds) * 10**9 + int(stamp_text[20:-1])
    require(
        req.created_at.endswith("Z") and source.closed_ns <= created_ns <= source.due_ns, "CREATED"
    )
    selected = [h for h in req.hypotheses if h.hypothesis_id == req.selected_hypothesis_id]
    require(
        len(selected) == 1
        and selected[0].identity_request.dataset_digest == source.dataset
        and owner.build_canonical_experiment_identity_v1(selected[0].identity_request)[
            "dataset_digest"
        ]
        == req.champion.experiment_identity["dataset_digest"],
        "DATASET",
    )
    for row in source.forecasts:
        require(
            set(row) == {"original", "frozen_ns", "known_ns", "currency", "estimate", "net"}
            and type(row["frozen_ns"]) is type(row["known_ns"]) is int
            and 0 < row["frozen_ns"] < row["known_ns"] <= source.closed_ns
            and row["currency"] in ("USD", "USDT")
            and isinstance(row["original"], str)
            and row["original"].strip(),
            "FORECAST",
        )
        error(row["estimate"], row["net"])


def manifest(sources, proofs):
    require(
        set(proofs) == set(REQUIRED)
        and all(isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in proofs.values()),
        "PREREQUISITES",
    )
    seen = set()
    jobs = []
    for source in sources:
        _validate(source)
        for key in [
            ("session", source.session),
            ("dataset", source.dataset),
            *(("original", x["original"]) for x in source.forecasts),
        ]:
            require(key not in seen, "DUPLICATE")
            seen.add(key)
        jobs.append(fingerprint(source))
    return dict(version=VERSION, scope="ISOLATED_REPLAY", proofs=proofs, jobs=jobs)


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _read(fd):
    entry = os.open("journal", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(entry, "rb") as f:
        info = os.fstat(entry)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "FILE")
        raw = f.read()
    packet = json.loads(raw)
    body = packet["body"]
    require(raw == _encode(sealed(body)) and body["version"] == VERSION, "CORRUPT")
    return body


def _save(fd, body):
    name = uuid4().hex
    entry = os.open(name, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=fd)
    with os.fdopen(entry, "wb") as f:
        f.write(_encode(sealed(body)))
        f.flush()
        os.fsync(f.fileno())
    os.replace(name, "journal", src_dir_fd=fd, dst_dir_fd=fd)
    os.fsync(fd)
    require(digest(_read(fd)) == digest(body), "READBACK")


def new_replay():
    root = Path(tempfile.mkdtemp(prefix=PREFIX, dir=ROOT))
    reject_reserved_learning_target(root / "journal")
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _save(
            fd,
            dict(
                version=VERSION, folder=root.name, inventory=[], proofs=None, records=[], ack=None
            ),
        )
    finally:
        os.close(fd)
    return root


def _ack(records):
    return digest(records) if records else None


def _check(records, jobs, now):
    seen = set()
    previous = 0
    for entry in records:
        job = entry["job"]
        require(
            set(entry) == {"job", "session", "published_ns", "scores", "loop"}
            and type(entry["published_ns"]) is int
            and job in jobs
            and job not in seen
            and previous <= entry["published_ns"] <= now
            and jobs[job].due_ns <= entry["published_ns"],
            "LINEAGE",
        )
        previous = entry["published_ns"]
        seen.add(job)
        owner.validate_canonical_automated_offline_research_loop_v1(entry["loop"])
        owner.validate_trial_binding_v1(entry["loop"], jobs[job].request)
        require(
            entry["session"] == jobs[job].session
            and digest(entry["scores"]) == digest(_scores(jobs[job])),
            "SCORES",
        )
    return seen


def _scores(source):
    return [
        dict(**row, absolute_error=error(row["estimate"], row["net"])) for row in source.forecasts
    ]


def _confirm(fd, body, now_ns):
    saved = _read(fd)
    require(digest(saved) == digest(body), "READBACK")
    saved["records"][-1]["published_ns"] = now_ns
    saved["ack"] = _ack(saved["records"])
    _save(fd, saved)
    return saved


def replay(root, sources, proofs, *, trusted, now_ns, slot_start_ns):
    """Pinned full inventory, including old sources. Logical clock in UTC nanoseconds."""
    require(type(now_ns) is type(slot_start_ns) is int and 0 < slot_start_ns <= now_ns, "CLOCK")
    require(root.parent == ROOT and root.name.startswith(PREFIX), "ROOT")
    reject_reserved_learning_target(root / "journal")
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, "ACCESS")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sources = tuple(sources)
        plan = manifest(sources, proofs)
        require(digest(plan) == trusted, "SEAL")
        jobs = dict(zip(plan["jobs"], sources, strict=True))
        body = _read(fd)
        require(
            set(body) == {"version", "folder", "inventory", "proofs", "records", "ack"}
            and isinstance(body["records"], list)
            and isinstance(body["inventory"], list)
            and body["inventory"] == sorted(set(body["inventory"])),
            "CORRUPT",
        )
        require(body["folder"] == root.name, "ROOT")
        require(body["proofs"] == (digest(proofs) if body["inventory"] else None), "VERSION")
        require(
            {row["job"] for row in body["records"]} <= set(body["inventory"]) <= jobs.keys()
            and all(s.closed_ns <= now_ns for s in sources),
            "INVENTORY",
        )
        seen = _check(body["records"], jobs, now_ns)
        if body["ack"] != _ack(body["records"]):
            require(body["records"] and body["ack"] == _ack(body["records"][:-1]), "ACK")
            body = _confirm(fd, body, now_ns)
        if sorted(jobs) != body["inventory"]:
            body["inventory"] = sorted(jobs)
            body["proofs"] = digest(proofs)
            _save(fd, body)
        due = sorted(
            (s.due_ns, key) for key, s in jobs.items() if key not in seen and s.due_ns <= now_ns
        )
        # Freeze every outstanding score before exposing any new development result.
        scored = {key: _scores(jobs[key]) for _, key in due}
        for _, key in due:
            source = jobs[key]
            _validate(source)
            require(fingerprint(source) == key, "CHANGED")
            result = owner.run_canonical_automated_offline_research_loop_v1(source.request)
            owner.validate_canonical_automated_offline_research_loop_v1(result)
            owner.validate_trial_binding_v1(result, source.request)
            require(
                fingerprint(source) == key
                and not result["automated_runtime_authority"]
                and result["promotion_authority"] == "NONE",
                "AUTHORITY",
            )
            body["proofs"] = digest(proofs)
            body["records"].append(
                dict(
                    job=key,
                    session=source.session,
                    published_ns=now_ns,
                    scores=scored[key],
                    loop=owner.canonical_record_payload_v1(result),
                )
            )
            _save(fd, body)
            body = _confirm(fd, body, now_ns)
        visible = [r for r in body["records"] if r["published_ns"] < slot_start_ns]
        return dict(
            ack=body["ack"],
            completed=len(body["records"]),
            new=len(due),
            pending=len(jobs) - len(body["records"]),
            development=visible,
            authority="NONE",
            training_allowed=False,
        )
    finally:
        os.close(fd)
