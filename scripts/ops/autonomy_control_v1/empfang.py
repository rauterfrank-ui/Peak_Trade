"""Short local receiver turns between normal polls. Never start from a cached remote answer."""

import time

from scripts.ops.autonomy_control_v1 import forschungszeit, studien, steuerung
from scripts.ops.scheduled_test_slots_v1 import manual
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments.double_play_study_peer_v1 import mailbox_wait

NS = 10**9
IDLE = 60


def delay(c, ack, now):
    """Seconds to next useful inspection. Zero means the local delivery is due."""
    task = ack.get("task") if ack else None
    if not task or task["slot"] not in (4, 5) or now >= task["end_ns"]:
        return IDLE
    row = c.schedule[task["block"] * 2 + task["slot"] - 4]
    if "timing" not in row:
        return IDLE
    step = ack["step"]
    if step in ("SHADOW_BIND", "PAPER_BIND"):
        ops = c.cfg["operations"]
        period = ops["max_age_s"] * NS
        first = row["first_ns"]
        mark = first + max(0, (now - first) // period) * period
        if now > mark + ops["delivery_s"] * NS:
            mark += period
        if mark > row["last_ns"]:
            return IDLE
        return min(IDLE, max(0, mark - now) / NS)
    if step == "SHADOW_COMMIT":
        return 0.05
    if step == "SHADOW_OUTCOME":
        before = ack.get("witness_before_ns")
        if before and c.directory.get("witnesses", ack["head"], optional=True) is None:
            return min(0.05, max(0.001, (before - now) / NS))
        return min(1, max(0.001, (task["end_ns"] - now) / NS))
    return IDLE


def turn(queue, revision, workers, c, ack):
    """Single writer under the existing receiver guard. Do not register or follow up here."""
    from scripts.ops.scheduled_test_slots_v1 import __main__ as poll
    from scripts.ops.scheduled_test_slots_v1.host import preflight, clean_revision

    preflight()
    clean_revision(revision)
    fresh = studien.enrollment(queue, revision)
    require(fresh and fresh.key == c.key and fresh.cfg == c.cfg, "STUDY_RELEASE")
    if ack["step"] in ("SHADOW_COMMIT", "SHADOW_OUTCOME"):
        # Existing work may finish even when the external gate is unavailable.
        return fresh.progress(recovery=True, polling=True)
    require(ack["step"] in ("PAPER_BIND", "SHADOW_BIND"), "STUDY_TICK_TASK")
    upstream = poll.github("branches/main")["commit"]["sha"]
    forschungszeit.authorize(queue, fresh, upstream)
    current = fresh.snapshot()
    require(current["head"] == ack["head"], "STUDY_TICK_CHANGED")
    if not current["task"]["due"]:
        return current
    from scripts.ops.autonomy_control_v1 import deckung

    deckung.refresh(fresh, time.time_ns(), polling=True)
    run = forschungszeit.issue(queue, fresh, current, upstream)
    if run:
        held = studien.reservation(queue, run)
        require(
            held
            and held["study"] == c.key
            and queue.plan(run)["requested"]
            == studien.selection(poll.requested_slots(queue, run), held),
            "STUDY_SIGNAL_SCOPE",
        )
        workers.schedule(queue, run, None)
    return current


def urgent(c, ack, now):
    if not ack or not ack.get("task") or ack["task"]["end_ns"] <= now:
        return False
    if ack["step"] == "SHADOW_COMMIT":
        # Only the strict decision interval may pre-empt other receiver duties.
        v = studien.study.originals.provenance
        t = studien.study.originals.timing
        basis = v.fetch(c.directory, c.p, ack["task"], "basis")
        cutoff = t.shadow_limit(c.p, basis) + t.contract(c.p)["shadow_commit"] + 1
        return (
            now >= cutoff - IDLE * NS or c.directory.feed(dict(head=ack["head"]), None) is not None
        )
    if ack["step"] == "SHADOW_OUTCOME":
        return bool(
            ack.get("witness_before_ns")
            and c.directory.get("witnesses", ack["head"], optional=True) is None
            or ack["task"]["end_ns"] - now <= IDLE * NS
        )
    if ack["step"] in ("SHADOW_BIND", "PAPER_BIND"):
        return delay(c, ack, now) < IDLE
    return False


def wait(queue, revision, workers):
    """Never extend the idle interval on repeated filesystem notifications."""
    from scripts.ops.scheduled_test_slots_v1 import host

    pool = getattr(workers, "workers", workers)
    if not isinstance(pool, host.BackgroundSlots) or queue.root != manual.BASE / "receiver":
        time.sleep(IDLE)
        return
    end = time.monotonic() + IDLE
    while time.monotonic() < end:
        try:
            c = studien.enrollment(queue, revision)
            if not forschungszeit.enabled(c) or "timing" not in c.p["originals"]:
                break
            d = c.directory
            with mailbox_wait(d.inbox, d.owner / "events", d.owner / "witnesses") as wake:
                ack = c.snapshot()
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return
                seconds = delay(c, ack, time.time_ns())
                if ack and ack["step"] in ("PAPER_BIND", "SHADOW_BIND"):
                    active = pool.active.get(ack["task"]["slot"])
                    if active is not None and not active.done():
                        # The worker may persist SHADOW_COMMIT during this wait.
                        wake(min(0.05, remaining))
                        continue
                    if seconds:
                        wake(min(seconds, remaining))
                        continue
                if seconds >= remaining:
                    break
                if seconds:
                    wake(seconds)
                with steuerung.work_section(
                    manual.BASE,
                    "test-slots",
                    revision,
                    safe=lambda: all(f.done() for f in pool.active.values()),
                ):
                    turn(queue, revision, workers, c, ack)
                if not seconds:
                    time.sleep(0.05)
        except (SystemExit, Exception) as exc:
            # The normal poll rechecks all gates. No launch or synthetic receipt on error.
            print({"study_wait": host.reason(exc)}, flush=True)
            if isinstance(exc, SystemExit) or steuerung.paused():
                break
            time.sleep(min(1, max(0, end - time.monotonic())))
    time.sleep(max(0, end - time.monotonic()))
