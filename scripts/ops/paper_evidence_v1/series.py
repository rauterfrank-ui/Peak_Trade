"""One manual generation, four slots. No process launcher, dispatch or approval writer."""

from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3
from time import time
from scripts.ops.scheduled_test_slots_v1 import manual
from scripts.ops.scheduled_test_slots_v1.journal import Journal, require, encode
from scripts.ops.offline_flat_originals_v1 import digest, retain, workspace


def journal(run_id, revision, slot):
    base = manual.BASE / "receiver"
    path = base / "jobs.sqlite"
    require(
        slot in (1, 2, 4, 5) and path.resolve(strict=True) == path and path.stat().st_nlink == 1,
        "SOURCE",
    )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        run = manual._read(db, run_id, revision)
        jobs = Journal._verify(db, run)
        require(
            not db.execute(
                "SELECT 1 FROM jobs WHERE run<>? AND state IN ('QUEUED','PREPARING','STARTING','UNCERTAIN')",
                (run.id,),
            ).fetchone(),
            "CONCURRENT",
        )
        row = jobs[slot]
        require(row["state"] == "STARTING" and row["seconds"] == 7200, "DISPATCH")
        info = json.loads(row["binding"])
        cfg = info["config"]
        require(
            cfg["session_id"] == row["session"]
            and cfg["lane"] == f"LANE_{slot}"
            and cfg["authority"] == "NONE"
            and cfg["n5_source"]["repository_sha"] == revision
            and run.created <= info["dispatch_at"] <= time(),
            "BINDING",
        )
        from scripts.ops.scheduled_test_slots_v1.host import profile_path, verify_profile

        if slot in (2, 5):
            path = profile_path(base / row["session"])
            require(
                path.resolve() == path and verify_profile(path, cfg) == info["profile_digest"],
                "PROFILE",
            )
            cfg = json.loads(path.read_bytes())
        return dict(
            assignments=digest([cfg]),
            run=run.id,
            revision=revision,
            source=sha256(run.identity().encode()).hexdigest(),
            slot=slot,
            session=row["session"],
            surface=row["surface"],
            seconds=row["seconds"],
            config=digest(cfg),
            profile=info["profile_digest"],
            dispatch=info["dispatch_at"],
            job=sha256(encode(row).encode()).hexdigest(),
        )


def claim(root, batch, facts, now):
    workspace(root)
    slot = facts["slot"]
    require(
        batch["slots"] == [1, 2, 4, 5]
        and slot in batch["slots"]
        and batch["authority"] == "NONE"
        and batch["revision"] == facts["revision"]
        and batch["run"] == facts["run"]
        and batch["opens"] <= facts["dispatch"] <= now < batch["expires"]
        and facts["session"] == f"scheduled-{batch['run']}-s{slot}"
        and facts["seconds"] == 7200
        and facts["surface"] == ("SHADOW" if slot in (1, 4) else "PAPER_EXCHANGE"),
        "BATCH",
    )
    require(not os.path.lexists(root / "closed.json"), "CLOSED")
    retain(root / "batch.json", batch)
    # Exclusive even if an identical packet is delivered after a crash.
    (root / f"slot-{slot}").mkdir(mode=0o700)
    require(not os.path.lexists(root / "closed.json"), "CLOSED")
    return retain(root / f"slot-{slot}" / "source.json", facts)


def window_points(start, duration, times):
    """Inclusive measurement window. Keep raw packets separate from gap credit."""
    return [t for t in times if start <= t <= start + duration]


def coverage(start, mono, end, end_mono, times, *, hard, duration, gap, allow_tail=True):
    import math

    require(
        all(
            type(x) in (float, int) and math.isfinite(x)
            for x in (start, mono, end, end_mono, hard, duration, gap, *times)
        )
        and 0 < gap <= duration <= 7200,
        "TIME",
    )
    elapsed = max(0, min(end, hard) - start)
    elapsed = max(0, min(elapsed, end_mono - mono))
    # A final observation can finish after the loop's deadline check. Validate
    # the whole sequence through closure before taking the measurement slice.
    measured = window_points(start, duration, times)
    points = [start, *measured, start + duration]
    covered = bool(
        measured
        and (allow_tail or len(measured) == len(times))
        and start <= times[0]
        and times[-1] <= end
        and all(a <= b for a, b in zip(times, times[1:]))
        and elapsed >= duration
        and end <= hard
        and all(0 <= b - a <= gap for a, b in zip(points, points[1:]))
    )
    return dict(elapsed=elapsed, covered=covered, authority="NONE")


def starts_measurement(result, *, observing):
    """Observation starts on the first readback. A model needs an entry review."""
    return observing or (
        result["status"] in ("FIRST_FILL_BOOKED", "EVALUATED", "ENTRY_DECIDED")
        and bool(result.get("entry_review"))
    )


def paper_coverage(order, window, first, start, end, end_mono, bookings):
    """One clock contract for the host, independent audit and signed replay."""
    from math import isfinite

    require(
        all(type(t) in (float, int) and isfinite(t) for t in bookings)
        and all(a < b for a, b in zip(bookings, bookings[1:])),
        "BOOKINGS",
    )
    from scripts.ops.scheduled_test_slots_v1.journal import DURATION

    opened, limit = window["started_at"], window["duration_seconds"]
    require(
        all(
            type(t) in (float, int) and isfinite(t)
            for t in (opened, limit, first, order["expires"], start["wall"])
        )
        and 0 < limit <= DURATION
        and bookings
        and opened <= first <= bookings[0] <= start["wall"],
        "WINDOW",
    )
    hard = min(opened + limit, first + DURATION, order["expires"])
    return coverage(
        start["wall"],
        start["mono"],
        end,
        end_mono,
        [t for t in bookings if t >= start["wall"]],
        hard=hard,
        duration=order["duration"],
        gap=order["gap"],
        # A late trade or holdout event must never be scored by extending the study.
        allow_tail=order["arm"] == "wait" and order["development"] is None,
    )


def stop(root, batch):
    workspace(root)
    from scripts.ops.offline_flat_originals_v1 import checked

    checked(root / "batch.json", digest(batch))
    return retain(
        root / "closed.json",
        dict(
            batch=digest(batch),
            status="LEARNING_REVIEW_REQUIRED",
            automatic_followup=False,
            authority="NONE",
        ),
    )


def anchor(facts):
    """Stable before dispatch. The separate, complete STARTING row is saved at claim."""
    return digest(
        {
            k: facts[k]
            for k in (
                "run",
                "source",
                "revision",
                "session",
                "surface",
                "seconds",
                "slot",
                "profile",
                "config",
                "assignments",
            )
        }
    )
