"""Finite Paper-2 training collection on regular, successful N5 deliveries only."""

import json
import os
import re
from time import time_ns
from types import SimpleNamespace

from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, host
from scripts.ops.scheduled_test_slots_v1.journal import Run, Journal, DURATION
from src.experiments.double_play_comparison_lock_v1 import digest, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from . import steuerung as ctl, studien, auftragspruefung as orders
from .entwicklungsakte import check
from .entwicklung import NS, study

FLAG = "PEAK_TRADE_COLLECTION_ONLY"


def manifest(release, revision, slots):
    check(
        release.get("paper_only") is True
        and not {"study", "development"}.intersection(release)
        and slots == [2],
        "COLLECTION_SCOPE",
    )
    ref = release["collection"]
    roles = orders.roles(ref["roles"], revision, "COLLECT")
    doc = orders.load(ref["order"])
    cfg = _verify(doc["mandate"], roles["keys"]["mandate"])
    check(
        _verify(doc["review"], roles["keys"]["reviewer"])
        == dict(collection=digest(doc["mandate"]), roles=digest(roles)),
        "COUNTERSIGN",
    )
    check(
        set(cfg)
        == {
            "revision",
            "identity",
            "canonical",
            "native",
            "start_ns",
            "end_ns",
            "max_sessions",
            "authority",
        }
        and cfg["authority"] == "NONE"
        and cfg["identity"] == digest(roles)
        and cfg["revision"] == revision
        and all(type(cfg[k]) is str and cfg[k].strip() for k in ("native", "canonical"))
        and type(cfg["max_sessions"]) is int
        and cfg["max_sessions"] > 0
        and stamp(cfg["start_ns"])
        and stamp(cfg["end_ns"])
        and roles["start_ns"] <= cfg["start_ns"] < cfg["end_ns"] - DURATION * NS
        and time_ns() < cfg["end_ns"] <= roles["expires_ns"],
        "COLLECTION_ORDER",
    )
    return SimpleNamespace(key=digest(cfg), cfg=cfg)


def current(rev):
    check(
        os.environ.get(FLAG) == "1"
        and os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
        and "PEAK_TRADE_DEVELOPMENT_ONLY" not in os.environ
        and ctl.head() == rev,
        "COLLECTION_HOST",
    )
    host.clean_revision(rev)
    release = ctl.permitted(ctl.host_plan(rev), rev)
    data = ctl.deployed()
    check(b"erhebung.poll(" in data["receiver_host.py"], "ADAPTER")
    return manifest(release, rev, ctl.slot_binding(data["active-slots.json"], rev))


def reservation(c, run):
    return dict(
        study=c.key,
        block=run.id,
        slot=2,
        signal="collection_v1",
        identity=run.identity(),
        revision=run.sha,
        limit=c.cfg["max_sessions"],
    )


def eligible(c, run, deadline):
    now = time_ns()
    return (
        not run.manual
        and not run.research
        and run.attempt == 1
        and run.sha == c.cfg["revision"]
        and str(run.id) not in (*study.EXCLUDED, "49845966406")
        and c.cfg["start_ns"] <= run.created * NS <= now < deadline * NS
        and now + DURATION * NS < c.cfg["end_ns"]
    )


def poll(journal, revision, inputs):
    check(journal.root == ctl.receiver / "receiver", "HOST")
    with ctl.work_section(
        ctl.receiver,
        "test-slots",
        revision,
        safe=lambda: all(f.done() for f in inputs.workers.active.values()),
    ):
        c = current(revision)
        activated = journal.sweep()
        for item in reversed(receiver._deliveries(revision)["workflow_runs"]):
            if (
                item["head_sha"] != revision
                or item.get("display_title") != receiver.FIVE_SLOT_TITLE
            ):
                continue
            run = Run.from_github(item, revision)
            if (
                run.created < activated
                or not eligible(c, run, journal.deadline(run))
                or studien.reservation(journal, run)
            ):
                continue
            check(
                receiver.checked_run(run.id, revision, five=True) == run
                and receiver.requested_slots(journal, run) == [2],
                "SOURCE",
            )
            check(
                current(revision).key == c.key and eligible(c, run, journal.deadline(run)),
                "CHANGED",
            )
            if journal.enqueue(run, requested=[2], study=reservation(c, run)) is None:
                return {}
            return {run.id: inputs.schedule(journal, run, None)}
        return {}


def before_start(root):
    match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", root.name)
    check(match and root.parent == ctl.receiver / "receiver" and root.resolve() == root, "SESSION")
    journal = Journal(root.parent)
    rev = json.loads(ctl.private(root.parent / "active-slots.json"))["revision"]
    run = receiver.checked_run(int(match[1]), rev, five=True)
    job = journal.job(run, 2)
    cfg = json.loads(job["binding"])["config"]
    c = current(rev)
    check(
        job["state"] == "STARTING"
        and studien.reservation(journal, run) == reservation(c, run)
        and journal.plan(run)["requested"] == [2]
        and cfg["lane"] == "LANE_2"
        and cfg["session_id"] == root.name == run.session(2)
        and cfg["native_instrument_id"] == c.cfg["native"]
        and cfg["canonical_instrument_id"] == c.cfg["canonical"]
        and eligible(c, run, journal.deadline(run))
        and not ctl.paused(),
        "COLLECTION_BINDING",
    )
    # Exactly one dispatch, including after a crash between this commit and start().
    with journal.transaction() as db:
        check(studien.reservation_in(db, run) == reservation(c, run), "RESERVATION")
        db.execute(
            "CREATE TABLE IF NOT EXISTS collection_dispatch_v1(run INTEGER PRIMARY KEY,study TEXT NOT NULL)"
        )
        check(
            db.execute(
                "INSERT OR IGNORE INTO collection_dispatch_v1 VALUES(?,?)", (run.id, c.key)
            ).rowcount
            == 1,
            "ALREADY_STARTED",
        )
    check(
        current(rev).key == c.key and eligible(c, run, journal.deadline(run)) and not ctl.paused(),
        "WITHDRAWN",
    )
