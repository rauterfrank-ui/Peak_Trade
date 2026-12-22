"""Private, restartable offline study journal. The consumer retains the last head externally."""

from contextlib import contextmanager, closing
from pathlib import Path
from hashlib import sha256
import os
import json
import sqlite3
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin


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


def latest(db, key):
    if not pin(key):
        raise ValueError("STUDY_ID")
    raw = parent = None
    n = 0
    for seq, raw, h in db.execute(
        "SELECT seq,payload,head FROM study_v1 WHERE study=? ORDER BY seq", (key,)
    ):
        n += 1
        if n != seq or _head(key, n, parent, raw) != h:
            raise ValueError("STUDY_CHAIN")
        parent = h
    if not n:
        return None
    state = json.loads(raw)["state"]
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


def append(db, key, state, record, now):
    seq = state.pop("sequence", 0) + 1
    parent = state.pop("head", None)
    ids = db.execute(
        "SELECT kind,value FROM used_v1 WHERE study=? ORDER BY kind,value", (key,)
    ).fetchall()
    state.update(used=digest(ids), at_ns=now)
    raw = encode(dict(state=state, record=record))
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
