"""Non-live study admission across processes on the same host."""

import fcntl
import json
import os
from pathlib import Path

from scripts.ops.autonomy_control_v1 import steuerung as ctl
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import double_play_study_store_v1 as store
from src.experiments.double_play_comparison_lock_v1 import digest, pin
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def folders(c):
    names = ["root", "owner", "inbox", "requests", "checkpoints"]
    if "learning_store" in c.cfg:
        names.append("learning_store")
    paths = {name: Path(c.cfg[name]) for name in names}
    paths["receiver"] = c.directory.receiver
    paths["budget"] = Path(c.cfg["operations"]["budget"])
    require(
        all(p.resolve(strict=True) == p and p.is_dir() for p in paths.values()), "STUDY_STORAGE"
    )
    return paths


def proposal(c):
    paths = folders(c)
    ops = c.cfg["operations"]
    per = ops["bytes_per_block"]
    count = len(c.p["request"]["windows"])
    require(
        count > 0
        and set(per) == set(paths)
        and all(type(v) is int and v > 0 for v in per.values()),
        "STUDY_ESTIMATE",
    )
    amounts = {}
    volumes = {}
    for name, p in paths.items():
        key = str(p.stat().st_dev)
        amounts[key] = amounts.get(key, 0) + per[name] * count
        volumes[key] = p
    claim = dict(bytes=amounts, binding=digest([c.cfg, str(c.directory.receiver)]))
    return paths["budget"], volumes, claim


def inspect(c, *, commit=False, release=False):
    """Reserve projected space before registration. Unknown work stays charged after crashes."""
    root, volumes, claim = proposal(c)
    require(
        pin(c.key) and root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077,
        "STUDY_BUDGET",
    )
    path = root / "allocations.json"
    if commit:
        require_nonlive_write_paths_v1(path)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if commit else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        rows = json.loads(ctl.private(path)) if os.path.lexists(path) else {}
        require(
            isinstance(rows, dict)
            and all(
                pin(k)
                and pin(v["binding"])
                and v["bytes"]
                and all(type(n) is int and n > 0 for n in v["bytes"].values())
                for k, v in rows.items()
            ),
            "STUDY_LEDGER",
        )
        existing = rows.get(c.key)
        require(existing is None or existing == claim, "STUDY_ALLOCATION_CHANGED")
        if release:
            require(commit and c.snapshot()["step"] in ("DONE", "STOP"), "STUDY_ACTIVE")
            rows.pop(c.key, None)
            status = "RELEASED"
        else:
            rows[c.key] = claim
            signals = [
                store.capacity(folder, planned=sum(v["bytes"].get(k, 0) for v in rows.values()))
                for k, folder in volumes.items()
            ]
            if any(s["status"] == "STOP" for s in signals):
                return "STORAGE_STOP"
            if any(
                s["memory_pressure"] != "NORMAL" or s["load_per_cpu"] is None or s["cpu_busy"]
                for s in signals
            ):
                return "HOST_BUSY"
            if any(s["status"] == "WARN" for s in signals):
                return "RESERVE_WARN"
            status = "OK"
        if commit and (existing is None) != release:
            ctl.dump(path, rows)
            require(json.loads(ctl.private(path)) == rows, "STUDY_LEDGER_READBACK")
        return status
    except BlockingIOError:
        return "BUDGET_BUSY"
    finally:
        os.close(fd)


def admit(c):
    if "operations" in c.cfg:
        state = inspect(c, commit=True)
        require(state == "OK", "STUDY_" + state)
