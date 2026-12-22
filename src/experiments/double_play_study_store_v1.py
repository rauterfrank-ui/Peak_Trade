"""Private, restartable offline study journal. The consumer retains the last head externally."""

from contextlib import contextmanager, closing
from pathlib import Path
from hashlib import sha256
import os
import json
import sqlite3
from functools import cache
import sys
import logging
import struct
import time
from threading import Lock, RLock
from weakref import WeakValueDictionary
import zlib
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin


_GIB = 1024**3
_connections = WeakValueDictionary()
_registry = Lock()


@contextmanager
def _local_transaction(file):
    """Keep simultaneous read-only and writable handles apart within this process.

    macOS returned SQLITE_IOERR_LOCK at BEGIN IMMEDIATE during concurrent
    read-only discovery. Other processes still synchronize through SQLite.
    Never retry a transaction or mask an I/O error.
    """
    with _registry:
        gate = _connections.setdefault((os.getpid(), file), RLock())
    if not gate.acquire(timeout=10):
        raise TimeoutError("STUDY_LOCAL_TRANSACTION")
    try:
        yield
    finally:
        gate.release()


@cache
def _pressure_query():
    """Bind the native function once. The measurement itself is never cached."""
    import ctypes

    query = ctypes.CDLL(None).sysctlbyname
    query.argtypes = (
        ctypes.c_char_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    )
    query.restype = ctypes.c_int
    return query


def _darwin_pressure():
    import ctypes

    query = _pressure_query()
    level = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(level))
    result = query(
        b"kern.memorystatus_vm_pressure_level", ctypes.byref(level), ctypes.byref(size), None, 0
    )
    if result != 0 or size.value != ctypes.sizeof(level):
        return "UNKNOWN"
    return {1: "NORMAL", 2: "WARN", 4: "CRITICAL"}.get(level.value, "UNKNOWN")


def _memory_pressure():
    """OS pressure signal on macOS, available-memory estimate on Linux."""
    try:
        if sys.platform == "darwin":
            return _darwin_pressure()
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
        AttributeError,
        ImportError,
    ):
        pass
    return "UNKNOWN"


def _load():
    # Run queue per logical CPU, not instantaneous CPU utilization.
    try:
        cores = os.cpu_count()
        return [v / cores for v in os.getloadavg()] if cores else None
    except (AttributeError, OSError):
        return None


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
    load = _load()
    busy = bool(load and min(load[:2]) >= 1)
    remaining = free - planned
    status = "OK"
    if remaining <= reserve or memory == "CRITICAL":
        status = "STOP"
    elif remaining <= 2 * reserve or memory != "NORMAL" or busy:
        status = "WARN"
    return dict(
        status=status,
        total_bytes=total,
        free_bytes=free,
        planned_bytes=planned,
        reserve_bytes=reserve,
        warning_bytes=2 * reserve,
        memory_pressure=memory,
        load_per_cpu=load,
        cpu_busy=busy,
    )


def require_capacity(directory, *, planned=0):
    snapshot = capacity(directory, planned=planned)
    if snapshot["status"] != "OK":
        logging.getLogger(__name__).warning("STUDY_CAPACITY %s %s", directory, snapshot)
    if snapshot["status"] == "STOP":
        raise ValueError("STUDY_CAPACITY_STOP")
    return snapshot


_SAMPLE_NS = 60 * 10**9
_SAMPLE_LIMIT = 1440


def _sample(db, snapshot):
    """Bounded operational history. Never part of evidence, policy or the study head."""
    at = time.time_ns()
    last = db.execute("SELECT max(at_ns) FROM capacity_v1").fetchone()[0]
    if last is not None and at - last < _SAMPLE_NS:
        return
    page = db.execute("PRAGMA page_size").fetchone()[0]
    size = db.execute("PRAGMA page_count").fetchone()[0] * page
    db.execute("INSERT INTO capacity_v1 VALUES (?,?,?)", (at, size, encode(snapshot)))
    db.execute(
        "DELETE FROM capacity_v1 WHERE at_ns <= (SELECT at_ns FROM capacity_v1 ORDER BY at_ns DESC LIMIT 1 OFFSET ?)",
        (_SAMPLE_LIMIT,),
    )
    trend = forecast(db)
    if trend and trend["warn_day"]:
        logging.getLogger(__name__).warning("STUDY_CAPACITY_FORECAST %s", trend)


def forecast(db):
    """Approximate with observed net change, keeping volume and journal separate."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='capacity_v1'"
    ).fetchone():
        return None
    rows = db.execute(
        "SELECT at_ns,size,snapshot FROM capacity_v1 ORDER BY at_ns DESC LIMIT ?", (_SAMPLE_LIMIT,)
    ).fetchall()
    if not rows:
        return None
    end, size, raw = rows[0]
    now = json.loads(raw)
    start, initial, first = rows[-1]
    elapsed = (end - start) / 1e9
    result = dict(
        samples=len(rows),
        seconds=elapsed,
        last_ns=end,
        journal_bytes=size,
        journal_bytes_per_day=None,
        volume_bytes_per_day=None,
        days_to_reserve=None,
        warn_day=False,
    )
    if elapsed < 300 or len(rows) < 3:
        return result
    old = json.loads(first)
    if old["total_bytes"] != now["total_bytes"]:
        return result
    journal = (size - initial) * 86400 / elapsed
    volume = (old["free_bytes"] - now["free_bytes"]) * 86400 / elapsed
    # Volume change may include journal growth. Do not count those bytes twice.
    rate = max(volume, journal)
    days = max(0, now["free_bytes"] - now["reserve_bytes"]) / rate if rate > 0 else None
    result.update(
        journal_bytes_per_day=journal,
        volume_bytes_per_day=volume,
        days_to_reserve=days,
        warn_day=days is not None and days <= 1,
    )
    return result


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
    with (
        _local_transaction(file),
        closing(sqlite3.connect(file, timeout=10, isolation_level=None)) as db,
    ):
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
        db.execute(
            "CREATE TABLE IF NOT EXISTS capacity_v1(at_ns INTEGER PRIMARY KEY,size INTEGER NOT NULL,snapshot BLOB NOT NULL)"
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


# Closed blocks contain their original byte sequence and a fresh full checkpoint.
# The checkpoint head commits to the compressed bytes as well as the preceding
# checkpoint. Existing standalone JSON rows remain readable.
_ARCHIVE = b"PTA1"
_PLAIN = b"PTU1"
_HEADER = struct.Struct(">4sQQ")
_MAX_BLOCK = 32 * 1024**2


def _parts(raw):
    if raw.startswith(_PLAIN):
        return None, None, raw[4:]
    if not raw.startswith(_ARCHIVE):
        return None, None, raw
    if len(raw) < _HEADER.size:
        raise ValueError("STUDY_ARCHIVE")
    _, first, size = _HEADER.unpack_from(raw)
    end = _HEADER.size + size
    if not first or not size or end >= len(raw):
        raise ValueError("STUDY_ARCHIVE")
    return first, raw[_HEADER.size : end], raw[end:]


def _expand(packet):
    decoder = zlib.decompressobj()
    try:
        data = decoder.decompress(packet, _MAX_BLOCK + 1)
    except zlib.error as exc:
        raise ValueError("STUDY_ARCHIVE") from exc
    if len(data) > _MAX_BLOCK or not decoder.eof or decoder.unused_data or not data.endswith(b"\n"):
        raise ValueError("STUDY_ARCHIVE")
    return data


def _close_block(db, key, seq, parent, raw):
    """Bound peak workspace. Very large blocks can stay as ordinary checked rows."""
    prev = db.execute(
        "SELECT seq,head FROM study_v1 WHERE study=? AND substr(payload,1,4) IN (?,?) ORDER BY seq DESC LIMIT 1",
        (key, _ARCHIVE, _PLAIN),
    ).fetchone()
    start, base = prev if prev else (0, None)
    if start + 1 >= seq:
        raise ValueError("STUDY_ARCHIVE")
    size = db.execute(
        "SELECT sum(length(payload)+65) FROM study_v1 WHERE study=? AND seq>?", (key, start)
    ).fetchone()[0]
    if size and size > _MAX_BLOCK:
        return _PLAIN + raw, parent, None
    buf = bytearray()
    last = base
    count = start
    for n, data, h in db.execute(
        "SELECT seq,payload,head FROM study_v1 WHERE study=? AND seq>? ORDER BY seq", (key, start)
    ):
        count += 1
        if n != count or _head(key, n, last, data) != h or b"\n" in data:
            raise ValueError("STUDY_CHAIN")
        if len(buf) + len(data) + 65 > _MAX_BLOCK:
            return _PLAIN + raw, parent, None
        buf.extend(h.encode("ascii"))
        buf.extend(data)
        buf.append(10)
        last = h
    if count != seq - 1 or last != parent:
        raise ValueError("STUDY_CHAIN")
    packet = zlib.compress(buf, level=3)
    if _expand(packet) != buf:
        raise ValueError("STUDY_ARCHIVE")
    return _HEADER.pack(_ARCHIVE, start + 1, len(packet)) + packet + raw, base, start + 1


def _checked_rows(db, key):
    """Check all stored bytes including every archived block before returning state."""
    parent = None
    n = 0
    for seq, raw, h in db.execute(
        "SELECT seq,payload,head FROM study_v1 WHERE study=? ORDER BY seq", (key,)
    ):
        if not isinstance(raw, bytes) or _head(key, seq, parent, raw) != h:
            raise ValueError("STUDY_CHAIN")
        first, packet, body = _parts(raw)
        if (first is None and seq != n + 1) or (
            first is not None and (first != n + 1 or first >= seq)
        ):
            raise ValueError("STUDY_CHAIN")
        yield seq, h, body, first, packet
        parent = h
        n = seq


def checkpoint_records(db, key):
    """Checked current records and completed verdicts, without expanding Paper history."""
    for _, _, raw, _, _ in _checked_rows(db, key):
        if not raw.startswith(b'{"delta":'):
            yield json.loads(raw)["record"]


def journal_rows(db, key):
    """Lossless audit and cold export, including every original signed ingress."""
    parent = None
    for seq, head, body, first, packet in _checked_rows(db, key):
        if packet is not None:
            current = first
            for line in _expand(packet).splitlines():
                raw = line[64:]
                h = _head(key, current, parent, raw)
                if line[:64] != h.encode("ascii"):
                    raise ValueError("STUDY_ARCHIVE")
                yield current, raw, h
                current += 1
                parent = h
            if current != seq:
                raise ValueError("STUDY_ARCHIVE")
        yield seq, body, head
        parent = head


def latest(db, key):
    if not pin(key):
        raise ValueError("STUDY_ID")
    anchor = parent = None
    changes = []
    n = 0
    for n, parent, raw, _, _packet in _checked_rows(db, key):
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


def append(db, key, state, record, now, *, previous=None, close_block=False):
    seq = state.pop("sequence", 0) + 1
    parent = state.pop("head", None)
    ids = db.execute(
        "SELECT kind,value FROM used_v1 WHERE study=? ORDER BY kind,value", (key,)
    ).fetchall()
    state.update(used=digest(ids), at_ns=now)
    raw = encode(_pack(state, record, previous))
    first = snapshot = None
    file = db.execute("PRAGMA database_list").fetchone()[2]
    directory = Path(file).parent
    if close_block:
        if not previous or previous["step"] != "REVIEW" or not {"peer", "record"} <= record.keys():
            raise ValueError("STUDY_ARCHIVE")
        pressure = require_capacity(directory, planned=2 * len(raw))
        if pressure["cpu_busy"] or pressure["memory_pressure"] != "NORMAL":
            raw = _PLAIN + raw
        else:
            raw, parent, first = _close_block(db, key, seq, parent, raw)
    if close_block or state.get("step") != "STOP":
        # Allow room for the append plus rollback pages. Emergency aborts
        # remain possible from the reserve even after admission has closed.
        extra = (
            0
            if first is None
            else db.execute(
                "SELECT sum(length(payload)) FROM study_v1 WHERE study=? AND seq>=?", (key, first)
            ).fetchone()[0]
        )
        snapshot = require_capacity(directory, planned=2 * (len(raw) + extra))
    head = _head(key, seq, parent, raw)
    db.execute("INSERT INTO study_v1 VALUES (?,?,?,?)", (key, seq, raw, head))
    if db.execute("SELECT payload FROM study_v1 WHERE head=?", (head,)).fetchone() != (raw,):
        raise ValueError("STUDY_READBACK")
    if first is not None:
        # Only after compression roundtrip, insert and readback. The enclosing
        # transaction restores every hot row on any interruption.
        deleted = db.execute(
            "DELETE FROM study_v1 WHERE study=? AND seq>=? AND seq<?", (key, first, seq)
        ).rowcount
        if deleted != seq - first:
            raise ValueError("STUDY_ARCHIVE")
    if snapshot is not None:
        _sample(db, snapshot)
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
    with (
        _local_transaction(file),
        closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db,
    ):
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def last_message(db, key, sequence):
    pair = db.execute(
        "SELECT a.head,b.payload FROM study_v1 a JOIN study_v1 b ON a.study=b.study AND a.seq=b.seq-1 WHERE b.study=? AND b.seq=?",
        (key, sequence),
    ).fetchone()
    if pair is not None and not pair[1].startswith(_ARCHIVE):
        return json.loads(_parts(pair[1])[2])["record"], pair[0]
    previous = None
    for seq, message, h in journal_rows(db, key):
        if seq == sequence:
            return json.loads(message)["record"], previous
        previous = h
    raise ValueError("STUDY_MESSAGE")
