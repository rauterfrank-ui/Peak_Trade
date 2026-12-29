"""Only synthetic publications. The public mandate cannot book a technical slot."""

from dataclasses import replace
import json
import shutil
from src.learning.stunde_null_schedule_receiver_v1 import Receiver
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
def test_first_choice_on_four_original_readers(five, monkeypatch):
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
    generation = plan["body"]["generation"]
    item = dict(
        instId=c.scope["native"],
        instType="SWAP",
        ctType="linear",
        uly=c.scope["native"].removesuffix("-SWAP"),
    )
    inventory = c.capture / f"universe-acquisition-{generation['round']}.json"
    inventory.write_text(json.dumps(dict(instruments_payload=dict(data=[item]))))
    shutil.copytree(c.base / "inputs", receiver / "inputs")
    journal.time.now = c.clock.now
    monkeypatch.setattr(review, "time", journal.time)
    monkeypatch.setattr(cycle.h, "_now", lambda: pd.Timestamp(c.clock.time_ns(), tz="UTC"))

    approval = review.host.LocalApproval("test", "study")
    endpoint = cycle.JournalEpisode(c.base, plan, plan["sha256"], receipt, approval, lambda: False)
    worker = Receiver(c.run, endpoint, {}.get)
    transport = worker.group()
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
            return cycle.roles.collect(
                transport, c.run, design, signal, db, endpoint.veto, cycle._receipt
            )

        copy = receiver / inventory.relative_to(c.base)
        copy.write_bytes(inventory.read_bytes() + b" ")
        with pytest.raises(ValueError, match="ROLE_ORIGINAL"):
            collect()
        copy.write_bytes(inventory.read_bytes())
        assert collect()["status"] == "WAIT_ROLES"
        assert all(db.job(c.run, k)["state"] == "QUEUED" for k in (1, 4, 2, 5))
        source.publish(c, later)
        assert source.intake._scope(c.base, c.run)["native"] != c.scope["native"]
        assert collect()["status"] == "WAIT_ROLES"
        bindings = {}
        for k in (1, 4, 2, 5):
            cfg = worker.configuration(k)
            assert cfg["canonical_instrument_id"] == c.scope["instrument"]
            assert cfg["native_instrument_id"] == c.scope["native"]
            assert cfg["session_id"] == c.run.session(k)
            db.change(c.run, k, "QUEUED", "PREPARING")
            session = db.root / c.run.session(k)
            if k != 4:
                path = session / "LANE_1/slot.json" if k == 1 else review.host.profile_path(session)
                with pytest.raises(ValueError):
                    worker.bind(k)
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(cfg))
                if k == 1:
                    with pytest.raises(ValueError, match="SHADOW_PROFILE_MISMATCH"):
                        worker.bind(k)
                    path.write_text(json.dumps(dict(cfg, independent_shadow_cycle=True)))
            if k == 4:
                c.clock.now += 86400
                with pytest.raises(ValueError, match="ROLE_WINDOW"):
                    worker.bind(k)
                c.clock.now -= 86400
            binding = bindings[k] = worker.bind(k)
            assert worker.bind(k) == binding
            db.change(c.run, k, "PREPARING", "STARTING", binding=binding)
            reason = "SHADOW_BUNDLE_VERIFIED" if k in (1, 4) else "WINDOW_ENDED_OCCUPIED"
            db.change(c.run, k, "STARTING", "RETURNED", reason=reason)
        assert len({b["origin"] for b in bindings.values()}) == 4
        # A selection describes the same instrument. Its digest is not a lane identity.
        assert len({b["config"]["n5_source"]["topology_root"] for b in bindings.values()}) == 4
        owners = [
            cycle.schedule.read_v1(db.root / f"s4-roles/{c.run.id}/owner-{k}.json")
            for k in bindings
        ]
        assert len({o["transition"] for o in owners}) == len({o["topology"] for o in owners}) == 4
        assert {o["first"] for o in owners} == {c.scope["selection"]}
        rows, deadline = review._snapshot(db, c.run)
        report = review.prepare(receiver, c.run.sha, approval, c.run)
        for k, binding in bindings.items():
            entry = report["slots"][str(k)]
            assert entry["status"] == "SOURCE_REVIEW_BLOCKED"
            assert entry["reason"] == ("FOREIGN_SESSION" if k != 1 else "TYPED_SHADOW_REQUIRED")
            assert (
                worker.reply(next(o["task"] for o in owners if o["config"] == binding["config"]))
                is None
            )
            assert review._binding(receiver, c.run, k, rows[k], deadline, approval) == binding
            foreign = dict(binding, schedule_task=bindings[1 if k != 1 else 4]["schedule_task"])
            with pytest.raises(ValueError, match="ROLE_PROOF"):
                review._binding(
                    receiver,
                    c.run,
                    k,
                    dict(rows[k], binding=json.dumps(foreign)),
                    deadline,
                    approval,
                )
            with pytest.raises(ValueError, match="SLOT_REVIEW"):
                worker.response(k)
        assert db.plan(c.run)["state"] == "NOT_REQUESTED"
        with pytest.raises(ValueError, match="VETO"):
            replace(worker, source=replace(endpoint, veto=lambda: True)).configuration(1)
        pause = receiver / "PAUSE"
        pause.touch()
        with pytest.raises(ValueError, match="COPY_STOP"):
            worker.configuration(2)
        pause.unlink()
        c.clock.now += 90 * 86400
        assert worker.configuration(5) == bindings[5]["config"]
        copy.write_bytes(inventory.read_bytes() + b" ")
        with pytest.raises(ValueError, match="ROLE_ORIGINAL"):
            worker.configuration(1)
        with pytest.raises(ValueError, match="ROLE_OWNER"):
            review._binding(receiver, c.run, 1, rows[1], deadline, approval)
        copy.write_bytes(inventory.read_bytes())
        proof = db.root / f"s4-roles/{c.run.id}/owner-1.json"
        proof.unlink()
        with pytest.raises((ValueError, FileNotFoundError)):
            worker.configuration(1)
        assert not proof.exists()
    with pytest.raises(ValueError, match="OFFLINE_RECEIVER"):
        review._binding(receiver, c.run, 4, rows[4], deadline, approval)
