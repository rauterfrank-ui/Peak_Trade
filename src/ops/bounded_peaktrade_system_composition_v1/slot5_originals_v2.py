"""Exclusive publication of scheduled Paper 5 public originals. No orders or sessions."""

from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Lock

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    canonical_bytes_v1,
    fsync_dir_v1,
)


def capture_folder(path):
    if path.name == "stale-get":
        path = path.parent
    if path.parent.name == "public":
        return bool(re.fullmatch(r"scheduled-[1-9][0-9]*-s5", path.parent.parent.name))
    if re.fullmatch(r"opening-market-[0-9]{8}T[0-9]{12}Z", path.name):
        return bool(
            re.fullmatch(r"scheduled-[1-9][0-9]*-s5", path.parent.name)
            and path.parent.parent.name == path.parent.name + "-entry"
        )
    return bool(re.fullmatch(r"scheduled-[1-9][0-9]*-s5-inputs", path.name))


def _verify(path, data):
    if (
        path.resolve(strict=True) != path
        or not path.is_file()
        or path.stat().st_nlink != 1
        or path.read_bytes() != data
    ):
        raise ValueError("PAPER5_ORIGINAL_CONFLICT")


def publish_once(path: Path, data: bytes):
    """The first writer wins. An uncertain sync is retried only for identical bytes."""
    if path.parent.resolve(strict=True) != path.parent:
        raise ValueError("PAPER5_ORIGINAL_PATH")
    if not os.path.lexists(path):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                # A reader seeing the transient second link must fail closed.
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    pass
            finally:
                tmp.unlink(missing_ok=True)
    _verify(path, data)
    fsync_dir_v1(path.parent)


@contextmanager
def retain_once(folder):
    """Serialize whole attempts, including the transport's parallel callbacks."""
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve(strict=True) != folder:
        raise ValueError("PAPER5_ORIGINAL_PATH")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        manifest = folder / "receipts.json"
        existing = os.path.lexists(manifest)
        if existing:
            old = json.loads(manifest.read_bytes())
            _verify(manifest, canonical_bytes_v1(old))
        else:
            # The opening owner records the retry or WS fallback *before*
            # collection. Neither sidecar is an original response or an
            # indication that the new attempt already acquired a market.
            allowed = (
                {"slot5-retry.json", "funding-fallback.json"}
                if folder.name.startswith("opening-market-") and capture_folder(folder)
                else set()
            )
            if any(p.name not in allowed for p in folder.glob("*.json")):
                raise ValueError("PAPER5_ORIGINAL_INCOMPLETE")
        records = {}
        lock = Lock()

        def retain(name, result, body):
            if not re.fullmatch("[a-z][a-z0-9-]*", name) or name == "receipts":
                raise ValueError("PAPER5_ORIGINAL_NAME")
            path = folder / (name + ".json")
            meta = asdict(result)
            del meta["payload"]
            row = dict(meta, file=str(path))
            with lock:
                if existing:
                    if old.get(name) != row:
                        raise ValueError("PAPER5_ORIGINAL_CONFLICT")
                    _verify(path, body)
                else:
                    if name in records and row != records[name]:
                        raise ValueError("PAPER5_ORIGINAL_CONFLICT")
                    publish_once(path, body)
                records[name] = row

        try:
            yield retain
        except BaseException:
            if not existing:
                publish_once(folder / "incomplete.json", canonical_bytes_v1(dict(complete=False)))
                publish_once(manifest, canonical_bytes_v1(records))
            raise
        else:
            publish_once(manifest, canonical_bytes_v1(records))
        for parent in folder.parents:
            fsync_dir_v1(parent)
    finally:
        os.close(fd)
