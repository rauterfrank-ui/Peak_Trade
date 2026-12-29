"""Only synthetic publications. The public mandate cannot book a technical slot."""

from dataclasses import replace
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
