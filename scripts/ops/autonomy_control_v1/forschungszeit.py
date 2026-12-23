"""One real receiver tick per eligible study window. Never a source of observations."""

import json
import re
import plistlib
from pathlib import Path
import subprocess
import sys
import time

from scripts.ops.autonomy_control_v1 import ressourcen, studien, steuerung as ctl, termine
from scripts.ops.scheduled_test_slots_v1 import manual
from scripts.ops.scheduled_test_slots_v1.journal import (
    Journal,
    Run,
    RESEARCH_BASE,
    RECEIVER_MAX_AGE_S,
    encode,
    plan_for,
    require,
)
from src.experiments.double_play_comparison_lock_v1 import digest

NS = 10**9


def enabled(c):
    return c is not None and termine.local(c.cfg.get("operations", {}))


def _number(tick):
    # The short numeric routing key is never used alone as proof of identity.
    return RESEARCH_BASE + int(digest(tick)[:13], 16) % RESEARCH_BASE


def record(db, run, held, tick):
    """Same transaction as reservation, jobs and plan. A collision must roll back."""
    require(run.id == _number(tick) and held["identity"] == run.identity(), "STUDY_TICK")
    db.execute("""CREATE TABLE IF NOT EXISTS research_ticks_v1(
        run INTEGER PRIMARY KEY REFERENCES runs(id) DEFERRABLE INITIALLY DEFERRED,
        study TEXT NOT NULL, block INTEGER NOT NULL, slot INTEGER NOT NULL,
        mark_ns INTEGER NOT NULL, body TEXT NOT NULL,
        UNIQUE(study,block,slot,mark_ns))""")
    db.execute(
        "INSERT INTO research_ticks_v1 VALUES (?,?,?,?,?,?)",
        (run.id, held["study"], held["block"], held["slot"], tick["mark_ns"], encode(tick)),
    )


def verify(db, run, slots):
    """Cold read for the receiver, learner and transition audit, independent of today's main."""
    row = db.execute(
        """SELECT t.*,r.source,r.first_attempt,r.deadline FROM research_ticks_v1 t
        JOIN runs r ON r.id=t.run WHERE t.run=?""",
        (run.id,),
    ).fetchone()
    require(row is not None, "STUDY_TICK_MISSING")
    tick = json.loads(row["body"])
    held = db.execute("SELECT binding FROM study_slots_v1 WHERE run=?", (run.id,)).fetchone()
    if not held:
        held = db.execute(
            "SELECT binding FROM study_replacements_v1 WHERE run=?", (run.id,)
        ).fetchone()
    require(held, "STUDY_TICK_RESERVATION")
    binding = json.loads(held[0])
    require(
        row["body"] == encode(tick)
        and run.id == _number(tick)
        and run.sha == tick["revision"]
        and row["source"] == run.identity()
        and row["first_attempt"] == run.attempt == 1
        and tick["mark_ns"] == row["mark_ns"] <= tick["at_ns"]
        and tick["at_ns"] <= tick["mark_ns"] + tick["delivery_s"] * NS
        and run.created == tick["at_ns"] // NS
        and row["deadline"] == run.created + RECEIVER_MAX_AGE_S
        and slots == [tick["slot"]]
        and slots[0] in (4, 5)
        and all(row[k] == tick[k] for k in ("study", "block", "slot"))
        and binding
        == dict(
            **{k: tick[k] for k in ("study", "block", "slot", "window", "revision", "end_ns")},
            identity=run.identity(),
            signal="study_clock_v1",
        ),
        "STUDY_TICK_CHANGED",
    )
    return tick


def checked(number, revision):
    queue = Journal(manual.BASE / "receiver")
    with manual._reader(queue) as db:
        owner = manual._owner(db)
        row = db.execute("SELECT source FROM runs WHERE id=?", (number,)).fetchone()
        require(row, "STUDY_TICK_MISSING")
        run = Run(number, revision, json.loads(row[0])[-1], 1)
        require(run.research and owner["activated"] <= run.created <= time.time(), "STUDY_TICK")
        Journal._verify(db, run)
        require(plan_for(db, run), "STUDY_TICK_PLAN")
        return run


def _previous(queue, c, task):
    with queue.transaction() as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_ticks_v1'"
        ).fetchone():
            return None
        row = db.execute(
            """SELECT run, body FROM research_ticks_v1 WHERE study=? AND block=? AND slot=?
               ORDER BY mark_ns DESC LIMIT 1""",
            (c.key, task["block"], task["slot"]),
        ).fetchone()
        if not row:
            return None
        tick = json.loads(row["body"])
        run = Run(row["run"], c.cfg["revision"], tick["at_ns"] // NS, 1)
        require(plan_for(db, run) and tick["manifest"] == digest(c.cfg), "STUDY_TICK_PLAN")
        return run


def issue(queue, c, ack, upstream):
    """No catch-up. Only the live, due task may consume a new delivery."""
    task = ack["task"]
    if not task or not task["due"] or task["slot"] not in (4, 5):
        return None
    prior = _previous(queue, c, task)
    now = time.time_ns()
    if prior and now < queue.deadline(prior) * NS:
        require(now >= prior.created * NS, "STUDY_CLOCK_REVERSED")
        # A crash can happen after binding the selection but before STARTING.
        # Only the existing preparation may be reopened, with its frozen inputs.
        state = queue.job(prior, task["slot"])["state"]
        if state in ("QUEUED", "PREPARING") and task["step"] in (
            "SHADOW_BIND",
            "PAPER_BIND",
            "SHADOW_COMMIT",
            "PAPER_EVENT",
        ):
            # The worker owns transitions under the lane lock. Never reassign
            # an expired preparation or keep launching input capture for it.
            if "timing" in c.schedule[task["block"] * 2 + task["slot"] - 4]:
                with manual._reader(queue) as db:
                    old = verify(db, prior, [task["slot"]])
                if now > old["timing"]["latest_ns"]:
                    from scripts.ops.scheduled_test_slots_v1.host import expire_preparation

                    expire_preparation(queue, prior, task["slot"])
                    return None
            return prior
        return None
    if task["step"] not in ("SHADOW_BIND", "PAPER_BIND"):
        return None
    ops = c.cfg["operations"]
    row = c.schedule[task["block"] * 2 + task["slot"] - 4]
    first = row["first_ns"]
    period = ops["max_age_s"] * NS
    mark = first + ((now - first) // period) * period
    from scripts.ops.autonomy_control_v1 import lieferungen

    if mark < first:
        return None
    if mark > row["last_ns"] or now > mark + ops["delivery_s"] * NS:
        if prior is None:
            lieferungen.refused(queue, c, task, min(mark, row["last_ns"]), now, "DELIVERY_ELAPSED")
        return None
    tick = dict(
        study=c.key,
        revision=c.cfg["revision"],
        manifest=digest(c.cfg),
        upstream=upstream,
        block=task["block"],
        slot=task["slot"],
        window=digest(task["window"]),
        end_ns=task["end_ns"],
        mark_ns=mark,
        at_ns=now,
        delivery_s=ops["delivery_s"],
    )
    if "timing" in row:
        from src.experiments.double_play_study_frame_v4 import transport_ns

        latest = min(row["start_by_ns"], (now // NS + ops["max_age_s"]) * NS - 1)
        if task["slot"] == 4:
            try:
                basis = studien.study.originals.provenance.fetch(c.directory, c.p, task, "basis")
                latest = min(latest, studien.study.originals.timing.shadow_limit(c.p, basis))
            except FileNotFoundError:
                lieferungen.refused(queue, c, task, mark, now, "BASIS_MISSING")
                return None
            except (OSError, ValueError, TypeError, KeyError):
                lieferungen.refused(queue, c, task, mark, now, "BASIS_INVALID")
                raise
        tick["timing"] = dict(
            schema=row["timing"],
            latest_ns=latest,
            transport_ns=transport_ns(c.cfg["timeout"]),
            selection_by_ns=row.get("selection_by_ns"),
        )
    run = Run(_number(tick), tick["revision"], now // NS, 1)
    held = c.choose(
        ack,
        run,
        now,
        queue.deadline(run),
        reject=lambda reason: lieferungen.refused(queue, c, task, mark, now, reason),
    )
    if not held:
        return None
    new = queue.enqueue(run, requested=[held["slot"]], study=held, tick=tick)
    if new is None:
        lieferungen.refused(queue, c, task, mark, now, "RESERVATION_DENIED")
    return run if new else None


def _descent(revision, upstream, root):
    # A missing object or unrelated history denies continuation. The receiver
    # must still be able to record an expired window on its original revision.
    try:
        ctl.command("git", "merge-base", "--is-ancestor", revision, upstream, cwd=root)
    except subprocess.SubprocessError as exc:
        raise ValueError("STUDY_CONTINUATION_DENIED") from exc


def _unchanged(plan, until):
    require(
        not ctl.paused()
        and plan == json.loads(ctl.private(ctl.directory / "enabled.json"))
        and time.time() < until,
        "STUDY_CLOCK_CHANGED",
    )


def authorize(queue, c, upstream):
    """The owner can allow an existing study on a specific, reviewed descendant.
    No approval of the new code or of another generation is implied.
    """
    from scripts.ops.scheduled_test_slots_v1 import host

    rev = c.cfg["revision"]
    require(enabled(c) and queue.root == ctl.receiver / "receiver", "STUDY_CLOCK_SCOPE")
    host.clean_revision(rev)
    plan = ctl.host_plan(rev)
    release = ctl.permitted(plan, rev)
    adapter = plistlib.loads(ctl.private(ctl.files()[ctl.labels[0] + ".plist"]))
    require(
        adapter["WorkingDirectory"] == str(host.REPO)
        and adapter["ProgramArguments"][:2] == [str(host.REPO / "scripts/pt"), "-B"]
        and adapter["EnvironmentVariables"]["PEAK_TRADE_PAPER_ONLY"] == "1"
        and Path(sys.prefix) == host.REPO / ".venv"
        and not Path(sys.prefix).is_symlink(),
        "STUDY_CLOCK_RUNTIME",
    )
    current = studien.enrollment(queue, rev)
    require(
        current
        and current.cfg == c.cfg
        and current.key == c.key
        and release.get("study_clock") == "study_clock_v1",
        "STUDY_CLOCK_RELEASE",
    )
    if upstream != rev:
        require(re.fullmatch("[0-9a-f]{40}", upstream), "STUDY_MAIN")
        grant = plan.get("research_continuations", {}).get(upstream)
        require(
            isinstance(grant, dict)
            and type(grant.get("expires")) is int
            and time.time() < grant["expires"] <= plan["expires"]
            and grant
            == dict(
                scope="CONTINUE_EXISTING_STUDY_V1",
                study=c.key,
                revision=rev,
                main=upstream,
                release=digest(release),
                expires=grant["expires"],
                compatibility="REVIEWED",
                safety="APPROVED",
            ),
            "STUDY_CONTINUATION_DENIED",
        )
        # Local objects only. No fetching, checkout update or implicit trust
        # of a rewritten branch. Missing ancestry is a hard hold.
        _descent(rev, upstream, host.REPO)
        ack = c.snapshot()
        require(
            ack
            and ack["step"] not in studien.study.CLOSED
            and ressourcen.inspect(c, check_released=True) == "RESERVED",
            "STUDY_CONTINUATION",
        )
    until = plan["expires"] if upstream == rev else grant["expires"]
    _unchanged(plan, until)
    return plan, until


def continuing(queue, rev, upstream):
    """Unapproved drift retains the original no-start/retirement path."""
    if not (ctl.directory / "enabled.json").is_file():
        return False
    plan = json.loads(ctl.private(ctl.directory / "enabled.json"))
    if upstream not in plan.get("research_continuations", {}):
        return False
    c = studien.enrollment(queue, rev)
    if not enabled(c):
        return False
    ack = c.snapshot()
    if not ack or ack["step"] in studien.study.CLOSED:
        return False
    try:
        authorize(queue, c, upstream)
    except ValueError as exc:
        # A denied or expired exception must never inhibit normal expiry.
        if str(exc) != "STUDY_CONTINUATION_DENIED":
            raise
        return False
    return True


def before_start(queue, run, upstream):
    """Repeat the revision check after capture and immediately before dispatch."""
    c = studien.enrollment(queue, run.sha)
    require(enabled(c), "STUDY_CLOCK_SCOPE")
    approved, until = authorize(queue, c, upstream)
    with manual._reader(queue) as db:
        plan = plan_for(db, run)
        require(plan, "STUDY_TICK_PLAN")
        tick = verify(db, run, plan["requested"])
    require(tick["manifest"] == digest(c.cfg) and tick["study"] == c.key, "STUDY_TICK_CHANGED")
    ack = c.snapshot()
    require(
        ack
        and ack["task"]
        and ack["task"]["due"]
        and ack["task"]["slot"] == tick["slot"]
        and ack["task"]["block"] == tick["block"]
        and digest(ack["task"]["window"]) == tick["window"]
        and ack["step"] in ("SHADOW_BIND", "PAPER_BIND", "SHADOW_COMMIT", "PAPER_EVENT"),
        "STUDY_TICK_TASK",
    )
    row = c.schedule[2 * tick["block"] + tick["slot"] - 4]
    from scripts.ops.autonomy_control_v1 import deckung
    from scripts.ops.scheduled_test_slots_v1.__main__ import github

    coverage = deckung.inspect(c, time.time_ns(), include_all=True)
    deadline = queue.deadline(run)
    timed = "timing" in row
    if timed:
        c.require_timing()
        require(
            tick.get("timing", {}).get("schema") == row["timing"]
            and tick["timing"]["selection_by_ns"] == row.get("selection_by_ns"),
            "STUDY_TICK_CHANGED",
        )
    # The checkpoint and journal reads can block. Never transfer approval to a new head.
    require(github("branches/main")["commit"]["sha"] == upstream, "STUDY_MAIN_CHANGED")
    # The remote read can itself outlast a grant, checkpoint or start window.
    _unchanged(approved, until)
    now = time.time_ns()
    latest = min(
        row["start_by_ns"],
        deadline * NS - 1,
        until * NS - 1,
        min(item["expires_ns"] for item in coverage.values()) - 1,
    )
    if timed:
        latest = min(latest, tick["timing"]["latest_ns"])
    require(
        now <= latest
        and tick["at_ns"] <= now <= row["start_by_ns"]
        and row["first_ns"] <= tick["mark_ns"] <= row["last_ns"]
        and (tick["mark_ns"] - row["first_ns"]) % (RECEIVER_MAX_AGE_S * NS) == 0
        and now < deadline * NS
        and not ctl.paused(),
        "STUDY_TICK_EXPIRED",
    )
    if timed and ack["step"] in ("SHADOW_COMMIT", "PAPER_EVENT"):
        from src.experiments.double_play_comparison_lock_v1 import sealed

        selected = ack["context"]["selection"]
        require(
            selected["body"]["session"] == run.session(tick["slot"])
            and selected["body"]["start_ns"] <= now,
            "STUDY_TICK_TASK",
        )
        return sealed(
            dict(
                schema=row["timing"],
                tick=digest(tick),
                study=c.key,
                head=ack["head"],
                session=run.session(tick["slot"]),
                selection=selected["sha256"],
                checked_ns=now,
                latest_ns=latest,
                upstream=upstream,
                authority="NONE",
            )
        )
    return True
