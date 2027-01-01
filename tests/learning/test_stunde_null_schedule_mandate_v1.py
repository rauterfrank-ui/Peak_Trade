"""Private temporary custody and generated test keys. No real approval or operator."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import pytest

from scripts.ops import offline_schedule_inputs_v1 as inputs
from tests.learning import test_stunde_null_schedule_commission_v1 as f
from tests.learning.test_stunde_null_schedule_commission_v1 import (
    lab as lab,
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
m, q, duty, s = inputs.api.mandates, f.q, f.duty, f.s


@pytest.fixture
def feed(lab, pressure, monkeypatch):
    monkeypatch.setattr(duty, "now", f.capacity.p.clock)
    now = duty.now()
    revision = "f" * 40

    def check_release(r, v):
        assert r == revision and v == "offline-test"

    monkeypatch.setattr(q, "_release", check_release)
    keys = f.fake_keys()
    entries = f.capacity.entries(lab)
    profile = f.capacity.profile(entries)
    parent = Path(profile["office"]).parent
    cycle = profile["cycle"]
    archive = f.make(parent, cycle)
    f.budget(profile, archive)
    roster, targets, dates = {}, {}, []
    first = int(next(iter(profile["days"])))
    for item in entries:
        draft = item["draft"]
        (day,) = draft["windows"]
        targets[day] = dict(
            root=item["root"], records=draft.pop("records"), register=draft.pop("register")
        )
        roster[day] = dict(
            universe=item["universe"],
            options=draft["qualification"].pop("days")[day],
            funding=draft["journal"].pop("funding")[day],
        )
        draft["journal"]["keys"] = {
            channel: {r: f.public(keys)[r][0] for r in ("author", "witness")}
            for channel in q.ready.study.CHANNELS
        }
        a = int(day) + 4 * s.DAY
        window = dict(
            first_close=q.ctx._iso(a),
            search_at=q.ctx._iso(a + 361 * s.MIN),
            second_close=q.ctx._iso(a + 364 * s.MIN),
            extra_fast=7,
            tolerance=0.1,
        )
        dates.append(dict(slot=5, window=window, draft=draft, constraints=item["constraints"]))
    stress = deepcopy(f.trial.POLICY)
    measured = dict(
        source=profile.pop("basis"),
        bytes=profile.pop("bytes"),
        known_ns=now,
        overhead_ns=duty.NS,
        replay_ns=duty.NS // 100,
    )
    custody = profile.pop("custody")
    profile.pop("cycle")
    measured.update(
        primary_bytes=custody["primary_bytes"],
        witness_bytes=custody["witness_bytes"],
        scope=inputs.scope(archive, targets, profile, roster),
    )
    values = dict(
        candidates=roster,
        comparison=dict(
            stress=stress,
            minimum_edge=q.comparison_criteria(0.25)["minimum_edge"],
            baseline=dict(example="unit test"),
            rationale=dict.fromkeys(["minimum_edge", *stress], "test"),
        ),
        calendar=dict(first_open_ns=first, lead_ns=s.MIN, advance_ns=s.MIN, days=dates),
        capacity=dict(
            targets=targets,
            measurement=measured,
            timing=dict(
                start_ns=now,
                occupied=[],
                storage_profile=profile,
            ),
        ),
    )
    common = dict(
        cycle=cycle,
        revision=revision,
        generation=1,
        known_ns=now,
        until_ns=now + 10 * s.DAY,
        authority="NONE",
    )
    index = dict(
        common,
        schema=inputs.VERSION,
        custody=archive.trusted,
        release="offline-test",
        keys=f.public(keys),
        roles={r: r for r in m.ROLES},
    )
    t = SimpleNamespace(
        archive=archive,
        values=values,
        keys=keys,
        index=index,
        active=None,
        proofs=None,
        observations=lab[2],
        wake=lab[3],
        records={},
    )

    def build():
        t.files = {}
        index["sources"] = {}
        for name, value in values.items():
            body = dict(common, source=name, value=value)
            body.update(t.records.get(name, {}))
            packet = s.sealed(deepcopy(body))
            index["sources"][name] = packet["sha256"]
            t.files[packet["sha256"]] = packet
        t.origin = s.dg(index)
        t.files[t.origin] = s.sealed(deepcopy(index))

    t.build = build
    t.build()
    t.intake = inputs.Intake(
        archive,
        lambda: False,
        lambda _: t.origin,
        lambda pin: t.files.get(pin),
        lambda _: t.active,
        lambda _: t.proofs,
    )

    def sign():
        t.offer = t.intake.poll()["body"]
        assert t.offer["status"] == "AWAITING_CONFIRMATIONS"
        t.case = t.offer["case"]
        t.active = s.dg(t.case)
        t.proofs = f.confirmations(t.case, t.keys, duty.now())

    t.sign = sign
    return t


def test_private_inbox_to_existing_planner_and_restart(feed, monkeypatch):
    t = feed
    root = t.archive.root.parent / "delivery"
    root.mkdir(mode=0o700)
    reader = inputs.Inbox(root, duty.storage._identity(str(root)))
    t.intake = replace(t.intake, read=reader)
    for pin, packet in t.files.items():
        missing = t.intake.poll()["body"]
        assert missing["status"] == "AWAITING_INPUTS"
        s.publish_v1(root / (pin + ".json"), packet["body"])
    t.sign()
    order = t.offer["proposal"]["body"]
    days = list(t.values["candidates"])
    assert [row["day"] for row in order["plan"]["body"]["days"]] == days
    profile = order["plan"]["body"]["storage"]["body"]["profile"]
    measurement = t.values["capacity"]["measurement"]
    assert profile["basis"] == s.dg(measurement) and profile["bytes"] == measurement["bytes"]
    assert profile["cycle"] == t.archive.cycle
    assert profile["custody"]["witness"] == str(t.archive.witness)
    assert order["plan"]["body"]["replay_ns"] == measurement["replay_ns"]
    for day in days:
        term = order["terms"][day]
        assert term["comparison"]["criteria"] == q.comparison_criteria(0.25)
        assert term["series"]["days"][0]["stress"] == f.trial.POLICY
        assert set(term["series"]["days"][0]) == {"slot", "criteria", "stress"}
        q._comparison(term["series"], term["comparison"])
    owner = t.intake.poll()
    assert owner.trusted == t.case["request"] and not t.observations
    assert t.archive.lookup("commission/request") is None
    again = replace(
        t.intake, read=lambda _: pytest.fail("replanning"), archive=replace(t.archive)
    ).poll()
    assert again.trusted == owner.trusted

    class Stop(Exception):
        pass

    def inspect(order, profile, entries):
        assert len(entries) == 2 and len(t.observations) == 16
        assert all(t.archive.heads(d)[1] for d in days)
        raise Stop

    monkeypatch.setattr(f.api, "_propose", inspect)
    with pytest.raises(Stop):
        again.advance(wait_until=t.wake, provide=None)
    assert t.archive.lookup("programme") is None


@pytest.mark.parametrize("role", m.ROLES)
def test_each_independent_signature_required(feed, role):
    t = feed
    t.sign()
    row = next(iter(t.proofs[role].values()))
    row["signature"] = "00" * 64
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.intake.poll()
    assert not t.observations and not t.archive.lookup("commission/mandate")


@pytest.mark.parametrize(
    "wrong,reason",
    [
        ("key", "MANDATE_KEYS"),
        ("journal", "MANDATE_CHANNELS"),
        ("alias", "COMMISSION_ROLES"),
        ("future", "INPUT_SOURCE"),
        ("expired", "INPUT_SOURCE"),
        ("generation", "INPUT_SOURCE"),
        ("unit", "INPUT_UNIT"),
        ("minimum", "QUAL_COMPARISON"),
        ("stress", "STRESS"),
        ("reason", "INPUT_RATIONALE"),
        ("missing", "INPUT_UNIVERSE"),
        ("target", "INPUT_MEASUREMENT"),
        ("days", "INPUT_DAY"),
        ("bound", "STORAGE_BOUNDS"),
        ("budget", "BOOT_CAPACITY"),
        ("override", "INPUT_OVERRIDE"),
        ("release", "INPUT_SOURCE"),
    ],
)
def test_bad_original_even_with_new_digest(feed, wrong, reason):
    t = feed
    day = next(iter(t.values["candidates"]))
    policy, capacity = t.values["comparison"], t.values["capacity"]
    grid, index = t.values["calendar"], t.index
    if wrong == "key":
        index["keys"]["custodian"] = index["keys"]["author"]
    if wrong == "journal":
        index["keys"]["author"] = f.public(f.fake_keys())["author"]
    if wrong == "alias":
        index["roles"]["custodian"] = "ＲＥＡＤＥＲ"
    if wrong == "future":
        t.records["capacity"] = dict(known_ns=duty.now() + 1)
    if wrong == "expired":
        t.records["capacity"] = dict(until_ns=duty.now())
    if wrong == "generation":
        t.records["calendar"] = dict(generation=True)
    if wrong == "unit":
        policy["minimum_edge"]["unit"] = "BPS"
    if wrong == "minimum":
        policy["minimum_edge"]["minimum"] = True
    if wrong == "stress":
        policy["stress"]["funding_minutes"] = 0
    if wrong == "reason":
        policy["rationale"]["alpha"] = " "
    if wrong == "missing":
        t.values["candidates"][day]["universe"].pop()
    if wrong == "target":
        capacity["targets"][day]["root"] += "-other"
    if wrong == "days":
        grid["days"].reverse()
    if wrong == "bound":
        capacity["measurement"]["bytes"]["office"] = 0
    if wrong == "budget":
        capacity["measurement"]["overhead_ns"] = 2 * s.DAY
    if wrong == "override":
        grid["days"][0]["draft"]["records"] = "old"
    if wrong == "release":
        t.records["candidates"] = dict(revision="0" * 40)
    t.build()
    with pytest.raises(ValueError, match=reason):
        t.intake.poll()
    assert not t.observations and not t.archive.lookup("commission/request")


def test_external_files_and_independent_head(feed):
    t = feed
    root = t.archive.root.parent

    def inbox(name):
        folder = root / name
        folder.mkdir(mode=0o700)
        return inputs.Inbox(folder, duty.storage._identity(str(folder)))

    data, signatures = inbox("sources"), inbox("confirmations")
    for pin, orig in t.files.items():
        s.publish_v1(data.root / (pin + ".json"), orig["body"])

    def delivered(proofs):
        return inputs.delivered(
            t.archive,
            veto=lambda: False,
            supplies=data,
            signatures=proofs,
            latest=t.intake.latest,
            current=t.intake.current,
        )

    with pytest.raises(ValueError, match="CUSTODY_OVERLAP"):
        delivered(data)
    t.intake = delivered(signatures)
    t.sign()
    for role in m.ROLES:
        status = t.intake.poll()["body"]
        assert role in status["missing"]
        s.publish_v1(
            signatures.root / (t.active + "-" + role + ".json"),
            dict(role=role, case=t.active, proofs=t.proofs[role]),
        )
    pin = t.active
    t.active = None
    assert t.intake.poll()["body"]["missing"] == ["independent_head"]
    assert t.archive.lookup("commission/mandate") is None
    t.active = pin
    owner = t.intake.poll()
    t.active = s.dg("revoked")
    for action in (t.intake.poll, lambda: owner.advance(wait_until=None, provide=None)):
        with pytest.raises(ValueError, match="MANDATE_REVOKED|MANDATE_ORIGIN"):
            action()
    assert not t.observations and t.archive.lookup("commission/request") is None


def test_replay_and_witness_order(feed):
    t = feed
    t.sign()
    t.wake(duty.now() + 1)
    newer = f.confirmations(t.case, t.keys, duty.now())
    newer["witness"] = t.proofs["witness"]
    t.proofs = newer
    with pytest.raises(ValueError, match="JOURNAL_TIME"):
        t.intake.poll()
    t.proofs = f.confirmations(t.case, t.keys, duty.now())
    t.values["comparison"]["minimum_edge"]["minimum"] = 0.5
    t.build()
    with pytest.raises(ValueError, match="MANDATE_ORIGIN"):
        t.intake.poll()
    t.active = None
    offer = t.intake.poll()["body"]
    t.active = s.dg(offer["case"])
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.intake.poll()
    assert not t.observations and t.archive.lookup("commission/mandate") is None


def test_time_loss_and_revocation_during_call(feed):
    t = feed
    t.sign()

    def rotate(pin):
        t.origin = s.dg("other")
        return t.proofs

    with pytest.raises(ValueError, match="INPUT_CHANGED"):
        replace(t.intake, confirmations=rotate).poll()
    t.build()

    def revoke(pin):
        t.active = None
        return t.proofs

    response = replace(t.intake, confirmations=revoke).poll()
    assert response["body"]["missing"] == ["independent_head"]
    t.wake(t.index["until_ns"])
    with pytest.raises(ValueError, match="INPUT_INDEX"):
        t.intake.poll()
    assert not t.observations and not t.archive.lookup("commission/mandate")


def test_no_expired_inputs_or_missing_receipt_on_restart(feed):
    t = feed
    t.records["candidates"] = dict(until_ns=duty.now() + 100)
    t.build()
    t.sign()
    owner = t.intake.poll()
    t.wake(duty.now() + 100)
    with pytest.raises(ValueError, match="MANDATE_INPUT_TIME"):
        owner.advance(wait_until=None, provide=None)
    t.archive._address("commission/mandate")[1].unlink()
    with pytest.raises(ValueError, match="ESCROW_PARTIAL"):
        t.intake.poll()
    assert not t.observations


def test_no_unconfirmed_commission_or_replaced_packet(feed):
    t = feed
    t.sign()
    owner = t.intake.poll()
    with pytest.raises(ValueError, match="MANDATE_MISSING"):
        replace(owner, mandate=None).advance(wait_until=None, provide=None)
    order = t.archive.original(owner.trusted)["body"]
    order["roles"]["reader"] = "another"
    packet = s.sealed(order)
    t.archive.retain(packet, trusted=packet["sha256"])
    with pytest.raises(ValueError, match="MANDATE_REQUEST"):
        replace(owner, trusted=packet["sha256"]).advance(wait_until=None, provide=None)
    assert t.archive.lookup("commission/request") is None and not t.observations


def test_directory_replaced_after_measurement(feed):
    t = feed
    root = Path(t.values["capacity"]["timing"]["storage_profile"]["vault"])
    root.rename(root.with_name("previous"))
    root.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="INPUT_MEASUREMENT"):
        t.intake.poll()
    assert not t.observations


def test_independent_lookup_takes_remaining_time(feed):
    t = feed
    t.sign()
    owner = t.intake.poll()

    def expired(_):
        t.wake(t.index["until_ns"])
        return t.active

    with pytest.raises(ValueError, match="MANDATE_TIME"):
        replace(owner, mandate=replace(owner.mandate, current=expired)).advance(
            wait_until=None, provide=None
        )
    assert not t.observations and t.archive.lookup("commission/request") is None


def test_generation_and_universe_change_invalidates_prior_roles(feed):
    t = feed
    t.sign()
    old = t.case
    t.index["generation"] = 2
    for name in inputs.SOURCES:
        t.records[name] = dict(generation=2)
    t.build()
    with pytest.raises(ValueError, match="MANDATE_ORIGIN"):
        t.intake.poll()
    t.active = t.proofs = None
    proposal = t.intake.poll()["body"]
    assert proposal["case"]["generation"] == 2
    assert proposal["case"]["request"] == old["request"]
    assert proposal["case"]["origin"] != old["origin"]
    assert not t.observations


def test_inventory_omission_cannot_reuse_capacity(feed):
    t = feed
    day = next(iter(t.values["candidates"].values()))
    native = day["universe"].pop()
    del day["options"][native], day["funding"][native]
    t.build()
    with pytest.raises(ValueError, match="INPUT_MEASUREMENT"):
        t.intake.poll()
    assert not t.observations


def test_changed_index_before_first_claim_blocks_even_if_old_mandate_is_current(feed):
    t = feed
    t.sign()
    owner = t.intake.poll()
    t.origin = s.dg("superseded")
    for action in (t.intake.poll, lambda: owner.advance(wait_until=None, provide=None)):
        with pytest.raises(ValueError, match="MANDATE_SOURCE_CHANGED"):
            action()
    assert not t.observations and not t.archive.lookup("commission/request")
