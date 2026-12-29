"""Only synthetic publications. The public mandate cannot book a technical slot."""

from dataclasses import replace
import json
import pytest
import pandas as pd

from scripts.ops import prepare_scheduled_learning_v1 as review
from src.learning import stunde_null_schedule_cycle_v1 as cycle
from tests.learning import test_stunde_null_slot3_public_v1 as source
from tests.learning.test_stunde_null_slot3_public_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    n1_path_reservation as n1_path_reservation,
)

journal = cycle.schedule.journal
enqueue = journal.Journal.enqueue


@pytest.mark.usefixtures("n1_path_reservation")
def test_separate_public_owner(five, monkeypatch):
    c = five
    monkeypatch.setattr(journal.Journal, "enqueue", enqueue)
    receiver = c.base.parent / "copy"
    store = c.base.parent / "copy-learning"
    receiver.mkdir()
    store.mkdir()
    db = journal.Journal(receiver / "receiver")
    journal.time.now = source.NOW - 1
    db.initialize(journal.RECEIVER_MAX_AGE_S)
    journal.time.now = source.NOW + 1
    plan = source.freeze(c, source.plan(c))
    receipt = source.ready(c)
    db.enqueue(c.run, requested=[1, 2, 4, 5])
    episode = cycle.JournalEpisode(c.base, plan, plan["sha256"], receipt, object(), lambda: False)
    with cycle.schedule.offline_copy(receiver, store):
        assert episode(c.run, 5) is None
        for before, after in zip(
            ("QUEUED", "PREPARING", "STARTING"), ("PREPARING", "STARTING", "RETURNED")
        ):
            db.change(c.run, 5, before, after)
        row = dict(status="CLOSED_EPISODES_FOR_REVIEW")

        def report(base, sha, approval, run):
            assert base == receiver and sha == run.sha and approval is episode.approval
            return dict(
                authority="NONE",
                run_id=run.id,
                revision=sha,
                slots={"3": db.plan(run) | dict(status=db.plan(run)["state"]), "5": row},
            )

        monkeypatch.setattr(review, "prepare", report)
        monkeypatch.setattr(cycle.h, "_now", lambda: pd.Timestamp(c.clock.time_ns(), tz="UTC"))
        actual, bundle, pin = episode(c.run, 5)
        assert actual == row and pin == bundle["sha256"]
        assert [x["body"]["slot"] for x in bundle["body"]["views"]] == [3, 1, 4, 2, 5]
        assert bundle["body"]["shared"]["body"]["receipt"] == receipt
        assert db.plan(c.run)["state"] == "NOT_REQUESTED"
        with pytest.raises(ValueError):
            replace(episode, receipt_pin="0" * 64)(c.run, 5)
        with pytest.raises(ValueError, match="PUBLIC_COPY"):
            replace(episode, public_root=receiver)(c.run, 5)
        (receiver / "PAUSE").touch()
        with pytest.raises(ValueError, match="COPY_STOP"):
            episode(c.run, 5)


@pytest.mark.usefixtures("n1_path_reservation")
def test_public_dispatch_before_four_decisions(five, monkeypatch):
    """07a publishes an actual synthetic receipt. No caller injects a roles bundle."""
    c = five
    monkeypatch.setattr(journal.Journal, "enqueue", enqueue)
    receiver = c.base.parent / "copy"
    store = c.base.parent / "copy-learning"
    receiver.mkdir()
    store.mkdir()
    db = journal.Journal(receiver / "receiver")
    journal.time.now = source.NOW - 1
    db.initialize(journal.RECEIVER_MAX_AGE_S)
    journal.time.now = source.NOW + 1
    db.enqueue(c.run, requested=[1, 2, 4, 5])
    rank = source.intake.load_and_validate_ranking_snapshot_v1(
        c.capture / "ranking", expected_repository_sha=c.run.sha
    ).snapshot
    other = next(x for x in rank.ranked_candidates if x.venue_native_id != c.scope["native"])
    later = source.plan(c, instrument=other.canonical_instrument_id, native=other.venue_native_id)
    plan = source.freeze(c, source.plan(c))
    receipt = source.ready(c)
    monkeypatch.setattr(cycle.h, "_now", lambda: pd.Timestamp(c.clock.time_ns(), tz="UTC"))

    def veto():
        return False

    endpoint = cycle.JournalEpisode(c.base, plan, plan["sha256"], receipt, object(), veto)
    tasks = {}

    def accept(task):
        slot = task["body"]["view"]["slot"]
        assert slot not in tasks
        tasks[slot] = task
        return task["sha256"]

    transport = cycle.roles.FiveRoles(endpoint, accept, lambda task: pytest.fail("early return"))
    design = cycle.schedule.sealed(
        dict(
            slot=5,
            instrument=c.scope["instrument"],
            native=c.scope["native"],
            criteria=dict(comparison=plan["body"]["comparison"]),
        )
    )
    signal = dict(receipt=cycle.schedule.sealed(dict(received_ns=c.run.created * 10**9)))
    with cycle.schedule.offline_copy(receiver, store):

        def collect():
            return cycle.roles.collect(transport, c.run, design, signal, db, veto, cycle._receipt)

        assert collect()["status"] == "WAIT_ROLES"
        assert sorted(tasks) == [1, 2, 4, 5]
        # Publish another valid LANE_3 assignment. The next reader must replay the original.
        source.publish(c, later)
        assert source.intake._scope(c.base, c.run)["native"] == other.venue_native_id
        assert other.venue_native_id != plan["body"]["scope"]["native"]
        transport = replace(transport, source=replace(endpoint, plan=json.loads(json.dumps(plan))))
        assert collect()["pending"] == dict.fromkeys(tasks, "QUEUED")
        for k, task in tasks.items():
            body = task["body"]
            assert body["public_receipt"] == receipt and body["public"]["slot"] == 3
            assert body["view"]["session"] == c.run.session(k)
            assert body["question"]["scope"] == plan["body"]["scope"]
            db.change(c.run, k, "QUEUED", "PREPARING")
            cfg = dict(
                session_id=c.run.session(k),
                lane=f"LANE_{k}",
                surface=journal.SURFACES[k],
                authority="NONE",
                canonical_instrument_id=c.scope["instrument"],
                native_instrument_id=c.scope["native"],
            )
            with pytest.raises(ValueError, match="ROLE_BINDING"):
                cycle.roles.bind_task(
                    task, c.run, k, dict(config=dict(cfg, native_instrument_id="OTHER")), veto=veto
                )
            with pytest.raises(ValueError, match="ROLE_BINDING"):
                cycle.roles.bind_task(
                    tasks[1 if k != 1 else 4], c.run, k, dict(config=cfg), veto=veto
                )
            bound = cycle.roles.bind_task(task, c.run, k, dict(config=cfg), veto=veto)
            assert bound["schedule_task"] == task["sha256"]
        assert collect()["pending"] == dict.fromkeys(tasks, "PREPARING")
        assert db.plan(c.run)["state"] == "NOT_REQUESTED"
        c.clock.now += 3 * 86400
        assert collect()["pending"] == dict.fromkeys(tasks, "PREPARING")
        (c.base / "PAUSE").touch()
        with pytest.raises(ValueError):
            collect()
        (c.base / "PAUSE").unlink()
        capture = c.capture / "market-capture.json"
        capture.write_text("{}")
        with pytest.raises((ValueError, KeyError)):
            collect()
