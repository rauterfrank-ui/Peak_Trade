"""Non-live study admission across processes on the same host."""

import fcntl
import json
import os
from pathlib import Path
import tempfile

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
    # Two slot receipts, refusal records, immutable handoff and successor journal.
    extra = dict(receiver=32768, requests=32768, root=16384)
    if "originals" in c.p:
        from src.experiments.double_play_study_originals_v2 import limits

        bounds = limits(c.p)
        # Existing per-block estimates include the base journal and normal mail.
        # Reserve the full additional input inventory, one staging area and
        # origin links in the journal and both copies of each reviewer receipt.
        n = bounds["events"] + 4
        size = bounds["packet_bytes"]
        extra["receiver"] += (bounds["captures"] + 1) * bounds["capture_bytes"]
        extra["owner"] = (n + 1) * size + 2 * n * 4096
        extra["root"] += 2 * n * 4096
        if "shadow_bytes" in bounds:
            # Six external notices and staging, one host preparation per slot.
            extra["receiver"] += bounds["shadow_bytes"] + 2 * size
            extra["owner"] += 8 * size
        if "measurement" in bounds:
            # Seven upstream inputs, phase, two witnesses, load log and staging.
            extra["owner"] += 13 * size
            from . import quelle

            if quelle.enabled(c):
                # Signed partner facts, including the two basis sets, plus staging.
                extra["owner"] += 20 * size
                if "qualification" in ops:
                    from . import eignung

                    # Session files outside the bounded evidence tree, on the receiver volume.
                    extra["receiver"] += eignung.policy(c.cfg)["session_extra_bytes"]
                # Up to three statuses per input, both health records and staging.
                extra["requests"] += (7 * 3 + 2 + 1) * size
        if "timing" in bounds:
            extra["owner"] += size
            extra["requests"] += size
        if "paper" in bounds:
            # Separate load, decision cursors, settlement receipts and staging.
            extra["receiver"] += (2 * n + 2) * size
            extra["owner"] += (n + 2) * size
            extra["root"] += n * size
    amounts = {}
    volumes = {}
    for name, p in paths.items():
        key = str(p.stat().st_dev)
        amounts[key] = amounts.get(key, 0) + (per[name] + extra.get(name, 0)) * count
        volumes[key] = p
    claim = dict(bytes=amounts, binding=digest([c.cfg, str(c.directory.receiver)]))
    return paths["budget"], volumes, claim


def _validate(rows):
    require(
        isinstance(rows, dict)
        and all(
            pin(k)
            and isinstance(v, dict)
            and set(v) == {"binding", "bytes"}
            and pin(v["binding"])
            and isinstance(v["bytes"], dict)
            and v["bytes"]
            and all(dev.isdecimal() and type(n) is int and n > 0 for dev, n in v["bytes"].items())
            for k, v in rows.items()
        ),
        "STUDY_LEDGER",
    )
    return rows


def _committed(root):
    folder = root / "reservations-v1"
    require(
        folder.resolve() == folder
        and folder.is_dir()
        and folder.stat().st_uid == os.getuid()
        and not folder.stat().st_mode & 0o077,
        "STUDY_LEDGER_SCOPE",
    )
    packet = json.loads(ctl.private(folder / "committed.json"))
    require(
        isinstance(packet, dict) and set(packet) == {"body", "digest"}, "STUDY_LEDGER_INTEGRITY"
    )
    body = packet["body"]
    require(
        isinstance(body, dict)
        and set(body) == {"budget", "rows", "before"}
        and packet["digest"] == digest(body)
        and body["budget"] == str(root)
        and pin(body["before"]),
        "STUDY_LEDGER_INTEGRITY",
    )
    return _validate(body["rows"]), body["before"]


def _mirror(path, rows):
    ctl.dump(path, rows)
    require(json.loads(ctl.private(path)) == rows, "STUDY_LEDGER_READBACK")


def _save(root, path, rows, before):
    # Commit the allocation set first. A crash may leave a stale JSON view.
    # The preceding digest also covers interrupted releases.
    folder = root / "reservations-v1"
    body = dict(budget=str(root), rows=rows, before=before)
    packet = dict(body=body, digest=digest(body))
    require_nonlive_write_paths_v1(folder / "committed.json")
    if not os.path.lexists(folder):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            ctl.dump(Path(tmp) / "committed.json", packet)
            os.rename(tmp, folder)
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    else:
        ctl.dump(folder / "committed.json", packet)
    require(_committed(root) == (rows, before), "STUDY_LEDGER_READBACK")
    _mirror(path, rows)


def inspect(c, *, commit=False, release=False, check_released=False, projected_blocks=0):
    """Reserve projected space before registration. Unknown work stays charged after crashes."""
    require(
        type(projected_blocks) is int
        and projected_blocks >= 0
        and (not projected_blocks or not (commit or release or check_released)),
        "STUDY_PROJECTION_ONLY",
    )
    root, volumes, claim = proposal(c)
    # Forecast an additional study at the same per-block cost. Never store this amount.
    extra = (
        {
            dev: amount // len(c.p["request"]["windows"]) * projected_blocks
            for dev, amount in claim["bytes"].items()
        }
        if projected_blocks
        else {}
    )
    return _inspect(
        root,
        volumes,
        c.key,
        claim,
        extra=extra,
        commit=commit,
        release=release,
        check_released=check_released,
        terminal=lambda: c.snapshot()["step"] in ("DONE", "STOP"),
    )


def _inspect(
    root,
    volumes,
    key,
    claim,
    *,
    extra,
    commit,
    release=False,
    check_released=False,
    terminal=None,
    require_existing=False,
    cycle=False,
    terminal_pin=None,
    telemetry=None,
):
    """One locked ledger shared by registered studies and bounded learning cycles."""
    require(
        pin(key) and root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077,
        "STUDY_BUDGET",
    )
    path = root / "allocations.json"
    if commit:
        require_nonlive_write_paths_v1(path)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if commit else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        _validate({key: claim})
        require(
            set(volumes) == set(claim["bytes"])
            and all(str(path.stat().st_dev) == dev for dev, path in volumes.items()),
            "STUDY_VOLUME",
        )
        view = _validate(json.loads(ctl.private(path))) if os.path.lexists(path) else None
        if os.path.lexists(root / "reservations-v1"):
            rows, previous = _committed(root)
            if view != rows:
                # Never discard an unexplained claim or accept a rolled-back view.
                require(
                    view is None
                    or digest(view) == previous
                    or all(rows.get(k) == v for k, v in view.items()),
                    "STUDY_LEDGER_CONFLICT",
                )
                if not commit:
                    return "LEDGER_REPAIR"
                _mirror(path, rows)
        else:
            require(view is None, "STUDY_LEDGER_UNBOUND")
            rows = {}
        before = digest(rows)
        existing = rows.get(key)
        require(existing is None or existing == claim, "STUDY_ALLOCATION_CHANGED")
        if cycle:
            closed = root / ("closed-" + key + ".json")
            closure = dict(claim=claim, terminal=terminal_pin)
            if os.path.lexists(closed):
                require(
                    release and pin(terminal_pin) and json.loads(ctl.private(closed)) == closure,
                    "STUDY_CYCLE_CLOSED",
                )
                if existing is None:
                    require(terminal(), "STUDY_ACTIVE")
                    return "RELEASED"
        if require_existing:
            require(existing is not None, "STUDY_RESERVATION_LOST")
        if check_released:
            require(not commit and not release, "STUDY_CHECK_ONLY")
            return "RELEASED" if existing is None else "RESERVED"
        if release:
            require(commit and terminal(), "STUDY_ACTIVE")
            if cycle:
                require_nonlive_write_paths_v1(closed)
                require(pin(terminal_pin), "STUDY_TERMINAL")
                ctl.dump(closed, closure)
                require(json.loads(ctl.private(closed)) == closure, "STUDY_CLOSURE")
            rows.pop(key, None)
            status = "RELEASED"
        else:
            rows[key] = claim
            signals = [
                store.capacity(
                    folder,
                    planned=extra.get(k, 0) + sum(v["bytes"].get(k, 0) for v in rows.values()),
                )
                for k, folder in volumes.items()
            ]
            if telemetry is not None:
                telemetry.update(zip(volumes, signals, strict=True))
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
            _save(root, path, rows, before)
        return status
    except BlockingIOError:
        return "BUDGET_BUSY"
    finally:
        os.close(fd)


def admit(c):
    if "operations" in c.cfg:
        state = inspect(c, commit=True)
        require(state == "OK", "STUDY_" + state)
