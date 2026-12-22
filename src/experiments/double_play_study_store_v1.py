"""Private, restartable offline study journal. The consumer retains the last head externally."""

from contextlib import contextmanager, closing
from pathlib import Path
from hashlib import sha256
import os
import json
import sqlite3
import subprocess
import sys
import logging
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin


_GIB = 1024**3


def _memory_pressure():
    """OS pressure signal on macOS, available-memory estimate on Linux."""
    try:
        if sys.platform == "darwin":
            level = int(
                subprocess.check_output(
                    ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                    stderr=subprocess.DEVNULL,
                    timeout=1,
                )
            )
            return {1: "NORMAL", 2: "WARN", 4: "CRITICAL"}.get(level, "UNKNOWN")
        if sys.platform.startswith("linux"):
            fields = {
                line.split(":")[0]: int(line.split()[1])
                for line in Path("/proc/meminfo").read_text().splitlines()
                if line.startswith(("MemTotal:", "MemAvailable:"))
            }
            pct = 100 * fields["MemAvailable"] / fields["MemTotal"]
            return "CRITICAL" if pct < 5 else "WARN" if pct < 10 else "NORMAL"
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        ZeroDivisionError,
        subprocess.SubprocessError,
    ):
        pass
    return "UNKNOWN"


def capacity(directory, *, planned=0):
    """Read-only telemetry. This reserve applies only to the offline research writer."""
    if type(planned) is not int or planned < 0:
        raise ValueError("STUDY_PLANNED_BYTES")
    usage = os.statvfs(directory)
    total = usage.f_blocks * usage.f_frsize
    free = usage.f_bavail * usage.f_frsize
    if total <= 0 or free < 0:
        raise ValueError("STUDY_CAPACITY_UNKNOWN")
    reserve = min(10 * _GIB, max(_GIB, total // 20))
    memory = _memory_pressure()
    remaining = free - planned
    status = "OK"
    if remaining <= reserve or memory == "CRITICAL":
        status = "STOP"
    elif remaining <= 2 * reserve or memory != "NORMAL":
        status = "WARN"
    return dict(
        status=status,
        total_bytes=total,
        free_bytes=free,
        planned_bytes=planned,
        reserve_bytes=reserve,
        warning_bytes=2 * reserve,
        memory_pressure=memory,
    )


def require_capacity(directory, *, planned=0):
    snapshot = capacity(directory, planned=planned)
    if snapshot["status"] != "OK":
        logging.getLogger(__name__).warning("STUDY_CAPACITY %s %s", directory, snapshot)
    if snapshot["status"] == "STOP":
        raise ValueError("STUDY_CAPACITY_STOP")


@contextmanager
def locked(root):
    root = Path(root)
    if (
        root.resolve(strict=True) != root
        or not root.is_dir()
        or root.stat().st_uid != os.getuid()
        or root.stat().st_mode & 0o077
    ):
        raise ValueError("STUDY_PRIVATE_ROOT")
    file = root / "study-v1.sqlite"
    require_nonlive_write_paths_v1(
        file, *(Path(str(file) + suffix) for suffix in ("-journal", "-wal", "-shm"))
    )
    with closing(sqlite3.connect(file, timeout=10, isolation_level=None)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA fullfsync=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS economic_v1(proposal TEXT,kind TEXT,packet BLOB NOT NULL,PRIMARY KEY(proposal,kind))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS study_v1(study TEXT,seq INTEGER,payload BLOB NOT NULL,head TEXT UNIQUE,PRIMARY KEY(study,seq))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS used_v1(kind TEXT,value TEXT,study TEXT,PRIMARY KEY(kind,value))"
        )
        yield db
        db.commit()


def claim(db, key, kind, value):
    if not isinstance(value, str) or not value:
        raise ValueError("STUDY_ID")
    if not db.execute("INSERT OR IGNORE INTO used_v1 VALUES (?,?,?)", (kind, value, key)).rowcount:
        raise ValueError("STUDY_REUSE_" + kind.upper())


def _head(key, n, parent, raw):
    return digest([key, n, parent, sha256(raw).hexdigest()])


_SERIES = ("prefix", "archive", "witnesses")


def _pack(state, record, previous):
    """Keep the original signed message once. Deltas only extend a witnessed Paper head."""
    data = record.get("body", {}).get("data", {})
    if not (
        previous and state["step"] == "PAPER_EVENT" and "pending" in state and "append" in data
    ):
        return dict(state=state, record=record)
    old = previous["context"]
    ctx = state["context"]
    count = len(ctx["prefix"])
    # The first point inherits a Shadow witness, not a Paper parent.
    if count == 1:
        return dict(state=state, record=record)
    if (
        previous["step"] != "PAPER_EVENT"
        or record["body"]["parent"] != previous["head"]
        or data["kind"] not in ("POINT", "CAPTURE")
        or not old.keys() <= ctx.keys()
        or any(len(ctx[k]) != count or ctx[k][:-1] != old.get(k, []) for k in _SERIES)
        or ctx["prefix"][-1] != data["append"]
        or ctx["archive"][-1] != data["ref"]
        or ctx["witnesses"][-1]["head"] != previous["head"]
    ):
        raise ValueError("STUDY_EXTENSION")
    changed = {
        k: v
        for k, v in ctx.items()
        if k not in _SERIES and (k not in old or encode(old[k]) != encode(v))
    }
    return dict(
        delta=dict(count=count, witness=ctx["witnesses"][-1]),
        state=dict(state, context=changed),
        record=record,
    )


def _restore(anchor, changes):
    state = json.loads(anchor)["state"]
    for raw in changes:
        change = json.loads(raw)
        delta = change["delta"]
        ctx = state["context"]
        state = change["state"]
        ctx.update(state["context"])
        message = change["record"]["body"]
        data = message["data"]
        if message["parent"] != delta["witness"]["head"]:
            raise ValueError("STUDY_EXTENSION")
        for k, value in zip(_SERIES, (data["append"], data["ref"], delta["witness"]), strict=True):
            rows = ctx.setdefault(k, [])
            rows.append(value)
            if len(rows) != delta["count"]:
                raise ValueError("STUDY_EXTENSION")
        state["context"] = ctx
    return state


def latest(db, key):
    if not pin(key):
        raise ValueError("STUDY_ID")
    anchor = parent = None
    changes = []
    n = 0
    for seq, raw, h in db.execute(
        "SELECT seq,payload,head FROM study_v1 WHERE study=? ORDER BY seq", (key,)
    ):
        n += 1
        if n != seq or _head(key, n, parent, raw) != h:
            raise ValueError("STUDY_CHAIN")
        parent = h
        # encode() sorts keys. Complete checkpoints supersede prior deltas,
        # but every historical byte still participates in the chain check.
        if raw.startswith(b'{"delta":'):
            if anchor is None:
                raise ValueError("STUDY_EXTENSION")
            changes.append(raw)
        else:
            anchor = raw
            changes.clear()
    if not n:
        return None
    state = _restore(anchor, changes)
    ids = db.execute(
        "SELECT kind,value FROM used_v1 WHERE study=? ORDER BY kind,value", (key,)
    ).fetchall()
    for kind, value in ids:
        if kind.startswith("dev:") and db.execute(
            "SELECT study FROM used_v1 WHERE kind=? AND value=?", (kind.split(":")[-1], value)
        ).fetchone() != ("development",):
            raise ValueError("STUDY_REGISTRY")
    if state["used"] != digest(ids):
        raise ValueError("STUDY_REGISTRY")
    return dict(state, head=parent, sequence=n)


def append(db, key, state, record, now, *, previous=None):
    seq = state.pop("sequence", 0) + 1
    parent = state.pop("head", None)
    ids = db.execute(
        "SELECT kind,value FROM used_v1 WHERE study=? ORDER BY kind,value", (key,)
    ).fetchall()
    state.update(used=digest(ids), at_ns=now)
    raw = encode(_pack(state, record, previous))
    if state.get("step") != "STOP":
        # Allow room for the append plus rollback pages. Emergency aborts
        # remain possible from the reserve even after admission has closed.
        file = db.execute("PRAGMA database_list").fetchone()[2]
        require_capacity(Path(file).parent, planned=2 * len(raw))
    head = _head(key, seq, parent, raw)
    db.execute("INSERT INTO study_v1 VALUES (?,?,?,?)", (key, seq, raw, head))
    if db.execute("SELECT payload FROM study_v1 WHERE head=?", (head,)).fetchone() != (raw,):
        raise ValueError("STUDY_READBACK")
    return dict(state, head=head, sequence=seq)


def reserve(db, kind, value, key=None):
    """Multiple studies may share training inputs. Never sample them as independent."""
    if key is not None:
        db.execute(
            "INSERT OR IGNORE INTO used_v1 VALUES (?,?,?)", ("dev:" + key + ":" + kind, value, key)
        )
    owner = db.execute(
        "SELECT study FROM used_v1 WHERE kind=? AND value=?", (kind, value)
    ).fetchone()
    if owner is None:
        claim(db, "development", kind, value)
    elif owner != ("development",):
        raise ValueError("STUDY_DEVELOPMENT_REUSE")


def audit_others(db, key):
    """Do not allow a deleted claim in an earlier study to release a used source."""
    for (other,) in db.execute("SELECT DISTINCT study FROM study_v1 WHERE study<>?", (key,)):
        latest(db, other)


@contextmanager
def reader(root):
    root = Path(root)
    file = root / "study-v1.sqlite"
    if file.resolve(strict=True) != file or not file.is_file() or file.stat().st_nlink != 1:
        raise ValueError("STUDY_READER")
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def last_message(db, key, sequence):
    previous, message = db.execute(
        "SELECT a.head,b.payload FROM study_v1 a JOIN study_v1 b ON a.study=b.study AND a.seq=b.seq-1 WHERE b.study=? AND b.seq=?",
        (key, sequence),
    ).fetchone()
    return json.loads(message)["record"], previous
