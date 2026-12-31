"""Private 08c custody, real filesystem and isolated, simulated measurements."""

from dataclasses import replace
import fcntl
import os

import pytest

from scripts.ops.offline_schedule_failure_custody_v1 import FailureCustody
from tests.learning import test_stunde_null_schedule_failure_handoff_v1 as hand
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
cap, h, b, p, s = hand.cap, hand.h, hand.b, hand.p, hand.s


@pytest.fixture
def owner(lab, monkeypatch):
    store = b.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    root, sequence = [lab[0].with_name(name) for name in ("custody", "sequence")]
    for path in (root, sequence):
        path.mkdir(mode=0o700)
    return FailureCustody.initialize(root, sequence, s.dg("one"), guard=lambda: None)


def test_separate_original_after_restart_and_effect(owner, lab, monkeypatch):
    state = hand.block(lab, owner.history, monkeypatch)
    assert state["status"] == "BLOCKED"
    tip = owner.checkpoint()
    assert tip[0] == 2
    reader = FailureCustody(owner.root, owner.anchor, lambda: None, tip)
    history = reader.history()
    address = history._address("0.receipt")
    pin = reader.lookup(address)
    data = s.read(reader.original(pin), pin)
    assert data["authority"] == "NONE" and data["sources"] == state["failure_memory"]
    assert s.read_v1(reader.root / "0.receipt")["evidence"] == [state["failures"]]
    reader.keep(address, pin)
    assert tip == reader.checkpoint()
    later = hand.single(lab, reader.history, "next")
    assert len(later["result"]["followup"]["answered"]) == 1
    assert reader.checkpoint()[0] == 4
    assert len(lab[2]) == 13 and owner.checkpoint() == reader.checkpoint()


def test_joint_verified_against_both_archives(owner, lab, monkeypatch):
    items = cap.entries(lab)
    profile = cap.profile(items)
    quoted = cap.plan(items, storage_profile=profile, history=owner.history())
    assert owner.checkpoint() == (0, owner.anchor)
    assert str(owner.root) in quoted["body"]["storage"]["body"]["locations"]
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            quoted,
            trusted=quoted["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
            history=owner.history(),
        )

    with monkeypatch.context() as mp:
        hand.memory.windows.vary_books(lab, mp, {13: 300})
        state = run()
    assert state == run() and len(lab[2]) == 13 and state["status"] == "BLOCKED"
    record = s.read_v1(owner.root / "0.receipt")
    assert record["original"]["heads"] == list(heads.values())
    assert list(map(len, record["evidence"])) == [0, 1]
    assert record["original"]["sources"] == state["failure_memory"]


def test_time_and_space_for_an_independent_read(lab, owner):
    items = cap.entries(lab)
    profile = cap.profile(items)

    def quote():
        return cap.plan(items, storage_profile=profile, history=owner.history())["body"]

    body = quote()
    costs = body["custody"]
    assert costs["verify_packets"] == sum(day["estimate"]["packets"] for day in body["days"])
    assert costs["closing_ns"] == body["overhead_ns"] + costs["verify_packets"] * body["replay_ns"]
    assert body["finish_ns"] == body["days"][-1]["estimate"]["finish_ns"] + costs["closing_ns"]
    assert body["days"][0]["start_ns"] == body["start_ns"] + costs["opening_ns"]
    device = str(owner.root.stat().st_dev)
    before = body["storage"]["body"]["volumes"][device]
    profile["bytes"]["packet"] += 1
    assert quote()["storage"]["body"]["volumes"][device] - before == costs["verify_packets"] + 2
    for entry in items:
        entry["constraints"]["attempts"] += 1
    more = quote()
    count = more["custody"]["verify_packets"]
    profile["bytes"]["packet"] += 1
    assert (
        quote()["storage"]["body"]["volumes"][device] - more["storage"]["body"]["volumes"][device]
        == count + 6
    )
    assert not lab[2] and owner.checkpoint()[0] == 0


@pytest.mark.parametrize(
    "bad",
    [
        "address",
        "anchor",
        "pause",
        "guard",
        "alias",
        "extra",
        "overlap",
        "mode",
        "missing",
        "replace",
        "lock",
    ],
)
def test_fail_closed_before_collection(lab, owner, bad):
    seq = owner.history().root
    path = owner.root
    plan = cap.entries(lab)
    policy = path / "policy.json"

    def veto():
        raise RuntimeError("pause")

    if bad == "anchor":
        owner = replace(owner, anchor="0" * 64)
    elif bad == "pause":
        (path / "PAUSE").touch()
    elif bad == "guard":
        owner = replace(owner, guard=veto)
    elif bad == "alias":
        (path.parent / "other").hardlink_to(policy)
    elif bad == "extra":
        (path / "orphan").touch()
    elif bad == "overlap":
        plan[0]["root"] = str(path / "inputs")
    elif bad == "mode":
        path.chmod(0o755)
    elif bad == "missing":
        policy.unlink()
    elif bad == "replace":
        seq.rename(seq.with_name("old"))
        seq.mkdir(mode=0o700)
    elif bad == "lock":
        fd = os.open(path, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises((OSError, ValueError, RuntimeError)):
            if bad == "address":
                owner.lookup("not-a-handoff")
            else:
                cap.plan(plan, history=owner.history())
    finally:
        if bad == "lock":
            os.close(fd)
    assert not lab[2] and not list(seq.iterdir())


@pytest.mark.parametrize("bad", ["rollback", "gap", "copy", "pin", "source", "conflict", "head"])
def test_bound_floor_and_independent_content(lab, owner, monkeypatch, bad):
    hand.block(lab, owner.history, monkeypatch)
    history = owner.history()
    addr = history._address("0.receipt")
    pin = owner.lookup(addr)
    owner = replace(owner, minimum=owner.checkpoint())
    path = owner.root / "0.receipt"
    record = s.read_v1(path)
    local = history.root / path.name
    if bad == "rollback":
        for folder in (history.root, owner.root):
            for name in ("0.claim", "0.receipt"):
                (folder / name).unlink()
    if bad == "gap":
        (owner.root / "0.claim").unlink()
    if bad == "copy":
        record["evidence"][0][0]["failure"] = "INVALID"
        path.unlink()
        s.publish_v1(path, record)
        owner = replace(owner, minimum=None)
    if bad == "pin":
        local.unlink()
        s.publish_v1(local, dict(record["original"], known_ns=1))
    if bad == "source":
        (lab[0].with_name("prior") / "4" / "receipt.json").unlink()
        assert owner.evidence(pin)["body"]["evidence"] == record["evidence"]
    if bad == "head":
        path.unlink()
    with pytest.raises((OSError, ValueError)):
        if bad == "conflict":
            owner.keep(addr, "0" * 64)
        else:
            cap.plan(cap.entries(lab), history=owner.history())
    assert len(lab[2]) == 5


def test_reject_rehashed_false_terminal_before_commit(lab, owner, monkeypatch):
    draft = cap.entries(lab)[0]
    pins = []
    original = FailureCustody.keep

    def stop(self, key, pin):
        if key.endswith(".receipt"):
            raise OSError("witness stopped")
        original(self, key, pin)

    with monkeypatch.context() as mp:
        mp.setattr(FailureCustody, "keep", stop)
        with pytest.raises(OSError):
            hand.block(lab, owner.history, mp, item=draft, pins=pins)
    history = owner.history()
    path = history.root / "0.receipt"
    expected = s.read_v1(path)
    wrong = dict(expected, known_ns=expected["known_ns"] - 1)
    path.unlink()
    s.publish_v1(path, wrong)
    with pytest.raises(ValueError, match="CUSTODY_TERMINAL"):
        owner.keep(history._address(path.name), s.dg(wrong))
    assert owner.checkpoint()[0] == 1
    path.unlink()
    s.publish_v1(path, expected)
    state = hand.single(lab, owner.history, "prior", item=draft, pins=pins)
    assert state["status"] == "BLOCKED" and len(lab[2]) == 5
    assert owner.checkpoint()[0] == 2


def test_single_pass_per_planning_snapshot(lab, owner, monkeypatch):
    from scripts.ops import offline_schedule_failure_custody_v1 as custody

    hand.block(lab, owner.history, monkeypatch)
    hand.single(lab, owner.history, "next")
    seen = []
    read = custody._file

    def track(path):
        if path.parent == owner.root and path.name != "policy.json":
            seen.append(path.name)
        return read(path)

    monkeypatch.setattr(custody, "_file", track)
    plan = cap.plan(cap.entries(lab), history=owner.history())
    assert seen == ["0.claim", "0.receipt", "1.claim", "1.receipt"]
    assert all(not row["followup"]["questions"] for row in plan["body"]["days"])


def test_claim_recovery_after_independent_write(lab, owner, monkeypatch):
    item = cap.entries(lab)[0]
    with monkeypatch.context() as mp:
        save = FailureCustody.keep

        def after(self, key, digest):
            save(self, key, digest)
            raise OSError("after custody commit")

        mp.setattr(FailureCustody, "keep", after)
        with pytest.raises(OSError):
            hand.single(lab, owner.history, "first", item=item)
    assert owner.checkpoint()[0] == 1 and not lab[2]
    result = hand.single(lab, owner.history, "first", item=item)
    assert result["status"] == "PROPOSAL_ONLY" and owner.checkpoint()[0] == 2
    assert len(lab[2]) == 8


def test_successful_programme_keeps_receipt_but_never_returns_late(owner, lab):
    items = cap.entries(lab)
    profile = cap.profile(items)
    quoted = cap.plan(items, storage_profile=profile, history=owner.history())
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            quoted,
            trusted=quoted["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
            history=owner.history(),
        )

    result = run()
    assert result["status"] == "PROPOSAL_ONLY" and result["authority"] == "NONE"
    record = owner.evidence(owner.lookup(owner.history()._address("0.receipt")))["body"]
    assert record["original"]["heads"] == list(heads.values())
    assert record["evidence"] == [[], []] and record["original"]["sources"] == []
    lab[3](quoted["body"]["custody"]["deadline_ns"])
    with pytest.raises(ValueError, match="CUSTODY_LATE"):
        run()
    assert len(lab[2]) == 16 and owner.checkpoint()[0] == 2
