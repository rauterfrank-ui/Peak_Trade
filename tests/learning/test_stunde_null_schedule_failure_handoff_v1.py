"""Private handoff probes with simulated clocks, keeper and venue."""

import pytest

from tests.learning import test_stunde_null_schedule_failure_memory_v1 as memory
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
cap, h, b, p, s = memory.cap, memory.h, memory.b, memory.p, memory.s


class Keeper:
    def __init__(self):
        self.pins = {}
        self.stop = None

    def lookup(self, key):
        return self.pins.get(key)

    def keep(self, key, pin):
        if self.stop and key.endswith(self.stop):
            raise OSError("custody unavailable")
        assert self.pins.setdefault(key, pin) == pin


@pytest.fixture
def line(lab, monkeypatch):
    store = b.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    path = lab[0].with_name("history")
    path.mkdir(mode=0o700)
    owner = Keeper()
    return lambda: b.History(path, s.dg("private"), owner)


def single(lab, line, name, *, item=None, pins=None, guard=lambda: None, **args):
    item = item or cap.entries(lab)[0]
    pins = [] if pins is None else pins
    return b.provision_study(
        lab[0].with_name(name),
        item["draft"],
        constraints=item["constraints"],
        trusted=pins[-1] if pins else None,
        guard=guard,
        wait_until=lab[3],
        checkpoint=pins.append,
        history=line(),
        **args,
    )


def block(lab, line, monkeypatch, **args):
    with monkeypatch.context() as mp:
        memory.windows.vary_books(lab, mp, {5: 300})
        return single(lab, line, "prior", **args)


def test_blocked_to_answered_to_clean_after_restart(lab, line, monkeypatch):
    old = block(lab, line, monkeypatch)
    assert old["status"] == "BLOCKED" and len(lab[2]) == 5
    later = single(lab, line, "later")
    [fid] = later["followup"]["questions"]
    assert later["followup"]["questions"][fid]["native"] == h.ADA
    assert later["result"]["followup"]["answered"] == [fid]
    assert later["followup"]["sources"] == old["failure_memory"]
    assert not cap.plan(cap.entries(lab), history=line())["body"]["days"][0]["followup"][
        "questions"
    ]
    assert len(lab[2]) == 13 and len(line().keeper.pins) == 4


def test_blocked_joint_plan_to_independent_plan(lab, line, monkeypatch):
    items = cap.entries(lab)
    profile = cap.profile(items)

    def plan():
        return cap.plan(items, storage_profile=profile, history=line())

    first = plan()
    assert not list(line().root.iterdir()) and not line().keeper.pins
    assert str(line().root) in first["body"]["storage"]["body"]["locations"]
    heads = dict.fromkeys(profile["days"])

    def run(history):
        return b.provision_studies(
            items,
            first,
            trusted=first["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
            history=history,
        )

    with pytest.raises(ValueError, match="HANDOFF_REQUIRED"):
        run(None)
    assert not any(heads.values()) and not lab[2]
    with monkeypatch.context() as mp:
        memory.windows.vary_books(lab, mp, {13: 300})
        state = run(line())
    assert state["status"] == "BLOCKED" and run(line()) == state
    assert len(lab[2]) == 13
    next_plan = cap.plan(cap.entries(lab), history=line())["body"]
    assert all(len(r["followup"]["questions"]) == 1 for r in next_plan["days"])
    assert next_plan["failure_memory"] == state["failure_memory"]
    assert len(line().keeper.pins) == 2 and len(lab[2]) == 13


def test_interrupted_publication_cold_resume_exactly_once(lab, line, monkeypatch):
    draft = cap.entries(lab)[0]
    pins = []
    owner = line().keeper
    owner.stop = ".receipt"
    with pytest.raises(OSError, match="custody"):
        block(lab, line, monkeypatch, item=draft, pins=pins)
    assert len(lab[2]) == 5 and len(owner.pins) == 1
    with pytest.raises(ValueError, match="HANDOFF_PIN"):
        cap.plan(cap.entries(lab), history=line())
    owner.stop = None

    def resume():
        return single(lab, line, "prior", item=draft, pins=pins)

    state = resume()
    assert state["status"] == "BLOCKED" and len(owner.pins) == 2
    owner.stop = ".claim"
    assert resume() == state and len(lab[2]) == 5
    assert (
        cap.plan(cap.entries(lab), history=line())["body"]["failure_memory"]
        == state["failure_memory"]
    )


def test_unconfirmed_initial_cannot_authorize_itself(lab, line, tmp_path):
    ref = memory.research(tmp_path)
    draft = cap.entries(lab)[0]
    line().keeper.stop = ".claim"
    with pytest.raises(OSError):
        single(lab, line, "start", item=draft, failure_memory=[ref, ref])
    line().keeper.stop = None
    with pytest.raises(ValueError, match="HANDOFF_UNCONFIRMED"):
        single(lab, line, "start", item=draft)
    assert not lab[2]
    pins = []
    state = single(lab, line, "start", item=draft, failure_memory=[ref, ref], pins=pins)
    assert len(state["followup"]["sources"]) == 1
    assert single(lab, line, "start", item=draft, pins=pins) == state
    with pytest.raises(ValueError, match="HANDOFF_REPLACE"):
        cap.plan(cap.entries(lab), history=line(), failure_memory=[ref])
    later = cap.plan(cap.entries(lab), history=line())
    assert all(not row["followup"]["questions"] for row in later["body"]["days"])


def test_open_claim_blocks_competing_day(lab, line, monkeypatch):
    def fail(_):
        raise OSError("external checkpoint")

    item = cap.entries(lab)[0]
    with pytest.raises(OSError, match="checkpoint"):
        b.provision_study(
            lab[0],
            item["draft"],
            constraints=item["constraints"],
            trusted=None,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=fail,
            history=line(),
        )
    with pytest.raises(ValueError, match="HANDOFF_PENDING"):
        single(lab, line, "second")
    assert len(line().keeper.pins) == 1 and not lab[2]


@pytest.mark.parametrize(
    "bad", ["prior", "pin", "gap", "lost", "time", "line", "link", "unknown", "root", "authority"]
)
def test_damage_cannot_drop_history_or_trigger_request(lab, line, monkeypatch, bad):
    block(lab, line, monkeypatch)
    book = line()
    last = book.root / "0.receipt"
    args = {}
    if bad == "prior":
        (lab[0].with_name("prior") / "4" / "receipt.json").unlink()
    if bad == "pin":
        book.keeper.pins[book._address("0.receipt")] = "a" * 64
    if bad == "gap":
        (book.root / "0.claim").unlink()
    if bad == "lost":
        last.unlink()
    if bad == "time":
        args["start_ns"] = p.clock() - 1
    if bad == "line":
        book = b.History(book.root, s.dg("other"), book.keeper)
    if bad == "link":
        (book.root.parent / "other").hardlink_to(last)
    if bad == "unknown":
        (book.root / "orphan").touch()
    if bad == "root":
        book.root.rename(book.root.with_name("elsewhere"))
        book.root.mkdir(mode=0o700)
    if bad == "authority":
        data = s.read_v1(last)
        last.unlink()
        s.publish_v1(last, dict(data, authority="PROPOSAL_ONLY"))
    with pytest.raises((ValueError, FileNotFoundError)):
        cap.plan(cap.entries(lab), history=book, **args)
    assert len(lab[2]) == 5


def test_veto_and_overlapping_archive_no_write(lab, line):
    def stop():
        raise RuntimeError("pause")

    with pytest.raises(RuntimeError, match="pause"):
        single(lab, line, "paused", guard=stop)
    items = cap.entries(lab)
    items[0]["root"] = str(line().root / "archive")
    with pytest.raises(ValueError, match="HANDOFF_OVERLAP"):
        cap.plan(items, history=line())
    assert not lab[2] and not list(line().root.iterdir()) and not line().keeper.pins


def test_unconfirmed_time_is_not_taken_from_disk(lab, line, monkeypatch):
    draft = cap.entries(lab)[0]
    pins = []
    book = line()
    book.keeper.stop = ".receipt"
    with pytest.raises(OSError):
        block(lab, line, monkeypatch, item=draft, pins=pins)
    path = book.root / "0.receipt"
    record = s.read_v1(path)
    path.unlink()
    s.publish_v1(path, dict(record, known_ns=record["known_ns"] - 1))
    book.keeper.stop = None
    with pytest.raises(ValueError, match="HANDOFF_CONFLICT"):
        single(lab, line, "prior", item=draft, pins=pins)
    assert len(lab[2]) == 5 and len(book.keeper.pins) == 1


def test_stale_joint_draft_cannot_reserve(lab, line, monkeypatch):
    items = cap.entries(lab)
    profile = cap.profile(items)
    plan = cap.plan(items, storage_profile=profile, history=line())
    block(lab, line, monkeypatch)
    with pytest.raises(ValueError, match="HANDOFF_FUTURE|BOOT_PROGRAMME"):
        b.provision_studies(
            items,
            plan,
            trusted=plan["sha256"],
            heads=dict.fromkeys(profile["days"]),
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=lambda *_: pytest.fail(),
            history=line(),
        )
    assert len(lab[2]) == 5 and not list(
        line().root.with_name("offline").joinpath("budget").iterdir()
    )


def test_prior_single_to_full_programme_then_no_reopening(lab, line, monkeypatch):
    prior = block(lab, line, monkeypatch)
    items = cap.entries(lab)
    profile = cap.profile(items)
    plan = cap.plan(items, storage_profile=profile, history=line())
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            plan,
            trusted=plan["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
            history=line(),
        )

    result = run()
    assert result == run() and result["authority"] == "NONE"
    for day in result["days"]:
        assert day["followup"]["sources"] == prior["failure_memory"]
        assert len(day["result"]["followup"]["answered"]) == 1
    assert len(lab[2]) == 21
    latest = cap.plan(cap.entries(lab), history=line())
    assert all(not day["followup"]["questions"] for day in latest["body"]["days"])
    assert len(line().keeper.pins) == 4
