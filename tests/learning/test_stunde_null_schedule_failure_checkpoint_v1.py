"""Private 08c roots only. Real file commits, simulated observations and interruptions."""

from dataclasses import replace
import os

import pytest

from scripts.ops.offline_schedule_failure_checkpoint_v1 import CheckpointStore
from scripts.ops.offline_schedule_failure_custody_v1 import FailureCustody
from tests.learning import test_stunde_null_schedule_failure_handoff_v1 as hand
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
cap, b, p, s = hand.cap, hand.b, hand.p, hand.s


def guard():
    pass


@pytest.fixture
def external(lab, monkeypatch):
    store = b.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    roots = [lab[0].with_name(name) for name in ("independent", "sequence", "custody")]
    for root in roots:
        root.mkdir(mode=0o700)
    return CheckpointStore.initialize(*roots, s.dg("line"), guard=guard)


def test_confirmed_minimum_survives_restart(external, lab, monkeypatch):
    owner = external.open(guard=guard)
    assert owner.minimum == (0, owner.anchor)
    state = hand.block(lab, owner.history, monkeypatch)
    assert state["status"] == "BLOCKED"
    tip = owner.checkpoint()
    assert tip[0] == 2
    new = CheckpointStore(external.root, external.trusted).open(guard=guard)
    assert new.minimum == tip
    for n in (1, 2):
        intent = s.read_v1(external.root / f"{n}.prepare")
        assert intent["tip"] == new._tip(n)
        assert s.read_v1(external.root / f"{n}.confirmed")["minimum"] == [n, intent["tip"]]
    result = hand.single(lab, new.history, "next")
    assert len(result["result"]["followup"]["answered"]) == 1
    assert external.open(guard=guard).minimum == new.checkpoint()
    assert new.checkpoint()[0] == 4 and len(lab[2]) == 13
    assert not any(
        r["followup"]["questions"]
        for r in cap.plan(cap.entries(lab), history=new.history())["body"]["days"]
    )


@pytest.mark.parametrize("stage", ["before", "after"])
def test_restart_completes_only_pending_packet(lab, external, monkeypatch, stage):
    owner = external.open(guard=guard)
    item = cap.entries(lab)[0]
    pins = []
    publish = FailureCustody._publish

    def interrupt(self, i, packet):
        if i != 1 or stage == "after":
            publish(self, i, packet)
        if i == 1:
            raise OSError("interrupted")

    with monkeypatch.context() as mp:
        mp.setattr(FailureCustody, "_publish", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            hand.block(lab, owner.history, mp, item=item, pins=pins)
    assert (external.root / "2.prepare").is_file() and not (external.root / "2.confirmed").exists()
    with pytest.raises(ValueError, match="CHECKPOINT_PENDING"):
        external.open(guard=guard)
    with pytest.raises(ValueError, match="CHECKPOINT_PENDING"):
        cap.plan(cap.entries(lab), history=owner.history())
    fresh = external.open(guard=guard, recover=True)
    state = hand.single(lab, fresh.history, "prior", item=item, pins=pins)
    assert fresh.minimum[0] == 2 and len(lab[2]) == 5 and state["status"] == "BLOCKED"
    assert external.open(guard=guard, recover=True).minimum == fresh.minimum


@pytest.mark.parametrize(
    "bad",
    [
        "origin",
        "pause",
        "guard",
        "mode",
        "swap",
        "alias",
        "extra",
        "overlap",
        "second_init",
        "bypass",
    ],
)
def test_bound_paths_before_first_work(external, lab, bad):
    owner = external.open(guard=guard)
    root = external.root
    identity = owner.history()
    items = cap.entries(lab)

    def stop():
        raise RuntimeError("pause")

    if bad == "origin":
        external = replace(external, trusted="0" * 64)
    elif bad == "pause":
        (root / "PAUSE").touch()
    elif bad == "mode":
        root.chmod(0o755)
    elif bad == "swap":
        root.rename(root.with_name("old"))
        root.mkdir(mode=0o700)
        s.publish_v1(root / "origin.json", s.read_v1(root.with_name("old") / "origin.json"))
    elif bad == "alias":
        root.with_name("copy").hardlink_to(root / "origin.json")
    elif bad == "extra":
        (root / "orphan").touch()
    elif bad == "overlap":
        items[0]["root"] = str(root / "day")
    with pytest.raises((ValueError, RuntimeError, OSError)):
        if bad == "second_init":
            CheckpointStore.initialize(
                root, identity.root, owner.root, identity.lineage, guard=guard
            )
        elif bad == "bypass":
            FailureCustody(owner.root, owner.anchor, guard).checkpoint()
        else:
            cap.plan(
                items, history=external.open(guard=stop if bad == "guard" else guard).history()
            )
    assert not lab[2] and not list(identity.root.iterdir())


@pytest.mark.parametrize(
    "bad",
    ["both", "lost", "witness", "truncate", "extra", "wrong", "rehashed", "changed", "missing"],
)
def test_no_adoption_from_older_or_damaged_evidence(external, lab, monkeypatch, bad):
    owner = external.open(guard=guard)
    line = owner.history()
    hand.block(lab, owner.history, monkeypatch)
    root = external.root
    if bad == "both":
        for path in (line.root, owner.root):
            for name in ("0.claim", "0.receipt"):
                (path / name).unlink()
    if bad == "lost":
        (root / "origin.json").unlink()
    if bad == "witness":
        (owner.root / "0.receipt").unlink()
    if bad == "truncate":
        (root / "2.confirmed").unlink()
        (root / "2.prepare").unlink()
    if bad == "extra":
        (root / "3.confirmed").touch()
    if bad == "wrong":
        (root / "2.confirmed").unlink()
        s.publish_v1(root / "2.confirmed", s.read_v1(root / "1.confirmed"))
    if bad in ("rehashed", "changed"):
        step = s.read_v1(root / "1.prepare")
        step["original"] = "a" * 64
        (root / "1.prepare").unlink()
        s.publish_v1(root / "1.prepare", step)
        if bad == "rehashed":
            done = s.read_v1(root / "1.confirmed")
            (root / "1.confirmed").unlink()
            s.publish_v1(root / "1.confirmed", dict(done, prepare=s.dg(step)))
    if bad == "missing":
        (root / "1.prepare").unlink()
    for recover in (False, True):
        with pytest.raises((ValueError, OSError)):
            external.open(guard=guard, recover=recover)
    assert len(lab[2]) == 5


def test_recovery_must_not_derive_a_new_intention(external, lab, monkeypatch):
    owner = external.open(guard=guard)
    with monkeypatch.context() as mp:

        def interrupt(self, i, packet):
            raise OSError("after intent")

        mp.setattr(FailureCustody, "_publish", interrupt)
        with pytest.raises(OSError):
            hand.single(lab, owner.history, "no_start")
    path = owner.history().root / "0.claim"
    claim = s.read_v1(path)
    path.unlink()
    s.publish_v1(path, dict(claim, operation="0" * 64))
    with pytest.raises(ValueError, match="CUSTODY_PIN"):
        external.open(guard=guard, recover=True)
    assert not lab[2] and not (external.root / "1.confirmed").exists()


def test_bound_joint_storage_time_and_automatic_receipts(external, lab, monkeypatch):
    owner = external.open(guard=guard)
    items = cap.entries(lab)
    profile = cap.profile(items)

    def plan():
        return cap.plan(items, storage_profile=profile, history=owner.history())

    packet = plan()
    body = packet["body"]
    cost = body["custody"]
    assert cost["opening_ns"] == 3 * body["overhead_ns"]
    assert cost["closing_ns"] == cost["opening_ns"] + cost["verify_packets"] * body["replay_ns"]
    locations = body["storage"]["body"]["locations"]
    assert str(external.root) in locations and len(list(external.root.iterdir())) == 1
    assert external.open(guard=guard).minimum == (0, owner.anchor)
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=guard,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
            history=external.open(guard=guard).history(),
        )

    first = run()
    assert first == run() and first["status"] == "PROPOSAL_ONLY" and first["authority"] == "NONE"
    assert len(lab[2]) == 16 and external.open(guard=guard).minimum == owner.checkpoint()
    assert len(list(external.root.iterdir())) == 5
