"""I39. Consume one isolated Paper stream from stdin. No timer or service installation."""

import argparse
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from src.experiments import double_play_window_worker_v1 as worker
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read

MODULE = "scripts.ops.run_double_play_window_worker_v1"
RETRY = 75


def _decode(raw):
    return json.loads(raw, object_pairs_hook=worker.journal._unique_fields)


def _once(root, raw):
    return subprocess.run(
        [
            str(Path(__file__).resolve().parents[2] / "scripts/pt"),
            "-B",
            "-m",
            MODULE,
            str(root),
            "--once",
        ],
        input=raw,
        capture_output=True,
        timeout=120,
    )


def _deliver(root, trusted, event):
    raw = encode(dict(trusted=trusted, event=event))
    event = _decode(raw)["event"]
    for delay in (0.1, 0.3, 0.9, None):
        try:
            child = _once(root, raw)
        except subprocess.TimeoutExpired:
            child = None
        if child is not None and child.returncode == 0:
            receipt = _decode(child.stdout)
            body = read(receipt, receipt["sha256"])
            expected = {trusted}
            if event is not None:
                expected.add(worker._chain(trusted, event))
            worker.require(
                body["schema"] == worker.VERSION
                and body["authority"] == "NONE"
                and pin(body["head"])
                and body["head"] in expected
                and (event is None or body["delivery"] == digest(event)),
                "REPLY",
            )
            return receipt
        if child is not None and child.returncode > 0 and child.returncode != RETRY:
            reason = (child.stdout or b"").strip()
            if re.fullmatch(rb"I[0-9]+_[A-Z0-9_]+", reason):
                raise ValueError(reason.decode())
            raise RuntimeError("I39_WORKER_STOP", child.returncode)
        if delay is None:
            raise RuntimeError("I39_RETRY_EXHAUSTED")
        time.sleep(delay)


def supervise(root, events, *, trusted=None):
    """Apply backpressure. Keep the unacknowledged message until the child commits."""
    for event in events:
        receipt = _deliver(root, trusted, event)
        trusted = receipt["body"]["head"]
        yield receipt


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--trusted")
    mode.add_argument("--once", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.once:
        try:
            out = worker.advance(args.root, **_decode(sys.stdin.read()))
        except ValueError as exc:
            if re.fullmatch(r"I[0-9]+_[A-Z0-9_]+", str(exc)):
                print(exc)
                return 1
            raise
        except sqlite3.OperationalError as exc:
            # Python 3.10 lacks sqlite_errorcode. SQLite primary codes 5 and 6 are BUSY and LOCKED.
            if getattr(exc, "sqlite_errorcode", 0) & 255 in (5, 6) or str(exc) in (
                "database is locked",
                "database table is locked",
            ):
                return RETRY
            raise
        print(encode(out["receipt"]).decode(), flush=True)
    else:
        for receipt in supervise(args.root, map(_decode, sys.stdin), trusted=args.trusted):
            print(encode(receipt).decode(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
