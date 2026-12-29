"""Synthetic public inputs only. Replay both the existing path and five test roles."""

import json
import shutil

import pytest

from src.ops.mf_membership_context_artifact_contract_v1 import membership_context_artifact_from_dict
from tests.ops.test_scheduled_test_slots_v1 import selection_horizon
from src.learning import stunde_null_slot3_public_v1 as public
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_slot3_prelearning_v1 import (
    NOW,
    approved as approved,
    case as case,
    env as env,
    intake,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
ALL = [1, 2, 3, 4, 5]


@pytest.fixture
def five(monkeypatch, request):
    journal = public.journal.Journal
    enqueue = journal.enqueue

    def assign(self, run, *, requested):
        return enqueue(self, run, requested=ALL)

    monkeypatch.setattr(journal, "enqueue", assign)
    c = request.getfixturevalue("case")
    c.active = c.base / "receiver/active-slots.json"
    c.active.write_text(
        json.dumps(dict(revision=c.run.sha, assignments=public.journal.assignments(ALL)))
    )
    c.scope = intake._scope(c.base, c.run)
    return c


def plan(c, mode="LEARNING", **change):
    fields = dict(instrument=c.scope["instrument"], native=c.scope["native"])
    return public.nominate(c.base, c.run, mode=mode, **(fields | change))


def replay(c, pin=None):
    return public.audit(c.base, c.run, cutoff_ns=c.clock.time_ns(), receipt_pin=pin)["body"]


def ready(c):
    c.clock.now += 0.05
    c.collect()
    c.clock.now = NOW + 4
    return c.prior()["receipt"]


def publish(c, choice):
    # A fresh, synthetic public generation. Never edit an existing selection.
    source = public.selection
    generation = c.capture.parent / "generation.json"
    gen = json.loads(generation.read_bytes())
    gen["folder"] = "capture-" + "e" * 32
    dest = c.capture.parent / gen["folder"]
    shutil.copytree(c.capture, dest, ignore=shutil.ignore_patterns("topology"))
    rank = intake.load_and_validate_ranking_snapshot_v1(
        dest / "ranking", expected_repository_sha=c.run.sha
    ).snapshot
    path = dest / "topology"
    writer = source.DurableLaneAssignmentSingleWriterV1(source.checkpoint_root_for(path))
    writer.acquire()
    try:
        source.publish_checked_lane_selections_v1(
            membership=membership_context_artifact_from_dict(choice["body"]["membership"]),
            ranking_snapshot=rank.to_dict(),
            topology_state_root_base=path,
            writer=writer,
            repository_sha=c.run.sha,
            producer_observed_at_unix=NOW,
            selection_validity_seconds=selection_horizon(rank.event_time, NOW),
        )
    finally:
        writer.release()
    generation.write_text(json.dumps(gen))


def freeze(c, n, mode="LEARNING"):
    return public.study_plan(
        c.base,
        c.run,
        n,
        nomination_pin=n["sha256"],
        mode=mode,
        comparison_pin=intake.digest_v1(dict(feature="spread", horizon_seconds=60)),
    )


@pytest.mark.parametrize("mode,other", [("TEST", False), ("LEARNING", True)])
def test_five(five, mode, other):
    c = five
    choice = {}
    if other:
        rank = intake.load_and_validate_ranking_snapshot_v1(
            c.capture / "ranking", expected_repository_sha=c.run.sha
        ).snapshot
        new = next(v for v in rank.ranked_candidates if v.venue_native_id != c.scope["native"])
        choice = dict(instrument=new.canonical_instrument_id, native=new.venue_native_id)
    n = plan(c, mode, **choice)
    assert intake._scope(c.base, c.run) == c.scope
    if other:
        with pytest.raises(ValueError, match="NOT_SELECTED"):
            freeze(c, n, mode)
        publish(c, n)
    p = freeze(c, n, mode)
    receipt = ready(c)
    kw = dict(plan_pin=p["sha256"], mode=mode, cutoff_ns=c.clock.time_ns(), receipt_pin=receipt)
    bundle = public.study_roles(c.base, c.run, p, **kw)
    result = bundle["body"]
    for number in ALL:
        role, case_data = public.read_role(
            bundle, bundle_pin=bundle["sha256"], slot=number, mode=mode, run=c.run
        )
        assert role["slot"] == number and case_data["question"]["scope"]["native"] == c.clock.native
    swapped = list(result["views"])
    swapped[1], swapped[2] = swapped[2], swapped[1]
    bad = public.sealed(dict(result, views=swapped))
    with pytest.raises(ValueError, match="ROLE_CHANGED"):
        public.read_role(bad, bundle_pin=bad["sha256"], slot=1, mode=mode, run=c.run)
    shared = result["shared"]
    q = shared["body"]["question"]
    assert q["scope"]["native"] == c.clock.native == n["body"]["native"]
    assert q["scope"]["instrument"] == n["body"]["instrument"]
    assert q["scope"]["session"] != c.run.session(3)
    rows = [v["body"] for v in result["views"]]
    assert [r["slot"] for r in rows] == [3, 1, 4, 2, 5]
    assert [r["role"] for r in rows] == [
        "DATA_QUALITY",
        "REFERENCE",
        "CONTROL",
        "REFERENCE",
        "CONTROL",
    ]
    assert len({r["session"] for r in rows}) == 5
    assert {r["case"] for r in rows} == {shared["sha256"]}
    assert len(c.clock.calls) == 13 and c.clock.closed == 1
    assert not result["runtime_verified"] and not result["training_allowed"]
    with pytest.raises(ValueError, match="ALREADY_STARTED"):
        plan(c, mode, **choice)
    with pytest.raises(ValueError, match="PLAN"):
        public.study_roles(c.base, c.run, p, **(kw | dict(mode="LIVE")))
    p["body"]["scope"]["native"] = "foreign"
    with pytest.raises(ValueError):
        public.study_roles(c.base, c.run, p, **kw)


def test_public_mandate_is_independent_of_five(case):
    c = case
    c.scope = intake._scope(c.base, c.run)
    assert replay(c)["status"] == "UNAVAILABLE"
    (c.base / "receiver/active-slots.json").write_text(
        json.dumps(dict(revision=c.run.sha, slots=[1, 3]))
    )
    with pytest.raises(ValueError, match="FIVE_REQUESTS"):
        plan(c)
    assert replay(c, ready(c))["status"] == "QUESTION_READY"


def test_no_mandate(five, monkeypatch):
    snapshot = intake.review._snapshot

    def without_third(queue, run):
        rows, deadline = snapshot(queue, run)
        del rows[3]
        return rows, deadline

    monkeypatch.setattr(intake.review, "_snapshot", without_third)
    assert replay(five)["status"] == "NOT_REQUESTED"
    assert not five.result.exists()


def test_explicit_mode_and_contract(five):
    c = five
    for changes in (dict(mode="LIVE"), dict(native="wrong"), dict(instrument="wrong")):
        with pytest.raises(ValueError):
            plan(c, **changes)
    n = plan(c)
    with pytest.raises(ValueError, match="CHOICE"):
        freeze(c, n, "TEST")
    c.active.write_text(json.dumps(dict(revision=c.run.sha, slots=[1, 2, 4, 5])))
    assert replay(c)["status"] == "UNAVAILABLE"
    assert not c.observation.exists()


def test_waits(five):
    c = five
    gen = c.capture.parent / "generation.json"
    old = gen.read_bytes()
    gen.unlink()
    assert replay(c)["status"] == "WAITING_FOR_ASSIGNMENT"
    gen.write_bytes(old)
    assert replay(c)["status"] == "WAITING_FOR_OBSERVATION"
    c.clock.now = NOW + 3600
    assert replay(c)["status"] == "NO_OBSERVATION"
    assert "question" not in replay(c) and not c.result.exists()


@pytest.mark.parametrize(
    "ticks,expected", [(1, "CHECK_QUANTITY_DEPTH"), (15, "CHECK_SPREAD_LIMIT")]
)
def test_knowledge_and_readback(five, ticks, expected):
    c = five
    c.clock.spread = ticks
    c.collect()
    c.clock.now = NOW + 3
    assert replay(c)["status"] == "WAITING_FOR_KNOWLEDGE"
    assert replay(c)["blocks_slot3_completion"] and not c.result.exists()
    c.clock.now += 1
    assert replay(c)["status"] == "UNAVAILABLE"
    receipt = c.prior()["receipt"]
    paths = public._paths(c.base, c.run)
    old = [p.read_bytes() for p in paths]
    q = replay(c, receipt)["question"]
    assert q["question"] == expected and q["fill_source"] == "NO_FILL"
    assert not q["training_allowed"] and q["receiver"] == "A"
    assert replay(c, "0" * 64)["status"] == "UNAVAILABLE"
    assert old == [p.read_bytes() for p in paths]


@pytest.mark.parametrize(
    "attack",
    ["pause", "plan", "book", "index", "mark", "native", "source", "funding", "clock", "receipt"],
)
def test_foreign_or_late_data(five, attack, monkeypatch):
    c = five
    receipt = ready(c)
    p, o, r = public._paths(c.base, c.run)
    if attack == "pause":
        (c.base / "PAUSE").touch()
    elif attack == "clock":
        monkeypatch.setattr(intake, "_stamp", lambda path: int((NOW + 3) * 1e9))
    else:
        path = {"plan": p, "receipt": r}.get(attack, o)
        data = intake.read_v1(path)
        if attack == "plan":
            data["scope"]["limit_bps"] = "999"
        elif attack == "receipt":
            data["cutoff_ns"] = data["input"]["known_ns"]
            receipt = intake.digest_v1(data)
        elif attack == "native":
            data["subscription"]["slot"]["native_id"] = "FOREIGN"
        elif attack == "mark":
            data["frame"]["connection"] = "foreign"
        elif attack == "source":
            data["sources"]["book"]["receipt"]["auth_header_sent"] = True
        elif attack == "funding":
            del data["sources"]["funding"]
        elif attack == "index":
            data["sources"]["index"]["receipt"]["acquired_at_utc"] = "2020-01-01T00:00:00Z"
        else:
            data["sources"]["book"]["body"] += " "
        path.write_text(json.dumps(dict(body=data, sha256=intake.digest_v1(data))))
    row = replay(c, receipt)
    assert row["status"] == "UNAVAILABLE" and row["blocks_slot3_completion"]
    assert "question" not in row
